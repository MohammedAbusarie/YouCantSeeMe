"""Instrument validation, paired differencing, fusion and calibration.

The methodological core of the pipeline, and the answer to "how do you test a
detector you cannot call directly".

Three ideas do the work:

**1. Validate the instrument before you measure with it.** A proxy detector is
only allowed to vote after it has separated known-human from known-machine text
on the reference corpus. Anything whose AUC interval covers 0.5 is recorded as
powerless and excluded. This is the step that was missing before, which is why
three proxies could agree with each other and disagree with the real detector.

**2. Compare inside a document, never across documents.** Absolute scores carry
between-document variance (discipline, length, register) that is one to two
orders of magnitude larger than the encoding effect. Pairing each variant with
its own clean source and looking at the difference removes that term exactly.
The paired effect is reported as Cohen's d_z with an exact signed-rank test.

**3. Fuse with leave-one-document-out cross-validation, then calibrate.** Fusion
weights are never fitted and evaluated on the same documents. Out-of-fold scores
go through isotonic regression onto the observed detector percentages, and a
split-conformal threshold turns "the proxy says low" into a coverage claim.
"""

from __future__ import annotations

import math
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

from . import stats


# --------------------------------------------------------------------------- #
# Stage 1: instrument validation on labelled text
# --------------------------------------------------------------------------- #


def validate_instruments(
    rows: Sequence[Dict[str, object]],
    min_auc: float = 0.65,
    min_n_per_class: int = 10,
    alpha: float = 0.05,
) -> Dict[str, object]:
    """Score each detector as a classifier of known human vs known machine text.

    ``rows`` items: ``{"detector", "value", "label"}`` with ``label=1`` machine.
    Returns per-detector AUC with an interval, the operating point at 5 % false
    positives, a verdict, and Holm-adjusted significance.
    """
    by_det: Dict[str, List[Dict[str, object]]] = {}
    attempts: Dict[str, int] = {}
    for r in rows:
        attempts[str(r["detector"])] = attempts.get(str(r["detector"]), 0) + 1
        if r.get("value") is None:
            continue
        by_det.setdefault(str(r["detector"]), []).append(r)

    results: Dict[str, Dict[str, object]] = {}
    pvals: List[float] = []
    names: List[str] = []
    for name in sorted(attempts):
        rs = by_det.get(name, [])
        labels = [int(r["label"]) for r in rs]  # type: ignore[arg-type]
        values = [float(r["value"]) for r in rs]  # type: ignore[arg-type]
        n_pos, n_neg = sum(labels), len(labels) - sum(labels)
        n_attempted = attempts[name]
        if n_pos < min_n_per_class or n_neg < min_n_per_class:
            results[name] = {
                "n": len(rs),
                "n_attempted": n_attempted,
                "coverage": len(rs) / n_attempted if n_attempted else 0.0,
                "n_machine": n_pos,
                "n_human": n_neg,
                "verdict": "insufficient-data",
                "note": f"need >= {min_n_per_class} per class with a value; "
                        f"got {n_pos} machine / {n_neg} human out of {n_attempted} attempts",
            }
            continue
        a = stats.auc(values, labels)
        lo, hi = stats.auc_ci(values, labels, alpha)
        op = stats.tpr_at_fpr(values, labels, 0.05)
        p = mann_whitney_p(values, labels)
        pvals.append(min(1.0, max(0.0, p)))
        names.append(name)
        if math.isnan(lo) or lo <= 0.5:
            verdict = "none"
        elif a >= 0.85 and lo >= 0.6:
            verdict = "strong"
        elif a >= min_auc and lo > 0.5:
            verdict = "usable"
        else:
            verdict = "weak"
        results[name] = {
            "n": len(rs),
            "n_attempted": n_attempted,
            "coverage": len(rs) / n_attempted if n_attempted else 0.0,
            "n_machine": n_pos,
            "n_human": n_neg,
            "auc": a,
            "auc_ci": [lo, hi],
            "p_value": p,
            "tpr_at_fpr_5pct": op["tpr"],
            "fpr_at_threshold": op["fpr"],
            "threshold": op["threshold"],
            "verdict": verdict,
        }

    adj = stats.holm(pvals) if pvals else []
    for name, a in zip(names, adj):
        results[name]["p_holm"] = a
        if results[name].get("verdict") in ("usable", "strong") and a > alpha:
            results[name]["verdict"] = "weak"
            results[name]["note"] = "not significant after Holm correction"

    usable = [n for n, r in results.items() if r.get("verdict") in ("usable", "strong")]
    families: Dict[str, int] = {}
    for n in usable:
        fam = _family_of(n)
        families[fam] = families.get(fam, 0) + 1
    return {
        "detectors": results,
        "usable": usable,
        "usable_families": families,
        "diversity_ok": len(families) >= 2,
        "n_rows": len(rows),
        "criterion": {
            "min_auc": min_auc,
            "min_n_per_class": min_n_per_class,
            "alpha": alpha,
            "note": (
                "AUC interval must exclude 0.5 and the Holm-adjusted p-value must pass. "
                "Coverage is reported because a detector that cannot score short paragraphs "
                "cannot be used for paragraph-level work, however good its AUC."
            ),
        },
    }


