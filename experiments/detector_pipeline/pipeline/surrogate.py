"""The mimic and the attack loop: how you actually use the battery to win.

Two halves, and the order matters.

**The mimic.** A scanner's percentage is a function of the text it extracts. If a
battery of local detectors can predict, paragraph by paragraph, which paragraphs the
scanner will colour, then the battery becomes an objective function we can optimise
against instead of a pile of scores. If it cannot predict them better than chance --
which is what happened with the rubric, AUC 0.45 -- then no amount of tuning will help
and the only honest route is repeated real scans. This module measures which of those
two worlds we are in, out-of-fold, by document.

**The attack loop.** Given several candidate encodings of the same source, rank them by
(1) conformance pass -- a variant that trips an integrity check is dead whatever its
score, (2) predicted flag risk from the mimic, (3) fidelity -- how much of the text a
human can still read. The Pareto frontier of (2) and (3) is the set of variants worth
spending a real scan on.

The strategic point this encodes: a text classifier can be moved by destroying the
statistics of the text layer, and that is exactly what a font-substitution cipher does.
But the same act that lowers the classifier's confidence also raises the risk of a
provenance flag, and provenance flags are account-configuration dependent and binary.
So the loop optimises under a hard constraint, never by trading integrity for score.
"""

from __future__ import annotations

import math
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

from . import stats


# --------------------------------------------------------------------------- #
# The mimic: predict the scanner's own paragraph mask
# --------------------------------------------------------------------------- #


def _wide(rows: Sequence[Dict[str, object]]) -> Tuple[List[str], List[str], Dict[str, List[float]], List[float]]:
    """Pivot long score rows into (documents, detectors, matrix, labels).

    Orientation is a declared property of each detector (``more_is_machine``), not
    something estimated from the labels -- estimating it from the same data that is
    then used for evaluation is one of the ways this kind of analysis goes wrong.
    """
    keys: Dict[Tuple[str, str], Dict[str, float]] = {}
    labels: Dict[Tuple[str, str], float] = {}
    direction: Dict[str, bool] = {}
    for r in rows:
        if r.get("value") is None or r.get("label") is None:
            continue
        key = (str(r.get("doc", "unknown")), str(r.get("id", "")))
        det = str(r["detector"])
        direction[det] = bool(r.get("more_is_machine", True))
        v = float(r["value"])  # type: ignore[arg-type]
        keys.setdefault(key, {})[det] = v if direction[det] else -v
        labels[key] = float(r["label"])  # type: ignore[arg-type]

    dets = sorted({d for row in keys.values() for d in row})
    order = sorted(keys)
    matrix: List[List[float]] = []
    for k in order:
        matrix.append([keys[k].get(d, float("nan")) for d in dets])
    docs = [k[0] for k in order]
    y = [labels[k] for k in order]
    return docs, dets, {"matrix": matrix}, y  # type: ignore[dict-item]


