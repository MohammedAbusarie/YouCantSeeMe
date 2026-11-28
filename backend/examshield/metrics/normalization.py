"""Unicode normalization, default-ignorable stripping, and UTS #39 confusable skeleton."""

from __future__ import annotations

from functools import lru_cache
from typing import Any, Dict, Optional
import unicodedata

from examshield.metrics.similarity import compute_similarity_metrics

try:
    from confusable_homoglyphs import confusables as _ch_confusables
    _HAS_CONFUSABLE_HOMOGLYPHS = True
except ImportError:  # pragma: no cover
    _ch_confusables = None
    _HAS_CONFUSABLE_HOMOGLYPHS = False


# Explicit zero-width / default-ignorable codepoints
_EXPLICIT_IGNORABLES = frozenset(
    list(range(0x200B, 0x2010))       # ZWSP, ZWNJ, ZWJ, LRM, RLM
    + list(range(0x202A, 0x202F))     # LRE, RLE, PDF, LRO, RLO
    + list(range(0x2060, 0x2070))     # WJ, invisible operators, LRI, RLI, FSI, PDI, etc.
    + list(range(0xFE00, 0xFE10))     # Variation Selectors VS1..VS16
    + list(range(0xE0100, 0xE01F0))   # Variation Selectors Supplement VS17..VS256
    + list(range(0xE0000, 0xE0080))   # Unicode Tags
    + [
        0xFEFF,  # BOM / ZWNBSP
        0x00AD,  # Soft Hyphen
        0x034F,  # Combining Grapheme Joiner
        0x061C,  # Arabic Letter Mark
        0x180E,  # Mongolian Vowel Separator
        0x115F,  # Hangul Choseong Filler
        0x1160,  # Hangul Jungseong Filler
        0x3164,  # Hangul Filler
        0xFFA0,  # Halfwidth Hangul Filler
    ]
)

_PRESERVED_CONTROLS = frozenset({"\n", "\r", "\t"})


