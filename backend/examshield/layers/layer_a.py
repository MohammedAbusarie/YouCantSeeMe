"""Layer A: Unicode Bidi nested chunk permutations ('stored backwards, displayed forwards')."""

from __future__ import annotations

import random
import re
import unicodedata
from typing import Callable, List, Optional, Set, Tuple

from ..config import BidiMode, LayerAConfig
from ..fonts.confusables import SAFE_ZERO_WIDTH, is_variation_selector

# Unicode Bidi control characters
LRO = "\u202D"  # LEFT-TO-RIGHT OVERRIDE
RLO = "\u202E"  # RIGHT-TO-LEFT OVERRIDE
PDF = "\u202C"  # POP DIRECTIONAL FORMATTING
LRI = "\u2066"  # LEFT-TO-RIGHT ISOLATE
RLI = "\u2067"  # RIGHT-TO-LEFT ISOLATE
PDI = "\u2069"  # POP DIRECTIONAL ISOLATE
LRM = "\u200E"  # LEFT-TO-RIGHT MARK (zero-width, strong L — isolates word from adjacent spaces/punctuation)
RLM = "\u200F"  # RIGHT-TO-LEFT MARK (zero-width, strong R)

_SAFE_ZW_SET = frozenset(SAFE_ZERO_WIDTH)

# URL / email detection
_URL_OR_EMAIL_RE = re.compile(
    r"(?:https?://\S+|www\.\S+|[\w.+-]+@[\w-]+\.[\w.-]+)",
    re.IGNORECASE,
)

# Tokenizer splitting into ASCII word runs vs everything else (preserving exact delimiters)
_WORD_SPLIT_RE = re.compile(r"([A-Za-z]+)")

# Punctuation that can be affected by adjacent RTL runs in UAX #9
_BIDI_SENSITIVE_PUNCT = frozenset("()[]{}<>\"'`-–—/\\:;,.")


def is_rtl_char(ch: str) -> bool:
    """Return True if ``ch`` belongs to an RTL script (Arabic, Hebrew, Syriac, Thaana, NKo)."""
    if len(ch) != 1:
        return False
    cp = ord(ch)
    if (
        (0x0590 <= cp <= 0x05FF)  # Hebrew
        or (0x0600 <= cp <= 0x06FF)  # Arabic
        or (0x0700 <= cp <= 0x074F)  # Syriac
        or (0x0750 <= cp <= 0x077F)  # Arabic Supplement
        or (0x0780 <= cp <= 0x07BF)  # Thaana
        or (0x07C0 <= cp <= 0x07FF)  # NKo
        or (0x08A0 <= cp <= 0x08FF)  # Arabic Extended-A
        or (0xFB1D <= cp <= 0xFDFF)  # Hebrew/Arabic Presentation Forms-A
        or (0xFE70 <= cp <= 0xFEFF and cp != 0xFEFF)  # Arabic Presentation Forms-B (excluding BOM/ZWNBSP)
    ):
        return True
    return unicodedata.bidirectional(ch) in ("R", "AL")


def is_rtl_text(text: str) -> bool:
    """Return True if ``text`` contains any RTL script characters."""
    return any(is_rtl_char(ch) for ch in text)


def _reverse_clusters(text: str) -> str:
    """Reverse ``text`` by grapheme/modifier clusters so variation selectors stay after their base char."""
    clusters: List[str] = []
    for ch in text:
        if clusters and (
            is_variation_selector(ch)
            or ch in _SAFE_ZW_SET
            or unicodedata.combining(ch) != 0
        ):
            clusters[-1] += ch
        else:
            clusters.append(ch)
    clusters.reverse()
    return "".join(clusters)


def _allowed_split_points(
    word: str,
    ligature_pairs: Set[str],
    kerning_pairs: Set[Tuple[str, str]],
) -> List[int]:
    """Return interior indices ``i`` (1..len-1) where splitting does not break a ligature or kern pair."""
    n = len(word)
    allowed: List[int] = []
    for i in range(1, n):
        if (word[i - 1], word[i]) in kerning_pairs:
            continue
        if word[i - 1 : i + 1] in ligature_pairs:
            continue
        if i >= 2 and word[i - 2 : i + 1] in ligature_pairs:
            continue
        if i + 2 <= n and word[i - 1 : i + 2] in ligature_pairs:
            continue
        allowed.append(i)
    return allowed