def mann_whitney_p(scores: Sequence[float], labels: Sequence[int]) -> float:
    """One-sided normal-approximation p-value for "this detector ranks machines higher".

    Used instead of a p-value derived from the AUC interval, because a perfectly
    separating detector has zero interval width and that construction collapses to
    p = 1 for the *best* possible detector -- exactly backwards.
    """
    n_pos = sum(1 for y in labels if y)
    n_neg = len(labels) - n_pos
    if n_pos < 1 or n_neg < 1:
        return 1.0
    u = stats.auc(scores, labels) * n_pos * n_neg
    mu = n_pos * n_neg / 2.0
    sigma = math.sqrt(n_pos * n_neg * (n_pos + n_neg + 1) / 12.0)
    if sigma <= 0:
        return 1.0
    z = (u - mu - 0.5) / sigma
    return min(1.0, max(0.0, 1.0 - stats.normal_cdf(z)))


def _family_of(name: str) -> str:
    table = {
        "ppl": "perplexity", "ppl_sigma": "perplexity",
        "fast_detectgpt": "curvature",
        "roberta_openai": "classifier", "roberta_chatgpt": "classifier",
        "binoculars": "ensemble",
        "burstiness": "lexical", "mattr": "lexical", "repetition": "lexical",
        "nominalisation": "lexical", "zipf_deviation": "lexical",
        "provenance_risk": "structural", "encoding_anomaly": "structural",
        "rubric": "rubric",
    }
    return table.get(name, "unknown")


# --------------------------------------------------------------------------- #
# Stage 2: paired differencing
# --------------------------------------------------------------------------- #


def paired_deltas(
    rows: Sequence[Dict[str, object]],
    alpha: float = 0.05,
) -> Dict[str, object]:
    """Within-document change caused by encoding, per detector.

    ``rows`` items: ``{"doc", "detector", "kind", "value", "more_is_machine"}``
    where ``kind`` is ``"clean"`` or ``"variant"``. Output deltas are oriented so
    that positive always means "the encoding made this text look more machine-like",
    whatever the detector's native direction is.
    """
    table: Dict[Tuple[str, str], Dict[str, float]] = {}
    direction: Dict[str, bool] = {}
    for r in rows:
        if r.get("value") is None:
            continue
        det = str(r["detector"])
        doc = str(r["doc"])
        kind = str(r["kind"])
        direction[det] = bool(r.get("more_is_machine", True))
        table.setdefault((doc, det), {})[kind] = float(r["value"])  # type: ignore[arg-type]

    per_det: Dict[str, List[float]] = {}
    per_doc: Dict[str, Dict[str, float]] = {}
    for (doc, det), pair in sorted(table.items()):
        if "clean" not in pair or "variant" not in pair:
            continue
        raw = pair["variant"] - pair["clean"]
        delta = raw if direction[det] else -raw
        per_det.setdefault(det, []).append(delta)
        per_doc.setdefault(doc, {})[det] = delta

    summary: Dict[str, Dict[str, object]] = {}
    pvals: List[float] = []
    names: List[str] = []
    for det, deltas in sorted(per_det.items()):
        if len(deltas) < 3:
            summary[det] = {"n_docs": len(deltas), "verdict": "insufficient-docs"}
            continue
        w = stats.wilcoxon_signed_rank(deltas)
        pvals.append(w["p"])
        names.append(det)
        sd = stats.stdev(deltas)
        summary[det] = {
            "n_docs": len(deltas),
            "mean_delta": stats.mean(deltas),
            "median_delta": stats.quantile(deltas, 0.5),
            # a constant shift has no standardised effect size; say so instead of 0
            "dz": stats.cohens_dz(deltas) if sd > 0 else None,
            "dz_note": "all documents moved by the same amount" if sd == 0 else "",
            "wilcoxon_p": w["p"],
            "method": w["method"],
            "moved_machineward": sum(1 for d in deltas if d > 0),
        }

    adj = stats.holm(pvals) if pvals else []
    for name, p in zip(names, adj):
        summary[name]["p_holm"] = p
        moved = int(summary[name]["moved_machineward"])  # type: ignore[arg-type]
        n = int(summary[name]["n_docs"])  # type: ignore[arg-type]
        if p <= alpha and moved > n / 2:
            summary[name]["verdict"] = "encoding-detectable"
        elif p <= alpha and moved < n / 2:
            summary[name]["verdict"] = "encoding-helps"
        else:
            summary[name]["verdict"] = "no-effect-detected"

    return {
        "detectors": summary,
        "documents": per_doc,
        "n_documents": len(per_doc),
        "alpha": alpha,
    }


