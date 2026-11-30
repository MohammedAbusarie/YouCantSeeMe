"""Power tables and the self-contained dry run."""

from __future__ import annotations

from pathlib import Path

from pipeline import power, selftest, stats


def test_certification_table_is_ordered():
    rows = power.certification_table()
    targets = [r["target"] for r in rows]
    scans = [r["scans_needed"] for r in rows]
    assert targets == sorted(targets)
    assert scans == sorted(scans)
    for r in rows:
        assert r["lower_bound"] >= r["target"] - 1e-9


def test_certification_plan_quotes_the_documented_number():
    plan = power.certification_plan(0.90)
    assert plan["scans_all_pass"] == 29
    assert plan["if_failures_allowed"]["0"]["scans"] == 29
    assert plan["if_failures_allowed"]["1"]["scans"] == 46
    assert "P(pass rate > 0.9)" in plan["rule"]


def test_sensitivity_table_shrinks_with_documents():
    rows = power.sensitivity_table([5, 20, 80])
    d = [r["min_detectable_dz"] for r in rows]
    assert d[0] > d[1] > d[2]
    assert all(r["interpretation"] for r in rows)


def test_plan_has_four_phases_with_gates():
    plan = power.plan()
    for key in ("phase_0_instrument", "phase_1_paired", "phase_2_real_scans", "phase_3_calibration"):
        assert key in plan
        assert plan[key].get("gate") or plan[key].get("rule")
    assert plan["phase_2_real_scans"]["total_scans"] == plan["phase_2_real_scans"]["scans_per_variant"] * 2


def test_mde_advice_warns_about_small_samples():
    assert "pilot" in power.mde_advice(6)
    assert "adequate" in power.mde_advice(200)


def test_scan_cost_arithmetic():
    cost = power.scan_cost(60, minutes_per_scan=12.0)
    assert cost["hours"] == 12.0


def test_selftest_end_to_end(runs_dir: Path):
    checks = selftest.run_selftest(str(runs_dir / "selftest"))
    assert checks["all_pass"], checks
    assert checks["detectors_run"] >= 7
    assert checks["report_sections"] is True
    assert checks["fusion_mode"] == "supervised-lodo"
    assert checks["fusion_auc_oof"] > 0.8


def test_selftest_is_repeatable(runs_dir: Path):
    a = selftest.run_selftest(str(runs_dir / "s1"))
    b = selftest.run_selftest(str(runs_dir / "s2"))
    for key in ("fusion_auc_oof", "ledger_pass_rate", "cert_scans_90", "report_chars"):
        assert a[key] == b[key]


def test_selftest_numbers_match_the_statistics_module(runs_dir: Path):
    checks = selftest.run_selftest(str(runs_dir / "s3"))
    assert checks["cert_scans_90"] == stats.cert_scans(0.90)
    assert checks["cert_scans_80"] == stats.cert_scans(0.80)
    assert checks["mde_20_docs"] == round(stats.min_detectable_dz(20), 3)
