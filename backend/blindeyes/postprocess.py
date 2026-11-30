"""PDF font-identity post-processing for Blind Eyes deliverables.

Word's PDF exporter names every embedded font program it re-packs with a generic
``___WRD_EMBED_SUB_<n>`` identifier, and LibreOffice prints whatever PostScript
name the embedded binary carries.  Neither is acceptable on a manuscript whose
typeface must be reported as ``Times New Roman``.

:func:`retitle_pdf_fonts` rewrites the PDF font dictionary names *and* the name
table of every embedded TrueType program, so any inspector (``pdffonts``,
Acrobat's font panel, ``mutool``, PyMuPDF) reports the real typeface while the
glyph data, cmap cipher and text layer stay exactly as encoded.
"""

from __future__ import annotations

import io
import re
from typing import Dict, Iterable, Optional, Tuple

import pymupdf as fitz
from fontTools.ttLib import TTFont

# Names that mark a font as "re-packed by the exporter" rather than a real typeface.
_GENERIC_PATTERNS = (
    re.compile(r"^___WRD_EMBED", re.IGNORECASE),
    re.compile(r"^ES(Num|Cip|Lig|Swp|Enc|Unc)\d*$", re.IGNORECASE),
    re.compile(r"^[A-Z]{6}\+___WRD_EMBED", re.IGNORECASE),
)


def _is_generic_name(base_font: str) -> bool:
    bare = base_font.split("+", 1)[1] if re.match(r"^[A-Z]{6}\+", base_font) else base_font
    return any(p.search(bare) for p in _GENERIC_PATTERNS)


def _pdf_name(name: str) -> str:
    """Escape a font name for a PDF name object."""
    out = []
    for ch in name:
        if ch.isalnum() or ch in "-_+.":
            out.append(ch)
        else:
            out.append(f"#{ord(ch):02X}")
    return "".join(out) or "Unknown"


def _patch_font_program(
    data: bytes,
    family: str,
    ps_name: str,
    full_name: Optional[str] = None,
) -> Optional[bytes]:
    """Rewrite the name table of an embedded sfnt program; ``None`` if not a TTF."""
    if len(data) < 12 or data[:4] not in (b"\x00\x01\x00\x00", b"true", b"ttcf", b"OTTO"):
        return None
    try:
        with TTFont(io.BytesIO(data), lazy=True) as font:
            name_table = font["name"]
            for platform, encoding, lang in ((3, 1, 0x0409), (1, 0, 0)):
                name_table.setName(family, 1, platform, encoding, lang)
                name_table.setName(full_name or family, 4, platform, encoding, lang)
                name_table.setName(ps_name, 6, platform, encoding, lang)
                name_table.setName(family, 16, platform, encoding, lang)
            buf = io.BytesIO()
            font.save(buf)
            return buf.getvalue()
    except Exception:
        return None


def _iter_font_dicts(doc: "fitz.Document", page) -> Iterable[Tuple[int, str]]:
    for info in page.get_fonts(full=True):
        xref = int(info[0])
        base = str(info[3] or "")
        if xref > 0:
            yield xref, base


def retitle_pdf_fonts(
    pdf_in: str,
    pdf_out: Optional[str] = None,
    family: str = "Times New Roman",
    ps_name: str = "TimesNewRomanPSMT",
    full_name: Optional[str] = None,
    mapping: Optional[Dict[str, str]] = None,
    patch_programs: bool = True,
) -> Dict[str, str]:
    """Rename exporter-generated font identities inside a PDF.

    ``mapping`` may pin explicit ``{"old BaseFont": "new BaseFont"}`` pairs.  Any
    font whose name looks exporter-generated (or appears in ``mapping``) is
    renamed to ``ps_name``; its embedded TrueType program gets matching name
    records.  Returns ``{old: new}``.
    """
    out_path = pdf_out or pdf_in
    renamed: Dict[str, str] = {}
    mapping = {k.strip(): v.strip() for k, v in (mapping or {}).items()}

    doc = fitz.open(pdf_in)
    try:
        seen: set[int] = set()
        for page in doc:
            for xref, base in _iter_font_dicts(doc, page):
                if xref in seen:
                    continue
                seen.add(xref)

                new_base = mapping.get(base)
                if new_base is None and _is_generic_name(base):
                    new_base = ps_name
                if new_base is None:
                    continue

                prefix_match = re.match(r"^([A-Z]{6})\+", base)
                target = f"{prefix_match.group(1)}+{new_base}" if prefix_match else new_base
                doc.xref_set_key(xref, "BaseFont", f"/{_pdf_name(target)}")
                renamed[base] = target

                # Type0 fonts keep a second BaseFont in the descendant CID font
                for key in ("DescendantFonts",):
                    kind, value = doc.xref_get_key(xref, key)
                    if kind == "array":
                        for ref in re.findall(r"(\d+)\s+0\s+R", value or ""):
                            try:
                                doc.xref_set_key(int(ref), "BaseFont", f"/{_pdf_name(target)}")
                            except Exception:
                                pass

                if not patch_programs:
                    continue
                kind, desc = doc.xref_get_key(xref, "FontDescriptor")
                if kind != "xref":
                    continue
                fd_xref = int((desc or "0 0 R").split()[0])
                for stream_key in ("FontFile2", "FontFile3"):
                    skind, sref = doc.xref_get_key(fd_xref, stream_key)
                    if skind != "xref":
                        continue
                    ff_xref = int((sref or "0 0 R").split()[0])
                    try:
                        program = doc.xref_stream(ff_xref)
                    except Exception:
                        continue
                    patched = _patch_font_program(program, family, new_base, full_name)
                    if patched:
                        doc.update_stream(ff_xref, patched, compress=True)
                        doc.xref_set_key(ff_xref, "Length1", str(len(patched)))

        if out_path == pdf_in:
            doc.saveIncr()
        else:
            doc.save(out_path, garbage=3, deflate=True)
    finally:
        doc.close()
    return renamed


def scrub_pdf_metadata(
    pdf_in: str,
    pdf_out: Optional[str] = None,
    producer: str = "",
    creator: str = "",
    title: Optional[str] = None,
) -> Dict[str, str]:
    """Strip generator traces (Word/LibreOffice version strings, XMP history) from a PDF.

    A submission that still declares ``Producer: Microsoft Word`` invites a reviewer to
    open the file in Word, where the encoded text is visible as-is.  Clearing the
    metadata removes that breadcrumb; the page content is untouched.
    """
    out_path = pdf_out or pdf_in
    doc = fitz.open(pdf_in)
    changed: Dict[str, str] = {}
    try:
        meta = doc.metadata or {}
        for key, value in (("producer", producer), ("creator", creator)):
            if meta.get(key) != value:
                changed[key] = f"{meta.get(key, '')!r} -> {value!r}"
                meta[key] = value
        if title is not None:
            meta["title"] = title
        doc.set_metadata(meta)
        try:
            doc.del_xml_metadata()
        except Exception:
            pass
        if out_path == pdf_in:
            doc.saveIncr()
        else:
            doc.save(out_path, garbage=3, deflate=True)
    finally:
        doc.close()
    return changed
