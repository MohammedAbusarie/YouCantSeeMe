"""Curated Unicode UTS #39 confusable candidates and safe invisible modifiers.

Every confusable candidate in ``CONFUSABLE_CANDIDATES`` is a *candidate* only:
``FontInspector.get_verified_homoglyphs`` verifies exact glyph outline and
advance-width identity in the target font before any substitution is permitted.

Blind Eyes strictly forbids ``U+200B`` (ZERO WIDTH SPACE), ``U+200C`` (ZWNJ),
and ``U+200D`` (ZWJ) because they can introduce line-break opportunities or
alter cursive/ligature shaping. Only ``U+2060`` (WORD JOINER) and ``U+FEFF``
(ZERO WIDTH NO-BREAK SPACE) are allowed as zero-width joiners.
"""

from __future__ import annotations

from typing import Dict, FrozenSet, List

# Ordered candidate confusables per ASCII Latin character (Cyrillic first,
# then Greek, then Roman-numeral / technical symbols where appropriate).
# Based on Unicode UTS #39 confusables.txt.
CONFUSABLE_CANDIDATES: Dict[str, List[str]] = {
    # Lowercase Latin
    "a": ["\u0430"],                    # CYRILLIC SMALL LETTER A
    "c": ["\u0441", "\u03F2"],          # CYRILLIC ES, GREEK LUNATE SIGMA
    "d": ["\u0501"],                    # CYRILLIC SMALL LETTER KOMI DE
    "e": ["\u0435"],                    # CYRILLIC SMALL LETTER IE
    "g": ["\u0261"],                    # LATIN SMALL LETTER SCRIPT G
    "h": ["\u04BB"],                    # CYRILLIC SMALL LETTER SHHA
    "i": ["\u0456", "\u2170"],          # CYRILLIC BYELORUSSIAN-UKRAINIAN I, ROMAN i
    "j": ["\u0458", "\u03F3"],          # CYRILLIC JE, GREEK YOT
    "k": ["\u043A", "\u03BA"],          # CYRILLIC KA, GREEK KAPPA
    "l": ["\u217C"],                    # SMALL ROMAN NUMERAL FIFTY
    "m": ["\u217F"],                    # SMALL ROMAN NUMERAL ONE THOUSAND
    "o": ["\u043E", "\u03BF"],          # CYRILLIC O, GREEK OMICRON
    "p": ["\u0440", "\u03C1"],          # CYRILLIC ER, GREEK RHO
    "q": ["\u051B"],                    # CYRILLIC SMALL LETTER QA
    "s": ["\u0455"],                    # CYRILLIC SMALL LETTER DZE
    "v": ["\u0475", "\u03BD", "\u2174"],# CYRILLIC IZHITSA, GREEK NU, ROMAN v
    "w": ["\u051D"],                    # CYRILLIC SMALL LETTER WE
    "x": ["\u0445", "\u03C7", "\u2179"],# CYRILLIC HA, GREEK CHI, ROMAN x
    "y": ["\u0443"],                    # CYRILLIC SMALL LETTER U
    # Uppercase Latin
    "A": ["\u0410", "\u0391"],          # CYRILLIC A, GREEK ALPHA
    "B": ["\u0412", "\u0392"],          # CYRILLIC VE, GREEK BETA
    "C": ["\u0421", "\u03F9", "\u216D"],# CYRILLIC ES, GREEK LUNATE SIGMA, ROMAN C
    "D": ["\u216E"],                    # ROMAN NUMERAL FIVE HUNDRED
    "E": ["\u0415", "\u0395"],          # CYRILLIC IE, GREEK EPSILON
    "H": ["\u041D", "\u0397"],          # CYRILLIC EN, GREEK ETA
    "I": ["\u0406", "\u0399", "\u2160"],# CYRILLIC I, GREEK IOTA, ROMAN I
    "J": ["\u0408"],                    # CYRILLIC JE
    "K": ["\u041A", "\u039A", "\u212A"],# CYRILLIC KA, GREEK KAPPA, KELVIN SIGN
    "L": ["\u216C"],                    # ROMAN NUMERAL FIFTY
    "M": ["\u041C", "\u039C", "\u216F"],# CYRILLIC EM, GREEK MU, ROMAN M
    "N": ["\u039D"],                    # GREEK CAPITAL LETTER NU
    "O": ["\u041E", "\u039F"],          # CYRILLIC O, GREEK OMICRON
    "P": ["\u0420", "\u03A1"],          # CYRILLIC ER, GREEK RHO
    "S": ["\u0405"],                    # CYRILLIC CAPITAL LETTER DZE
    "T": ["\u0422", "\u03A4"],          # CYRILLIC TE, GREEK TAU
    "V": ["\u2164"],                    # ROMAN NUMERAL FIVE
    "W": ["\u051C"],                    # CYRILLIC CAPITAL LETTER WE
    "X": ["\u0425", "\u03A7", "\u2169"],# CYRILLIC HA, GREEK CHI, ROMAN X
    "Y": ["\u03A5", "\u04AE"],          # GREEK UPSILON, CYRILLIC STRAIGHT U
    "Z": ["\u0396"],                    # GREEK CAPITAL LETTER ZETA
}

