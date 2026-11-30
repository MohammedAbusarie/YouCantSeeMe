"""Layer E: numeric and lexical substitution inside an embedded variant face.

E1 substitutes digits, E2 performs whole-word swaps through OpenType GSUB ligature rules,
E3 applies a seeded letter cipher to explicitly marked words.  All three are compiled into
one embedded font per style, recorded in the substitution record, and reversible through
the key file.  Typical use: studying how numeric fields and terminology survive a round
trip through text extraction.
"""

from __future__ import annotations

import ast
import hashlib
import operator
import random
import re
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Sequence, Set, Tuple

from ..config import DEFAULT_CS_WORD_SWAPS, LayerEConfig, WordSwapPair
from .layer_a import is_rtl_text
from .layer_d import _seeded_derangement, apply_cipher_to_text, generate_letter_cipher

# ---------------------------------------------------------------------------
# E1: Number substitution & Substituted Answer Key
# ---------------------------------------------------------------------------

_MONTH_NAMES = (
    r"(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|"
    r"Jul(?:y)?|Aug(?:ust)?|Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)"
)

# Protected patterns whose digits must NEVER be substituted by E1
_E1_PROTECTED_PATTERNS: List[re.Pattern[str]] = [
    # Dates: 2026/07/10, 10-07-2026, 2026.07.10
    re.compile(r"\b\d{1,4}[/-]\d{1,2}[/-]\d{1,4}\b"),
    # Dates with month names: July 10, 2026 | 10 July 2026 | 10-Jul-2026
    re.compile(rf"\b{_MONTH_NAMES}\.?\s+\d{{1,2}}(?:st|nd|rd|th)?(?:,?\s+\d{{2,4}})?\b", re.IGNORECASE),
    re.compile(rf"\b\d{{1,2}}(?:st|nd|rd|th)?[\s-]+{_MONTH_NAMES}\.?(?:[\s,-]+\d{{2,4}})?\b", re.IGNORECASE),
    # Page numbers: Page 3, Page 3 of 10, p. 5, pp. 2-4
    re.compile(r"\b(?:page|pg\.?|pp?\.?)\s*\d+(?:\s*(?:of|-|–)\s*\d+)?\b", re.IGNORECASE),
    # Question / section / structural labels: Q1., Q12:, Question 3, Part 2, Section 4, Table 1, Figure 2
    re.compile(
        r"\b(?:Q|Question|Part|Section|Sec\.?|Table|Fig(?:ure)?|Problem|Task|Step|Item|Exercise)\s*#?\s*\d+(?:\.\d+)?[.):]?",
        re.IGNORECASE,
    ),
    # Leading list / question numbers at start of string: "1.", "12)", "(3)"
    re.compile(r"^\s*\(?\d+[.)]\s*"),
    # Time stamps like 10:30 or 14:00:00
    re.compile(r"\b\d{1,2}:\d{2}(?::\d{2})?\b"),
    # URLs and emails
    re.compile(r"(?:https?://\S+|www\.\S+|[\w.+-]+@[\w-]+\.[\w.-]+)", re.IGNORECASE),
]

# Standalone number token (integer or decimal), NOT immediately preceded by a letter or underscore
_NUMBER_RE = re.compile(r"(?<![A-Za-z0-9_])(\d+(?:\.\d+)?)(?![0-9_])")

# Simple binary/chained arithmetic expressions with numeric literals (e.g. "12 + 8", "100 - 25 * 2")
_ARITH_EXPR_RE = re.compile(
    r"(?<![A-Za-z0-9_])(\d+(?:\.\d+)?(?:\s*[+\-*/]\s*\d+(?:\.\d+)?)+)(?![A-Za-z0-9_])"
)

_SAFE_BIN_OPS: Dict[type, Callable[[float, float], float]] = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
}


def _safe_eval_arithmetic(expr: str) -> Optional[float]:
    """Safely evaluate a simple numeric arithmetic expression using AST (no ``eval``)."""
    try:
        tree = ast.parse(expr.strip(), mode="eval")
    except SyntaxError:
        return None

    def _eval_node(node: ast.AST) -> float:
        if isinstance(node, ast.Expression):
            return _eval_node(node.body)
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
            return float(node.value)
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
            val = _eval_node(node.operand)
            return val if isinstance(node.op, ast.UAdd) else -val
        if isinstance(node, ast.BinOp) and type(node.op) in _SAFE_BIN_OPS:
            left = _eval_node(node.left)
            right = _eval_node(node.right)
            if isinstance(node.op, ast.Div) and right == 0:
                raise ZeroDivisionError()
            return _SAFE_BIN_OPS[type(node.op)](left, right)
        raise ValueError("Unsupported AST node")

    try:
        return _eval_node(tree)
    except Exception:
        return None


