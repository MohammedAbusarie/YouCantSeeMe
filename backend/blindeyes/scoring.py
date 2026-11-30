"""Rubric-based text scoring — no cipher, no model, no network.

This is the local, deterministic half of a "reviewer's eye": the stylometric battery a
stylistic reviewer (or an LLM asked to judge a manuscript) applies to the *prose* —
plus the provenance checks that fire on the *file* rather than the writing.

Four dimensions, each scored 0-100 where higher = more machine-like, combined with fixed
weights (lexical 35 %, structural 25 %, specificity 25 %, integrity 15 %):

* **lexical** — stock-AI vocabulary, em dashes, contrastive templates, sentence-length
  variance, type/token ratio.
* **structural** — list cadence, bullet-length symmetry, summative closers, citation
  density, hedging.
* **specificity** — numbers, named components, mechanism verbs, typos and truncation
  (human markers lower the score).
* **integrity** — mixed scripts, invisible characters, reflow debris. This dimension is
  about the *file*, not the writing: a clean manuscript scores 0.

Everything here is computed from the text itself, is reproducible, and is deliberately
conservative: it is a guide for rewriting the passages that read machine-made, not a
substitute for a trained classifier.
"""

from __future__ import annotations

import math
import re
import statistics
import unicodedata
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Tuple

from .metrics.normalization import confusable_skeleton, strip_default_ignorables

# High-frequency machine-writing markers (kept small and auditable on purpose).
STOCK_AI_TERMS: Tuple[str, ...] = (
    "delve", "leverage", "crucial", "pivotal", "robust", "seamless", "holistic",
    "underscore", "underscores", "tapestry", "realm", "furthermore", "moreover",
    "comprehensive", "intricate", "nuanced", "foster", "fosters", "myriad", "utilize",
    "utilizes", "meticulous", "landscape", "paradigm", "testament", "navigating",
    "paramount", "reiterate", "multifaceted", "endeavor",
)

CONTRAST_PATTERNS: Tuple[re.Pattern[str], ...] = (
    re.compile(r"\bnot only\b.{0,80}\bbut also\b", re.I | re.S),
    re.compile(r"\bnot\s+\w+[,\s]+but\s+\w+", re.I),
    re.compile(r"\brather than\b", re.I),
)

SUMMATIVE_OPENERS = (
    "together,", "together they", "overall,", "in summary", "in short", "in conclusion",
    "thus,", "therefore,", "ultimately,", "taken together",
)

HEDGES = ("may", "might", "could", "likely", "usually", "often", "suggest", "suggests",
          "appears", "approximately", "roughly", "tends to")

NOMINAL_SUFFIXES = ("tion", "sion", "ment", "ness", "ity", "ance", "ence", "ism")

_INVISIBLE_RANGES = ((0x200B, 0x200F), (0x202A, 0x202E), (0x2060, 0x2064),
                     (0x2066, 0x2069), (0xFE00, 0xFE0F), (0xFEFF, 0xFEFF),
                     (0xE0100, 0xE01EF))

_CONFUSABLE_SCRIPTS = {"CYRILLIC", "ARMENIAN", "CHEROKEE", "HEBREW", "ARABIC"}


@dataclass
class Metrics:
    words: int = 0
    sentences: int = 0
    mean_sentence_len: float = 0.0
    sentence_sigma: float = 0.0
    type_token_ratio: float = 0.0
    mean_word_len: float = 0.0
    long_word_share: float = 0.0
    nominalization_density: float = 0.0
    em_dashes: int = 0
    semicolons: int = 0
    stock_terms: int = 0
    contrast_templates: int = 0
    digits: int = 0
    citations: int = 0
    hedges: int = 0
    first_person: int = 0
    bullets: int = 0
    bullet_length_cv: float = 0.0
    summative_closers: int = 0
    typos: int = 0
    mixed_script_letters: int = 0
    invisible_chars: int = 0
    reflow_debris: int = 0


@dataclass
class ScoreReport:
    words: int
    composite: float
    band: str
    dimensions: Dict[str, float]
    metrics: Metrics
    evidence: List[str] = field(default_factory=list)


def _sentences(text: str) -> List[str]:
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+", text) if s.strip()]


def _tokens(text: str) -> List[str]:
    return re.findall(r"[A-Za-z][A-Za-z'\-]*", text)


def _is_invisible(ch: str) -> bool:
    cp = ord(ch)
    return any(lo <= cp <= hi for lo, hi in _INVISIBLE_RANGES)


