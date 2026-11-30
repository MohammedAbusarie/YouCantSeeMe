"""Detector interface.

Every detector answers one question in the same shape, so that the pipeline can
treat a 10 ms lexical counter and a 20 GB ensemble as interchangeable rows in a
dataframe. Three rules keep that possible:

* ``score(text)`` never raises for data reasons -- a failure becomes
  :class:`DetectorOutput` with ``error`` set, so one broken model cannot abort a
  run that already cost money;
* every detector declares ``family``, ``tier`` and ``cost_note`` so the runner can
  budget before it loads anything;
* ``available()`` is cheap and side-effect free: it only reports whether the
  optional dependency is importable, never downloads a weight.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, Optional, Protocol, Sequence, runtime_checkable


TIERS: Dict[str, str] = {
    "t0": "structural / provenance: no model, milliseconds, deterministic",
    "t1": "lexical statistics: no model, milliseconds, deterministic",
    "t2": "small causal LM (gpt2-class): perplexity and burstiness, seconds on CPU",
    "t3": "curvature (Fast-DetectGPT / DetectGPT-style sampling): minutes on CPU, seconds on GPU",
    "t4": "classifier or ensemble (roberta detectors, Binoculars): GPU, hundreds of MB to tens of GB",
}


@dataclass
class DetectorOutput:
    name: str
    family: str
    tier: str
    value: Optional[float]
    higher_means_more_machine: bool = True
    extra: Dict[str, Any] = field(default_factory=dict)
    error: Optional[str] = None

    @property
    def ok(self) -> bool:
        return self.error is None and self.value is not None


@runtime_checkable
class Detector(Protocol):
    name: str
    family: str
    tier: str
    higher_means_more_machine: bool
    cost_note: str

    def available(self) -> bool: ...

    def weight_bytes(self) -> int: ...

    def score(self, text: str) -> DetectorOutput: ...


class BaseDetector:
    """Shared plumbing: failure capture, weighting, and a stable identity."""

    name = "base"
    family = "none"
    tier = "t0"
    higher_means_more_machine = True
    cost_note = "no cost"
    requires: Sequence[str] = ()

    def available(self) -> bool:
        import importlib.util

        for mod in self.requires:
            if importlib.util.find_spec(mod) is None:
                return False
        return True

    def weight_bytes(self) -> int:
        return 0

    def _run(self, text: str) -> tuple[Optional[float], Dict[str, Any]]:
        raise NotImplementedError

    def score(self, text: str) -> DetectorOutput:
        try:
            value, extra = self._run(text)
        except Exception as exc:  # noqa: BLE001 - a detector failure is data, not a crash
            return DetectorOutput(
                name=self.name,
                family=self.family,
                tier=self.tier,
                value=None,
                higher_means_more_machine=self.higher_means_more_machine,
                error=f"{type(exc).__name__}: {exc}",
            )
        if value is not None and value != value:  # NaN
            return DetectorOutput(
                name=self.name,
                family=self.family,
                tier=self.tier,
                value=None,
                higher_means_more_machine=self.higher_means_more_machine,
                extra=extra,
                error="not-applicable",
            )
        return DetectorOutput(
            name=self.name,
            family=self.family,
            tier=self.tier,
            value=value,
            higher_means_more_machine=self.higher_means_more_machine,
            extra=extra,
        )