def _format_num(val: float) -> str:
    if val.is_integer():
        return str(int(val))
    return f"{val:.4f}".rstrip("0").rstrip(".")


def generate_digit_permutation(seed: int) -> Dict[str, str]:
    """Generate a deterministic derangement on ASCII digits ``'0'..'9'`` (true_digit -> stored_digit)."""
    rng = random.Random(seed ^ 0x45314E55)  # 'E1NU'
    digits = [str(d) for d in range(10)]
    return _seeded_derangement(digits, rng)


def substitute_number_str(num_str: str, digit_perm: Dict[str, str]) -> str:
    """Map every digit in ``num_str`` through ``digit_perm`` (preserving decimal points)."""
    return "".join(digit_perm.get(ch, ch) for ch in num_str)


@dataclass
class SubstitutionRecord:
    """Single number substituted by E1."""

    location: str
    original_value: str
    substituted_value: str
    context: str


@dataclass
class ArithmeticComparison:
    """Comparison of true vs substituted evaluation for an arithmetic expression."""

    location: str
    original_expr: str
    substituted_expr: str
    original_result: str
    substituted_result: str


@dataclass
class SubstitutionMap:
    """Records every E1/E2/E3 substitution applied to a document.

    The record is the audit trail: which digit, word or cipher change was made, where, and
    what the original value was.  It is what makes the transform reversible and what lets a
    study compare "what the page says" with "what a parser read".
    """

    digit_perm: Dict[str, str] = field(default_factory=dict)
    font_family_e1: Optional[str] = None
    font_family_e2: Optional[str] = None
    font_family_e3: Optional[str] = None
    value_records: List[SubstitutionRecord] = field(default_factory=list)
    arithmetic_evals: List[ArithmeticComparison] = field(default_factory=list)
    word_swaps_applied: List[Tuple[str, str, str]] = field(default_factory=list)  # (location, original, substituted)
    ciphered_words_applied: List[Tuple[str, str, str]] = field(default_factory=list)  # (location, original, stored)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "digit_permutation": dict(self.digit_perm),
            "fonts": {
                "e1_digits": self.font_family_e1,
                "e2_word_swaps": self.font_family_e2,
                "e3_letter_cipher": self.font_family_e3,
            },
            "substituted_values": [
                {
                    "location": r.location,
                    "original": r.original_value,
                    "substituted": r.substituted_value,
                    "context": r.context,
                }
                for r in self.value_records
            ],
            "arithmetic_evaluations": [
                {
                    "location": a.location,
                    "original_expr": a.original_expr,
                    "substituted_expr": a.substituted_expr,
                    "true_answer": a.original_result,
                    "substituted_answer": a.substituted_result,
                }
                for a in self.arithmetic_evals
            ],
            "word_swaps": [
                {"location": loc, "original": orig, "substituted": pois}
                for loc, orig, pois in self.word_swaps_applied
            ],
            "ciphered_words": [
                {"location": loc, "original": orig, "stored": stored}
                for loc, orig, stored in self.ciphered_words_applied
            ],
        }


def _e1_protected_mask(text: str) -> List[bool]:
    mask = [False] * len(text)
    for pat in _E1_PROTECTED_PATTERNS:
        for m in pat.finditer(text):
            for i in range(m.start(), m.end()):
                mask[i] = True
    return mask