def fit_mimic(
    rows: Sequence[Dict[str, object]],
    alpha: float = 0.05,
    l2: float = 2.0,
    min_docs: int = 2,
    min_labels_per_class: int = 10,
) -> Dict[str, object]:
    """Leave-one-document-out mimic of the scanner's paragraph mask.

    Returns out-of-fold AUC (the only number that means anything), per-document AUC,
    univariate AUC per detector, the fitted weights, and an isotonic map from the
    fused score to a flag probability.
    """
    docs, dets, packed, y = _wide(rows)
    matrix: List[List[float]] = packed["matrix"]  # type: ignore[assignment]
    n = len(docs)
    if n == 0 or not dets:
        return {"status": "empty", "reason": "no scored rows with both a value and a label"}

    n_pos = int(sum(y))
    if n_pos < min_labels_per_class or (n - n_pos) < min_labels_per_class:
        return {
            "status": "insufficient",
            "reason": f"{n_pos} flagged / {n - n_pos} unflagged paragraphs; need >= "
                      f"{min_labels_per_class} of each",
            "n_paragraphs": n,
            "n_flagged": n_pos,
            "documents": len(set(docs)),
        }
    uniq_docs = sorted(set(docs))
    if len(uniq_docs) < min_docs:
        return {"status": "insufficient", "reason": f"{len(uniq_docs)} documents; need >= {min_docs}"}

    # univariate reference: if no single detector is better than chance, say so first
    uni: Dict[str, Dict[str, object]] = {}
    for j, det in enumerate(dets):
        vals, labs = [], []
        for i in range(n):
            v = matrix[i][j]
            if v == v:
                vals.append(v)
                labs.append(int(y[i]))
        a = stats.auc(vals, labs) if len(set(labs)) == 2 else float("nan")
        lo, hi = stats.auc_ci(vals, labs, alpha) if len(set(labs)) == 2 else (float("nan"), float("nan"))
        op = stats.tpr_at_fpr(vals, labs, 0.05) if len(set(labs)) == 2 else {"tpr": float("nan")}
        uni[det] = {"n": len(vals), "auc": a, "auc_ci": [lo, hi], "tpr_at_fpr_5pct": op["tpr"]}
    uni = dict(sorted(uni.items(), key=lambda kv: -(kv[1]["auc"] if kv[1]["auc"] == kv[1]["auc"] else -1)))

    # LODO fit. Probabilities from different folds are not on the same scale: each
    # fold trains on a slightly different class prevalence, which shifts the intercept.
    # Pooling raw fold probabilities therefore distorts the pooled AUC, so each fold's
    # out-of-fold logits are re-centred on the grand mean (logit-scale, monotone, keeps
    # within-fold ordering) before they are pooled and calibrated.
    oof_logit = [float("nan")] * n
    per_doc: Dict[str, List[Tuple[float, int]]] = {}
    fold_logits: Dict[str, List[int]] = {}
    for hold in uniq_docs:
        train = [i for i in range(n) if docs[i] != hold]
        test = [i for i in range(n) if docs[i] == hold]
        if len({y[i] for i in train}) < 2 or len(train) < 10:
            continue
        med = [
            stats.quantile([matrix[i][j] for i in train if matrix[i][j] == matrix[i][j]], 0.5) if any(
                matrix[i][j] == matrix[i][j] for i in train
            ) else 0.0
            for j in range(len(dets))
        ]
        X = [[(matrix[i][j] if matrix[i][j] == matrix[i][j] else med[j]) for j in range(len(dets))] for i in train]
        model = stats.logistic_fit(X, [int(y[i]) for i in train], l2=l2)
        fold_logits[hold] = []
        for i in test:
            row = [(matrix[i][j] if matrix[i][j] == matrix[i][j] else med[j]) for j in range(len(dets))]
            p = stats.logistic_predict(model, row)
            oof_logit[i] = stats.logit(p)
            fold_logits[hold].append(i)

    fold_means = {k: stats.mean([oof_logit[i] for i in v]) for k, v in fold_logits.items() if v}
    grand = stats.mean(list(fold_means.values())) if fold_means else 0.0
    for hold, idxs in fold_logits.items():
        shift = grand - fold_means.get(hold, grand)
        for i in idxs:
            oof_logit[i] += shift
            per_doc.setdefault(hold, []).append((stats.sigmoid(oof_logit[i]), int(y[i])))

    scored = [(stats.sigmoid(oof_logit[i]), int(y[i])) for i in range(n) if oof_logit[i] == oof_logit[i]]
    if len(scored) < 20:
        return {
            "status": "insufficient",
            "reason": (
                f"only {len(scored)} out-of-fold predictions. Leave-one-document-out needs at "
                "least 3 documents that contain both classes, otherwise holding one out removes "
                "a class and the fold cannot train. Split the corpus into more documents "
                "(e.g. per paper, not per class)."
            ),
            "n": len(scored),
            "documents": uniq_docs,
        }

    oof_scores = [p for p, _ in scored]
    oof_labels = [t for _, t in scored]
    auc = stats.auc(oof_scores, oof_labels)
    lo, hi = stats.auc_ci(oof_scores, oof_labels, alpha)
    op = stats.tpr_at_fpr(oof_scores, oof_labels, 0.05)

    # per-document AUC is only defined where the document holds both classes
    doc_auc: Dict[str, float] = {}
    fold_auc: List[float] = []
    for doc, pairs in per_doc.items():
        p = [a for a, _ in pairs]
        t = [b for _, b in pairs]
        if 0 < sum(t) < len(t):
            doc_auc[doc] = stats.auc(p, t)
            fold_auc.append(doc_auc[doc])
        else:
            doc_auc[doc] = float("nan")
    auc_fold_mean = stats.mean(fold_auc) if fold_auc else float("nan")

    # the whole battery, fitted on everything, kept only for future scoring
    med_all = [
        stats.quantile([matrix[i][j] for i in range(n) if matrix[i][j] == matrix[i][j]], 0.5)
        if any(matrix[i][j] == matrix[i][j] for i in range(n)) else 0.0
        for j in range(len(dets))
    ]
    X_all = [[(matrix[i][j] if matrix[i][j] == matrix[i][j] else med_all[j]) for j in range(len(dets))] for i in range(n)]
    final = stats.logistic_fit(X_all, [int(v) for v in y], l2=l2)

    # isotonic: fused score -> observed flag rate
    cal = stats.isotonic_calibration(oof_scores, oof_labels)

    verdict = (
        "mimic-usable" if (auc == auc and auc >= 0.75 and lo > 0.5)
        else "mimic-weak" if (auc == auc and auc >= 0.6 and lo > 0.5)
        else "mimic-useless"
    )
    return {
        "status": "fitted",
        "verdict": verdict,
        "n_paragraphs": n,
        "n_flagged": n_pos,
        "documents": uniq_docs,
        "auc_oof": auc,
        "auc_oof_ci": [lo, hi],
        "auc_fold_mean": auc_fold_mean,
        "n_folds_with_both_classes": len(fold_auc),
        "fold_intercept_shift": {k: round(grand - v, 4) for k, v in fold_means.items()},
        "tpr_at_fpr_5pct": op["tpr"],
        "per_document_auc": doc_auc,
        "univariate": uni,
        "weights": {d: final["coef"][k + 1] for k, d in enumerate(dets)},  # type: ignore[index]
        "intercept": final["coef"][0],  # type: ignore[index]
        # the coefficients live on the standardised scale; without these two vectors
        # every prediction is made in the wrong units and saturates at 0 or 1
        "centres": final["centres"],
        "scales": final["scales"],
        "medians": med_all,
        "detectors": dets,
        "isotonic": {"x": cal["x"], "y": cal["y"], "residual_sd": cal["residual_sd"]},
        "reading": (
            "Out-of-fold AUC is the only number here that survives scrutiny. >= 0.75 means the "
            "battery can be optimised against; 0.6-0.75 means it ranks roughly; below 0.6 means "
            "buy scans instead of tuning. auc_fold_mean averages per-document AUCs and needs "
            "documents that contain both classes; auc_oof pools fold-centred logits. If the two "
            "disagree by more than 0.1, the mimic is unstable across documents and should not be "
            "used to choose a variant."
        ),
    }


