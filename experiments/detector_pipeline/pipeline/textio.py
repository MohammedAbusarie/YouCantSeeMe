"""Text extraction and hashing helpers.

Deliberately dependency-light: DOCX is read with :mod:`zipfile` plus a regex over
``word/document.xml``, so it works on any Python 3.9+ interpreter without
python-docx. PDF needs a real parser and is therefore optional -- the caller gets
a clear :class:`ExtractionError` naming the missing extra instead of a traceback.
"""

from __future__ import annotations

import hashlib
import io
import json
import re
import unicodedata
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from typing import Dict, List, Optional

_DOCX_TOKEN = re.compile(
    r"(?P<para></w:p>)|(?P<tab><w:tab[^>]*/>)|(?P<br><w:br[^>]*/>)"
    r"|(?P<t><w:t(?:\s[^>]*)?>(?P<text>.*?)</w:t>)",
    re.S,
)
_XML_ENTITY = {"&amp;": "&", "&lt;": "<", "&gt;": ">", "&quot;": '"', "&apos;": "'"}

_W_NS = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


class ExtractionError(RuntimeError):
    """Raised when a document cannot be turned into text at all."""


def _docx_text_via_xml(xml: str) -> Optional[str]:
    """Parse the part properly; return None if it is not well-formed.

    A regex over ``w:t`` works on files written by one library and fails silently on
    files written by another: an unpaired or self-closing tag makes the non-greedy
    match swallow the XML between two runs, so run properties leak into the extracted
    text. That happened on an encoded manuscript and would have scored XML as prose.
    ElementTree costs a few milliseconds and cannot make that mistake.
    """
    try:
        root = ET.fromstring(xml)
    except ET.ParseError:
        return None
    paragraphs: List[str] = []
    for para in root.iter(f"{_W_NS}p"):
        buf: List[str] = []
        for node in para.iter():
            tag = node.tag
            if tag == f"{_W_NS}t":
                buf.append(node.text or "")
            elif tag == f"{_W_NS}tab":
                buf.append("\t")
            elif tag in (f"{_W_NS}br", f"{_W_NS}cr"):
                buf.append("\n")
        paragraphs.append("".join(buf))
    return "\n".join(paragraphs)


def sha256_bytes(blob: bytes) -> str:
    return hashlib.sha256(blob).hexdigest()


def sha256_text(text: str) -> str:
    return sha256_bytes(text.encode("utf-8"))


def sha256_file(path: str | Path) -> str:
    h = hashlib.sha256()
    with Path(path).open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _unescape(s: str) -> str:
    for k, v in _XML_ENTITY.items():
        s = s.replace(k, v)
    return s


def _docx_part_text(xml: str) -> str:
    """Paragraph text from one OOXML part.

    Prefers a real XML parse. Falls back to a token walk only when the part is not
    well-formed, because the token walk is the version that can leak run properties
    into the text when a ``w:t`` element is unpaired.
    """
    parsed = _docx_text_via_xml(xml)
    if parsed is not None:
        return parsed
    out: List[str] = []
    for m in _DOCX_TOKEN.finditer(xml):
        if m.group("para"):
            out.append("\n")
        elif m.group("tab"):
            out.append("\t")
        elif m.group("br"):
            out.append("\n")
        else:
            out.append(_unescape(m.group("text") or ""))
    return "".join(out)


def docx_text(path: str | Path, include_headers: bool = False) -> str:
    """Paragraph-per-line text from a .docx, straight out of the OOXML parts."""
    with zipfile.ZipFile(path) as zf:
        names = set(zf.namelist())
        parts = ["word/document.xml"]
        if include_headers:
            parts += [n for n in zf.namelist() if re.match(r"word/(header|footer)\d*\.xml$", n)]
        chunks: List[str] = []
        for part in parts:
            if part not in names:
                continue
            xml = zf.read(part).decode("utf-8", errors="replace")
            text = _docx_part_text(xml).strip("\n")
            if text:
                chunks.append(text)
    return _normalise_ws("\n".join(chunks))


def docx_paragraphs(path: str | Path) -> List[str]:
    """Paragraph list; keeps empty entries out but preserves reading order."""
    text = docx_text(path)
    return [p.strip() for p in text.split("\n\n") if p.strip()]


def docx_paragraph_list(path: str | Path) -> List[str]:
    """One entry per Word paragraph.

    ``docx_text`` normalises whitespace, which can merge paragraphs that were
    separated by a single newline. For paragraph-level scoring we want the real
    boundary, so this reads the part again and splits on the ``w:p`` breaks.
    """
    with zipfile.ZipFile(path) as zf:
        names = set(zf.namelist())
        if "word/document.xml" not in names:
            raise ExtractionError(f"{path} has no word/document.xml")
        xml = zf.read("word/document.xml").decode("utf-8", errors="replace")
        raw = _docx_part_text(xml)
    out: List[str] = []
    for line in raw.split("\n"):
        s = re.sub(r"[ \t\u00a0]+", " ", line).strip()
        if s:
            out.append(s)
    return out


