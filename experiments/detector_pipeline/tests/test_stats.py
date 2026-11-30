"""Exact statistics, checked against closed forms and known values."""

from __future__ import annotations

import math

import pytest

from pipeline import stats


def test_wilson_interval_contains_point_and_narrows():
    lo, hi = stats.wilson_interval(18, 20)
    assert lo < 0.9 < hi
    lo2, hi2 = stats.wilson_interval(45, 50)
    assert (hi2 - lo2) < (hi - lo)


def test_wilson_extremes():
    lo, hi = stats.wilson_interval(0, 10)
    assert lo == 0.0 and 0.0 < hi < 0.35
    lo, hi = stats.wilson_interval(10, 10)
    assert hi > 0.99 and 0.65 < lo < 1.0


def test_clopper_pearson_brackets_the_estimate():
    lo, hi = stats.clopper_pearson(7, 10)
    assert lo < 0.7 < hi
    assert lo == pytest.approx(0.3475, abs=2e-3)
    assert hi == pytest.approx(0.9333, abs=2e-3)


def test_all_pass_lower_bound_matches_closed_form():
    assert stats.all_pass_lower_bound(29) == pytest.approx(0.05 ** (1 / 29))
    assert stats.all_pass_lower_bound(29) == pytest.approx(0.9018, abs=1e-3)
    assert stats.all_pass_lower_bound(14) == pytest.approx(0.8069, abs=1e-3)


def test_certification_scan_counts():
    # the numbers quoted in docs/PROTOCOL.md
    assert stats.cert_scans(0.90) == 29
    assert stats.cert_scans(0.80) == 14
    assert stats.cert_scans(0.95) == 59
    with pytest.raises(ValueError):
        stats.cert_scans(1.0)


def test_certification_with_failures_table():
    table = stats.cert_scans_with_failures(0.90, max_failures=2)
    assert set(table) == {0, 1, 2}
    assert table[0]["scans"] == 29
    assert table[1]["scans"] == 46
    assert table[2]["scans"] == 61
    for f, row in table.items():
        assert row["lower_bound"] >= 0.90
        assert int(row["scans"]) > 29 or f == 0


def test_beta_cdf_identities():
    assert stats.beta_cdf(0.5, 1, 1) == pytest.approx(0.5)
    assert stats.beta_cdf(0.3, 2, 2) == pytest.approx(0.216, abs=1e-6)
    assert stats.beta_cdf(0.0, 2, 3) == 0.0
    assert stats.beta_cdf(1.0, 2, 3) == 1.0


def test_beta_quantile_inverts_beta_cdf():
    q = stats.beta_quantile(0.05, 4, 6)
    assert stats.beta_cdf(q, 4, 6) == pytest.approx(0.05, abs=1e-6)


def test_posterior_is_symmetric_for_half_successes():
    post = stats.beta_binom_posterior(5, 10)
    assert post["mean"] == pytest.approx(0.5)
    assert post["lo"] == pytest.approx(1 - post["hi"])


def test_sequential_verdict_certifies_after_enough_passes():
    assert stats.sequential_verdict(0, 0)["decision"] == "continue"
    early = stats.sequential_verdict(5, 5, p0=0.2, target=0.9)
    assert early["decision"] == "continue"  # 5/5 is not yet 95 % sure of 90 %
    late = stats.sequential_verdict(29, 29, p0=0.2, target=0.9)
    assert late["decision"] == "certified"
    assert late["p_above_target"] > 0.95
    assert late["scans_left_hint"] == 0


def test_sequential_verdict_rejects_a_bad_variant():
    bad = stats.sequential_verdict(1, 20, p0=0.2, target=0.9)
    assert bad["decision"] == "rejected"
    assert bad["p_above_floor"] < 0.05


def test_sequential_verdict_stays_open_when_undecided():
    assert stats.sequential_verdict(2, 20)["decision"] == "continue"


def test_normal_ppf_matches_known_values():
    assert stats.normal_ppf(0.975) == pytest.approx(1.959964, abs=1e-6)
    assert stats.normal_ppf(0.5) == pytest.approx(0.0, abs=1e-9)
    assert stats.normal_ppf(0.841344746) == pytest.approx(1.0, abs=1e-6)
    assert stats.normal_cdf(1.96) == pytest.approx(0.975, abs=1e-3)


def test_auc_perfect_and_chance():
    assert stats.auc([1, 2, 3, 4], [0, 0, 1, 1]) == 1.0
    assert stats.auc([1, 2, 3, 4], [1, 0, 1, 0]) == pytest.approx(0.25)


def test_auc_handles_ties_by_averaging():
    # all scores equal: the Mann-Whitney statistic must collapse to 0.5
    assert stats.auc([1, 1, 1, 1], [0, 1, 0, 1]) == pytest.approx(0.5)


def test_auc_ci_brackets_the_estimate():
    import random

    rng = random.Random(7)
    scores = [rng.gauss(0, 1) for _ in range(40)] + [rng.gauss(1.2, 1) for _ in range(40)]
    labels = [0] * 40 + [1] * 40
    a = stats.auc(scores, labels)
    lo, hi = stats.auc_ci(scores, labels)
    assert lo < a < hi
    assert lo > 0.5


