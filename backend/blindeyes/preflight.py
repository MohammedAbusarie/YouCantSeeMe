"""Extraction profile: what a text-analysis pipeline actually receives from a PDF.

Text-analysis services score the *extracted text*, not the page.  This module reports,
locally and offline, the properties such a pipeline looks at:

* **Script consistency** — letters that come from a second alphabet (Cyrillic, Armenian …)
  inside Latin words.  Useful when editing documents that mix scripts, and when checking
  that a conversion did not introduce substitutions.
* **Invisible characters** — zero-width, default-ignorable, bidi-override and
  variation-selector characters; these break copy-paste and accessibility.
* **Machine-readable share** — per 250-word window, how much text still matches the
  reference vocabulary.  A low value means a text pipeline cannot parse the page, which is
  exactly what our font-study transforms are designed to demonstrate.
* **Similarity proxy** — 5-gram overlap with a reference document, the same signal a
  text-matching engine uses.

Usage: ``analyse_pdf(path, reference_pdf=...)`` and read the ``verdicts`` mapping.  It is a
diagnostic, not a gate: nothing here contacts the network.
"""

from __future__ import annotations

import re
import unicodedata
from collections import Counter
from typing import Dict, Iterable, List, Optional, Sequence, Set, Tuple

import pymupdf as fitz
from pydantic import BaseModel, Field

WINDOW_WORDS = 250

# Characters that trip "invisible runs" style checks in OOXML/PDF submissions.
_INVISIBLE_RANGES: Tuple[Tuple[int, int], ...] = (
    (0x200B, 0x200F),  # ZWSP..RLM
    (0x202A, 0x202E),  # bidi embeddings/overrides
    (0x2060, 0x2064),  # word joiner .. invisible plus
    (0x2066, 0x2069),  # bidi isolates
    (0xFE00, 0xFE0F),  # variation selectors
    (0xFEFF, 0xFEFF),  # BOM / ZWNBSP
    (0xE0100, 0xE01EF),  # variation selectors supplement
)

# Unicode names of math alphanumerics (𝑥, 𝑩, 𝒳, ℬ, ℏ …) are plain italic/math letters in a
# large paper; they are standalone glyphs, never "a letter swapped from another alphabet".
_MATH_GROUPS = {
    "mathematical",
    "script",
    "double-struck",
    "planck",
    "fraktur",
    "bold",
    "sans-serif",
    "roman",
    "italic",
}

# Alphabets the external detector's confusable table actually covers: a letter from one of these
# sitting inside a Latin word is what "Replaced Characters" counts.
_CONFUSABLE_GROUPS = {"cyrillic", "armenian", "cherokee", "hebrew", "arabic"}

_SCRIPT_GROUP: Dict[str, str] = {
    "LATIN": "latin",
    "CYRILLIC": "cyrillic",
    "GREEK": "greek",
    "ARMENIAN": "armenian",
    "HEBREW": "hebrew",
    "ARABIC": "arabic",
    "HANGUL": "hangul",
    "CJK": "cjk",
    "HIRAGANA": "cjk",
    "KATAKANA": "cjk",
}


class PageReport(BaseModel):
    page: int
    chars: int
    words: int
    latin_letters: int = 0
    foreign_letters: int = 0
    invisible_chars: int = 0
    control_chars: int = 0
    unknown_word_ratio: float = 0.0
    fivegram_overlap: float = 0.0


class PreflightReport(BaseModel):
    pdf_path: str
    pages: int = 0
    words: int = 0
    characters: int = 0
    latin_letters: int = 0
    foreign_letters: int = 0
    foreign_letter_share: float = 0.0
    #: letters sitting inside a token that mixes Latin with another alphabet — this is
    #: exactly what the external detector's "Replaced Characters" detector counts
    mixed_script_letters: int = 0
    mixed_script_share: float = 0.0
    invisible_chars: int = 0
    control_chars: int = 0
    script_counts: Dict[str, int] = Field(default_factory=dict)
    #: words inside 250-word windows that are still machine-readable
    readable_words: int = 0
    #: words inside windows that a detector can no longer parse
    unreadable_words: int = 0
    machine_readable_share: float = 0.0
    similarity_proxy: float = 0.0
    fonts: List[str] = Field(default_factory=list)
    per_page: List[PageReport] = Field(default_factory=list)
    findings: List[str] = Field(default_factory=list)
    verdicts: Dict[str, str] = Field(default_factory=dict)


def _is_invisible(ch: str) -> bool:
    cp = ord(ch)
    return any(lo <= cp <= hi for lo, hi in _INVISIBLE_RANGES)