def split_text_for_e1_digits(
    text: str,
    digit_perm: Dict[str, str],
    answer_key: Optional[SubstitutionMap] = None,
    location: str = "",
) -> List[Tuple[str, bool]]:
    """Split ``text`` into ``(segment, uses_e1_font)`` segments, substitution eligible numbers.

    Skipped numbers (dates, page numbers, question labels like ``Q1.`` / ``1)`` / ``(1)``,
    letter-prefixed IDs like ``P1`` / ``CS101``) remain untouched with ``uses_e1_font=False``.
    Eligible numbers are replaced with their digit-permuted form with ``uses_e1_font=True``,
    and recorded into ``answer_key`` if supplied.
    """
    if not text or not digit_perm or is_rtl_text(text):
        return [(text, False)] if text else []

    protected = _e1_protected_mask(text)
    segments: List[Tuple[str, bool]] = []
    pos = 0

    for m in _NUMBER_RE.finditer(text):
        start, end = m.start(1), m.end(1)
        if any(protected[i] for i in range(start, end)):
            continue
        if start > pos:
            segments.append((text[pos:start], False))
        orig_num = m.group(1)
        pois_num = substitute_number_str(orig_num, digit_perm)
        segments.append((pois_num, True))
        if answer_key is not None:
            ctx_start = max(0, start - 30)
            ctx_end = min(len(text), end + 30)
            answer_key.value_records.append(
                SubstitutionRecord(
                    location=location,
                    original_value=orig_num,
                    substituted_value=pois_num,
                    context=text[ctx_start:ctx_end].strip(),
                )
            )
        pos = end

    if pos < len(text):
        segments.append((text[pos:], False))

    # Detect and evaluate simple arithmetic expressions for the substituted answer key
    if answer_key is not None:
        for m in _ARITH_EXPR_RE.finditer(text):
            start, end = m.start(1), m.end(1)
            if any(protected[i] for i in range(start, end)):
                continue
            orig_expr = m.group(1)
            pois_expr = _NUMBER_RE.sub(lambda nm: substitute_number_str(nm.group(1), digit_perm), orig_expr)
            if pois_expr == orig_expr:
                continue
            orig_val = _safe_eval_arithmetic(orig_expr)
            pois_val = _safe_eval_arithmetic(pois_expr)
            if orig_val is not None and pois_val is not None:
                answer_key.arithmetic_evals.append(
                    ArithmeticComparison(
                        location=location,
                        original_expr=orig_expr,
                        substituted_expr=pois_expr,
                        original_result=_format_num(orig_val),
                        substituted_result=_format_num(pois_val),
                    )
                )

    return segments


# ---------------------------------------------------------------------------
# E2: Whole-word swaps via OpenType GSUB ligature font
# ---------------------------------------------------------------------------

@dataclass
class WordSwapCandidate:
    """Candidate meaning-flipping word found in the document for examiner approval."""

    original: str
    substituted: str
    occurrences: int
    contexts: List[str] = field(default_factory=list)


def _match_case(template: str, target: str) -> str:
    """Adapt ``target``'s casing to match ``template`` (UPPER, Title, or lower)."""
    if template.isupper():
        return target.upper()
    if template[:1].isupper() and template[1:].islower():
        return target[:1].upper() + target[1:]
    return target


def detect_word_swap_candidates(
    paragraphs: Sequence[str],
    custom_pairs: Optional[Sequence[WordSwapPair]] = None,
    max_contexts: int = 3,
) -> List[WordSwapCandidate]:
    """Scan ``paragraphs`` for candidate meaning-flipping words from ``DEFAULT_CS_WORD_SWAPS`` + ``custom_pairs``."""
    pair_map: Dict[str, WordSwapPair] = {}
    for p in DEFAULT_CS_WORD_SWAPS:
        if p.enabled:
            pair_map[p.original.lower()] = p
    if custom_pairs:
        for p in custom_pairs:
            if p.enabled:
                pair_map[p.original.lower()] = p

    counts: Dict[str, int] = {}
    contexts: Dict[str, List[str]] = {}

    for para in paragraphs:
        if not para or is_rtl_text(para):
            continue
        for key, pair in pair_map.items():
            pat = re.compile(rf"(?<![A-Za-z0-9_-]){re.escape(pair.original)}(?![A-Za-z0-9_-])", re.IGNORECASE)
            for m in pat.finditer(para):
                counts[key] = counts.get(key, 0) + 1
                ctx_list = contexts.setdefault(key, [])
                if len(ctx_list) < max_contexts:
                    s = max(0, m.start() - 40)
                    e = min(len(para), m.end() + 40)
                    ctx_list.append(para[s:e].strip())

    candidates: List[WordSwapCandidate] = []
    for key, count in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0])):
        pair = pair_map[key]
        candidates.append(
            WordSwapCandidate(
                original=pair.original,
                substituted=pair.substituted,
                occurrences=count,
                contexts=contexts.get(key, []),
            )
        )
    return candidates