def test_tpr_at_fpr_respects_the_budget():
    scores = [0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9, 1.0]
    labels = [0, 0, 0, 0, 0, 1, 1, 1, 1, 1]
    op = stats.tpr_at_fpr(scores, labels, fpr=0.2)
    assert op["fpr"] <= 0.2
    assert op["tpr"] == 1.0


def test_wilcoxon_exact_small_sample():
    # five positive differences: exact two-sided p = 2/32 = 0.0625
    out = stats.wilcoxon_signed_rank([1, 2, 3, 4, 5])
    assert out["n"] == 5
    assert out["method"] == "exact"
    assert out["p"] == pytest.approx(0.0625)


def test_wilcoxon_drops_zeros_and_handles_ties():
    out = stats.wilcoxon_signed_rank([0, 0, 1, 1, 1, 1])
    assert out["n"] == 4


def test_wilcoxon_symmetric_under_sign_flip():
    a = stats.wilcoxon_signed_rank([0.3, 0.5, -0.1, 0.2, 0.9])
    b = stats.wilcoxon_signed_rank([-0.3, -0.5, 0.1, -0.2, -0.9])
    assert a["p"] == pytest.approx(b["p"])


def test_cohens_dz_and_mde():
    assert stats.cohens_dz([1, 1, 1, 1]) == 0.0  # zero variance guard
    assert stats.min_detectable_dz(20) == pytest.approx(0.626, abs=1e-3)
    assert stats.required_n_dz(0.3) == 88
    assert stats.required_n_dz(0.5) == 32


def test_cohens_kappa_extremes():
    assert stats.cohens_kappa([1, 1, 0, 0], [1, 1, 0, 0]) == pytest.approx(1.0)
    assert stats.cohens_kappa([1, 0, 1, 0], [0, 1, 0, 1]) == pytest.approx(-1.0)


def test_holm_is_monotone_and_conservative():
    adj = stats.holm([0.01, 0.04, 0.03])
    assert adj[0] <= adj[2] <= adj[1] or adj[1] >= adj[0]
    assert all(a >= p for a, p in zip(adj, [0.01, 0.04, 0.03]))
    assert max(adj) <= 1.0


def test_pava_removes_violations():
    fit = stats.pava([1, 3, 2, 4])
    assert all(b >= a for a, b in zip(fit, fit[1:]))
    assert fit == [1.0, 2.5, 2.5, 4.0]


def test_isotonic_calibration_roundtrip():
    xs = [0.0, 1.0, 2.0, 3.0, 4.0, 5.0]
    ys = [5.0, 9.0, 12.0, 13.0, 30.0, 31.0]
    cal = stats.isotonic_calibration(xs, ys)
    assert cal["monotone_violations"] == 0
    assert stats.apply_isotonic(cal, 2.5) == pytest.approx(12.5, abs=1.0)
    assert stats.apply_isotonic(cal, -10) == 5.0
    assert stats.apply_isotonic(cal, 99) == 31.0


def test_conformal_quantile_picks_the_right_order_statistic():
    scores = [float(i) for i in range(1, 20)]  # 19 values
    q = stats.conformal_quantile(scores, alpha=0.05)
    assert q == 19.0  # ceil(20*0.95) = 19 -> the largest
    q2 = stats.conformal_quantile(scores, alpha=0.2)
    assert q2 == 16.0  # ceil(20*0.8) = 16


def test_logistic_recovers_a_clear_separation():
    X = [[float(i)] for i in range(-10, 11)]
    y = [1 if row[0] > 0 else 0 for row in X]
    model = stats.logistic_fit(X, y, l2=0.1)
    assert stats.logistic_predict(model, [5.0]) > 0.9
    assert stats.logistic_predict(model, [-5.0]) < 0.1
    assert stats.brier(y, [stats.logistic_predict(model, r) for r in X]) < 0.15


def test_logistic_handles_constant_column():
    X = [[1.0, 5.0], [2.0, 5.0], [3.0, 5.0], [4.0, 5.0]]
    y = [0, 0, 1, 1]
    model = stats.logistic_fit(X, y)
    assert math.isfinite(model["coef"][0])


def test_spearman_perfect_and_reversed():
    x = [1, 2, 3, 4, 5]
    assert stats.spearman(x, x) == pytest.approx(1.0)
    assert stats.spearman(x, list(reversed(x))) == pytest.approx(-1.0)


def test_solve_gaussian_elimination():
    x = stats.solve([[2.0, 1.0], [1.0, 3.0]], [3.0, 5.0])
    assert x[0] == pytest.approx(0.8)
    assert x[1] == pytest.approx(1.4)


def test_quantile_type7():
    assert stats.quantile([1, 2, 3, 4], 0.5) == pytest.approx(2.5)
    assert stats.quantile([1, 2, 3, 4], 0.0) == 1.0
    assert stats.quantile([1, 2, 3, 4], 1.0) == 4.0


def test_zscore_of_constant_vector_is_zero():
    assert stats.zscore([3, 3, 3]) == [0.0, 0.0, 0.0]


def test_bootstrap_is_deterministic():
    vals = [1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0]
    a = stats.bootstrap_ci(vals, stats.mean, n_boot=200)
    b = stats.bootstrap_ci(vals, stats.mean, n_boot=200)
    assert a == b
    assert a[0] < stats.mean(vals) < a[1]