def score_paragraph(mimic: Dict[str, object], values: Dict[str, Optional[float]]) -> Optional[float]:
    """Apply a fitted mimic to one paragraph's detector values (probability of a flag).

    The coefficients were fitted on standardised features, so the values must be put
    on the same scale before they are multiplied. Skipping that step produces
    probabilities that sit at exactly 0 or 1 for every paragraph -- confident-looking
    and meaningless -- which is why a mimic without ``centres``/``scales`` is refused.
    """
    if mimic.get("status") != "fitted":
        return None
    if "centres" not in mimic or "scales" not in mimic:
        raise ValueError(
            "surrogate.json has no centres/scales: it was fitted before the standardisation "
            "fix and its coefficients are on the wrong scale. Refit it."
        )
    dets: List[str] = mimic["detectors"]  # type: ignore[assignment]
    medians: List[float] = mimic["medians"]  # type: ignore[assignment]
    centres: List[float] = mimic["centres"]  # type: ignore[assignment]
    scales: List[float] = mimic["scales"]  # type: ignore[assignment]
    weights: Dict[str, float] = mimic["weights"]  # type: ignore[assignment]
    z = float(mimic["intercept"])  # type: ignore[arg-type]
    for j, det in enumerate(dets):
        v = values.get(det)
        x = medians[j] if v is None else float(v)
        scale = scales[j] if scales[j] else 1.0
        z += weights[det] * ((x - centres[j]) / scale)
    return stats.sigmoid(z)


