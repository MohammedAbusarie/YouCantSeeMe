"""Tokenizer bloat and character expansion metrics for Blind Eyes."""

from __future__ import annotations

from functools import lru_cache
import re
from typing import Any, Dict, Optional

try:
    import tiktoken
    _HAS_TIKTOKEN = True
except ImportError:  # pragma: no cover
    tiktoken = None  # type: ignore[assignment]
    _HAS_TIKTOKEN = False


TEXT_FIELD_LIMIT = 65_535
PRIMARY_TOKENIZERS = ("cl100k_base", "o200k_base")
SECONDARY_TOKENIZERS = ("p50k_base", "r50k_base")

# Deterministic byte-level / regex fallback tokenizer when tiktoken is unavailable
_FALLBACK_TOKEN_RE = re.compile(r"[A-Za-z]+|[0-9]+|\s+|.", re.DOTALL)


@lru_cache(maxsize=8)
def _get_tiktoken_encoding(name: str) -> Optional[Any]:
    if not _HAS_TIKTOKEN or tiktoken is None:
        return None
    try:
        return tiktoken.get_encoding(name)
    except Exception:
        return None


def _count_tokens_fallback(text: str) -> int:
    """UTF-8 byte-aware regex fallback token counter."""
    if not text:
        return 0
    total = 0
    for m in _FALLBACK_TOKEN_RE.finditer(text):
        piece = m.group(0)
        # Non-ASCII codepoints (such as variation selectors or homoglyphs)
        # typically expand to 1–3 BPE tokens each.
        if len(piece) == 1 and ord(piece) > 127:
            total += len(piece.encode("utf-8", errors="replace"))
        else:
            total += 1
    return total


def count_tokens(text: str, encoding_name: str = "cl100k_base") -> tuple[int, bool]:
    """Count tokens using tiktoken encoding_name. Returns (count, used_tiktoken)."""
    enc = _get_tiktoken_encoding(encoding_name)
    if enc is not None:
        return len(enc.encode(text, disallowed_special=())), True
    return _count_tokens_fallback(text), False


def compute_token_metrics(original: str, encoded: str) -> Dict[str, Any]:
    """Compute token counts and bloat factors across primary and secondary tokenizers.

    Primary tokenizers: ``cl100k_base`` (GPT-4 / GPT-3.5) and ``o200k_base`` (GPT-4o).
    Secondary tokenizers: ``p50k_base`` and ``r50k_base`` (legacy BPE / Codex / GPT-2 family).
    Also reports character counts, expansion ratio, and a ``text_field_warning``
    whenever ``len(encoded) > 65_535`` (common LMS / DB TEXT field limit).
    """
    tokenizers_report: Dict[str, Dict[str, Any]] = {}

    for name in (*PRIMARY_TOKENIZERS, *SECONDARY_TOKENIZERS):
        before, ok_before = count_tokens(original, name)
        after, ok_after = count_tokens(encoded, name)
        bloat = round(after / max(1, before), 4)
        tokenizers_report[name] = {
            "tokens_before": before,
            "tokens_after": after,
            "bloat_factor": bloat,
            "exact_tokenizer": bool(ok_before and ok_after),
        }

    char_before = len(original)
    char_after = len(encoded)
    char_expansion = round(char_after / max(1, char_before), 4)
    text_field_warning = char_after > TEXT_FIELD_LIMIT

    cl100k = tokenizers_report["cl100k_base"]
    o200k = tokenizers_report["o200k_base"]
    secondary = tokenizers_report["p50k_base"]

    return {
        "tokenizers": tokenizers_report,
        "cl100k_before": cl100k["tokens_before"],
        "cl100k_after": cl100k["tokens_after"],
        "cl100k_bloat": cl100k["bloat_factor"],
        "o200k_before": o200k["tokens_before"],
        "o200k_after": o200k["tokens_after"],
        "o200k_bloat": o200k["bloat_factor"],
        "secondary_tokenizer": "p50k_base",
        "secondary_before": secondary["tokens_before"],
        "secondary_after": secondary["tokens_after"],
        "secondary_bloat": secondary["bloat_factor"],
        "char_count_before": char_before,
        "char_count_after": char_after,
        "char_expansion_ratio": char_expansion,
        "text_field_warning": text_field_warning,
        "text_field_limit": TEXT_FIELD_LIMIT,
    }
