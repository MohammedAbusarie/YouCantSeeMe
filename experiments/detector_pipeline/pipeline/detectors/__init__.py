"""Detector registry.

``build()`` is the only place that decides what exists. It returns *all* known
detectors together with a reason for each one that is unavailable, so the report
can say "t4 skipped: torch not installed in this venv" instead of silently
producing a different number from the last run.
"""

from __future__ import annotations

from typing import Dict, List, Optional, Sequence, Tuple

from .base import TIERS, BaseDetector, Detector, DetectorOutput
from .local import (
    BurstinessDetector,
    EncodingAnomaly,
    MattrDetector,
    NominalisationDetector,
    ProvenanceRisk,
    RepetitionDetector,
    RubricDetector,
    ZipfDeviationDetector,
)
from .models import (
    BinocularsDetector,
    BurstinessPerplexityDetector,
    ChatGptDetector,
    FastDetectGptDetector,
    OpenAIDetector,
    PerplexityDetector,
)

FACTORY: Dict[str, type] = {
    # t0
    "provenance_risk": ProvenanceRisk,
    "encoding_anomaly": EncodingAnomaly,
    "rubric": RubricDetector,
    # t1
    "burstiness": BurstinessDetector,
    "mattr": MattrDetector,
    "repetition": RepetitionDetector,
    "nominalisation": NominalisationDetector,
    "zipf_deviation": ZipfDeviationDetector,
    # t2
    "ppl": PerplexityDetector,
    "ppl_sigma": BurstinessPerplexityDetector,
    # t3
    "fast_detectgpt": FastDetectGptDetector,
    # t4
    "roberta_openai": OpenAIDetector,
    "roberta_chatgpt": ChatGptDetector,
    "binoculars": BinocularsDetector,
}

#: Sensible default batteries. ``free`` runs anywhere; ``light`` adds gpt2;
#: ``full`` adds the curvature detector; ``sota`` adds the classifiers.
BATTERIES: Dict[str, Tuple[str, ...]] = {
    "free": ("provenance_risk", "encoding_anomaly", "rubric", "burstiness", "mattr", "repetition",
             "nominalisation", "zipf_deviation"),
    "light": ("provenance_risk", "encoding_anomaly", "rubric", "burstiness", "mattr", "repetition",
              "nominalisation", "zipf_deviation", "ppl", "ppl_sigma"),
    "full": ("provenance_risk", "encoding_anomaly", "rubric", "burstiness", "mattr", "repetition",
             "nominalisation", "zipf_deviation", "ppl", "ppl_sigma", "fast_detectgpt"),
    "sota": ("provenance_risk", "encoding_anomaly", "rubric", "burstiness", "mattr", "repetition",
             "nominalisation", "zipf_deviation", "ppl", "ppl_sigma", "fast_detectgpt",
             "roberta_openai", "roberta_chatgpt"),
}


def known() -> List[str]:
    return sorted(FACTORY)


def build(
    names: Optional[Sequence[str]] = None,
    battery: Optional[str] = None,
    tiers: Optional[Sequence[str]] = None,
) -> Tuple[List[Detector], List[Dict[str, str]]]:
    """Instantiate the requested detectors; return ``(available, skipped)``."""
    if names:
        wanted = list(names)
    elif battery:
        if battery not in BATTERIES:
            raise KeyError(f"unknown battery {battery!r}; known: {sorted(BATTERIES)}")
        wanted = list(BATTERIES[battery])
    else:
        wanted = list(BATTERIES["free"])

    available: List[Detector] = []
    skipped: List[Dict[str, str]] = []
    for name in wanted:
        cls = FACTORY.get(name)
        if cls is None:
            skipped.append({"name": name, "reason": "unknown detector"})
            continue
        det = cls()
        if tiers and det.tier not in tiers:
            skipped.append({"name": name, "reason": f"tier {det.tier} excluded by --tiers"})
            continue
        try:
            ok = det.available()
        except Exception as exc:  # noqa: BLE001
            ok = False
            skipped.append({"name": name, "reason": f"availability check failed: {exc}"})
            continue
        if not ok:
            skipped.append({"name": name, "reason": f"missing dependency ({', '.join(det.requires) or 'see docs'})"})
            continue
        available.append(det)
    return available, skipped


def describe(detectors: Sequence[Detector]) -> List[Dict[str, object]]:
    return [
        {
            "name": d.name,
            "family": d.family,
            "tier": d.tier,
            "tier_meaning": TIERS.get(d.tier, ""),
            "higher_means_more_machine": d.higher_means_more_machine,
            "cost": d.cost_note,
            "weight_bytes": d.weight_bytes(),
        }
        for d in detectors
    ]