def _mixed_script_letters(text: str) -> int:
    count = 0
    for token in re.findall(r"[^\W\d_]+", text, re.UNICODE):
        scripts = set()
        for ch in token:
            try:
                scripts.add(unicodedata.name(ch).split(" ", 1)[0])
            except ValueError:
                continue
        if "LATIN" in scripts and scripts & _CONFUSABLE_SCRIPTS:
            count += sum(1 for ch in token
                         if unicodedata.name(ch, "").split(" ", 1)[0] in _CONFUSABLE_SCRIPTS)
    return count


def measure(text: str) -> Metrics:
    m = Metrics()
    sentences = _sentences(text)
    tokens = _tokens(text)
    lowered = [t.lower() for t in tokens]
    words = len(tokens)
    m.words = words
    m.sentences = len(sentences)

    if sentences:
        lengths = [len(_tokens(s)) for s in sentences if _tokens(s)]
        if lengths:
            m.mean_sentence_len = round(statistics.fmean(lengths), 2)
            m.sentence_sigma = round(statistics.pstdev(lengths), 2) if len(lengths) > 1 else 0.0
    if words:
        m.type_token_ratio = round(len(set(lowered)) / words, 3)
        m.mean_word_len = round(statistics.fmean(len(t) for t in tokens), 2)
        m.long_word_share = round(sum(1 for t in tokens if len(t) >= 9) / words, 3)
        m.nominalization_density = round(
            sum(1 for t in lowered if t.endswith(NOMINAL_SUFFIXES)) / words, 3)

    m.em_dashes = text.count("\u2014")
    m.semicolons = text.count(";")
    m.stock_terms = sum(lowered.count(term) for term in STOCK_AI_TERMS)
    m.contrast_templates = sum(len(p.findall(text)) for p in CONTRAST_PATTERNS)
    m.digits = len(re.findall(r"\d", text))
    m.citations = len(re.findall(r"\[\d+(?:[,\u2013-]\s*\d+)*\]", text)) + len(
        re.findall(r"\([A-Z][A-Za-z]+ et al\.,? \d{4}\)", text))
    m.hedges = sum(lowered.count(h) for h in HEDGES)
    m.first_person = sum(lowered.count(w) for w in ("we", "our", "us", "i"))

    bullets = [ln.strip() for ln in text.splitlines() if ln.strip().startswith(("\u2022", "-", "*"))]
    m.bullets = len(bullets)
    if len(bullets) >= 2:
        lens = [len(b) for b in bullets]
        mean = statistics.fmean(lens)
        m.bullet_length_cv = round(statistics.pstdev(lens) / mean, 3) if mean else 0.0

    for s in sentences:
        low = s.lower()
        if any(low.startswith(op) for op in SUMMATIVE_OPENERS):
            m.summative_closers += 1

    m.typos = len(re.findall(r"\b(?:arpply|objet|recieve|seperate|occured|thier|teh)\b", text, re.I))
    m.mixed_script_letters = _mixed_script_letters(text)
    m.invisible_chars = sum(1 for ch in text if _is_invisible(ch))
    m.reflow_debris = len(re.findall(r"[a-z]-\s+[a-z]", text))
    return m


def _clamp(value: float) -> float:
    return float(max(0.0, min(100.0, value)))


def score_metrics(m: Metrics) -> Dict[str, float]:
    """Turn measurements into the four 0-100 dimension scores (higher = more machine-like)."""
    per_1k = 1000.0 / max(1, m.words)

    # --- lexical & stylistic (35 %)
    lexical = 42.0
    lexical += min(30.0, m.stock_terms * per_1k * 14.0)
    lexical += min(12.0, m.contrast_templates * per_1k * 10.0)
    lexical += min(6.0, m.em_dashes * per_1k * 8.0)
    if m.sentence_sigma >= 7.0:
        lexical -= 18.0
    elif m.sentence_sigma >= 4.5:
        lexical -= 8.0
    elif m.sentence_sigma < 2.5 and m.sentences >= 6:
        lexical += 12.0
    if m.type_token_ratio >= 0.55:
        lexical -= 4.0

    # --- structural & rhetorical template (25 %)
    structural = 35.0
    if m.bullets >= 3:
        structural += 18.0 if m.bullet_length_cv <= 0.15 else 6.0
    if m.summative_closers:
        structural += min(15.0, m.summative_closers * 8.0)
    if m.citations == 0 and m.words >= 80:
        structural += 12.0
    elif m.citations >= 3:
        structural -= 10.0
    if m.sentences >= 6 and 13.0 <= m.mean_sentence_len <= 21.0 and m.sentence_sigma < 5.0:
        structural += 10.0

    # --- semantic specificity & grounding (25 %)  (lower = better grounded)
    specificity = 55.0
    if m.digits == 0 and m.words >= 80:
        specificity += 18.0
    else:
        specificity -= min(15.0, m.digits * per_1k * 2.0)
    if m.citations >= 2:
        specificity -= 12.0
    if m.typos:
        specificity -= min(15.0, m.typos * 8.0)
    if m.hedges * per_1k >= 2.0:
        specificity -= 8.0
    if m.long_word_share >= 0.22:
        specificity += 5.0

    # --- text-integrity & provenance (15 %)  (about the file, not the writing)
    integrity = 0.0
    if m.words:
        # calibrated on the reference report: 44 % mixed-script letters -> 88/100
        share = m.mixed_script_letters / max(1, m.words)
        integrity += min(80.0, share * 200.0)
    integrity += min(20.0, m.invisible_chars * 2.0)
    integrity += min(10.0, m.reflow_debris * 2.0)

    return {
        "lexical": _clamp(lexical),
        "structural": _clamp(structural),
        "specificity": _clamp(specificity),
        "integrity": _clamp(integrity),
    }


