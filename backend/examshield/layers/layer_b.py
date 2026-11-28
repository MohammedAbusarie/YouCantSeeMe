"""Layer B: Token bloat via font-verified default-ignorable variation selectors."""

from __future__ import annotations

import random
import re
from dataclasses import dataclass
from typing import List, Optional, Sequence, Set, Tuple

from ..config import LayerBConfig
from .layer_a import is_rtl_text

_URL_OR_EMAIL_RE = re.compile(
    r"(?:https?://\S+|www\.\S+|[\w.+-]+@[\w-]+\.[\w.-]+)",
    re.IGNORECASE,
)
_WORD_RE = re.compile(r"[A-Za-z]+")


@dataclass
class LayerBBudget:
    """Cumulative character budget across runs in a document for Layer B."""

    max_total_chars: int = 500_000
    emitted_chars: int = 0
    added_selectors: int = 0
    capped: bool = False

    def remaining_for_selectors(self, incoming_len: int) -> int:
        rem = self.max_total_chars - (self.emitted_chars + incoming_len)
        return max(0, rem)


def _is_between_ligature_or_kern(
    text: str,
    idx: int,
    ligature_pairs: Set[str],
    kerning_pairs: Set[Tuple[str, str]],
) -> bool:
    """Return True if inserting a modifier after ``text[idx]`` would split a ligature or kern pair."""
    n = len(text)
    if idx + 1 >= n:
        return False
    ch = text[idx]
    nxt = text[idx + 1]
    if (ch, nxt) in kerning_pairs:
        return True
    if text[idx : idx + 2] in ligature_pairs:
        return True
    if idx >= 1 and text[idx - 1 : idx + 2] in ligature_pairs:
        return True
    if idx + 3 <= n and text[idx : idx + 3] in ligature_pairs:
        return True
    return False


def apply_layer_b(
    text: str,
    config: LayerBConfig,
    rng: random.Random,
    verified_ignorables: Sequence[str],
    ligature_pairs: Optional[Set[str]] = None,
    kerning_pairs: Optional[Set[Tuple[str, str]]] = None,
    budget: Optional[LayerBBudget] = None,
    exclude_words: Optional[Set[str]] = None,
    budget_remaining: Optional[int] = None,
) -> Tuple[str, bool]:
    """Attach verified variation selectors to eligible letters in ``text``.

    Returns ``(transformed_text, was_capped)`` where ``was_capped`` is True if either
    ``config.max_expansion_ratio`` or ``config.max_total_chars`` limited insertions.
    """
    if budget is None and budget_remaining is not None:
        budget = LayerBBudget(max_total_chars=len(text) + max(0, budget_remaining))
    if not text or not config.enabled or config.intensity <= 0.0 or not verified_ignorables:
        if budget is not None:
            budget.emitted_chars += len(text)
        return text, False

    if is_rtl_text(text):
        if budget is not None:
            budget.emitted_chars += len(text)
        return text, False

    ligs = ligature_pairs or set()
    kerns = kerning_pairs or set()
    excl = {w.lower() for w in (exclude_words or set())}

    # Protected character indices (URLs, emails, excluded words)
    protected = [False] * len(text)
    for m in _URL_OR_EMAIL_RE.finditer(text):
        for i in range(m.start(), m.end()):
            protected[i] = True
    if excl:
        for m in _WORD_RE.finditer(text):
            if m.group(0).lower() in excl:
                for i in range(m.start(), m.end()):
                    protected[i] = True

    orig_len = len(text)
    max_by_ratio = int(orig_len * config.max_expansion_ratio) - orig_len
    if max_by_ratio < 0:
        max_by_ratio = 0

    if budget is not None:
        max_by_total = budget.remaining_for_selectors(orig_len)
    else:
        max_by_total = max(0, config.max_total_chars - orig_len)

    allowed_insertions = min(max_by_ratio, max_by_total)
    inserted = 0
    was_capped = False

    out: List[str] = []
    for i, ch in enumerate(text):
        out.append(ch)
        if protected[i]:
            continue
        if not ch.isalpha() or not ch.isascii():
            continue
        if _is_between_ligature_or_kern(text, i, ligs, kerns):
            continue
        if rng.random() >= config.intensity:
            continue

        # Number of selectors to attach (1..selectors_per_letter)
        count = rng.randint(1, config.selectors_per_letter)
        if inserted + count > allowed_insertions:
            count = allowed_insertions - inserted
            was_capped = True
        if count <= 0:
            was_capped = True
            continue

        for _ in range(count):
            out.append(rng.choice(verified_ignorables))
        inserted += count

    result = "".join(out)
    if budget is not None:
        budget.emitted_chars += len(result)
        budget.added_selectors += inserted
        if was_capped:
            budget.capped = True

    return result, was_capped