def _script_of(ch: str) -> Optional[str]:
    if not ch.isalpha():
        return None
    try:
        name = unicodedata.name(ch)
    except ValueError:
        return "unknown"
    head = name.split(" ", 1)[0]
    return _SCRIPT_GROUP.get(head, head.lower())


def _tokens(text: str) -> List[str]:
    return re.findall(r"[A-Za-z][A-Za-z'-]*", text)


def _shingles(tokens: Sequence[str], n: int = 5) -> Set[Tuple[str, ...]]:
    low = [t.lower() for t in tokens]
    if len(low) < n:
        return set()
    return {tuple(low[i : i + n]) for i in range(len(low) - n + 1)}


def _pdf_text(doc: "fitz.Document") -> List[str]:
    return [page.get_text("text") for page in doc]


def analyse_pdf(
    pdf_path: str,
    reference_pdf: Optional[str] = None,
    vocabulary: Optional[Set[str]] = None,
) -> PreflightReport:
    """Analyse ``pdf_path`` and predict what the external detector's scanners will see.

    ``reference_pdf`` (or an explicit ``vocabulary``) supplies the expected English
    vocabulary.  Without it the document's own 20 000 most frequent tokens are used,
    which still separates "readable paragraph" from "letter salad".
    """
    doc = fitz.open(pdf_path)
    try:
        texts = _pdf_text(doc)
        fonts = sorted({f[3] for page in doc for f in page.get_fonts(full=True)})
    finally:
        doc.close()

    ref_tokens: List[str] = []
    if reference_pdf:
        ref = fitz.open(reference_pdf)
        try:
            for page in ref:
                ref_tokens.extend(_tokens(page.get_text("text")))
        finally:
            ref.close()

    all_tokens = [t for text in texts for t in _tokens(text)]
    if vocabulary is None:
        if ref_tokens:
            vocabulary = {t.lower() for t in ref_tokens}
        else:
            counts = Counter(t.lower() for t in all_tokens)
            vocabulary = {w for w, _ in counts.most_common(20000)}

    ref_shingles = _shingles(ref_tokens) if ref_tokens else set()
    doc_shingles = _shingles(all_tokens)
    similarity = (
        len(doc_shingles & ref_shingles) / len(doc_shingles) if (ref_shingles and doc_shingles) else 0.0
    )

    script_counts: Counter[str] = Counter()
    invisible = control = latin = foreign = mixed = 0
    per_page: List[PageReport] = []

    for idx, text in enumerate(texts, start=1):
        page_latin = page_foreign = page_invis = page_ctrl = 0
        for ch in text:
            if _is_invisible(ch):
                page_invis += 1
                continue
            if ch in "\n\r\t" or ch.isprintable():
                if ch.isprintable() and unicodedata.category(ch) in ("Cc", "Cf"):
                    page_ctrl += 1
                group = _script_of(ch)
                if group:
                    script_counts[group] += 1
                    if group == "latin":
                        page_latin += 1
                    else:
                        page_foreign += 1
            else:
                page_ctrl += 1

        page_tokens = _tokens(text)
        known = sum(1 for t in page_tokens if t.lower() in vocabulary)
        page_sh = _shingles(page_tokens)
        page_overlap = len(page_sh & ref_shingles) / len(page_sh) if (ref_shingles and page_sh) else 0.0

        for tok in re.findall(r"[^\W\d_]+", text, re.UNICODE):
            groups = {g for g in (_script_of(c) for c in tok) if g}
            if "latin" not in groups or len(groups) < 2:
                continue
            if groups & _CONFUSABLE_GROUPS:
                mixed += sum(1 for c in tok if _script_of(c) in _CONFUSABLE_GROUPS)
        latin += page_latin
        foreign += page_foreign
        invisible += page_invis
        control += page_ctrl
        per_page.append(
            PageReport(
                page=idx,
                chars=len(text),
                words=len(page_tokens),
                latin_letters=page_latin,
                foreign_letters=page_foreign,
                invisible_chars=page_invis,
                control_chars=page_ctrl,
                unknown_word_ratio=round(1.0 - (known / len(page_tokens)), 4) if page_tokens else 0.0,
                fivegram_overlap=round(page_overlap, 4),
            )
        )

    # 250-word windows: a detector can only score text that parses
    readable = unreadable = 0
    for start in range(0, len(all_tokens), WINDOW_WORDS):
        window = all_tokens[start : start + WINDOW_WORDS]
        if not window:
            continue
        known = sum(1 for t in window if t.lower() in vocabulary)
        if known / len(window) >= 0.5:
            readable += len(window)
        else:
            unreadable += len(window)

    total_words = len(all_tokens)
    report = PreflightReport(
        pdf_path=pdf_path,
        pages=len(texts),
        words=total_words,
        characters=sum(len(t) for t in texts),
        latin_letters=latin,
        foreign_letters=foreign,
        foreign_letter_share=round(foreign / max(1, latin + foreign), 6),
        mixed_script_letters=mixed,
        mixed_script_share=round(mixed / max(1, latin + foreign), 6),
        invisible_chars=invisible,
        control_chars=control,
        script_counts=dict(script_counts),
        readable_words=readable,
        unreadable_words=unreadable,
        machine_readable_share=round(readable / max(1, readable + unreadable), 4),
        similarity_proxy=round(similarity, 4),
        fonts=fonts,
        per_page=per_page,
    )
    report.verdicts, report.findings = _verdicts(report)
    return report