def _split_into_chunks(
    word: str,
    rng: random.Random,
    ligature_pairs: Set[str],
    kerning_pairs: Set[Tuple[str, str]],
) -> List[str]:
    """Split ``word`` into 2-4 char chunks without breaking ligatures or kerning pairs."""
    n = len(word)
    if n < 4:
        return [word]

    allowed = set(_allowed_split_points(word, ligature_pairs, kerning_pairs))
    if not allowed:
        return [word]

    chunks: List[str] = []
    pos = 0
    while pos < n:
        remaining = n - pos
        if remaining <= 4:
            chunks.append(word[pos:])
            break

        # Prefer chunk lengths of 2, 3, or 4 whose end index is an allowed split point
        # and leaves at least 2 characters for the final chunk.
        candidates = [
            pos + length
            for length in (2, 3, 4)
            if (pos + length) in allowed and (n - (pos + length)) >= 2
        ]
        if not candidates:
            # Look ahead for the next allowed split point
            future = [idx for idx in sorted(allowed) if idx > pos and (n - idx) >= 1]
            if not future:
                chunks.append(word[pos:])
                break
            split_at = future[0]
        else:
            split_at = rng.choice(candidates)

        chunks.append(word[pos:split_at])
        pos = split_at

    return chunks


def _has_kern_or_lig(
    chunk: str,
    ligature_pairs: Set[str],
    kerning_pairs: Set[Tuple[str, str]],
) -> bool:
    """Return True if reversing ``chunk`` under RLO would break a GPOS kerning pair or ligature."""
    n = len(chunk)
    for i in range(n - 1):
        if (chunk[i], chunk[i + 1]) in kerning_pairs:
            return True
        if chunk[i : i + 2] in ligature_pairs:
            return True
        if i + 2 < n and chunk[i : i + 3] in ligature_pairs:
            return True
    return False


def _reorder_word(
    word: str,
    config: LayerAConfig,
    rng: random.Random,
    ligature_pairs: Set[str],
    kerning_pairs: Set[Tuple[str, str]],
    inner_transform: Optional[Callable[[str], str]] = None,
    glue_char: str = "",
) -> str:
    """Apply Bidi reordering to a single pure-ASCII word while preserving exact visual order."""
    xform = inner_transform if inner_transform is not None else (lambda s: s)

    if config.chunk_mode == "nested":
        chunks = _split_into_chunks(word, rng, ligature_pairs, kerning_pairs)
    else:
        chunks = [word]

    g = glue_char
    if config.bidi_mode == BidiMode.ISOLATES:
        if len(chunks) == 1:
            if _has_kern_or_lig(chunks[0], ligature_pairs, kerning_pairs):
                return xform(chunks[0])
            transformed = xform(chunks[0])
            return f"{LRM}{RLI}{RLO}{_reverse_clusters(transformed)}{PDF}{PDI}{LRM}"

        # Reverse chunk order inside RLI; each chunk is LRI..PDI separated by zero-width RLM (level 1).
        # UAX #9 L2: Pass 1 (L>=2) reverses each chunk; Pass 2 (L>=1) reverses the whole sequence -> original order.
        parts = [f"{LRI}{xform(chunk)}{PDI}" for chunk in reversed(chunks)]
        sep = f"{g}{RLM}{g}" if g else RLM
        return f"{LRM}{RLI}{sep.join(parts)}{PDI}{LRM}"

    # Default: BidiMode.OVERRIDES (RLO / LRO / PDF)
    # Guard both ends with LRM (strong L) so UAX #9 Rule N1 never merges adjacent RLO words across spaces/digits.
    if len(chunks) == 1:
        if _has_kern_or_lig(chunks[0], ligature_pairs, kerning_pairs):
            return xform(chunks[0])
        transformed = xform(chunks[0])
        return f"{LRM}{RLO}{_reverse_clusters(transformed)}{PDF}{LRM}"

    # If any RLO-reversed chunk would break a kerning pair or ligature, emit it as LRO with RLM separator
    # so LTR kerning is preserved inside every chunk while logical order is still reversed!
    encoded_parts: List[str] = []
    prev_was_lro = False
    for rev_idx, chunk in enumerate(reversed(chunks)):
        transformed = xform(chunk)
        needs_lro = (rev_idx % 2 == 0) or _has_kern_or_lig(chunk, ligature_pairs, kerning_pairs)
        if needs_lro:
            if prev_was_lro:
                encoded_parts.append(RLM)
            encoded_parts.append(f"{LRO}{transformed}{PDF}")
            prev_was_lro = True
        else:
            encoded_parts.append(_reverse_clusters(transformed))
            prev_was_lro = False
    return f"{LRM}{RLO}{g.join(encoded_parts)}{PDF}{LRM}"