def document_paragraphs(path: str | Path) -> List[str]:
    """Paragraphs for any supported type: one per Word paragraph, blanks elsewhere."""
    p = Path(path)
    suffix = p.suffix.lower()
    if suffix == ".docx":
        return docx_paragraph_list(p)
    if suffix == ".txt":
        return [s.strip() for s in Path(p).read_text(encoding="utf-8", errors="replace").split("\n") if s.strip()]
    return paragraphs(read_text(p))


def pdf_text(path: str | Path) -> str:
    try:
        import fitz  # PyMuPDF
    except Exception as exc:  # pragma: no cover - optional dependency
        raise ExtractionError(
            "PDF extraction needs PyMuPDF (pip install pymupdf); "
            "use the .docx form or install it in the job's venv"
        ) from exc
    out: List[str] = []
    with fitz.open(str(path)) as doc:
        for page in doc:
            out.append(page.get_text("text"))
    return _normalise_ws("\n\n".join(out))


def txt_text(path: str | Path) -> str:
    return _normalise_ws(Path(path).read_text(encoding="utf-8", errors="replace"))


def read_text(path: str | Path) -> str:
    p = Path(path)
    suffix = p.suffix.lower()
    if suffix == ".docx":
        return docx_text(p)
    if suffix == ".pdf":
        return pdf_text(p)
    if suffix in (".txt", ".md", ".csv", ".json"):
        return txt_text(p)
    raise ExtractionError(f"unsupported document type: {suffix}")


def _normalise_ws(text: str) -> str:
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"[ \t\u00a0]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def paragraphs(text: str) -> List[str]:
    return [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]


def words(text: str) -> List[str]:
    return re.findall(r"[A-Za-z][A-Za-z'\u2019-]*", text)


def word_count(text: str) -> int:
    return len(words(text))


def sentences(text: str) -> List[str]:
    parts = re.split(r"(?<=[.!?])[\"')\]]?\s+", text)
    return [p.strip() for p in parts if p.strip()]


def load_corpus(path: str | Path) -> List[Dict[str, object]]:
    """A corpus is JSONL or a JSON list of records with ``text`` and ``label``.

    ``label == 1`` means "written by a machine", ``0`` means "written by a human".
    Records may also carry ``doc``, ``index`` and any metadata; nothing is required
    beyond ``text`` and ``label``.
    """
    p = Path(path)
    raw = p.read_text(encoding="utf-8", errors="replace")
    if p.suffix.lower() == ".jsonl":
        rows = [json.loads(line) for line in raw.splitlines() if line.strip()]
    else:
        rows = json.loads(raw)
        if isinstance(rows, dict):
            rows = rows.get("records", rows.get("rows", []))
    out: List[Dict[str, object]] = []
    for i, rec in enumerate(rows):
        text = str(rec.get("text", "")).strip()
        if not text:
            continue
        label = rec.get("label", rec.get("is_ai", rec.get("machine")))
        if label is None:
            # paragraph corpora built from a paid report carry the scanner's own mask
            label = rec.get("turnitin_flag", rec.get("flagged"))
        out.append(
            {
                "id": str(rec.get("id", f"rec{i:05d}")),
                "doc": str(rec.get("doc", "unknown")),
                "index": int(rec.get("index", i)),
                "text": text,
                "label": None if label is None else int(bool(label)),
                "meta": {k: v for k, v in rec.items() if k not in ("text", "label", "is_ai", "machine")},
            }
        )
    return out


def write_corpus(path: str | Path, records: List[Dict[str, object]]) -> None:
    Path(path).write_text(
        "\n".join(json.dumps(r, ensure_ascii=False) for r in records) + "\n", encoding="utf-8"
    )


def script_histogram(text: str) -> Dict[str, int]:
    """Counts of letters by Unicode script-ish bucket, for provenance checks."""
    out: Dict[str, int] = {
        "latin": 0, "cyrillic": 0, "greek": 0, "armenian": 0, "cherokee": 0,
        "hebrew": 0, "arabic": 0, "other": 0, "invisible": 0, "replacement": 0,
    }
    for ch in text:
        if ch == "\ufffd":
            out["replacement"] += 1
            continue
        cat = unicodedata.category(ch)
        if cat in ("Cf", "Cc") and ch not in "\n\t":
            out["invisible"] += 1
            continue
        if not ch.isalpha():
            continue
        try:
            name = unicodedata.name(ch)
        except ValueError:
            out["other"] += 1
            continue
        if "CYRILLIC" in name:
            out["cyrillic"] += 1
        elif "GREEK" in name:
            out["greek"] += 1
        elif "ARMENIAN" in name:
            out["armenian"] += 1
        elif "CHEROKEE" in name:
            out["cherokee"] += 1
        elif "HEBREW" in name:
            out["hebrew"] += 1
        elif "ARABIC" in name:
            out["arabic"] += 1
        elif "LATIN" in name:
            out["latin"] += 1
        else:
            out["other"] += 1
    return out


def stream_hash(rows: List[Dict[str, object]]) -> str:
    buf = io.StringIO()
    for r in rows:
        buf.write(json.dumps(r, sort_keys=True, ensure_ascii=False))
        buf.write("\n")
    return sha256_text(buf.getvalue())