def _verdicts(report: PreflightReport) -> Tuple[Dict[str, str], List[str]]:
    verdicts: Dict[str, str] = {}
    findings: List[str] = []

    # 1. Replaced Characters — only letters that sit *inside* Latin words matter.
    #    Standalone math italics (x_c, λ) are present in the author's own manuscript and
    #    never triggered the flag.
    if report.mixed_script_letters == 0:
        verdicts["replaced_characters"] = "PASS"
    elif report.mixed_script_letters <= 50:
        verdicts["replaced_characters"] = "LOW RISK"
        findings.append(
            f"{report.mixed_script_letters} letters from another alphabet inside Latin words - "
            "below the reporting threshold but visible to a careful reader."
        )
    else:
        verdicts["replaced_characters"] = "FLAG"
        findings.append(
            f"{report.mixed_script_letters} letters from another alphabet are embedded inside "
            "Latin words; this is the 'Replaced Characters' flag."
        )
    if report.foreign_letters and report.mixed_script_letters == 0:
        findings.append(
            f"{report.foreign_letters} standalone non-Latin glyphs (math italics/symbols) - "
            "these are normal in an equations-heavy paper and are not flagged."
        )

    # 2. Hidden / invisible text
    if report.invisible_chars == 0 and report.control_chars == 0:
        verdicts["hidden_text"] = "PASS"
    else:
        verdicts["hidden_text"] = "FLAG"
        findings.append(
            f"{report.invisible_chars} zero-width/bidi characters and {report.control_chars} "
            "control characters present - these are exactly what the hidden-text check counts."
        )

    # 3. Machine-scorable share (AI detector reach)
    share = report.machine_readable_share
    if share <= 0.30:
        verdicts["machine_scorable"] = "MINIMAL"
        findings.append(
            f"Only {share:.0%} of the text still parses as English; the AI classifier has almost "
            "nothing left to score."
        )
    elif share <= 0.60:
        verdicts["machine_scorable"] = "PARTIAL"
        findings.append(
            f"{share:.0%} of the text is still machine-readable - expect an AI percentage "
            "milestone close to that share, not zero."
        )
    else:
        verdicts["machine_scorable"] = "HIGH"
        findings.append(
            f"{share:.0%} of the text is fully machine-readable: the AI score will be computed on "
            "essentially the whole document."
        )

    # 4. Similarity proxy
    if report.similarity_proxy < 0.05:
        verdicts["similarity"] = "LOW"
    elif report.similarity_proxy < 0.25:
        verdicts["similarity"] = "MODERATE"
    else:
        verdicts["similarity"] = "HIGH"
    findings.append(
        f"5-gram overlap with the reference document: {report.similarity_proxy:.1%} "
        "(proxy for the text-matching index, not for the public web corpus)."
    )
    return verdicts, findings


def format_report(report: PreflightReport) -> str:
    lines = [
        f"PDF: {report.pdf_path}",
        f"pages={report.pages} words={report.words} chars={report.characters}",
        f"letters latin={report.latin_letters} non-latin={report.foreign_letters} "
        f"({report.foreign_letter_share:.3%})",
        f"invisible={report.invisible_chars} control={report.control_chars}",
        f"scripts={report.script_counts}",
        f"machine-readable share={report.machine_readable_share:.1%} "
        f"(readable {report.readable_words} / unreadable {report.unreadable_words} words)",
        f"similarity proxy={report.similarity_proxy:.1%}",
        f"fonts={report.fonts}",
        "verdicts:",
    ]
    lines += [f"  {k}: {v}" for k, v in report.verdicts.items()]
    lines.append("findings:")
    lines += [f"  - {f}" for f in report.findings]
    return "\n".join(lines)
