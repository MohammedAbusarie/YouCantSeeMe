"""The free detectors: deterministic, dependency-free, and honest about scope."""

from __future__ import annotations

from pipeline import textio
from pipeline.detectors import BATTERIES, build, describe, known
from pipeline.detectors.local import (
    BurstinessDetector,
    EncodingAnomaly,
    MattrDetector,
    NominalisationDetector,
    ProvenanceRisk,
    RepetitionDetector,
    RubricDetector,
    ZipfDeviationDetector,
)

HUMAN = (
    "We reran the calibration four times. The third run disagreed with the second by two points, "
    "which nobody expected. I still do not know why. The tripod was loose for part of the day, and "
    "the second site used a different lens, so the comparison is weaker than the paper admits."
)
HUMAN_2 = (
    "Two reviewers asked for the same ablation and neither asked for the experiment that would settle it. "
    "So we added the ablation, it cost three weeks, and the conclusion did not move. In hindsight the "
    "honest thing was to say the dataset cannot answer the question, which is what the revision now says."
)
LONG_HUMAN = HUMAN + " " + HUMAN_2
MACHINE = (
    "The proposed method demonstrates significant improvements over existing approaches. "
    "Furthermore, the ablation study provides valuable insights into the contribution of each component. "
    "Overall, the results demonstrate the potential of the proposed approach for real world applications."
)
LONG_MACHINE = MACHINE * 3


def _rot(text: str, k: int = 5) -> str:
    """Case-insensitive letter rotation: the exact analogue of the OCR cipher."""
    out = []
    for c in text:
        if "a" <= c <= "z":
            out.append(chr((ord(c) - 97 + k) % 26 + 97))
        elif "A" <= c <= "Z":
            out.append(chr((ord(c) - 65 + k) % 26 + 65))
        else:
            out.append(c)
    return "".join(out)


def test_provenance_is_zero_on_plain_ascii():
    out = ProvenanceRisk().score(HUMAN)
    assert out.ok and out.value == 0.0


def test_provenance_fires_on_a_single_homoglyph():
    poisoned = HUMAN.replace("o", "\u043e", 1)
    out = ProvenanceRisk().score(poisoned)
    assert out.value > 0.0
    assert out.extra["mixed_script_words"] >= 1


def test_encoding_anomaly_counts_hidden_characters():
    out = EncodingAnomaly().score("a\u200bb\u00adc" * 20)
    assert out.ok and out.value > 0
    out_clean = EncodingAnomaly().score(HUMAN)
    assert out_clean.value is not None and out_clean.value < 5.0


def test_burstiness_prefers_uniform_sentences():
    uniform = " ".join(["Sure. Fine. Okay. Good. Nice. Yes. True. Right."] * 3)
    assert BurstinessDetector().score(uniform).value > BurstinessDetector().score(LONG_HUMAN).value


def test_burstiness_is_capped():
    uniform = " ".join(["Sure."] * 40)
    assert BurstinessDetector().score(uniform).value <= 200.0


def test_mattr_needs_enough_tokens():
    assert MattrDetector().score("too short here").value is None
    out = MattrDetector().score(LONG_MACHINE)
    assert out.ok and 0.0 <= out.value <= 1.0


def test_repetition_fires_on_repeated_text():
    repeated = " ".join(["The proposed method demonstrates significant improvements."] * 9)
    rep = RepetitionDetector().score(repeated)
    var = RepetitionDetector().score(LONG_HUMAN)
    assert rep.ok and var.ok
    assert rep.value > var.value


def test_nominalisation_and_zipf_return_numbers():
    for det in (NominalisationDetector(), ZipfDeviationDetector()):
        out = det.score(LONG_HUMAN)
        assert out.ok and out.value is not None
        assert out.value >= 0.0


def test_rubric_detector_wraps_the_project_scorer():
    det = RubricDetector()
    if not det.available():
        return
    out = det.score(LONG_HUMAN)
    assert out.ok
    assert 0.0 <= out.value <= 100.0
    assert "dimensions" in out.extra


def test_detector_failure_is_captured_not_raised():
    class Boom(ProvenanceRisk):
        name = "boom"

        def _run(self, text):
            raise RuntimeError("model exploded")

    out = Boom().score("anything")
    assert out.value is None
    assert "model exploded" in (out.error or "")


def test_nan_becomes_not_applicable():
    class Nan(BurstinessDetector):
        name = "nan"

        def _run(self, text):
            return float("nan"), {}

    out = Nan().score("x")
    assert out.value is None and out.error == "not-applicable"


def test_registry_battery_shape():
    dets, skipped = build(battery="free")
    names = [d.name for d in dets]
    assert "provenance_risk" in names
    assert len(dets) + len(skipped) == len(BATTERIES["free"])
    for row in describe(dets):
        assert row["tier"] in {"t0", "t1", "t2", "t3", "t4"}
        assert row["cost"]


def test_registry_tier_filter():
    dets, skipped = build(battery="light", tiers=["t0"])
    assert all(d.tier == "t0" for d in dets)
    assert any(s["name"] == "ppl" for s in skipped)


def test_registry_unknown_name_reported():
    dets, skipped = build(names=["nope"])
    assert dets == []
    assert skipped[0]["reason"] == "unknown detector"


def test_known_lists_every_factory_entry():
    assert "fast_detectgpt" in known()
    assert "ppl" in known()


def test_detectors_are_deterministic():
    for det in (ProvenanceRisk(), EncodingAnomaly(), BurstinessDetector(), MattrDetector(), RepetitionDetector()):
        assert det.score(LONG_HUMAN).value == det.score(LONG_HUMAN).value


def test_length_based_detectors_ignore_a_substitution_cipher():
    """A letter cipher must not move length or deduplication statistics.

    That invariance is the design goal of the encoding: the text looks different
    to a reader but keeps the shape the lexical detectors measure. Suffix-based
    signals (``nominalisation``) are legitimately perturbed, so they are excluded
    from this claim rather than weakened to fit it.
    """
    for det in (BurstinessDetector(), MattrDetector(), RepetitionDetector()):
        before = det.score(LONG_HUMAN)
        after = det.score(_rot(LONG_HUMAN))
        assert before.ok and after.ok
        assert after.value == before.value


def test_suffix_detector_does_change_under_a_cipher():
    before = NominalisationDetector().score(LONG_HUMAN)
    after = NominalisationDetector().score(_rot(LONG_HUMAN))
    assert before.ok and after.ok
    assert after.value != before.value