# --------------------------------------------------------------------------- #
# Stage 3: redundancy, unsupervised index, supervised fusion
# --------------------------------------------------------------------------- #


def detector_agreement(per_doc: Dict[str, Dict[str, float]]) -> Dict[str, object]:
    """Pairwise Spearman between detector deltas, plus the mean off-diagonal.

    A battery with mean off-diagonal above ~0.9 has one effective detector, and
    fusing it is theatre. Reported so the report can say so.
    """
    docs = [d for d, row in per_doc.items() if len(row) >= 2]
    dets = sorted({det for row in per_doc.values() for det in row})
    matrix: Dict[str, Dict[str, float]] = {a: {} for a in dets}
    off: List[float] = []
    for i, a in enumerate(dets):
        for b in dets[i + 1 :]:
            xs, ys = [], []
            for d in docs:
                row = per_doc[d]
                if a in row and b in row:
                    xs.append(row[a])
                    ys.append(row[b])
            rho = stats.spearman(xs, ys) if len(xs) >= 4 else float("nan")
            matrix[a][b] = rho
            matrix[b][a] = rho
            if rho == rho:
                off.append(rho)
    return {
        "spearman": matrix,
        "mean_offdiag": stats.mean(off) if off else float("nan"),
        "redundant": bool(off) and stats.mean(off) > 0.9,
        "n_docs": len(docs),
    }


def unsupervised_index(
    per_doc: Dict[str, Dict[str, float]],
    usable: Optional[Sequence[str]] = None,
) -> Dict[str, float]:
    """Mean of per-detector standardised deltas; needs no labels.

    Scale-free across detectors, so a 0.3-nat perplexity shift and a 6-point rubric
    shift contribute comparably. Positive = encoding moved the text toward
    machine-like according to the battery on average.
    """
    dets = usable or sorted({d for row in per_doc.values() for d in row})
    dets = [d for d in dets if any(d in row for row in per_doc.values())]
    cols: Dict[str, Dict[str, float]] = {}
    for det in dets:
        vals = [row[det] for row in per_doc.values() if det in row]
        if len(vals) < 3:
            continue
        zs = stats.zscore(vals)
        j = 0
        col: Dict[str, float] = {}
        for doc, row in per_doc.items():
            if det in row:
                col[doc] = zs[j]
                j += 1
        cols[det] = col
    out: Dict[str, float] = {}
    for doc in per_doc:
        vals = [cols[d][doc] for d in cols if doc in cols[d]]
        if vals:
            out[doc] = stats.mean(vals)
    return out