# --------------------------------------------------------------------------- #
# Scoring variant artifacts through a fitted mimic
# --------------------------------------------------------------------------- #


def expected_share_from_scores(
    rows: Sequence[Dict[str, object]],
    mimic: Dict[str, object],
) -> Dict[Tuple[str, str], Dict[str, float]]:
    """Per (variant, document): expected flagged share and readability.

    ``rows`` items: ``{"variant", "doc", "id", "detector", "value"}``. Paragraphs are
    grouped by id, scored through the mimic, then averaged to a document-level
    expectation. Lexical detectors cannot see a substitution cipher, so a variant whose
    scores match its clean source will come out with the same risk as the source --
    which is the correct answer, and the reason the cipher is the interesting move.
    """
    grouped: Dict[Tuple[str, str], Dict[str, Dict[str, Optional[float]]]] = {}
    for r in rows:
        if r.get("value") is None:
            continue
        key = (str(r.get("variant", "")), str(r.get("doc", "")))
        pid = str(r.get("id", ""))
        grouped.setdefault(key, {}).setdefault(pid, {})[str(r["detector"])] = float(r["value"])  # type: ignore[arg-type]

    out: Dict[Tuple[str, str], Dict[str, float]] = {}
    for key, paras in grouped.items():
        probs = [p for p in (score_paragraph(mimic, vals) for vals in paras.values()) if p is not None]
        if not probs:
            continue
        risk = document_risk(probs)
        out[key] = {
            "expected_share": risk["expected_share"],
            "share_above_0.5": risk["share_above_0.5"],
            "p90": risk["p90"],
            "n_paragraphs": risk["n"],
            "saturated": risk["saturated"],
            "extrapolation_warning": bool(risk["saturated"] > 0.5),
        }
    return out


# --------------------------------------------------------------------------- #
# The attack loop: rank candidate encodings under the hard integrity constraint
# --------------------------------------------------------------------------- #


def document_risk(paragraph_probabilities: Sequence[float], threshold: float = 0.5) -> Dict[str, float]:
    """Aggregate paragraph flag probabilities into a document-level risk picture."""
    ps = [p for p in paragraph_probabilities if p == p]
    if not ps:
        return {"n": 0.0, "expected_share": float("nan"), "share_above_0.5": float("nan"),
                "max": float("nan"), "p90": float("nan"), "saturated": float("nan")}
    saturated = sum(1 for p in ps if p > 0.999 or p < 0.001) / len(ps)
    return {
        "n": float(len(ps)),
        "expected_share": stats.mean(ps),
        "share_above_0.5": sum(1 for p in ps if p >= threshold) / len(ps),
        "max": max(ps),
        "p90": stats.quantile(ps, 0.9),
        # a mimic asked about text unlike its training text answers 0 or 1; that is not
        # confidence, it is extrapolation, and it must never be read as a ranking
        "saturated": saturated,
    }