# Comprehensive Cyrillic / Greek / Armenian / Cherokee / Latin-ext -> ASCII Latin
# skeleton map following UTS #39 confusables prototypes.
_STATIC_CONFUSABLE_MAP: Dict[str, str] = {
    # Cyrillic uppercase
    "\u0410": "A",  # А
    "\u0412": "B",  # В
    "\u0421": "C",  # С
    "\u0415": "E",  # Е
    "\u041D": "H",  # Н
    "\u0406": "I",  # І
    "\u0408": "J",  # Ј
    "\u041A": "K",  # К
    "\u041C": "M",  # М
    "\u041E": "O",  # О
    "\u0420": "P",  # Р
    "\u0405": "S",  # Ѕ
    "\u0422": "T",  # Т
    "\u0425": "X",  # Х
    "\u04AE": "Y",  # Ү
    "\u0423": "Y",  # У
    "\u051C": "W",  # Ԝ
    "\u051A": "Q",  # Ԛ
    "\u04C0": "I",  # Ӏ (Palochka)
    # Cyrillic lowercase
    "\u0430": "a",  # а
    "\u0441": "c",  # с
    "\u0501": "d",  # ԁ
    "\u0435": "e",  # е
    "\u04BB": "h",  # һ
    "\u0456": "i",  # і
    "\u0458": "j",  # ј
    "\u043A": "k",  # к
    "\u04CF": "l",  # ӏ
    "\u043C": "m",  # м
    "\u043E": "o",  # о
    "\u0440": "p",  # р
    "\u051B": "q",  # ԛ
    "\u0433": "r",  # г
    "\u0455": "s",  # ѕ
    "\u0443": "y",  # у
    "\u04AF": "y",  # ү
    "\u0475": "v",  # ѵ
    "\u051D": "w",  # ԝ
    "\u0445": "x",  # х
    "\u0451": "e",  # ё
    "\u0457": "i",  # ї
    "\u0432": "b",  # в
    "\u043D": "h",  # н
    "\u0442": "t",  # т
    # Greek uppercase
    "\u0391": "A",  # Α
    "\u0392": "B",  # Β
    "\u0395": "E",  # Ε
    "\u0396": "Z",  # Ζ
    "\u0397": "H",  # Η
    "\u0399": "I",  # Ι
    "\u039A": "K",  # Κ
    "\u039C": "M",  # Μ
    "\u039D": "N",  # Ν
    "\u039F": "O",  # Ο
    "\u03A1": "P",  # Ρ
    "\u03A4": "T",  # Τ
    "\u03A5": "Y",  # Υ
    "\u03A7": "X",  # Χ
    "\u03F9": "C",  # Ϲ (Lunate Sigma)
    "\u037F": "J",  # Ϳ
    # Greek lowercase
    "\u03B1": "a",  # α
    "\u03B5": "e",  # ε
    "\u03B9": "i",  # ι
    "\u03BA": "k",  # κ
    "\u03BD": "v",  # ν
    "\u03BF": "o",  # ο
    "\u03C1": "p",  # ρ
    "\u03F2": "c",  # ϲ (Lunate sigma)
    "\u03C4": "t",  # τ
    "\u03C5": "u",  # υ
    "\u03C7": "x",  # χ
    "\u03F3": "j",  # ϳ
    # Armenian / Cherokee / Latin-Extended / IPA common homoglyphs
    "\u0570": "h",  # հ
    "\u0578": "n",  # ո
    "\u057C": "n",  # ռ
    "\u0585": "o",  # օ
    "\u057D": "u",  # ս
    "\u0561": "a",  # ա
    "\u0563": "q",  # գ
    "\u0575": "j",  # յ
    "\u0131": "i",  # ı (dotless i)
    "\u0237": "j",  # ȷ (dotless j)
    "\u0261": "g",  # ɡ (script g)
    "\u026A": "I",  # ɪ
    "\u0280": "R",  # ʀ
    "\u028F": "Y",  # ʏ
    "\u0299": "B",  # ʙ
    "\u029C": "H",  # ʜ
    "\u029F": "L",  # ʟ
    "\u1D00": "A",  # ᴀ
    "\u1D04": "C",  # ᴄ
    "\u1D05": "D",  # ᴅ
    "\u1D07": "E",  # ᴇ
    "\u1D0A": "J",  # ᴊ
    "\u1D0B": "K",  # ᴋ
    "\u1D0D": "M",  # ᴍ
    "\u1D0F": "O",  # ᴏ
    "\u1D18": "P",  # ᴘ
    "\u1D1B": "T",  # ᴛ
    "\u1D1C": "U",  # ᴜ
    "\u1D20": "V",  # ᴠ
    "\u1D21": "W",  # ᴡ
    "\u1D22": "Z",  # ᴢ
    "\u2110": "I",  # ℐ
    "\u2111": "I",  # ℑ
    "\u2112": "L",  # ℒ
    "\u2113": "l",  # ℓ
    "\u211B": "R",  # ℛ
    "\u211C": "R",  # ℜ
    "\u212A": "K",  # K (Kelvin)
    "\u212B": "A",  # Å (Angstrom)
    "\u212C": "B",  # ℬ
    "\u2130": "E",  # ℰ
    "\u2131": "F",  # ℱ
    "\u2133": "M",  # ℳ
    "\u2134": "o",  # ℴ
    "\u2160": "I",  # Ⅰ
    "\u2164": "V",  # Ⅴ
    "\u2169": "X",  # Ⅹ
    "\u216C": "L",  # Ⅼ
    "\u216D": "C",  # Ⅽ
    "\u216E": "D",  # Ⅾ
    "\u216F": "M",  # Ⅿ
    "\u2170": "i",  # ⅰ
    "\u2174": "v",  # ⅴ
    "\u2179": "x",  # ⅹ
    "\u217C": "l",  # ⅼ
    "\u217D": "c",  # ⅽ
    "\u217E": "d",  # ⅾ
    "\u217F": "m",  # ⅿ
    "\u2010": "-",  # Hyphen
    "\u2011": "-",  # Non-breaking hyphen
    "\u2012": "-",  # Figure dash
    "\u2013": "-",  # En dash
    "\u2014": "-",  # Em dash
    "\u2212": "-",  # Minus sign
    "\u00A0": " ",  # NBSP
    "\u2000": " ",
    "\u2001": " ",
    "\u2002": " ",
    "\u2003": " ",
    "\u2004": " ",
    "\u2005": " ",
    "\u2006": " ",
    "\u2007": " ",
    "\u2008": " ",
    "\u2009": " ",
    "\u200A": " ",
    "\u202F": " ",
    "\u205F": " ",
    "\u3000": " ",
}


def normalize_nfc(text: str) -> str:
    """Apply Unicode NFC normalization."""
    return unicodedata.normalize("NFC", text)


def normalize_nfkc(text: str) -> str:
    """Apply Unicode NFKC normalization."""
    return unicodedata.normalize("NFKC", text)


