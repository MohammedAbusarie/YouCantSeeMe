"""Detectors that need no model at all: t0 provenance and t1 lexical.

These are the workhorses of the reliability argument, for one reason: they are
deterministic and free, so they can be run on every artifact of every experiment
without a budget conversation. They also cover the failure mode that actually
killed the earlier attempts -- provenance artifacts (mixed scripts, invisible
characters, replacement glyphs) rather than prose style.
"""

from __future__ import annotations

import math
import os
import re
import statistics
import sys
from typing import Any, Dict, List, Optional, Sequence

from .. import textio
from .base import BaseDetector


# --------------------------------------------------------------------------- #
# t0 -- provenance / structural
# --------------------------------------------------------------------------- #


class ProvenanceRisk(BaseDetector):
    """One number for "would an integrity checker complain about this text".

    Built from the four signals that the real detector demonstrably reacts to:
    letters borrowed from another script inside a Latin word, invisible
    formatting characters, U+FFFD replacement glyphs, and the share of characters
    outside printable ASCII. Weighted so that a single mixed-script letter is
    already visible: 0.0 is clean, 1.0 is saturated.
    """

    name = "provenance_risk"
    family = "structural"
    tier = "t0"
    cost_note = "pure python, ~1 ms"

    def _run(self, text: str) -> tuple[Optional[float], Dict[str, Any]]:
        hist = textio.script_histogram(text)
        foreign = sum(hist[k] for k in ("cyrillic", "greek", "armenian", "cherokee", "hebrew", "arabic"))
        letters = hist["latin"] + foreign
        mixed_words = _mixed_script_words(text)
        risk = (
            2.0 * (foreign / letters if letters else 0.0)
            + 1.0 * min(1.0, mixed_words / max(1, len(textio.words(text))))
            + 1.0 * min(1.0, hist["invisible"] / max(1, len(text)))
            + 3.0 * min(1.0, hist["replacement"] / max(1, len(text)))
        )
        return min(1.0, risk), {**hist, "mixed_script_words": mixed_words, "foreign_letters": foreign}


class EncodingAnomaly(BaseDetector):
    """Byte-level oddities that a copy-paste pipeline leaves behind.

    Counts: soft hyphen, zero-width family, bidi overrides, tag characters,
    private-use characters, and runs of more than two identical spaces. Value is
    the count per 1000 characters, so long and short documents compare.
    """

    name = "encoding_anomaly"
    family = "structural"
    tier = "t0"
    cost_note = "pure python, ~1 ms"

    def _run(self, text: str) -> tuple[Optional[float], Dict[str, Any]]:
        hidden = 0
        for ch in text:
            o = ord(ch)
            if (
                0x00AD == o
                or 0x200B <= o <= 0x200F
                or 0x202A <= o <= 0x202E
                or 0x2060 <= o <= 0x2064
                or 0xE0000 <= o <= 0xE007F
                or 0xE000 <= o <= 0xF8FF
            ):
                hidden += 1
        wide = len(re.findall(r" {3,}", text))
        per_k = 1000.0 * (hidden + wide) / max(1, len(text))
        return per_k, {"hidden_chars": hidden, "wide_space_runs": wide}


# --------------------------------------------------------------------------- #
# t1 -- lexical statistics
# --------------------------------------------------------------------------- #


class BurstinessDetector(BaseDetector):
    """Coefficient of variation of sentence length.

    Machine prose clusters around a comfortable mean sentence; human prose is
    lumpy. Value is the *inverse* CV so that higher means more machine-like.
    """

    name = "burstiness"
    family = "lexical"
    tier = "t1"
    higher_means_more_machine = True
    cost_note = "pure python, ~2 ms"

    def _run(self, text: str) -> tuple[Optional[float], Dict[str, Any]]:
        lengths = [textio.word_count(s) for s in textio.sentences(text)]
        lengths = [n for n in lengths if n > 0]
        if len(lengths) < 3:
            return None, {"sentences": len(lengths)}
        m = statistics.fmean(lengths)
        sd = statistics.pstdev(lengths)
        cv = sd / m if m else 0.0
        return min(200.0, 1.0 / (cv + 1e-3)), {"sentences": len(lengths), "mean_len": m, "cv": cv}


class MattrDetector(BaseDetector):
    """Moving-average type-token ratio (window 50), inverted.

    Low MATTR means the vocabulary keeps recycling itself, which is the single
    most robust lexical signature in the reference corpora used here.
    """

    name = "mattr"
    family = "lexical"
    tier = "t1"
    worse_high = False
    cost_note = "pure python, ~3 ms"

    def _run(self, text: str) -> tuple[Optional[float], Dict[str, Any]]:
        toks = [w.lower() for w in textio.words(text)]
        if len(toks) < 60:
            return None, {"tokens": len(toks)}
        win = 50
        ratios = []
        for i in range(0, len(toks) - win + 1, 10):
            chunk = toks[i : i + win]
            ratios.append(len(set(chunk)) / win)
        mattr = statistics.fmean(ratios)
        return 1.0 - mattr, {"tokens": len(toks), "mattr": mattr}


class RepetitionDetector(BaseDetector):
    """Share of tokens accounted for by the ten most frequent content bigrams."""

    name = "repetition"
    family = "lexical"
    tier = "t1"
    cost_note = "pure python, ~3 ms"

    def _run(self, text: str) -> tuple[Optional[float], Dict[str, Any]]:
        toks = [w.lower() for w in textio.words(text)]
        if len(toks) < 40:
            return None, {"tokens": len(toks)}
        bigrams = list(zip(toks, toks[1:]))
        counts: Dict[tuple, int] = {}
        for bg in bigrams:
            counts[bg] = counts.get(bg, 0) + 1
        top = sorted(counts.values(), reverse=True)[:10]
        return sum(top) / len(bigrams), {"distinct_bigrams": len(counts)}