def redteam_table(variants: Sequence[Dict[str, object]]) -> Dict[str, object]:
    """Rank variants by predicted risk subject to the integrity gate.

    Each input row describes one variant of one document::

        {"variant": "ocr65_s7", "doc": "paper_a", "conformance": "PASS",
         "expected_share": 0.12, "readable_share": 0.45, "decode_ok": True,
         "scans": 0, "real_percent": None}

    ``expected_share`` is the mimic's expected share of flagged paragraphs;
    ``readable_share`` is the fraction of text a human can still read (0 = fully
    substituted, 1 = untouched). The frontier trades one against the other.
    """
    rows: List[Dict[str, object]] = []
    for v in variants:
        share = v.get("expected_share")
        readable = v.get("readable_share")
        gated = str(v.get("conformance", "")).upper() != "PASS"
        score = None
        if isinstance(share, (int, float)) and share == share:
            score = -float(share)  # type: ignore[arg-type]
            if gated:
                score -= 10.0  # a failed gate cannot be outscored
            if v.get("decode_ok") is False:
                score -= 1.0
        rows.append(
            {
                "variant": v.get("variant", ""),
                "doc": v.get("doc", ""),
                "conformance": v.get("conformance", ""),
                "expected_share": share,
                "readable_share": readable,
                "decode_ok": v.get("decode_ok"),
                "real_percent": v.get("real_percent"),
                "score": score,
                "gated_out": gated,
                "extrapolated": bool(v.get("extrapolation_warning")),
            }
        )

    # aggregate per variant across documents
    agg: Dict[str, Dict[str, object]] = {}
    for r in rows:
        name = str(r["variant"])
        a = agg.setdefault(
            name,
            {"variant": name, "docs": 0, "gated": 0, "shares": [], "readable": [], "reals": [], "decode_fail": 0},
        )
        a["docs"] = int(a["docs"]) + 1  # type: ignore[arg-type]
        if r["gated_out"]:
            a["gated"] = int(a["gated"]) + 1  # type: ignore[arg-type]
        if isinstance(r["expected_share"], (int, float)):
            a["shares"].append(float(r["expected_share"]))  # type: ignore[union-attr]
        if isinstance(r["readable_share"], (int, float)):
            a["readable"].append(float(r["readable_share"]))  # type: ignore[union-attr]
        if isinstance(r["real_percent"], (int, float)):
            a["reals"].append(float(r["real_percent"]))  # type: ignore[union-attr]
        if r["decode_ok"] is False:
            a["decode_fail"] = int(a["decode_fail"]) + 1  # type: ignore[arg-type]
        if r.get("extrapolated"):
            a["extrapolated"] = int(a.get("extrapolated", 0)) + 1  # type: ignore[arg-type]

    ranked: List[Dict[str, object]] = []
    for name, a in agg.items():
        shares: List[float] = a["shares"]  # type: ignore[assignment]
        readable: List[float] = a["readable"]  # type: ignore[assignment]
        reals: List[float] = a["reals"]  # type: ignore[assignment]
        mean_share = stats.mean(shares) if shares else float("nan")
        mean_read = stats.mean(readable) if readable else float("nan")
        gated = int(a["gated"])  # type: ignore[arg-type]
        ranked.append(
            {
                "variant": name,
                "docs": a["docs"],
                "gated_out": gated,
                "mean_expected_share": mean_share,
                "mean_readable_share": mean_read,
                "decode_failures": a["decode_fail"],
                "mean_real_percent": stats.mean(reals) if reals else None,
                "n_scans": len(reals),
                "extrapolated_docs": int(a.get("extrapolated", 0)),  # type: ignore[arg-type]
                "usable": gated == 0,
            }
        )

    usable = [r for r in ranked if r["usable"] and r["mean_expected_share"] == r["mean_expected_share"]]
    usable.sort(key=lambda r: float(r["mean_expected_share"]))  # type: ignore[arg-type]
    frontier = _pareto(
        [(float(r["mean_expected_share"]), float(r["mean_readable_share"]))  # type: ignore[arg-type]
         for r in usable if r["mean_readable_share"] == r["mean_readable_share"]],
        [str(r["variant"]) for r in usable if r["mean_readable_share"] == r["mean_readable_share"]],
    )
    rejected = [r for r in ranked if not r["usable"]]
    return {
        "variants": ranked,
        "ranked_by_risk": [r["variant"] for r in usable],
        "pareto_frontier": frontier,
        "rejected_by_conformance": [r["variant"] for r in rejected],
        "rule": (
            "A variant that fails conformance is rejected outright: integrity flags are binary "
            "and account-configuration dependent, so no score can compensate for one. Among the "
            "survivors, the frontier trades predicted flag share against readability; pick the "
            "point you can defend and spend real scans only on it."
        ),
    }


