"""Layer D: embedded variant face (seeded character substitution in the font's cmap).

Builds a copy of the document's own typeface whose character map resolves substituted
characters back to the original glyphs, so the page renders unchanged while the extracted
character stream differs.  The mapping is seeded, recorded in the key file and reversible.
"""

from __future__ import annotations

import hashlib
import random
import string
from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence, Set, Tuple

from ..config import LayerDConfig
from .layer_a import is_rtl_text


def _seeded_derangement(items: Sequence[str], rng: random.Random) -> Dict[str, str]:
    """Return a deterministic derangement mapping (no item maps to itself)."""
    n = len(items)
    if n < 2:
        raise ValueError("Need at least 2 items for a derangement")
    perm = list(items)
    for _ in range(100):
        rng.shuffle(perm)
        if all(a != b for a, b in zip(items, perm)):
            return dict(zip(items, perm))
    # Fallback cyclic shift by random offset 1..n-1
    shift = rng.randint(1, n - 1)
    return {items[i]: items[(i + shift) % n] for i in range(n)}



# ---------------------------------------------------------------------------
# Cipher styles
# ---------------------------------------------------------------------------

# OCR-confusion classes: letters that real scanners/copiers routinely confuse because they
# share an arch, a bowl, an ascender or a descender.  Substituting *inside* a class keeps the
# extracted text looking like a badly OCR'd copy of the page instead of a code, while still
# breaking every token and every n-gram.
_OCR_CLASSES_LOWER: Tuple[Tuple[str, ...], ...] = (
    # vowels stay vowels -> the extracted text remains pronounceable ("thet" not "thqt")
    ("a", "e", "i", "o", "u"),
    # ascenders / stems (b-d, h-k, t-f are the classic scanner confusions)
    ("b", "d", "h", "k", "t", "f", "l"),
    # descenders (p-q, g-y, j are confused constantly)
    ("p", "q", "g", "y", "j"),
    # x-height bowls and the c/s/z family
    ("c", "s", "z"),
    # arches (rn <-> m is the most common OCR error of all)
    ("n", "m", "r"),
    # diagonals
    ("v", "w", "x"),
)


def _class_permutation(
    letters: Sequence[str],
    rng: random.Random,
    substitution_rate: float,
) -> Dict[str, str]:
    """Permute ``letters`` inside their class, keeping a share of them fixed (identity)."""
    items = list(letters)
    if len(items) < 2 or substitution_rate <= 0.0:
        return {ch: ch for ch in items}

    fixed_count = int(round((1.0 - substitution_rate) * len(items)))
    fixed_count = max(0, min(len(items) - 1, fixed_count))
    shuffled = items[:]
    rng.shuffle(shuffled)
    fixed = shuffled[:fixed_count]
    movable = [ch for ch in items if ch not in fixed]

    if len(movable) < 2:  # need at least one swap inside the movable set
        fixed = fixed[:-1]
        movable = [ch for ch in items if ch not in fixed]

    mapping = {ch: ch for ch in fixed}
    mapping.update(_seeded_derangement(movable, rng))
    return mapping


def generate_ocr_cipher(seed: int, substitution_rate: float = 0.65) -> Dict[str, str]:
    """Deterministic cipher whose *extracted* text reads like an OCR pass of the page.

    Every letter is replaced by another letter of the same OCR-confusion class
    (vowels stay vowels, ascenders stay ascenders, descenders stay descenders),
    and ``substitution_rate`` of the alphabet is actually changed - the rest maps
    to itself, exactly like a scanner that gets most characters right.
    """
    rng = random.Random(seed ^ 0x4F435231)  # 'OCR1'
    rate = max(0.0, min(1.0, float(substitution_rate)))
    combined: Dict[str, str] = {}
    for cls in _OCR_CLASSES_LOWER:
        combined.update(_class_permutation(cls, rng, rate))
    for cls in _OCR_CLASSES_LOWER:
        upper = tuple(ch.upper() for ch in cls)
        combined.update(_class_permutation(upper, rng, rate))
    return combined