def split_text_for_e2_swaps(
    text: str,
    approved_swaps: Sequence[WordSwapPair],
    answer_key: Optional[SubstitutionMap] = None,
    location: str = "",
) -> Tuple[List[Tuple[str, bool]], List[Tuple[str, str]]]:
    """Split ``text`` into ``(segment, uses_e2_font)`` for approved word swaps.

    Returns ``(segments, concrete_swaps_used)`` where ``concrete_swaps_used`` contains
    the exact case-matched ``(true_original_word, stored_substituted_word)`` pairs to compile
    into the GSUB ligature font via ``build_word_swap_font``.
    """
    enabled = [p for p in approved_swaps if p.enabled and p.original and p.substituted]
    if not text or not enabled or is_rtl_text(text):
        return ([(text, False)] if text else []), []

    # Longest original word first so "non-preemptive" matches before "preemptive"
    ordered = sorted(enabled, key=lambda p: len(p.original), reverse=True)
    lookup = {p.original.lower(): p.substituted for p in ordered}
    union_pat = re.compile(
        r"(?<![A-Za-z0-9_-])("
        + "|".join(re.escape(p.original) for p in ordered)
        + r")(?![A-Za-z0-9_-])",
        re.IGNORECASE,
    )

    segments: List[Tuple[str, bool]] = []
    concrete_swaps: List[Tuple[str, str]] = []
    pos = 0

    for m in union_pat.finditer(text):
        start, end = m.start(1), m.end(1)
        if start > pos:
            segments.append((text[pos:start], False))
        orig_word = m.group(1)
        base_pois = lookup[orig_word.lower()]
        pois_word = _match_case(orig_word, base_pois)
        segments.append((pois_word, True))
        concrete_swaps.append((orig_word, pois_word))
        if answer_key is not None:
            answer_key.word_swaps_applied.append((location, orig_word, pois_word))
        pos = end

    if pos < len(text):
        segments.append((text[pos:], False))

    return segments, concrete_swaps


# ---------------------------------------------------------------------------
# E3: Targeted letter cipher on explicitly marked words
# ---------------------------------------------------------------------------

def split_text_for_e3_cipher(
    text: str,
    marked_words: Sequence[str],
    char_map: Dict[str, str],
    answer_key: Optional[SubstitutionMap] = None,
    location: str = "",
) -> List[Tuple[str, bool]]:
    """Split ``text`` into ``(segment, uses_e3_font)``, ciphering ONLY ``marked_words``."""
    clean_words = [w.strip() for w in marked_words if w and w.strip()]
    if not text or not clean_words or not char_map or is_rtl_text(text):
        return [(text, False)] if text else []

    ordered = sorted(set(clean_words), key=len, reverse=True)
    pat = re.compile(
        r"(?<![A-Za-z0-9_])("
        + "|".join(re.escape(w) for w in ordered)
        + r")(?![A-Za-z0-9_])",
        re.IGNORECASE,
    )

    segments: List[Tuple[str, bool]] = []
    pos = 0
    for m in pat.finditer(text):
        start, end = m.start(1), m.end(1)
        if start > pos:
            segments.append((text[pos:start], False))
        orig_word = m.group(1)
        stored_word = apply_cipher_to_text(orig_word, char_map)
        segments.append((stored_word, True))
        if answer_key is not None:
            answer_key.ciphered_words_applied.append((location, orig_word, stored_word))
        pos = end

    if pos < len(text):
        segments.append((text[pos:], False))

    return segments


# ---------------------------------------------------------------------------
# Unified Layer E Plan helper
# ---------------------------------------------------------------------------

@dataclass
class LayerEPlan:
    """Prepared deterministic maps and font family names for Layer E (E1/E2/E3)."""

    e1_enabled: bool = False
    e1_family_name: Optional[str] = None
    e1_digit_perm: Dict[str, str] = field(default_factory=dict)

    e2_enabled: bool = False
    e2_family_name: Optional[str] = None
    e2_approved_swaps: List[WordSwapPair] = field(default_factory=list)

    e3_enabled: bool = False
    e3_family_name: Optional[str] = None
    e3_char_map: Dict[str, str] = field(default_factory=dict)
    e3_marked_words: List[str] = field(default_factory=list)

    answer_key: SubstitutionMap = field(default_factory=SubstitutionMap)


def build_layer_e_plan(config: LayerEConfig, seed: int) -> Optional[LayerEPlan]:
    """Create a deterministic ``LayerEPlan`` for the enabled Layer E sub-layers."""
    if not config.enabled:
        return None

    seed_hex = hashlib.sha256(f"layer_e:{seed}".encode("utf-8")).hexdigest()[:8]
    plan = LayerEPlan()
    plan.answer_key = SubstitutionMap()

    if config.e1_number_substitution:
        plan.e1_enabled = True
        plan.e1_family_name = f"ESNum_{seed_hex}"
        plan.e1_digit_perm = generate_digit_permutation(seed)
        plan.answer_key.digit_perm = dict(plan.e1_digit_perm)
        plan.answer_key.font_family_e1 = plan.e1_family_name

    if config.e2_word_swaps and config.e2_approved_swaps:
        plan.e2_enabled = True
        plan.e2_family_name = f"ESLig_{seed_hex}"
        plan.e2_approved_swaps = [p for p in config.e2_approved_swaps if p.enabled]
        plan.answer_key.font_family_e2 = plan.e2_family_name

    if config.e3_letter_cipher and config.e3_marked_words:
        plan.e3_enabled = True
        plan.e3_family_name = f"ESCip_{seed_hex}"
        plan.e3_char_map = generate_letter_cipher(seed ^ 0x4533)
        plan.e3_marked_words = list(config.e3_marked_words)
        plan.answer_key.font_family_e3 = plan.e3_family_name

    return plan