def _pareto(points: Sequence[Tuple[float, float]], names: Sequence[str]) -> List[str]:
    """Lower risk is better, higher readability is better."""
    out: List[str] = []
    for i, (risk_i, read_i) in enumerate(points):
        dominated = False
        for j, (risk_j, read_j) in enumerate(points):
            if i == j:
                continue
            if risk_j <= risk_i and read_j >= read_i and (risk_j < risk_i or read_j > read_i):
                dominated = True
                break
        if not dominated:
            out.append(names[i])
    return out


def render_redteam(result: Dict[str, object], mimic: Optional[Dict[str, object]] = None) -> str:
    lines: List[str] = ["# Red-team ranking", ""]
    if mimic:
        if mimic.get("status") == "fitted":
            lo, hi = mimic["auc_oof_ci"]  # type: ignore[index]
            lines += [
                f"Mimic: out-of-fold AUC **{mimic['auc_oof']:.3f}** [{lo:.3f}, {hi:.3f}] over "
                f"{mimic['n_paragraphs']} paragraphs / {len(mimic['documents'])} documents "
                f"-- verdict `{mimic['verdict']}`",
                "",
            ]
        else:
            lines += [f"Mimic not fitted: {mimic.get('reason', mimic.get('status'))}", ""]

    lines += ["| variant | docs | gated | expected flagged share | readable | real % | scans |",
              "|---|---|---|---|---|---|---|"]
    for r in result.get("variants", []):  # type: ignore[union-attr]
        share = r["mean_expected_share"]
        read = r["mean_readable_share"]
        real = r["mean_real_percent"]
        lines.append(
            f"| `{r['variant']}` | {r['docs']} | {r['gated_out']} | "
            f"{'-' if share != share else f'{share:.3f}'} | "
            f"{'-' if read != read else f'{read:.2f}'} | "
            f"{'-' if real is None else f'{real:.0f}'} | {r['n_scans']} |"
        )
    lines += ["", f"Ranked by risk: {', '.join(result.get('ranked_by_risk') or []) or 'none'}"]
    lines += [f"Pareto frontier: {', '.join(result.get('pareto_frontier') or []) or 'none'}"]
    if result.get("rejected_by_conformance"):
        lines += [f"Rejected by the integrity gate: {', '.join(result['rejected_by_conformance'])}"]
    extrapolated = [str(r["variant"]) for r in result.get("variants", [])  # type: ignore[union-attr]
                    if int(r.get("extrapolated_docs") or 0) > 0]
    if extrapolated:
        lines += [
            "",
            f"> **Extrapolation warning:** {', '.join(extrapolated)} was scored on text unlike the "
            "mimic's training text (saturated probabilities), so its share is not a ranking signal. "
            "Fit the mimic on paragraphs of the same granularity as the artifacts being compared.",
        ]
    lines += ["", result.get("rule", "")]
    return "\n".join(lines) + "\n"
