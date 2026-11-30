"""Power analysis: what a given amount of work can and cannot prove.

Two different questions, two different budgets, and confusing them is how
projects end up with a folder of 6-document ablations and no conclusion.

* **Certification** -- "this artifact passes". A pass/fail outcome per scan, so
  the budget is a number of scans and the answer is a lower confidence bound on
  the pass rate. Exact binomial, no assumptions.
* **Sensitivity** -- "this variant is measurably better than that one". A paired
  continuous outcome per document, so the budget is a number of documents and the
  answer is the smallest effect the design can detect.

Every table here is printed by ``run_pipeline.py power`` and reproduced in
``docs/PROTOCOL.md``.
"""

from __future__ import annotations

import math
from typing import Dict, List, Sequence, Tuple

from . import stats


def certification_plan(
    target: float = 0.90,
    alpha: float = 0.05,
    max_failures: int = 2,
) -> Dict[str, object]:
    """Fewest all-pass scans that certify ``target`` pass rate at ``1-alpha``."""
    plain = stats.cert_scans(target, alpha)
    table = stats.cert_scans_with_failures(target, alpha, max_failures)
    return {
        "target_pass_rate": target,
        "alpha": alpha,
        "scans_all_pass": plain,
        "lower_bound_at_that_n": stats.all_pass_lower_bound(plain, alpha),
        "if_failures_allowed": {
            str(f): {"scans": int(v["scans"]), "lower_bound": v["lower_bound"]}
            for f, v in table.items()
        },
        "rule": (
            "keep submitting the same variant until the beta-binomial posterior puts "
            f"P(pass rate > {target}) above 0.95; report the posterior mean and interval, "
            "never a bare percentage"
        ),
    }


def certification_table(
    targets: Sequence[float] = (0.80, 0.85, 0.90, 0.95),
    alpha: float = 0.05,
) -> List[Dict[str, object]]:
    rows = []
    for t in targets:
        n = stats.cert_scans(t, alpha)
        rows.append(
            {
                "target": t,
                "scans_needed": n,
                "lower_bound": stats.all_pass_lower_bound(n, alpha),
                "upper_wilson_at_n": stats.wilson_interval(n, n)[1],
            }
        )
    return rows


def sensitivity_table(
    n_docs: Sequence[int] = (5, 10, 20, 30, 50, 80, 120),
    alpha: float = 0.05,
    power: float = 0.8,
) -> List[Dict[str, object]]:
    """Smallest paired effect each document count can detect."""
    rows = []
    for n in n_docs:
        dz = stats.min_detectable_dz(n, alpha, power)
        rows.append(
            {
                "documents": n,
                "min_detectable_dz": dz,
                "interpretation": _interpret(dz),
                "docs_for_dz_0_3": stats.required_n_dz(0.3, alpha, power),
            }
        )
    return rows


def _interpret(dz: float) -> str:
    if dz >= 1.2:
        return "only gross effects visible; not a real experiment"
    if dz >= 0.8:
        return "large effects only"
    if dz >= 0.5:
        return "moderate effects; enough to rank variants, not to certify"
    if dz >= 0.3:
        return "usable for variant ranking and regression detection"
    return "precise enough to certify a small effect"


def scan_cost(n_scans: int, minutes_per_scan: float = 12.0, cost_per_scan: float = 0.0) -> Dict[str, float]:
    return {
        "scans": float(n_scans),
        "hours": n_scans * minutes_per_scan / 60.0,
        "cost": n_scans * cost_per_scan,
    }


def plan(target_pass_rate: float = 0.90, variants: int = 2, docs_per_variant: int = 20) -> Dict[str, object]:
    """A concrete, budgeted experiment plan the report can print verbatim."""
    cert = certification_plan(target_pass_rate)
    sens = sensitivity_table([docs_per_variant])
    return {
        "phase_0_instrument": {
            "purpose": "prove the proxy battery can tell human from machine text at all",
            "work": "200 human paragraphs + 200 machine paragraphs through the free battery",
            "gate": "at least one detector with AUC CI above 0.5 after Holm, in >= 2 families",
            "cost": "seconds on any CPU",
        },
        "phase_1_paired": {
            "purpose": "measure what the encoding does inside each document",
            "work": f"{docs_per_variant} documents x (clean + encoded) x free battery",
            "gate": sens[0]["interpretation"],
            "min_detectable_dz": sens[0]["min_detectable_dz"],
        },
        "phase_2_real_scans": {
            "purpose": "certify the pass rate on the real detector",
            "scans_per_variant": cert["scans_all_pass"],
            "variants": variants,
            "total_scans": cert["scans_all_pass"] * variants,
            "rule": cert["rule"],
            "cost": scan_cost(cert["scans_all_pass"] * variants),  # type: ignore[arg-type]
        },
        "phase_3_calibration": {
            "purpose": "turn the fused score into a predicted real percentage",
            "work": ">= 15 labelled documents (pass and fail), then isotonic fit",
            "gate": "Spearman >= 0.5 between fused score and real percentage",
        },
    }


def mde_advice(n_docs: int, alpha: float = 0.05, power: float = 0.8) -> str:
    dz = stats.min_detectable_dz(n_docs, alpha, power)
    need = stats.required_n_dz(0.3, alpha, power)
    if n_docs < need:
        return (
            f"{n_docs} documents detect only dz>={dz:.2f}; a 0.30 effect needs {need} documents. "
            "Report the paired effect with its interval and call it a pilot, not a result."
        )
    return f"{n_docs} documents detect dz>={dz:.2f}: adequate for variant ranking."
