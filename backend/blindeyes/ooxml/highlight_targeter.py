"""PDF Highlight Targeter for Blind Eyes.

Extracts highlighted regions (both the external detector-style vector-drawn colored rectangles
and standard PDF highlight annotations) from a mirrored PDF, maps them to matching
paragraphs/sentences in the source `.docx`, and computes target coverage metrics.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

import pymupdf as fitz
from pydantic import BaseModel, Field


class HighlightRegion(BaseModel):
    """A contiguous highlighted text region extracted from a PDF page."""

    page_number: int = Field(description="1-based PDF page number")
    text: str
    word_count: int
    char_count: int
    source: str = Field(description="'vector_fill' or 'annotation'")
    color: Tuple[float, float, float] = Field(default=(0.32, 0.777, 0.855))


class HighlightExtractionResult(BaseModel):
    """Structured result of extracting highlights from a mirrored PDF."""

    pdf_path: str
    color_mode: str = "blue"
    total_pages: int = 0
    pages_with_highlights: List[int] = Field(default_factory=list)
    total_pdf_words: int = 0
    highlighted_word_count: int = 0
    highlighted_ratio: float = 0.0
    regions: List[HighlightRegion] = Field(default_factory=list)
    phrases: List[str] = Field(default_factory=list)


class HighlightCoverageReport(BaseModel):
    """Coverage report measuring how well an encoded .docx covered PDF highlights."""

    total_highlighted_phrases: int = 0
    matched_in_original_phrases: int = 0
    modified_in_encoded_phrases: int = 0
    total_highlighted_words: int = 0
    words_matched_in_original: int = 0
    words_modified_in_encoded: int = 0
    coverage_percent: float = 0.0
    overall_pdf_coverage_percent: float = 0.0
    unmatched_phrases: List[str] = Field(default_factory=list)


def _is_target_highlight_color(rgb: Tuple[float, ...], color_mode: str = "blue") -> bool:
    """Return True if an RGB fill color (0..1) represents a target highlight."""
    if len(rgb) < 3:
        return False
    r, g, b = float(rgb[0]), float(rgb[1]), float(rgb[2])

    # Ignore grayscale / white / black backgrounds
    if abs(r - g) < 0.04 and abs(g - b) < 0.04:
        return False

    mode = color_mode.lower().strip()
    if mode == "blue":
        # the external detector AI highlight is ~(0.32, 0.777, 0.855); also allow other light/medium blue/cyan highlights
        return b >= 0.65 and g >= 0.45 and r <= 0.85 and b > r + 0.10
    if mode == "yellow":
        return r >= 0.75 and g >= 0.70 and b <= 0.55
    if mode == "green":
        return g >= 0.55 and r <= 0.65 and b <= 0.70
    if mode == "pink" or mode == "red" or mode == "orange":
        return r >= 0.70 and b <= 0.75
    # "any": any non-grayscale highlight color that isn't near-white
    return min(r, g, b) < 0.92


def normalize_for_match(text: str) -> str:
    """Normalize whitespace, soft hyphens, and curly quotes/dashes for fuzzy PDF->DOCX matching."""
    if not text:
        return ""
    s = text.replace("\u00ad", "").replace("\u200b", "").replace("\ufeff", "")
    # Normalize common typographic quotes/dashes
    s = (
        s.replace("\u201c", '"')
        .replace("\u201d", '"')
        .replace("\u2018", "'")
        .replace("\u2019", "'")
        .replace("\u2013", "-")
        .replace("\u2014", "-")
        .replace("\u2212", "-")
    )
    # Remove line-break hyphenation artifacts like "re- identification" -> "re-identification" or "document- ple"
    s = re.sub(r"\s+", " ", s).strip()
    return s


def _alnum_words(text: str) -> List[str]:
    """Extract lowercase alphanumeric tokens for resilient n-gram matching."""
    return re.findall(r"[a-z0-9]+", normalize_for_match(text).lower())


def extract_pdf_highlights(pdf_path: str, color_mode: str = "blue") -> HighlightExtractionResult:
    """Extract highlighted text regions and phrases from a mirrored PDF.

    Supports both vector-drawn highlight rectangles (e.g. the external detector AI reports)
    and standard PDF Highlight annotations.
    """
    src = Path(pdf_path)
    if not src.is_file():
        raise FileNotFoundError(f"Highlighted PDF not found: {pdf_path}")

    regions: List[HighlightRegion] = []
    pages_with_highlights: List[int] = []
    total_pdf_words = 0
    highlighted_word_count = 0

    with fitz.open(str(src)) as doc:
        total_pages = len(doc)
        for page_idx, page in enumerate(doc):
            page_num = page_idx + 1
            page_rect = page.rect
            page_area = page_rect.get_area() or 1.0

            # 1. Collect vector-drawn highlight rectangles
            highlight_rects: List[Tuple[fitz.Rect, str, Tuple[float, float, float]]] = []
            for d in page.get_drawings():
                fill = d.get("fill")
                rect = d.get("rect")
                if not fill or not rect:
                    continue
                # Skip tiny lines or huge page-background boxes
                if rect.height < 4.0 or rect.width < 4.0:
                    continue
                if rect.get_area() > 0.55 * page_area:
                    continue
                if _is_target_highlight_color(fill, color_mode=color_mode):
                    rgb = (round(float(fill[0]), 3), round(float(fill[1]), 3), round(float(fill[2]), 3))
                    highlight_rects.append((fitz.Rect(rect), "vector_fill", rgb))

            # 2. Collect standard PDF Highlight annotations (type 8)
            for annot in page.annots() or []:
                if annot.type and annot.type[0] == 8:
                    colors = annot.colors or {}
                    stroke = colors.get("stroke") or colors.get("fill") or (0.32, 0.777, 0.855)
                    rgb = (
                        round(float(stroke[0]), 3),
                        round(float(stroke[1]), 3),
                        round(float(stroke[2]), 3),
                    )
                    highlight_rects.append((fitz.Rect(annot.rect), "annotation", rgb))

            words = page.get_text("words")
            total_pdf_words += len(words)
            if not highlight_rects or not words:
                continue

            # Group contiguous highlighted words on this page
            cur_words: List[str] = []
            cur_source = "vector_fill"
            cur_color = (0.32, 0.777, 0.855)
            page_hl_words = 0

            for w in words:
                w_rect = fitz.Rect(w[:4])
                w_area = w_rect.get_area()
                if w_area <= 0:
                    continue
                matched_rect: Optional[Tuple[str, Tuple[float, float, float]]] = None
                for h_rect, src_kind, rgb in highlight_rects:
                    inter = w_rect & h_rect
                    if not inter.is_empty and inter.get_area() > 0.30 * w_area:
                        matched_rect = (src_kind, rgb)
                        break

                if matched_rect is not None:
                    cur_words.append(w[4])
                    cur_source, cur_color = matched_rect
                    page_hl_words += 1
                else:
                    if cur_words:
                        phrase = normalize_for_match(" ".join(cur_words))
                        if phrase:
                            regions.append(
                                HighlightRegion(
                                    page_number=page_num,
                                    text=phrase,
                                    word_count=len(cur_words),
                                    char_count=len(phrase),
                                    source=cur_source,
                                    color=cur_color,
                                )
                            )
                        cur_words = []

            if cur_words:
                phrase = normalize_for_match(" ".join(cur_words))
                if phrase:
                    regions.append(
                        HighlightRegion(
                            page_number=page_num,
                            text=phrase,
                            word_count=len(cur_words),
                            char_count=len(phrase),
                            source=cur_source,
                            color=cur_color,
                        )
                    )

            if page_hl_words > 0:
                highlighted_word_count += page_hl_words
                pages_with_highlights.append(page_num)

    # Deduplicate phrases while preserving order
    seen: Set[str] = set()
    phrases: List[str] = []
    for reg in regions:
        if reg.text not in seen:
            seen.add(reg.text)
            phrases.append(reg.text)

    ratio = round((highlighted_word_count / total_pdf_words) * 100.0, 2) if total_pdf_words else 0.0
    return HighlightExtractionResult(
        pdf_path=str(src),
        color_mode=color_mode,
        total_pages=total_pages,
        pages_with_highlights=pages_with_highlights,
        total_pdf_words=total_pdf_words,
        highlighted_word_count=highlighted_word_count,
        highlighted_ratio=ratio,
        regions=regions,
        phrases=phrases,
    )


class TargetMatcher:
    """Fast matcher that checks whether a DOCX paragraph or sentence overlaps target phrases."""

    def __init__(
        self,
        target_phrases: Sequence[str],
        ngram_size: int = 4,
        expand_chars: int = 0,
    ) -> None:
        self.ngram_size = ngram_size
        self.expand_chars = max(0, int(expand_chars))
        self.norm_phrases: List[str] = [normalize_for_match(p) for p in target_phrases if p and p.strip()]
        self.ngrams: Set[Tuple[str, ...]] = set()
        self.short_phrases: List[str] = []

        for ph in self.norm_phrases:
            toks = _alnum_words(ph)
            if len(toks) < ngram_size:
                if len(toks) >= 2:
                    self.short_phrases.append(" ".join(toks))
            else:
                for i in range(len(toks) - ngram_size + 1):
                    self.ngrams.add(tuple(toks[i : i + ngram_size]))

    def matches_text(self, text: str) -> bool:
        """Return True if `text` overlaps any target phrase via substring or n-gram match."""
        if not self.norm_phrases or not text or not text.strip():
            return False

        norm_t = normalize_for_match(text)
        toks = _alnum_words(norm_t)
        if not toks:
            return False

        # Fast n-gram overlap check
        if len(toks) >= self.ngram_size and self.ngrams:
            for i in range(len(toks) - self.ngram_size + 1):
                if tuple(toks[i : i + self.ngram_size]) in self.ngrams:
                    return True

        # Check short phrases or if a short paragraph is contained inside a longer target phrase
        joined = " ".join(toks)
        for sp in self.short_phrases:
            if sp in joined or joined in sp:
                return True

        if len(toks) >= 2:
            for ph in self.norm_phrases:
                ph_joined = " ".join(_alnum_words(ph))
                if joined in ph_joined or ph_joined in joined:
                    return True

        return False

    def split_sentences_by_target(self, text: str) -> List[Tuple[str, bool]]:
        """Split `text` into sentence-like chunks, marking each chunk True if it matches targets."""
        if not text:
            return []
        # Split on sentence-ending punctuation followed by whitespace, keeping delimiters attached
        parts = re.split(r"(?<=[.!?])\s+", text)
        if len(parts) <= 1:
            return [(text, self.matches_text(text))]

        # Re-attach exact whitespace from original text
        result: List[Tuple[str, bool]] = []
        pos = 0
        for idx, part in enumerate(parts):
            found = text.find(part, pos)
            if found == -1:
                result.append((part, self.matches_text(part)))
                continue
            if found > pos:
                # Leading/inter-sentence whitespace: attach to previous or keep non-targeted
                ws = text[pos:found]
                if result:
                    prev_txt, prev_flag = result[-1]
                    result[-1] = (prev_txt + ws, prev_flag)
                else:
                    result.append((ws, False))
            result.append((part, self.matches_text(part)))
            pos = found + len(part)
        if pos < len(text):
            tail = text[pos:]
            if result:
                prev_txt, prev_flag = result[-1]
                result[-1] = (prev_txt + tail, prev_flag)
            else:
                result.append((tail, False))
        return result

    def get_target_intervals(self, paragraph_text: str) -> List[Tuple[int, int, bool]]:
        """Return (start, end, is_target) character intervals over the full paragraph text.

        ``expand_chars > 0`` widens every targeted run by that many characters on both
        sides (and merges the results), so a detector that scores 250-word windows
        never sees a flagged sentence surrounded by clean, machine-readable context.
        """
        chunks = self.split_sentences_by_target(paragraph_text)
        intervals: List[Tuple[int, int, bool]] = []
        pos = 0
        for txt, is_tgt in chunks:
            end = pos + len(txt)
            intervals.append((pos, end, is_tgt))
            pos = end

        if self.expand_chars <= 0 or not paragraph_text:
            return intervals

        n = len(paragraph_text)
        mask = bytearray(n)
        for start, end, is_tgt in intervals:
            if not is_tgt:
                continue
            for i in range(max(0, start - self.expand_chars), min(n, end + self.expand_chars)):
                mask[i] = 1

        rebuilt: List[Tuple[int, int, bool]] = []
        i = 0
        while i < n:
            j = i
            cur = mask[i]
            while j < n and mask[j] == cur:
                j += 1
            rebuilt.append((i, j, bool(cur)))
            i = j
        return rebuilt


def compute_highlight_coverage(
    highlight_result: HighlightExtractionResult,
    original_docx: str,
    encoded_docx: str,
) -> HighlightCoverageReport:
    """Measure how many highlighted PDF phrases/words were matched in original and modified in encoded."""
    from docx import Document

    def _extract_docx_text(path: str) -> str:
        doc = Document(path)
        parts = [p.text for p in doc.paragraphs]
        for tbl in doc.tables:
            for row in tbl.rows:
                for cell in row.cells:
                    parts.append(cell.text)
        return normalize_for_match(" ".join(parts))

    orig_text = _extract_docx_text(original_docx)
    enc_text = _extract_docx_text(encoded_docx)

    total_phrases = len(highlight_result.phrases)
    matched_orig_phrases = 0
    modified_enc_phrases = 0
    words_matched_orig = 0
    words_modified_enc = 0
    unmatched: List[str] = []

    for ph in highlight_result.phrases:
        ph_norm = normalize_for_match(ph)
        wlist = ph_norm.split()
        if not wlist:
            continue

        # Break into 5-word chunks to stay resilient against PDF line-wrap differences
        chunks = [" ".join(wlist[i : i + 5]) for i in range(0, len(wlist), 5)]
        chunks = [c for c in chunks if len(c.split()) >= 2] or [ph_norm]

        ph_matched = False
        ph_modified = False
        for ch in chunks:
            if ch in orig_text:
                ph_matched = True
                w_cnt = len(ch.split())
                words_matched_orig += w_cnt
                if ch not in enc_text:
                    ph_modified = True
                    words_modified_enc += w_cnt

        if ph_matched:
            matched_orig_phrases += 1
            if ph_modified:
                modified_enc_phrases += 1
        else:
            unmatched.append(ph_norm[:120])

    cov_pct = (
        round((words_modified_enc / words_matched_orig) * 100.0, 1)
        if words_matched_orig > 0
        else 0.0
    )
    overall_pct = (
        round((words_modified_enc / highlight_result.highlighted_word_count) * 100.0, 1)
        if highlight_result.highlighted_word_count > 0
        else 0.0
    )

    return HighlightCoverageReport(
        total_highlighted_phrases=total_phrases,
        matched_in_original_phrases=matched_orig_phrases,
        modified_in_encoded_phrases=modified_enc_phrases,
        total_highlighted_words=highlight_result.highlighted_word_count,
        words_matched_in_original=words_matched_orig,
        words_modified_in_encoded=words_modified_enc,
        coverage_percent=cov_pct,
        overall_pdf_coverage_percent=overall_pct,
        unmatched_phrases=unmatched[:15],
    )