WEIGHTS = {"lexical": 0.35, "structural": 0.25, "specificity": 0.25, "integrity": 0.15}


def band_for(score: float) -> str:
    if score < 40:
        return "human-leaning"
    if score < 60:
        return "inconclusive"
    if score < 80:
        return "substantial machine signals"
    return "machine-like"


def normalize_for_prose(text: str) -> str:
    """Fold confusables and drop invisibles so the *writing* can be measured on its own.

    Provenance artifacts are counted on the raw text (integrity dimension); every stylistic
    measurement is taken on this repaired copy — the same split a careful reviewer uses.
    """
    return strip_default_ignorables(confusable_skeleton(text))


def score_text(text: str) -> ScoreReport:
    """Score a passage of prose on the four dimensions. Deterministic, model-free."""
    raw = measure(text)
    m = measure(normalize_for_prose(text))
    # integrity is a property of the file as received, never of the repaired copy
    m.invisible_chars = raw.invisible_chars
    m.mixed_script_letters = raw.mixed_script_letters
    m.reflow_debris = raw.reflow_debris
    dims = score_metrics(m)
    composite = round(sum(dims[k] * w for k, w in WEIGHTS.items()), 1)
    evidence: List[str] = []
    if m.stock_terms:
        evidence.append(f"{m.stock_terms} stock-AI term(s)")
    if m.contrast_templates:
        evidence.append(f"{m.contrast_templates} contrast template(s) (not only/rather than)")
    if m.em_dashes:
        evidence.append(f"{m.em_dashes} em dash(es)")
    if m.bullets >= 3 and m.bullet_length_cv <= 0.15:
        evidence.append(f"{m.bullets} bullets with {m.bullet_length_cv:.0%} length spread")
    if m.summative_closers:
        evidence.append(f"{m.summative_closers} summative closer(s)")
    if m.digits == 0 and m.words >= 80:
        evidence.append("no quantitative anchors")
    if m.citations == 0 and m.words >= 80:
        evidence.append("no citations in this passage")
    if m.sentence_sigma:
        evidence.append(f"sentence-length sigma {m.sentence_sigma:.1f}")
    if m.mixed_script_letters:
        evidence.append(f"{m.mixed_script_letters} mixed-script letters (provenance artifact)")
    if m.invisible_chars:
        evidence.append(f"{m.invisible_chars} invisible character(s)")
    return ScoreReport(
        words=m.words,
        composite=composite,
        band=band_for(composite),
        dimensions={k: round(v, 1) for k, v in dims.items()},
        metrics=m,
        evidence=evidence,
    )


def score_paragraphs(
    texts: Sequence[str],
    gate: Optional[float] = None,
    relative: float = 8.0,
    top_n: int = 12,
) -> List[Tuple[int, ScoreReport]]:
    """Score paragraphs and return the hottest ones.

    A paragraph is reported when it clears ``gate`` (if given) or sits ``relative`` points
    above the document mean — the local equivalent of "this passage reads more machine-made
    than the rest of the paper".
    """
    scored = [(i, score_text(t)) for i, t in enumerate(texts) if len(_tokens(t)) >= 25]
    if not scored:
        return []
    mean = statistics.fmean(r.composite for _, r in scored)
    threshold = gate if gate is not None else mean + relative
    hot = [(i, r) for i, r in scored if r.composite >= threshold]
    return sorted(hot, key=lambda kv: kv[1].composite, reverse=True)[:top_n]
