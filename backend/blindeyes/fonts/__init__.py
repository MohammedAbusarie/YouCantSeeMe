"""Font inspection, confusable tables, and open-licensed font embedding for Blind Eyes."""

from .confusables import (
    CONFUSABLE_CANDIDATES,
    FORBIDDEN_ZERO_WIDTH,
    REVERSE_CONFUSABLE_MAP,
    SAFE_ZERO_WIDTH,
    VARIATION_SELECTORS_BMP,
    VARIATION_SELECTORS_SUPP,
)
from .embedder import (
    OPEN_LICENSED_FAMILIES,
    build_digit_variant_font,
    build_letter_cipher_font,
    build_word_swap_font,
    embed_font_in_docx_parts,
    obfuscate_odttf,
)
from .inspector import FontInspector

__all__ = [
    "CONFUSABLE_CANDIDATES",
    "FORBIDDEN_ZERO_WIDTH",
    "REVERSE_CONFUSABLE_MAP",
    "SAFE_ZERO_WIDTH",
    "VARIATION_SELECTORS_BMP",
    "VARIATION_SELECTORS_SUPP",
    "OPEN_LICENSED_FAMILIES",
    "FontInspector",
    "build_digit_variant_font",
    "build_letter_cipher_font",
    "build_word_swap_font",
    "embed_font_in_docx_parts",
    "obfuscate_odttf",
]
