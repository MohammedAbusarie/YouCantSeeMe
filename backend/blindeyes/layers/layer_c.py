"""Layer C: glyph-equivalence variants and non-breaking joiners.

Selects Unicode characters whose outlines and metrics are identical in the target typeface
(verified against the font's ``cmap``/``glyf``/``hmtx`` tables) so a document keeps its exact
line breaking while the character stream differs.  This is the classic "same picture,
different bytes" study object for extraction and normalisation research.
"""

from __future__ import annotations

import random
import re
from typing import Dict, List, Optional, Set, Tuple

from ..config import LayerCConfig
from ..fonts.confusables import FORBIDDEN_ZERO_WIDTH, SAFE_ZERO_WIDTH
from .layer_a import is_rtl_text

_URL_OR_EMAIL_RE = re.compile(
    r"(?:https?://\S+|www\.\S+|[\w.+-]+@[\w-]+\.[\w.-]+)",
    re.IGNORECASE,
)
_WORD_RE = re.compile(r"[A-Za-z]+")


def _in_ligature_or_kern_char(
    text: str,
    idx: int,
    ligature_pairs: Set[str],
    kerning_pairs: Set[Tuple[str, str]],
) -> bool:
    """Return True if ``text[idx]`` participates in any ligature or kerning pair."""
    n = len(text)
    ch = text[idx]
    if idx > 0 and (text[idx - 1], ch) in kerning_pairs:
        return True
    if idx + 1 < n and (ch, text[idx + 1]) in kerning_pairs:
        return True
    if idx > 0 and text[idx - 1 : idx + 1] in ligature_pairs:
        return True
    if idx + 1 < n and text[idx : idx + 2] in ligature_pairs:
        return True
    if idx >= 2 and text[idx - 2 : idx + 1] in ligature_pairs:
        return True
    if idx >= 1 and idx + 1 < n and text[idx - 1 : idx + 2] in ligature_pairs:
        return True
    if idx + 2 < n and text[idx : idx + 3] in ligature_pairs:
        return True
    return False


def _between_ligature_or_kern(
    text: str,
    idx: int,
    ligature_pairs: Set[str],
    kerning_pairs: Set[Tuple[str, str]],
) -> bool:
    """Return True if inserting a ZW char after ``text[idx]`` splits a ligature or kern pair."""
    n = len(text)
    if idx + 1 >= n:
        return False
    if (text[idx], text[idx + 1]) in kerning_pairs:
        return True
    if text[idx : idx + 2] in ligature_pairs:
        return True
    if idx >= 1 and text[idx - 1 : idx + 2] in ligature_pairs:
        return True
    if idx + 3 <= n and text[idx : idx + 3] in ligature_pairs:
        return True
    return False


def apply_layer_c(
    text: str,
    config: LayerCConfig,
    rng: random.Random,
    verified_homoglyphs: Dict[str, str],
    ligature_pairs: Optional[Set[str]] = None,
    kerning_pairs: Optional[Set[Tuple[str, str]]] = None,
    is_equation: bool = False,
    exclude_words: Optional[Set[str]] = None,
    verified_zero_width: Optional[List[str]] = None,
) -> str:
    """Apply Layer C (verified homoglyphs + safe non-breaking ZW joiners) to ``text``.

    - Substitutes Latin letters ONLY when present in ``verified_homoglyphs``.
    - Inserts ONLY ``U+2060`` (WORD JOINER) or ``U+FEFF`` (never U+200B/ZWJ/ZWNJ).
    - Skips ligature and kerning pairs for both homoglyph swaps and ZW insertions.
    - When ``is_equation=True``, disables homoglyphs unless ``config.equations_homoglyphs`` is True.
    - Skips RTL text, URLs, emails, and excluded words.
    """
    if not text or not config.enabled or config.intensity <= 0.0:
        return text

    if is_rtl_text(text):
        return text

    do_homoglyphs = config.enable_homoglyphs and bool(verified_homoglyphs) and (
        (not is_equation) or config.equations_homoglyphs
    )
    do_zw = config.enable_zero_width and config.zero_width_rate > 0.0

    if not do_homoglyphs and not do_zw:
        return text

    ligs = ligature_pairs or set()
    kerns = kerning_pairs or set()
    excl = {w.lower() for w in (exclude_words or set())}

    # Protected indices: URLs, emails, excluded words
    protected = [False] * len(text)
    for m in _URL_OR_EMAIL_RE.finditer(text):
        for i in range(m.start(), m.end()):
            protected[i] = True
    if excl:
        for m in _WORD_RE.finditer(text):
            if m.group(0).lower() in excl:
                for i in range(m.start(), m.end()):
                    protected[i] = True

    zw_source = verified_zero_width if verified_zero_width is not None else SAFE_ZERO_WIDTH
    safe_zw = [ch for ch in zw_source if ch not in FORBIDDEN_ZERO_WIDTH]
    n = len(text)
    out: List[str] = []

    for i, ch in enumerate(text):
        emitted = ch
        if not protected[i]:
            # 1. Verified homoglyph substitution
            if (
                do_homoglyphs
                and ch in verified_homoglyphs
                and not _in_ligature_or_kern_char(text, i, ligs, kerns)
                and rng.random() < config.intensity
            ):
                emitted = verified_homoglyphs[ch]

        out.append(emitted)

        # 2. Safe non-breaking zero-width insertion between adjacent ASCII letters
        if (
            do_zw
            and safe_zw
            and not protected[i]
            and i + 1 < n
            and not protected[i + 1]
            and ch.isascii()
            and ch.isalpha()
            and text[i + 1].isascii()
            and text[i + 1].isalpha()
            and not _between_ligature_or_kern(text, i, ligs, kerns)
            and rng.random() < (config.intensity * config.zero_width_rate)
        ):
            out.append(rng.choice(safe_zw))

    return "".join(out)