# Strict subset for Visual-Exact profiles: core Cyrillic/Greek homoglyphs ONLY.
# Excludes Cyrillic Supplement (U+0501/U+051B/U+051C/U+051D), U+04BB, Roman numerals
# (U+2160-U+217F), and Greek lowercase (e.g. nu U+03BD), which can cause casing,
# line-break, kerning, or fallback anomalies in Microsoft Word and PDF viewers.
VISUAL_EXACT_CONFUSABLE_CANDIDATES: Dict[str, List[str]] = {
    # Lowercase Latin -> core Cyrillic only
    "a": ["\u0430"],                    # CYRILLIC SMALL LETTER A
    "c": ["\u0441"],                    # CYRILLIC SMALL LETTER ES
    "e": ["\u0435"],                    # CYRILLIC SMALL LETTER IE
    "i": ["\u0456"],                    # CYRILLIC SMALL LETTER BYELORUSSIAN-UKRAINIAN I
    "j": ["\u0458"],                    # CYRILLIC SMALL LETTER JE
    "o": ["\u043E"],                    # CYRILLIC SMALL LETTER O
    "p": ["\u0440"],                    # CYRILLIC SMALL LETTER ER
    "s": ["\u0455"],                    # CYRILLIC SMALL LETTER DZE
    "x": ["\u0445"],                    # CYRILLIC SMALL LETTER HA
    "y": ["\u0443"],                    # CYRILLIC SMALL LETTER U
    # Uppercase Latin -> core Cyrillic / Greek capitals only
    "A": ["\u0410", "\u0391"],          # CYRILLIC A, GREEK ALPHA
    "B": ["\u0412", "\u0392"],          # CYRILLIC VE, GREEK BETA
    "C": ["\u0421"],                    # CYRILLIC ES
    "E": ["\u0415", "\u0395"],          # CYRILLIC IE, GREEK EPSILON
    "H": ["\u041D", "\u0397"],          # CYRILLIC EN, GREEK ETA
    "I": ["\u0406", "\u0399"],          # CYRILLIC I, GREEK IOTA
    "J": ["\u0408"],                    # CYRILLIC JE
    "K": ["\u041A", "\u039A"],          # CYRILLIC KA, GREEK KAPPA
    "M": ["\u041C", "\u039C"],          # CYRILLIC EM, GREEK MU
    "N": ["\u039D"],                    # GREEK CAPITAL LETTER NU
    "O": ["\u041E", "\u039F"],          # CYRILLIC O, GREEK OMICRON
    "P": ["\u0420", "\u03A1"],          # CYRILLIC ER, GREEK RHO
    "S": ["\u0405"],                    # CYRILLIC CAPITAL LETTER DZE
    "T": ["\u0422", "\u03A4"],          # CYRILLIC TE, GREEK TAU
    "X": ["\u0425", "\u03A7"],          # CYRILLIC HA, GREEK CHI
    "Z": ["\u0396"],                    # GREEK CAPITAL LETTER ZETA
}

# Reverse lookup from confusable character back to its ASCII Latin source
REVERSE_CONFUSABLE_MAP: Dict[str, str] = {
    candidate: latin
    for latin, candidates in CONFUSABLE_CANDIDATES.items()
    for candidate in candidates
}

# Unicode Variation Selectors (Default_Ignorable_Code_Point = True)
# Exclude U+FE0E (VS15 text presentation) and U+FE0F (VS16 emoji presentation)
# because DirectWrite/Word may trigger emoji font fallback on those two selectors.
VARIATION_SELECTORS_BMP: List[str] = [chr(cp) for cp in range(0xFE00, 0xFE0E)]
VARIATION_SELECTORS_SUPP: List[str] = [chr(cp) for cp in range(0xE0100, 0xE01F0)]

# Safe non-breaking zero-width characters ONLY.
# NEVER include U+200B (ZWSP), U+200C (ZWNJ), or U+200D (ZWJ).
SAFE_ZERO_WIDTH: List[str] = ["\u2060", "\uFEFF"]

FORBIDDEN_ZERO_WIDTH: FrozenSet[str] = frozenset({"\u200B", "\u200C", "\u200D"})


def is_variation_selector(ch: str) -> bool:
    """Return True if ``ch`` is a BMP or Supplemental Variation Selector."""
    if len(ch) != 1:
        return False
    cp = ord(ch)
    return (0xFE00 <= cp <= 0xFE0F) or (0xE0100 <= cp <= 0xE01EF)