def generate_letter_cipher(
    seed: int,
    style: str = "ocr",
    substitution_rate: float = 0.65,
) -> Dict[str, str]:
    """Generate a deterministic seeded letter-cipher map (true_char -> stored_cipher_char).

    ``style="ocr"`` (default) confines every substitution to an OCR-confusion class and
    leaves part of the alphabet untouched, so extracted text looks like a bad scan.
    ``style="random"`` builds a full derangement of ``a..z`` / ``A..Z`` instead.
    """
    if (style or "ocr").lower().startswith("ocr"):
        return generate_ocr_cipher(seed, substitution_rate)
    rng = random.Random(seed ^ 0x4C415944)  # 'LAYD'
    lower_map = _seeded_derangement(list(string.ascii_lowercase), rng)
    upper_map = _seeded_derangement(list(string.ascii_uppercase), rng)
    combined: Dict[str, str] = {}
    combined.update(lower_map)
    combined.update(upper_map)
    return combined


@dataclass
class LayerDPlan:
    """Prepared Layer D cipher mapping and deterministic embedded font family name."""

    family_name: str
    char_map: Dict[str, str]          # true_char -> stored_cipher_char
    inverse_map: Dict[str, str]       # stored_cipher_char -> true_char


def build_layer_d_plan(config: LayerDConfig, seed: int) -> Optional[LayerDPlan]:
    """Build a deterministic cipher plan for Layer D.

    ``acknowledge_non_extractable`` is no longer a hard requirement: it is recorded
    nowhere and never blocks the build (the gate is disabled).
    """
    if not config.enabled:
        return None
    char_map = generate_letter_cipher(
        seed,
        style=getattr(config, "cipher_style", "ocr"),
        substitution_rate=getattr(config, "cipher_substitution_rate", 0.65),
    )
    inverse_map = {v: k for k, v in char_map.items()}
    seed_hex = hashlib.sha256(f"layer_d:{seed}".encode("utf-8")).hexdigest()[:8]
    return LayerDPlan(
        family_name=f"ESCip_{seed_hex}",
        char_map=char_map,
        inverse_map=inverse_map,
    )


def apply_cipher_to_text(text: str, char_map: Dict[str, str]) -> str:
    """Replace every character in ``char_map`` with its stored cipher character.

    Must be paired with rendering the resulting run in the matching ``ESCip_*`` font
    built by ``build_letter_cipher_font``.
    """
    if not text or not char_map or is_rtl_text(text):
        return text
    return "".join(char_map.get(ch, ch) for ch in text)


def should_cipher_word(
    word: str,
    config: LayerDConfig,
    rng: random.Random,
    exclude_words: Optional[Set[str]] = None,
) -> bool:
    """Return True if ``word`` should be isolated into a cipher-font run under ``config.intensity``."""
    if not config.enabled or config.intensity <= 0.0:
        return False
    if not word or is_rtl_text(word):
        return False
    if exclude_words and word.lower() in {w.lower() for w in exclude_words}:
        return False
    if not any(ch.isascii() and ch.isalpha() for ch in word):
        return False
    return rng.random() < config.intensity


def create_layer_d_cipher(
    rng: random.Random,
    style: str = "ocr",
    substitution_rate: float = 0.65,
) -> Dict[str, str]:
    """Generate a deterministic letter cipher from ``rng`` (true -> stored)."""
    if (style or "ocr").lower().startswith("ocr"):
        # rng-driven variant of the OCR-class cipher (same construction, same guarantees)
        rate = max(0.0, min(1.0, float(substitution_rate)))
        combined: Dict[str, str] = {}
        for cls in _OCR_CLASSES_LOWER:
            combined.update(_class_permutation(cls, rng, rate))
        for cls in _OCR_CLASSES_LOWER:
            combined.update(_class_permutation(tuple(ch.upper() for ch in cls), rng, rate))
        return combined
    lower_map = _seeded_derangement(list(string.ascii_lowercase), rng)
    upper_map = _seeded_derangement(list(string.ascii_uppercase), rng)
    combined: Dict[str, str] = {}
    combined.update(lower_map)
    combined.update(upper_map)
    return combined


def apply_layer_d(
    text: str,
    cipher: Dict[str, str],
    intensity: float,
    rng: random.Random,
) -> tuple[str, Dict[str, int]]:
    """Apply Layer D cipher to ``text`` when ``intensity > 0``."""
    if not text or not cipher or intensity <= 0.0 or is_rtl_text(text):
        return text, {"chars_ciphered": 0}
    if intensity < 1.0 and rng.random() >= intensity:
        return text, {"chars_ciphered": 0}
    out = apply_cipher_to_text(text, cipher)
    changed = sum(1 for a, b in zip(text, out) if a != b)
    return out, {"chars_ciphered": changed}

