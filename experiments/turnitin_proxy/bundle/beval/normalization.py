"""Minimal confusable/invisible normalisation for the evaluation bundle."""
from __future__ import annotations
import unicodedata

_PRESERVED = set("\n\r\t")
_EXPLICIT = {0x200B, 0x200C, 0x200D, 0x2060, 0xFEFF}


def is_default_ignorable(ch: str) -> bool:
    if ch in _PRESERVED:
        return False
    if ord(ch) in _EXPLICIT:
        return True
    return unicodedata.category(ch) in ("Cf", "Cc")


def strip_default_ignorables(text: str) -> str:
    return "".join(ch for ch in text if not is_default_ignorable(ch))


def confusable_skeleton(text: str) -> str:
    if not text:
        return ""
    out = []
    for ch in unicodedata.normalize("NFD", text):
        if ord(ch) < 128:
            out.append(ch)
            continue
        nfkc = unicodedata.normalize("NFKC", ch)
        out.append(nfkc)
    return unicodedata.normalize("NFKC", "".join(out))
