"""The mimic and the attack loop: can the battery stand in for the scanner, and how
do we then use it to choose a variant."""

from __future__ import annotations

import pytest

from pipeline import surrogate


def _rows(n_par: int = 120, n_docs: int = 3, signal: float = 1.6, seed: int = 11) -> list:
    """A synthetic paragraph corpus: one informative detector, two useless ones."""
    import random

    rng = random.Random(seed)
    rows = []
    for d in range(n_docs):
        doc = f"doc{d}"
        for i in range(n_par // n_docs):
            pid = f"{doc}_p{i}"
            # every third paragraph is "flagged" and the informative detector sees it
            label = 1 if i % 3 == 0 else 0
            informative = rng.gauss(signal * label, 1.0)
            rows.append({"id": pid, "doc": doc, "detector": "rubric", "value": informative,
                         "label": label, "more_is_machine": True})
            rows.append({"id": pid, "doc": doc, "detector": "noise1", "value": rng.gauss(0, 1),
                         "label": label, "more_is_machine": True})
            rows.append({"id": pid, "doc": doc, "detector": "noise2", "value": rng.gauss(0, 1),
                         "label": label, "more_is_machine": True})
    return rows


def test_wide_orientation_respects_declared_direction():
    rows = [
        {"id": "p1", "doc": "d1", "detector": "ppl", "value": 10.0, "label": 0, "more_is_machine": False},
        {"id": "p2", "doc": "d1", "detector": "ppl", "value": 5.0, "label": 1, "more_is_machine": False},
    ]
    docs, dets, packed, y = surrogate._wide(rows)
    matrix = packed["matrix"]
    # lower perplexity is more machine-like, so after orientation the machine row scores higher
    assert matrix[1][0] > matrix[0][0]


def test_fit_mimic_finds_the_signal():
    out = surrogate.fit_mimic(_rows())
    assert out["status"] == "fitted"
    assert out["auc_oof"] > 0.85
    assert out["verdict"] in ("mimic-usable", "mimic-weak")
    lo, hi = out["auc_oof_ci"]
    assert lo > 0.5
    assert set(out["weights"]) == {"rubric", "noise1", "noise2"}


def test_fit_mimic_ranks_the_informative_detector_first():
    out = surrogate.fit_mimic(_rows())
    first = next(iter(out["univariate"]))
    assert first == "rubric"
    assert out["univariate"]["rubric"]["auc"] > 0.8


def test_fit_mimic_reports_when_there_is_no_signal():
    out = surrogate.fit_mimic(_rows(signal=0.0))
    assert out["status"] == "fitted"
    lo, hi = out["auc_oof_ci"]
    assert lo <= 0.6  # the interval must admit chance
    assert out["verdict"] in ("mimic-weak", "mimic-useless")


def test_fit_mimic_refuses_with_too_few_labels():
    rows = [r for r in _rows(n_par=30)]
    out = surrogate.fit_mimic(rows, min_labels_per_class=50)
    assert out["status"] == "insufficient"
    assert "need >= 50" in out["reason"]


def test_fit_mimic_refuses_empty_input():
    assert surrogate.fit_mimic([])["status"] == "empty"


def test_isotonic_map_is_monotone():
    out = surrogate.fit_mimic(_rows())
    ys = out["isotonic"]["y"]
    assert all(b >= a for a, b in zip(ys, ys[1:]))


def test_document_risk_aggregates():
    risk = surrogate.document_risk([0.1, 0.2, 0.9, 0.95])
    assert risk["n"] == 4
    assert risk["expected_share"] == pytest.approx(0.5375)
    assert risk["share_above_0.5"] == 0.5
    assert risk["max"] == 0.95


def test_document_risk_survives_empty():
    risk = surrogate.document_risk([])
    assert risk["n"] == 0
    assert risk["expected_share"] != risk["expected_share"]  # NaN


def test_fit_mimic_saves_the_standardisation_and_uses_it():
    """Regression: coefficients are fitted on standardised features.

    Applying them to raw values made every prediction saturate at 0 or 1 -- an
    untampered manuscript scored "0.0 % flagged" for all 117 paragraphs, which looked
    like a clean bill of health and was purely a units bug.
    """
    rows = _rows(n_par=150, n_docs=3, signal=2.0, seed=5)
    out = surrogate.fit_mimic(rows)
    assert "centres" in out and "scales" in out
    assert len(out["centres"]) == len(out["detectors"])

    # a paragraph sitting where flagged paragraphs sit must score above one sitting
    # where unflagged paragraphs sit, and neither may be pinned to 0/1
    flagged_like = {d: out["centres"][i] + 2.0 * out["scales"][i] for i, d in enumerate(out["detectors"])}
    plain_like = {d: out["centres"][i] - 2.0 * out["scales"][i] for i, d in enumerate(out["detectors"])}
    p_high = surrogate.score_paragraph(out, flagged_like)
    p_low = surrogate.score_paragraph(out, plain_like)
    assert p_high > p_low
    assert not (p_high > 0.999 and p_low < 0.001), "predictions are saturated: check the scale"


def test_score_paragraph_refuses_an_unstandardised_surrogate():
    broken = {
        "status": "fitted",
        "detectors": ["ppl"],
        "medians": [0.0],
        "weights": {"ppl": 1.0},
        "intercept": 0.0,
    }
    with pytest.raises(ValueError, match="centres"):
        surrogate.score_paragraph(broken, {"ppl": 1.0})


def test_expected_share_uses_the_training_scale():
    rows = _rows(n_par=150, n_docs=3, signal=2.0, seed=6)
    mimic = surrogate.fit_mimic(rows)
    plain = [{"variant": "v", "doc": "paper", "id": f"p{i}", "detector": "rubric", "value": -1.5}
             for i in range(5)]
    flagged = [{"variant": "v", "doc": "paper", "id": f"p{i}", "detector": "rubric", "value": 1.5}
               for i in range(5)]
    share_plain = surrogate.expected_share_from_scores(plain, mimic)[("v", "paper")]["expected_share"]
    share_flagged = surrogate.expected_share_from_scores(flagged, mimic)[("v", "paper")]["expected_share"]
    assert share_flagged > share_plain


def test_document_risk_flags_saturation():
    assert surrogate.document_risk([1.0, 1.0, 0.9999])["saturated"] == 1.0
    assert surrogate.document_risk([0.4, 0.6])["saturated"] == 0.0


def test_expected_share_marks_extrapolation():
    mimic = surrogate.fit_mimic(_rows())
    rows = [{"variant": "v", "doc": "d", "id": f"p{i}", "detector": "rubric", "value": 900.0} for i in range(4)]
    out = surrogate.expected_share_from_scores(rows, mimic)
    assert out[("v", "d")]["extrapolation_warning"] is True


def test_redteam_reports_extrapolated_variants():
    out = surrogate.redteam_table([
        {"variant": "far", "doc": "a", "conformance": "PASS", "expected_share": 1.0,
         "readable_share": 0.5, "extrapolation_warning": True},
    ])
    assert out["variants"][0]["extrapolated_docs"] == 1
    md = surrogate.render_redteam(out, {"status": "fitted", "auc_oof": 0.9, "auc_oof_ci": [0.8, 0.95],
                                        "n_paragraphs": 100, "documents": ["a"], "verdict": "mimic-usable"})
    assert "Extrapolation warning" in md


def test_expected_share_from_scores_groups_paragraphs():
    mimic = surrogate.fit_mimic(_rows())
    rows = []
    for i in range(6):
        label = 1 if i % 3 == 0 else 0
        rows.append({"variant": "v1", "doc": "paper", "id": f"p{i}", "detector": "rubric",
                     "value": 1.6 if label else 0.0})
    out = surrogate.expected_share_from_scores(rows, mimic)
    assert ("v1", "paper") in out
    assert out[("v1", "paper")]["n_paragraphs"] == 6
    assert 0.0 <= out[("v1", "paper")]["expected_share"] <= 1.0


def test_expected_share_requires_a_fitted_mimic():
    rows = [{"variant": "v", "doc": "d", "id": "p", "detector": "rubric", "value": 1.0}]
    assert surrogate.expected_share_from_scores(rows, {"status": "insufficient"}) == {}


def test_redteam_rejects_a_variant_that_fails_conformance():
    out = surrogate.redteam_table([
        {"variant": "clean_cipher", "doc": "a", "conformance": "PASS", "expected_share": 0.40, "readable_share": 0.3},
        {"variant": "poisoned", "doc": "a", "conformance": "FAIL", "expected_share": 0.01, "readable_share": 0.3},
    ])
    assert out["rejected_by_conformance"] == ["poisoned"]
    assert out["ranked_by_risk"] == ["clean_cipher"]
    assert "poisoned" not in out["pareto_frontier"]


def test_redteam_ranks_by_risk_among_survivors():
    out = surrogate.redteam_table([
        {"variant": "risky", "doc": "a", "conformance": "PASS", "expected_share": 0.60, "readable_share": 0.9},
        {"variant": "safe", "doc": "a", "conformance": "PASS", "expected_share": 0.10, "readable_share": 0.4},
        {"variant": "middle", "doc": "a", "conformance": "PASS", "expected_share": 0.30, "readable_share": 0.6},
    ])
    assert out["ranked_by_risk"] == ["safe", "middle", "risky"]


def test_redteam_pareto_keeps_the_trade_off():
    out = surrogate.redteam_table([
        {"variant": "readable", "doc": "a", "conformance": "PASS", "expected_share": 0.50, "readable_share": 1.00},
        {"variant": "balanced", "doc": "a", "conformance": "PASS", "expected_share": 0.20, "readable_share": 0.50},
        {"variant": "opaque", "doc": "a", "conformance": "PASS", "expected_share": 0.05, "readable_share": 0.00},
        {"variant": "dominated", "doc": "a", "conformance": "PASS", "expected_share": 0.55, "readable_share": 0.10},
    ])
    assert set(out["pareto_frontier"]) == {"readable", "balanced", "opaque"}


def test_redteam_aggregates_across_documents():
    out = surrogate.redteam_table([
        {"variant": "v", "doc": "a", "conformance": "PASS", "expected_share": 0.10, "readable_share": 0.5},
        {"variant": "v", "doc": "b", "conformance": "PASS", "expected_share": 0.30, "readable_share": 0.5},
    ])
    entry = out["variants"][0]
    assert entry["docs"] == 2
    assert entry["mean_expected_share"] == pytest.approx(0.20)
    assert entry["usable"] is True


def test_redteam_marks_decode_failures():
    out = surrogate.redteam_table([
        {"variant": "v", "doc": "a", "conformance": "PASS", "expected_share": 0.1,
         "readable_share": 0.5, "decode_ok": False},
    ])
    assert out["variants"][0]["decode_failures"] == 1


def test_redteam_render_contains_the_rule_and_tables():
    out = surrogate.redteam_table([
        {"variant": "a", "doc": "d", "conformance": "PASS", "expected_share": 0.2, "readable_share": 0.5},
    ])
    md = surrogate.render_redteam(out, {"status": "fitted", "auc_oof": 0.81,
                                        "auc_oof_ci": [0.7, 0.9], "n_paragraphs": 300,
                                        "documents": ["d"], "verdict": "mimic-usable"})
    assert "out-of-fold AUC" in md
    assert "Pareto frontier" in md
    assert "integrity" in md


def test_redteam_render_survives_missing_mimic():
    md = surrogate.render_redteam({"variants": [], "ranked_by_risk": [], "pareto_frontier": []},
                                  {"status": "insufficient", "reason": "too few labels"})
    assert "too few labels" in md