def is_default_ignorable(ch: str) -> bool:
    """Return True if ``ch`` is a default-ignorable, format, or non-whitespace control char."""
    if ch in _PRESERVED_CONTROLS:
        return False
    cp = ord(ch)
    if cp in _EXPLICIT_IGNORABLES:
        return True
    cat = unicodedata.category(ch)
    if cat in ("Cf", "Cc"):
        return True
    return False


def strip_default_ignorables(text: str) -> str:
    """Strip Unicode Cf, Cc (except \\n\\r\\t), Mn variation selectors, and zero-width chars."""
    if not text:
        return ""
    return "".join(ch for ch in text if not is_default_ignorable(ch))


@lru_cache(maxsize=4096)
def _map_confusable_char(ch: str) -> str:
    """Map a single non-ASCII character to its Latin/ASCII confusable prototype."""
    cp = ord(ch)
    if cp < 128:
        return ch

    mapped = _STATIC_CONFUSABLE_MAP.get(ch)
    if mapped is not None:
        return mapped

    # Try NFKC first (handles mathematical bold/italic, fullwidth, superscripts, ligatures)
    nfkc = unicodedata.normalize("NFKC", ch)
    if nfkc != ch and all(ord(c) < 128 for c in nfkc):
        return nfkc

    # Consult UTS #39 confusable_homoglyphs database if installed
    if _HAS_CONFUSABLE_HOMOGLYPHS and _ch_confusables is not None:
        try:
            res = _ch_confusables.is_confusable(ch, preferred_aliases=["LATIN"], greedy=False)
            if res:
                for entry in res:
                    for homo in entry.get("homoglyphs", ()):
                        cand = homo.get("c", "")
                        if cand and all(ord(c) < 128 for c in cand):
                            return cand
                # Fallback: pick any Latin-alias homoglyph
                for entry in res:
                    for homo in entry.get("homoglyphs", ()):
                        cand = homo.get("c", "")
                        if cand:
                            return cand
        except Exception:
            pass

    return nfkc


def confusable_skeleton(text: str) -> str:
    """Compute UTS #39 confusable skeleton mapping to Latin/ASCII prototypes + NFKC."""
    if not text:
        return ""
    # Step 1: NFD decomposition
    decomposed = unicodedata.normalize("NFD", text)
    # Step 2: Map confusable characters to Latin prototypes
    mapped = "".join(_map_confusable_char(ch) for ch in decomposed)
    # Step 3: Final NFKC normalization
    return unicodedata.normalize("NFKC", mapped)


def compute_normalization_resistance(original: str, encoded: str) -> Dict[str, Any]:
    """Report honestly how much similarity/word-recovery returns after normalizations.

    Evaluates:
      1. ``raw``: unprocessed encoded text
      2. ``after_nfkc``: NFKC normalization
      3. ``after_strip_ignorables``: stripping default-ignorables / zero-width / VS
      4. ``after_confusable_skeleton``: UTS #39 confusable skeleton mapping
      5. ``after_all_three``: NFKC + strip default-ignorables + confusable skeleton
    """
    nfkc_text = normalize_nfkc(encoded)
    stripped_text = strip_default_ignorables(encoded)
    skeleton_text = confusable_skeleton(encoded)
    combined_text = confusable_skeleton(strip_default_ignorables(nfkc_text))

    stages = {
        "raw": compute_similarity_metrics(original, encoded),
        "after_nfkc": compute_similarity_metrics(original, nfkc_text),
        "after_strip_ignorables": compute_similarity_metrics(original, stripped_text),
        "after_confusable_skeleton": compute_similarity_metrics(original, skeleton_text),
        "after_all_three": compute_similarity_metrics(original, combined_text),
    }

    raw_rec = stages["raw"]["word_recovery_rate"]
    nfkc_rec = stages["after_nfkc"]["word_recovery_rate"]
    strip_rec = stages["after_strip_ignorables"]["word_recovery_rate"]
    skel_rec = stages["after_confusable_skeleton"]["word_recovery_rate"]
    comb_rec = stages["after_all_three"]["word_recovery_rate"]
    max_rec = max(raw_rec, nfkc_rec, strip_rec, skel_rec, comb_rec)

    return {
        "stages": stages,
        "raw_word_recovery": raw_rec,
        "nfkc_word_recovery": nfkc_rec,
        "strip_ignorables_word_recovery": strip_rec,
        "skeleton_word_recovery": skel_rec,
        "combined_word_recovery": comb_rec,
        "max_word_recovery": max_rec,
        "resistance_score": round(max(0.0, 1.0 - max_rec), 6),
    }