def fused_model(
    per_doc: Dict[str, Dict[str, float]],
    labels: Optional[Dict[str, int]] = None,
    usable: Optional[Sequence[str]] = None,
    l2: float = 1.0,
    alpha: float = 0.05,
) -> Dict[str, object]:
    """Leave-one-document-out logistic fusion, or an unsupervised index fallback.

    ``labels`` maps document id to 1 when the real detector's output for the
    *variant* of that document was a failure (AI % surfaced or integrity flag).
    With fewer than 8 labelled documents the supervised path is refused rather
    than fitted: a 6-parameter model on 7 documents produces confident nonsense.
    """
    dets = list(usable) if usable else sorted({d for row in per_doc.values() for d in row})
    dets = [d for d in dets if sum(1 for row in per_doc.values() if d in row) >= 3]
    docs = [doc for doc, row in per_doc.items() if any(name in row for name in dets)]
    if not docs or not dets:
        return {"mode": "none", "reason": "no paired documents with a usable detector"}

    # impute missing deltas with the column median, then build the matrix
    cols = {d: [per_doc[doc].get(d) for doc in docs] for d in dets}
    medians = {}
    for d in dets:
        present = [v for v in cols[d] if v is not None]
        medians[d] = stats.quantile(present, 0.5) if present else 0.0
    X = [[cols[d][i] if cols[d][i] is not None else medians[d] for d in dets] for i in range(len(docs))]

    index = unsupervised_index(per_doc, dets)
    base = {
        "mode": "unsupervised",
        "detectors": dets,
        "index": index,
        "n_docs": len(docs),
        "imputed_cells": sum(1 for d in dets for v in cols[d] if v is None),
    }

    if not labels:
        base["reason"] = "no labels yet: index only, no probability and no threshold"
        return base
    y = [int(labels.get(doc, -1)) for doc in docs]
    labelled = [i for i, v in enumerate(y) if v >= 0]
    if len(labelled) < 8 or len({y[i] for i in labelled}) < 2:
        base["reason"] = (
            f"{len(labelled)} labelled documents with "
            f"{len({y[i] for i in labelled})} classes: supervised fusion refused (need >= 8 and both classes)"
        )
        base["n_labelled"] = len(labelled)
        return base

    # LODO: one fold per labelled document
    oof: List[float] = []
    for i in labelled:
        train = [j for j in labelled if j != i]
        model = stats.logistic_fit([X[j] for j in train], [y[j] for j in train], l2=l2)
        oof.append(stats.logistic_predict(model, X[i]))
    y_oof = [y[i] for i in labelled]
    final = stats.logistic_fit([X[i] for i in labelled], y_oof, l2=l2)
    weights = {d: final["coef"][k + 1] for k, d in enumerate(dets)}  # type: ignore[index]
    oof_map = {docs[i]: p for i, p in zip(labelled, oof)}

    pos = [p for p, yy in zip(oof, y_oof) if yy]
    neg = [p for p, yy in zip(oof, y_oof) if not yy]
    conformal = stats.conformal_quantile(neg, alpha) if len(neg) >= 2 else float("nan")

    return {
        "mode": "supervised-lodo",
        "detectors": dets,
        "index": index,
        "oof": oof_map,
        "intercept": final["coef"][0],  # type: ignore[index]
        "weights": weights,
        "auc_oof": stats.auc(oof, y_oof),
        "auc_oof_ci": stats.auc_ci(oof, y_oof, alpha),
        "brier": stats.brier(y_oof, oof),
        "log_loss": stats.log_loss(y_oof, oof),
        "separation": {
            "fail_mean": stats.mean(pos) if pos else float("nan"),
            "pass_mean": stats.mean(neg) if neg else float("nan"),
        },
        "conformal_pass_threshold": conformal,
        "n_labelled": len(labelled),
        "n_docs": len(docs),
        "note": "out-of-fold probabilities; never used to fit and score the same document",
    }


# --------------------------------------------------------------------------- #
# Stage 4: calibration onto the real detector's own percentage
# --------------------------------------------------------------------------- #


def calibrate(
    fused: Dict[str, object],
    real_percent: Dict[str, float],
    threshold: int = 20,
    alpha: float = 0.05,
) -> Dict[str, object]:
    """Map the fused signal onto the real detector's AI percentage.

    ``real_percent`` maps document id to the percentage the real detector showed
    for that document's variant. Isotonic regression is used because the relation
    is monotone by construction and we have no basis for assuming its shape.
    """
    score_key = "oof" if fused.get("mode") == "supervised-lodo" else "index"
    scores: Dict[str, float] = dict(fused.get(score_key) or {})  # type: ignore[arg-type]
    paired = [(scores[d], real_percent[d]) for d in scores if d in real_percent]
    if len(paired) < 5:
        return {
            "status": "insufficient",
            "need": 5,
            "have": len(paired),
            "note": "calibration needs at least 5 documents with a real percentage",
        }
    xs = [p[0] for p in paired]
    ys = [p[1] for p in paired]
    cal = stats.isotonic_calibration(xs, ys)
    resid_sd = float(cal["residual_sd"])  # type: ignore[arg-type]
    band = 1.96 * resid_sd
    return {
        "status": "fitted",
        "n": len(paired),
        "knots": {"x": cal["x"], "y": cal["y"]},
        "residual_sd": resid_sd,
        "band_95": band,
        "monotone_violations": cal["monotone_violations"],
        "threshold": threshold,
        "threshold_score": _score_at_value(cal, float(threshold)),
        "spearman": stats.spearman(xs, ys),
        "note": (
            "predicted_percent = apply_isotonic(knots, score); "
            "the prediction band is +/- the residual SD, which is honest only for "
            "documents resembling the calibration set"
        ),
    }


def _score_at_value(cal: Dict[str, object], target: float) -> float:
    xs: List[float] = cal["x"]  # type: ignore[assignment]
    ys: List[float] = cal["y"]  # type: ignore[assignment]
    for i in range(len(ys)):
        if ys[i] >= target:
            return xs[i]
    return xs[-1] if xs else float("nan")


def prediction(cal: Dict[str, object], score: float) -> Dict[str, object]:
    if cal.get("status") != "fitted":
        return {"status": "uncalibrated", "predicted_percent": None}
    pct = stats.apply_isotonic({"x": cal["knots"]["x"], "y": cal["knots"]["y"]}, score)  # type: ignore[index]
    band = float(cal.get("band_95") or 0.0)
    return {
        "status": "calibrated",
        "predicted_percent": pct,
        "interval_95": [max(0.0, pct - band), min(100.0, pct + band)],
        "below_threshold": pct < float(cal.get("threshold") or 20),
    }