class NominalisationDetector(BaseDetector):
    """Density of Latinate nominalisations plus hedging connectives.

    A crude stand-in for the "academic register" dimension: machine-written
    academic prose over-uses both, human specialists use them unevenly.
    """

    name = "nominalisation"
    family = "lexical"
    tier = "t1"
    cost_note = "pure python, ~2 ms"

    SUFFIXES = ("tion", "sion", "ment", "ness", "ity", "ance", "ence", "ism")
    HEDGES = (
        "may", "might", "could", "likely", "usually", "often", "suggest",
        "suggests", "arguably", "generally", "typically", "furthermore",
        "moreover", "additionally", "overall", "notably",
    )

    def _run(self, text: str) -> tuple[Optional[float], Dict[str, Any]]:
        toks = [w.lower() for w in textio.words(text)]
        if len(toks) < 40:
            return None, {"tokens": len(toks)}
        nom = sum(1 for t in toks if t.endswith(self.SUFFIXES))
        hedge = sum(1 for t in toks if t in self.HEDGES)
        return (nom + 2.0 * hedge) / len(toks), {"nominalisations": nom, "hedges": hedge}


class ZipfDeviationDetector(BaseDetector):
    """Deviation of the token-frequency profile from a Zipf fit.

    Uses the least-squares slope of log(rank) vs log(frequency); machine text
    tends to sit flatter than human text of the same length. Value is the
    absolute deviation from the slope seen in human academic prose (-1.0),
    so higher means more machine-like.
    """

    name = "zipf_deviation"
    family = "lexical"
    tier = "t1"
    cost_note = "pure python, ~3 ms"

    HUMAN_SLOPE = -1.05

    def _run(self, text: str) -> tuple[Optional[float], Dict[str, Any]]:
        toks = [w.lower() for w in textio.words(text)]
        if len(toks) < 80:
            return None, {"tokens": len(toks)}
        counts: Dict[str, int] = {}
        for t in toks:
            counts[t] = counts.get(t, 0) + 1
        freqs = sorted(counts.values(), reverse=True)[:200]
        xs = [math.log(i + 1) for i in range(len(freqs))]
        ys = [math.log(f) for f in freqs]
        n = len(xs)
        mx, my = sum(xs) / n, sum(ys) / n
        den = sum((x - mx) ** 2 for x in xs)
        slope = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / den if den else 0.0
        return abs(slope - self.HUMAN_SLOPE), {"slope": slope, "types": len(counts)}


def _mixed_script_words(text: str) -> int:
    """Words that mix Latin with letters from another confusable script."""
    count = 0
    for w in re.findall(r"[^\s]{2,}", text):
        has_latin = False
        has_foreign = False
        for ch in w:
            if not ch.isalpha():
                continue
            try:
                name = _unicodedata().name(ch)
            except ValueError:
                continue
            if "LATIN" in name:
                has_latin = True
            elif any(s in name for s in ("CYRILLIC", "GREEK", "ARMENIAN", "CHEROKEE", "HEBREW", "ARABIC")):
                has_foreign = True
        if has_latin and has_foreign:
            count += 1
    return count


def _unicodedata():
    import unicodedata

    return unicodedata


# --------------------------------------------------------------------------- #
# t0 -- project-native scorer (the rubric from backend/blindeyes/scoring.py)
# --------------------------------------------------------------------------- #


class RubricDetector(BaseDetector):
    """Wraps the repository's own cipher-free rubric scorer, if importable."""

    name = "rubric"
    family = "rubric"
    tier = "t0"
    cost_note = "pure python, ~5 ms"

    def available(self) -> bool:
        return _blindeyes_module("scoring") is not None

    def _run(self, text: str) -> tuple[Optional[float], Dict[str, Any]]:
        mod = _blindeyes_module("scoring")
        if mod is None:
            return None, {"reason": "backend.blindeyes.scoring not on sys.path"}
        rep = mod.score_text(text)
        return float(rep.composite), {"dimensions": dict(rep.dimensions), "band": mod.band_for(rep.composite)}


def _blindeyes_module(name: str):
    """Import ``backend.blindeyes.<name>`` without polluting the caller's sys.path."""
    for candidate in _backend_roots():
        if candidate not in sys.path:
            sys.path.insert(0, candidate)
        try:
            pkg = __import__("blindeyes", fromlist=[name])
            return getattr(pkg, name, None) or __import__(f"blindeyes.{name}", fromlist=["_"])
        except Exception:  # noqa: BLE001
            continue
    return None


def _backend_roots() -> List[str]:
    """Find the repository's ``backend`` directory from anywhere in the tree."""
    env = os.environ.get("BLINDEYES_BACKEND")
    if env and os.path.isdir(env):
        return [env]
    roots: List[str] = []
    here = os.path.abspath(os.path.dirname(__file__))
    for _ in range(6):
        candidate = os.path.join(here, "backend")
        if os.path.isfile(os.path.join(candidate, "blindeyes", "scoring.py")):
            roots.append(candidate)
            break
        parent = os.path.dirname(here)
        if parent == here:
            break
        here = parent
    return roots
