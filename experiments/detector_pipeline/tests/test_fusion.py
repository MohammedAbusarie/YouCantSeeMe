"""Instrument validation, paired differencing, fusion and calibration."""

from __future__ import annotations

import math

import pytest

from pipeline import fusion


def _rows_with_auc(auc_target: float, n: int = 40, detector: str = "ppl") -> list:
    """Deterministic rows whose AUC is close to ``auc_target``."""
    rows = []
    for i in range(n):
        label = 1 if i >= n // 2 else 0
        # machine values sit higher by an offset proportional to the target AUC
        base = i / n
        value = base + (0.35 if label else 0.0) * (auc_target / 1.0)
        rows.append({"detector": detector, "value": value, "label": label, "id": f"r{i}"})
    return rows


def test_validate_instruments_flags_a_useless_detector():
    rows = [{"detector": "noise", "value": float(i % 7), "label": i % 2, "id": str(i)} for i in range(60)]
    out = fusion.validate_instruments(rows)
    assert out["detectors"]["noise"]["verdict"] in ("none", "weak")
    assert out["usable"] == []


def test_validate_instruments_accepts_a_real_separation():
    rows = [
        {"detector": "ppl", "value": 0.01 * i, "label": 0 if i < 20 else 1, "id": str(i)}
        for i in range(40)
    ]
    out = fusion.validate_instruments(rows)
    entry = out["detectors"]["ppl"]
    assert entry["auc"] == pytest.approx(1.0)
    assert entry["verdict"] == "strong"
    assert "ppl" in out["usable"]


def test_validate_instruments_needs_both_classes():
    rows = [{"detector": "ppl", "value": float(i), "label": 1, "id": str(i)} for i in range(40)]
    out = fusion.validate_instruments(rows)
    assert out["detectors"]["ppl"]["verdict"] == "insufficient-data"


def test_diversity_flag_requires_two_families():
    one_family = [
        {"detector": "ppl", "value": float(i) + 10 * (i > 19), "label": int(i >= 20), "id": str(i)}
        for i in range(40)
    ]
    out = fusion.validate_instruments(one_family)
    assert out["diversity_ok"] is False


def test_paired_deltas_orients_by_direction():
    rows = [
        {"doc": "d1", "detector": "up", "kind": "clean", "value": 1.0, "more_is_machine": True},
        {"doc": "d1", "detector": "up", "kind": "variant", "value": 2.0, "more_is_machine": True},
        {"doc": "d1", "detector": "down", "kind": "clean", "value": 10.0, "more_is_machine": False},
        {"doc": "d1", "detector": "down", "kind": "variant", "value": 4.0, "more_is_machine": False},
    ]
    out = fusion.paired_deltas(rows)
    assert out["documents"]["d1"]["up"] == pytest.approx(1.0)
    # a drop in a "lower means machine" detector is machineward movement
    assert out["documents"]["d1"]["down"] == pytest.approx(6.0)


def test_paired_deltas_needs_both_sides():
    rows = [{"doc": "d1", "detector": "up", "kind": "clean", "value": 1.0}]
    out = fusion.paired_deltas(rows)
    assert out["detectors"] == {}


def test_paired_deltas_detects_a_consistent_shift():
    rows = []
    for i in range(6):
        rows.append({"doc": f"d{i}", "detector": "ppl", "kind": "clean", "value": 20.0 + i, "more_is_machine": False})
        rows.append({"doc": f"d{i}", "detector": "ppl", "kind": "variant", "value": 12.0 + i, "more_is_machine": False})
    out = fusion.paired_deltas(rows)
    entry = out["detectors"]["ppl"]
    assert entry["mean_delta"] == pytest.approx(8.0)
    assert entry["moved_machineward"] == 6
    assert entry["verdict"] == "encoding-detectable"


def test_agreement_flags_redundancy():
    per_doc = {f"d{i}": {"a": float(i), "b": 2.0 * i} for i in range(10)}
    out = fusion.detector_agreement(per_doc)
    assert out["mean_offdiag"] > 0.9
    assert out["redundant"] is True