# ---------------------------------------------------------------------------
# Direct processor-compatible adapter functions
# ---------------------------------------------------------------------------

def create_digit_derangement(rng: random.Random) -> Dict[str, str]:
    """Generate a deterministic 10-digit derangement from ``rng`` (true_digit -> stored_digit)."""
    return _seeded_derangement([str(d) for d in range(10)], rng)


def apply_e1_numbers(
    text: str,
    digit_perm: Dict[str, str],
    location: str = "",
) -> Tuple[str, List[Dict[str, Any]]]:
    """Variant eligible numbers in ``text`` and return ``(substituted_text, records)``."""
    ak = SubstitutionMap(digit_perm=dict(digit_perm))
    segments = split_text_for_e1_digits(text, digit_perm, answer_key=ak, location=location)
    out = "".join(seg for seg, _ in segments)
    records: List[Dict[str, Any]] = [
        {
            "location": r.location,
            "original": r.original_value,
            "substituted": r.substituted_value,
            "context": r.context,
        }
        for r in ak.value_records
    ]
    for a in ak.arithmetic_evals:
        records.append(
            {
                "type": "arithmetic",
                "location": a.location,
                "original_expr": a.original_expr,
                "substituted_expr": a.substituted_expr,
                "true_answer": a.original_result,
                "substituted_answer": a.substituted_result,
            }
        )
    return out, records


def find_e2_candidates(
    text: str,
    swap_pairs: Optional[Sequence[WordSwapPair]] = None,
) -> List[Dict[str, Any]]:
    """Find candidate meaning-flipping words in ``text`` for examiner approval."""
    cands = detect_word_swap_candidates([text], custom_pairs=swap_pairs)
    return [
        {
            "original": c.original,
            "substituted": c.substituted,
            "occurrences": c.occurrences,
            "contexts": c.contexts,
        }
        for c in cands
    ]


def apply_e2_swaps(
    text: str,
    approved_swaps: Sequence[WordSwapPair],
    location: str = "",
) -> Tuple[str, List[Dict[str, Any]]]:
    """Apply approved E2 word swaps to ``text`` and return ``(substituted_text, records)``."""
    ak = SubstitutionMap()
    segments, concrete = split_text_for_e2_swaps(text, approved_swaps, answer_key=ak, location=location)
    out = "".join(seg for seg, _ in segments)
    records = [
        {"location": location, "original": orig, "substituted": pois}
        for orig, pois in concrete
    ]
    return out, records


def apply_e3_cipher(
    text: str,
    marked_words: Sequence[str],
    cipher: Dict[str, str],
    location: str = "",
) -> Tuple[str, List[Dict[str, Any]]]:
    """Apply E3 letter cipher to explicitly marked words and return ``(text, records)``."""
    ak = SubstitutionMap()
    segments = split_text_for_e3_cipher(text, marked_words, cipher, answer_key=ak, location=location)
    out = "".join(seg for seg, _ in segments)
    records = [
        {"location": loc, "original": orig, "stored": stored}
        for loc, orig, stored in ak.ciphered_words_applied
    ]
    return out, records


def generate_substitution_map(
    e1_records: List[Dict[str, Any]],
    e2_records: List[Dict[str, Any]],
    e3_records: List[Dict[str, Any]],
) -> Dict[str, Any]:
    """Aggregate E1, E2, and E3 substitution records into a structured substituted answer key."""
    values = [r for r in e1_records if r.get("type") != "arithmetic"]
    arith = [r for r in e1_records if r.get("type") == "arithmetic"]
    return {
        "summary": {
            "numbers_substituted": len(values),
            "arithmetic_expressions_evaluated": len(arith),
            "word_swaps_applied": len(e2_records),
            "ciphered_words_applied": len(e3_records),
        },
        "substituted_values": values,
        "arithmetic_evaluations": arith,
        "word_swaps": e2_records,
        "ciphered_words": e3_records,
    }