def apply_layer_a(
    text: str,
    config: LayerAConfig,
    rng: random.Random,
    ligature_pairs: Optional[Set[str]] = None,
    kerning_pairs: Optional[Set[Tuple[str, str]]] = None,
    inner_transform: Optional[Callable[[str], str]] = None,
    exclude_words: Optional[Set[str]] = None,
    glue_char: str = "",
) -> str:
    """Apply Layer A (Bidi reordering) to ``text``, optionally embedding ``inner_transform`` inside chunks.

    - Never includes spaces or line breaks inside a Bidi control span.
    - Skips RTL text, URLs, emails, digits/alphanumeric tokens, and excluded words.
    - Protects punctuation-adjacent edges from UAX #9 neutral-character reordering.
    - Respects ``ligature_pairs`` and ``kerning_pairs`` when choosing chunk splits.
    """
    if not text or not config.enabled or config.intensity <= 0.0:
        return inner_transform(text) if (text and inner_transform) else text

    if is_rtl_text(text):
        return text

    ligs = ligature_pairs or set()
    kerns = kerning_pairs or set()
    excl = {w.lower() for w in (exclude_words or set())}
    xform = inner_transform if inner_transform is not None else (lambda s: s)

    # Identify protected character spans (URLs and emails)
    protected_spans: List[Tuple[int, int]] = [
        (m.start(), m.end()) for m in _URL_OR_EMAIL_RE.finditer(text)
    ]

    def _in_protected(start: int, end: int) -> bool:
        for ps, pe in protected_spans:
            if start < pe and end > ps:
                return True
        return False

    out: List[str] = []
    pos = 0
    for match in _WORD_SPLIT_RE.finditer(text):
        start, end = match.start(), match.end()
        if start > pos:
            out.append(text[pos:start])

        word = match.group(0)
        prev_ch = text[start - 1] if start > 0 else ""
        next_ch = text[end] if end < len(text) else ""

        # Skip URLs/emails, digit-adjacent tokens (e.g. "x2", "3ms"), excluded words, short words
        is_digit_adj = prev_ch.isdigit() or next_ch.isdigit()
        if (
            _in_protected(start, end)
            or is_digit_adj
            or word.lower() in excl
            or len(word) < config.min_word_length
        ):
            out.append(word if (_in_protected(start, end) or word.lower() in excl) else xform(word))
            pos = end
            continue

        # Protect punctuation-adjacent edges in OVERRIDES mode by leaving 1 edge char outside RLO..PDF
        prefix = ""
        suffix = ""
        core = word
        if config.bidi_mode == BidiMode.OVERRIDES:
            if prev_ch in _BIDI_SENSITIVE_PUNCT and len(core) > config.min_word_length:
                prefix = core[0]
                core = core[1:]
            if next_ch in _BIDI_SENSITIVE_PUNCT and len(core) > config.min_word_length:
                suffix = core[-1]
                core = core[:-1]

        if len(core) >= config.min_word_length and rng.random() < config.intensity:
            reordered = _reorder_word(core, config, rng, ligs, kerns, inner_transform=xform, glue_char=glue_char)
            out.append(f"{xform(prefix)}{reordered}{xform(suffix)}")
        else:
            out.append(xform(word))

        pos = end

    if pos < len(text):
        out.append(text[pos:])

    return "".join(out)