def test_agreement_survives_independent_detectors():
    per_doc = {
        "d0": {"a": 1.0, "b": -1.0}, "d1": {"a": 2.0, "b": 3.0},
        "d2": {"a": 3.0, "b": -2.0}, "d3": {"a": 4.0, "b": 5.0},
        "d4": {"a": 5.0, "b": -6.0}, "d5": {"a": 6.0, "b": 7.0},
    }
    out = fusion.detector_agreement(per_doc)
    assert out["redundant"] is False


def test_unsupervised_index_is_scale_free():
    per_doc = {f"d{i}": {"a": float(i), "b": 1000.0 * i} for i in range(10)}
    idx = fusion.unsupervised_index(per_doc)
    assert idx["d0"] < idx["d9"]
    assert all(math.isfinite(v) for v in idx.values())


def test_fused_model_refuses_supervised_with_too_few_labels():
    per_doc = {f"d{i}": {"a": float(i % 3), "b": float(i % 5)} for i in range(6)}
    labels = {f"d{i}": i % 2 for i in range(6)}
    out = fusion.fused_model(per_doc, labels=labels)
    assert out["mode"] == "unsupervised"
    assert "refused" in out["reason"]


def test_fused_model_needs_two_classes():
    per_doc = {f"d{i}": {"a": float(i), "b": float(i) ** 2} for i in range(12)}
    labels = {f"d{i}": 1 for i in range(12)}
    out = fusion.fused_model(per_doc, labels=labels)
    assert out["mode"] == "unsupervised"


def test_fused_model_learns_out_of_fold():
    per_doc = {}
    labels = {}
    for i in range(20):
        strong = i % 2 == 1
        per_doc[f"d{i}"] = {"anomaly": 5.0 if strong else 0.1, "noise": float(i % 4)}
        labels[f"d{i}"] = 1 if strong else 0
    out = fusion.fused_model(per_doc, labels=labels)
    assert out["mode"] == "supervised-lodo"
    assert out["auc_oof"] > 0.8
    assert out["weights"]["anomaly"] > abs(out["weights"]["noise"])
    assert 0.0 <= out["brier"] <= 1.0
    lo, hi = out["auc_oof_ci"]
    assert lo <= out["auc_oof"] <= hi


def test_fused_model_weights_intercept_present():
    per_doc = {f"d{i}": {"a": float(i % 2), "b": float(i % 3)} for i in range(16)}
    labels = {f"d{i}": i % 2 for i in range(16)}
    out = fusion.fused_model(per_doc, labels=labels)
    assert "intercept" in out
    assert set(out["weights"]) == set(out["detectors"])


def test_calibration_needs_enough_points():
    fused = {"mode": "unsupervised", "index": {"d0": 0.1, "d1": 0.2}}
    out = fusion.calibrate(fused, {"d0": 10.0})
    assert out["status"] == "insufficient"


def test_calibration_is_monotone_and_predictable():
    docs = [f"d{i}" for i in range(10)]
    index = {d: float(i) for i, d in enumerate(docs)}
    percent = {d: float(5 + 3 * i) for i, d in enumerate(docs)}
    fused = {"mode": "unsupervised", "index": index}
    cal = fusion.calibrate(fused, percent)
    assert cal["status"] == "fitted"
    assert cal["monotone_violations"] == 0
    assert cal["spearman"] == pytest.approx(1.0)
    pred = fusion.prediction(cal, 9.0)
    assert pred["status"] == "calibrated"
    assert pred["predicted_percent"] == pytest.approx(32.0, abs=1.0)
    assert pred["below_threshold"] is False


def test_calibration_threshold_score_is_consistent():
    docs = [f"d{i}" for i in range(12)]
    index = {d: float(i) for i, d in enumerate(docs)}
    percent = {d: float(2 * i) for i, d in enumerate(docs)}
    cal = fusion.calibrate({"index": index}, percent, threshold=20)
    assert cal["threshold_score"] == pytest.approx(10.0, abs=1.1)
    assert fusion.prediction(cal, cal["threshold_score"])["predicted_percent"] == pytest.approx(20.0, abs=2.0)


def test_prediction_without_calibration():
    assert fusion.prediction({"status": "insufficient"}, 1.0)["status"] == "uncalibrated"
