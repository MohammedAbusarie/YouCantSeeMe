"""The stages themselves: conformance, validation, pairing, fusion, ledger, report.

Each stage is a pure function of (inputs, detectors, guard) that returns a
JSON-able dict, writes its own artifact, and records every write through the
guard. That way a run is reproducible from the manifest alone and nothing can
land outside the pipeline directory.

Stage order and what each one buys:

===== ========================== ==============================================
S0    conformance                the artifact is still a document: no foreign
                                 scripts, no invisible characters, no replacement
                                 glyphs, same length, same word-length profile
S1    instrument validation      the proxies can separate known human from known
                                 machine text at all, in more than one family
S2    paired differencing        what the encoding changes *inside* each document
S3    fusion + calibration       one number per document, weights fitted
                                 out-of-fold, mapped onto the real percentage
S4    ledger                     what the real detector actually said, with a
                                 sequential stop rule and a tamper-evident chain
===== ========================== ==============================================
"""

from __future__ import annotations

import csv
import io
import math
import os
from typing import Callable, Dict, Iterable, List, Optional, Sequence, Tuple

from . import fusion, manifest, power, stats, textio
from .detectors import Detector
from .guard import IsolationGuard

Log = Callable[[str], None]


def _csv(rows: Sequence[Dict[str, object]], fieldnames: Optional[Sequence[str]] = None) -> str:
    if not rows:
        return ""
    names = list(fieldnames or rows[0].keys())
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=names, extrasaction="ignore")
    w.writeheader()
    for r in rows:
        w.writerow({k: _flat(r.get(k)) for k in names})
    return buf.getvalue()


def _flat(v: object) -> object:
    if isinstance(v, float):
        return f"{v:.6g}"
    if isinstance(v, (list, tuple)):
        return "|".join(str(_flat(x)) for x in v)
    if isinstance(v, dict):
        return ";".join(f"{k}={_flat(x)}" for k, x in v.items())
    return v


def _num(v: object, spec: str = "+.3f", dash: str = "n/a") -> str:
    """Format an optional number without pretending a missing value is zero."""
    if v is None or (isinstance(v, float) and v != v):
        return dash
    try:
        return format(float(v), spec)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return dash


# --------------------------------------------------------------------------- #
# S0: conformance
# --------------------------------------------------------------------------- #


def stage_conformance(
    clean_text: str,
    variant_text: str,
    guard: IsolationGuard,
    name: str = "conformance",
    max_length_drift: float = 0.05,
    max_length_profile_drift: float = 0.15,
    min_ascii_share: float = 0.98,
) -> Dict[str, object]:
    """Deterministic gates that reject a broken artifact before any statistics."""
    h_clean = textio.script_histogram(clean_text)
    h_var = textio.script_histogram(variant_text)
    foreign_var = sum(h_var[k] for k in ("cyrillic", "greek", "armenian", "cherokee", "hebrew", "arabic"))
    total_var = sum(h_var.values()) or 1

    words_clean = textio.word_count(clean_text)
    words_var = textio.word_count(variant_text)
    drift = abs(words_var - words_clean) / words_clean if words_clean else 1.0

    ascii_share = sum(1 for ch in variant_text if 32 <= ord(ch) < 127 or ch in "\n\t") / max(1, len(variant_text))
    len_profile = _length_profile_distance(textio.words(clean_text), textio.words(variant_text))

    checks = {
        "no_foreign_script": foreign_var == 0,
        "no_invisible_characters": h_var["invisible"] == 0,
        "no_replacement_glyphs": h_var["replacement"] == 0,
        "ascii_dominated": ascii_share >= min_ascii_share,
        "word_count_stable": drift <= max_length_drift,
        "word_length_profile_stable": len_profile <= max_length_profile_drift,
        "non_empty": words_var > 0,
    }
    verdict = "PASS" if all(checks.values()) else "FAIL"
    result = {
        "artifact": name,
        "verdict": verdict,
        "checks": checks,
        "failed": [k for k, v in checks.items() if not v],
        "measurements": {
            "foreign_letters_variant": foreign_var,
            "invisible_variant": h_var["invisible"],
            "replacement_variant": h_var["replacement"],
            "ascii_share": ascii_share,
            "word_count_clean": words_clean,
            "word_count_variant": words_var,
            "word_count_drift": drift,
            "word_length_profile_distance": len_profile,
            "foreign_letter_share": foreign_var / total_var,
        },
        "thresholds": {
            "max_length_drift": max_length_drift,
            "max_length_profile_drift": max_length_profile_drift,
            "min_ascii_share": min_ascii_share,
        },
    }
    guard.write_json(f"{name}_conformance.json", result)
    return result


def _length_profile_distance(a: Sequence[str], b: Sequence[str]) -> float:
    """Two-sample Kolmogorov-Smirnov distance on word lengths (0 = identical)."""
    if not a or not b:
        return 1.0
    la = sorted(len(w) for w in a)
    lb = sorted(len(w) for w in b)
    grid = sorted(set(la) | set(lb))
    d = 0.0
    i = j = 0
    for x in grid:
        while i < len(la) and la[i] <= x:
            i += 1
        while j < len(lb) and lb[j] <= x:
            j += 1
        d = max(d, abs(i / len(la) - j / len(lb)))
    return d


# --------------------------------------------------------------------------- #
# S1: instrument validation
# --------------------------------------------------------------------------- #


def score_corpus(
    records: Sequence[Dict[str, object]],
    detectors: Sequence[Detector],
    guard: IsolationGuard,
    log: Log = lambda m: None,
    limit: Optional[int] = None,
    min_words: int = 25,
) -> List[Dict[str, object]]:
    """Run every detector over every record; one row per (record, detector)."""
    rows: List[Dict[str, object]] = []
    usable = [r for r in records if textio.word_count(str(r["text"])) >= min_words]
    if limit:
        usable = usable[:limit]
    for i, rec in enumerate(usable):
        text = str(rec["text"])
        for det in detectors:
            out = det.score(text)
            rows.append(
                {
                    "id": rec["id"],
                    "doc": rec["doc"],
                    "index": rec["index"],
                    "label": rec.get("label"),
                    "detector": det.name,
                    "tier": det.tier,
                    "family": det.family,
                    "more_is_machine": det.higher_means_more_machine,
                    "value": out.value,
                    "error": out.error,
                    "words": textio.word_count(text),
                }
            )
        if (i + 1) % 25 == 0:
            log(f"  scored {i + 1}/{len(usable)} records")
    guard.write_text("scores.csv", _csv(rows))
    return rows


def stage_validate(
    rows: Sequence[Dict[str, object]],
    guard: IsolationGuard,
    min_auc: float = 0.65,
    alpha: float = 0.05,
) -> Dict[str, object]:
    labelled = [r for r in rows if r.get("label") is not None]
    flat = [
        {"detector": r["detector"], "value": r["value"], "label": int(r["label"]), "id": r["id"]}
        for r in labelled
    ]
    result = fusion.validate_instruments(flat, min_auc=min_auc, alpha=alpha)
    result["n_records"] = len({r["id"] for r in rows})
    result["n_labelled_rows"] = len(flat)
    result["errors"] = _error_census(rows)
    guard.write_json("instruments.json", result)
    return result


def _error_census(rows: Sequence[Dict[str, object]]) -> Dict[str, int]:
    out: Dict[str, int] = {}
    for r in rows:
        err = r.get("error")
        if err:
            out[str(err)] = out.get(str(err), 0) + 1
    return dict(sorted(out.items(), key=lambda kv: -kv[1]))


def stage_paired(
    pairs: Sequence[Dict[str, str]],
    detectors: Sequence[Detector],
    guard: IsolationGuard,
    log: Log = lambda m: None,
    min_words: int = 25,
) -> Dict[str, object]:
    """Score clean/variant pairs and reduce them to within-document deltas."""
    rows: List[Dict[str, object]] = []
    conformance: List[Dict[str, object]] = []
    for pair in pairs:
        doc = pair["doc"]
        clean_text = textio.read_text(pair["clean"])
        variant_text = textio.read_text(pair["variant"])
        if textio.word_count(clean_text) < min_words:
            log(f"  skip {doc}: clean text too short")
            continue
        conf = stage_conformance(clean_text, variant_text, guard, name=doc)
        conformance.append(conf)
        if conf["verdict"] != "PASS":
            log(f"  {doc}: conformance FAIL ({', '.join(conf['failed'])}) -- scored anyway, flagged")
        for kind, text in (("clean", clean_text), ("variant", variant_text)):
            for det in detectors:
                out = det.score(text)
                rows.append(
                    {
                        "doc": doc,
                        "kind": kind,
                        "detector": det.name,
                        "tier": det.tier,
                        "family": det.family,
                        "more_is_machine": det.higher_means_more_machine,
                        "value": out.value,
                        "error": out.error,
                        "words": textio.word_count(text),
                    }
                )
        log(f"  paired {doc}")

    guard.write_text("paired_scores.csv", _csv(rows))
    result = fusion.paired_deltas(rows)
    result["conformance"] = [
        {"artifact": c["artifact"], "verdict": c["verdict"], "failed": c["failed"]} for c in conformance
    ]
    result["conformance_all_pass"] = all(c["verdict"] == "PASS" for c in conformance)
    result["errors"] = _error_census(rows)
    guard.write_json("paired.json", result)
    _write_delta_csv(result, guard)
    return result


def _write_delta_csv(paired: Dict[str, object], guard: IsolationGuard) -> None:
    docs: Dict[str, Dict[str, float]] = paired.get("documents") or {}  # type: ignore[assignment]
    rows = [{"doc": d, **vals} for d, vals in sorted(docs.items())]
    if rows:
        names = ["doc"] + sorted({k for r in rows for k in r if k != "doc"})
        guard.write_text("deltas.csv", _csv(rows, names))


# --------------------------------------------------------------------------- #
# S2 -> S3: fusion and calibration
# --------------------------------------------------------------------------- #


def stage_fuse(
    paired: Dict[str, object],
    guard: IsolationGuard,
    instruments: Optional[Dict[str, object]] = None,
    labels: Optional[Dict[str, int]] = None,
    real_percent: Optional[Dict[str, float]] = None,
    alpha: float = 0.05,
) -> Dict[str, object]:
    docs: Dict[str, Dict[str, float]] = paired.get("documents") or {}  # type: ignore[assignment]
    usable = None
    if instruments and instruments.get("usable"):
        usable = [str(x) for x in instruments["usable"]]  # type: ignore[index]
    fused = fusion.fused_model(docs, labels=labels, usable=usable, alpha=alpha)
    fused["agreement"] = fusion.detector_agreement(docs)
    if real_percent:
        fused["calibration"] = fusion.calibrate(fused, real_percent, alpha=alpha)
    guard.write_json("fusion.json", fused)
    return fused


# --------------------------------------------------------------------------- #
# S4: the ledger
# --------------------------------------------------------------------------- #


def stage_ledger(
    ledger_path: str,
    p0: float,
    target: float,
    alpha: float = 0.05,
) -> Dict[str, object]:
    led = manifest.ScanLedger(ledger_path)
    integrity = led.verify()
    summary = led.pass_summary(p0=p0, target=target)
    return {
        "ledger": str(ledger_path),
        "integrity": integrity,
        "scans": len(led.scans()),
        "variants": len(summary),
        "summary": summary,
        "flag_census": led.flag_census(),
        "account_matrix": led.account_matrix(),
        "rule": {
            "p0": p0,
            "target": target,
            "cert_scans": stats.cert_scans(target, alpha),
            "decision": "beta-binomial posterior, stop when P(rate > target) > 0.95",
        },
    }


# --------------------------------------------------------------------------- #
# Reporting
# --------------------------------------------------------------------------- #


def render_report(state: Dict[str, object]) -> str:
    lines: List[str] = []
    add = lines.append
    add("# Detector reliability report")
    add("")
    add(f"Generated: {state.get('generated_at', '')}")
    add(f"Root: `{state.get('root', '')}`")
    add(f"Battery: {state.get('battery', '')} | detectors run: {state.get('n_detectors', 0)}")
    add("")

    skipped = state.get("skipped") or []
    if skipped:
        add("## Detectors not run")
        add("")
        add("| detector | reason |")
        add("|---|---|")
        for s in skipped:  # type: ignore[union-attr]
            add(f"| `{s['name']}` | {s['reason']} |")
        add("")

    conf = state.get("conformance")
    if conf:
        add("## S0 conformance (hard gates)")
        add("")
        add("| artifact | verdict | failed checks |")
        add("|---|---|---|")
        for c in conf:  # type: ignore[union-attr]
            add(f"| `{c['artifact']}` | **{c['verdict']}** | {', '.join(c['failed']) or '-'} |")
        add("")

    inst = state.get("instruments") or {}
    if inst.get("detectors"):
        add("## S1 instrument validation (can the proxies detect anything at all?)")
        add("")
        add("| detector | n | coverage | AUC | 95 % CI | TPR@FPR5% | p (Holm) | verdict |")
        add("|---|---|---|---|---|---|---|---|")
        for name, r in inst["detectors"].items():  # type: ignore[union-attr]
            cov = r.get("coverage", 0.0)
            if "auc" not in r:
                add(f"| `{name}` | {r.get('n', 0)} | {cov:.2f} | - | - | - | - | {r.get('verdict')} |")
                continue
            lo, hi = r["auc_ci"]
            add(
                f"| `{name}` | {r['n']} | {cov:.2f} | {r['auc']:.3f} | [{lo:.3f}, {hi:.3f}] | "
                f"{r['tpr_at_fpr_5pct']:.2f} | {r.get('p_holm', float('nan')):.4g} | {r['verdict']} |"
            )
        add("")
        add(f"Usable: {', '.join(inst.get('usable') or []) or 'none'} | "
            f"families: {inst.get('usable_families')} | diversity ok: {inst.get('diversity_ok')}")
        add("")

    paired = state.get("paired") or {}
    if paired.get("detectors"):
        add("## S2 paired differencing (what the encoding does inside a document)")
        add("")
        add("| detector | docs | mean delta | d_z | moved machineward | Wilcoxon p (Holm) | verdict |")
        add("|---|---|---|---|---|---|---|")
        for name, r in paired["detectors"].items():  # type: ignore[union-attr]
            if "mean_delta" not in r:
                add(f"| `{name}` | {r.get('n_docs', 0)} | - | - | - | - | {r.get('verdict', 'insufficient')} |")
                continue
            add(
                f"| `{name}` | {r['n_docs']} | {r['mean_delta']:+.4g} | {_num(r.get('dz'))} | "
                f"{r['moved_machineward']}/{r['n_docs']} | {r.get('p_holm', float('nan')):.4g} | {r['verdict']} |"
            )
            if r.get("dz_note"):
                add(f"| | _{r['dz_note']}_ | | | | | |")
        add("")
        add(f"Documents paired: {paired.get('n_documents', 0)} | conformance all pass: {paired.get('conformance_all_pass')}")
        add("")

    fused = state.get("fusion") or {}
    if fused.get("mode"):
        add("## S3 fusion")
        add("")
        add(f"Mode: **{fused['mode']}** over {', '.join(fused.get('detectors') or [])}")
        if fused.get("mode") == "supervised-lodo" and "auc_oof" in fused:
            lo, hi = fused.get("auc_oof_ci", [float("nan")] * 2)
            add("")
            add(f"Out-of-fold AUC: **{fused['auc_oof']:.3f}** [{lo:.3f}, {hi:.3f}] | "
                f"Brier {fused['brier']:.3f} | log loss {fused['log_loss']:.3f}")
            add("")
            add("| detector | weight |")
            add("|---|---|")
            for name, w in (fused.get("weights") or {}).items():
                add(f"| `{name}` | {w:+.3f} |")
            add("")
            n_lab = int(fused.get("n_labelled") or 0)
            if n_lab < 15:
                add(f"> **Caveat:** out-of-fold AUC rests on {n_lab} labelled documents. "
                    "Below 15 labels the interval is wider than any difference worth acting on; "
                    "treat this as a plumbing check, not as evidence about the real detector.")
                add("")
        if fused.get("reason"):
            add(f"_{fused['reason']}_")
            add("")
        ag = fused.get("agreement") or {}
        if ag:
            add(f"Detector agreement: mean off-diagonal Spearman {ag.get('mean_offdiag', float('nan')):.3f} "
                f"(redundant: {ag.get('redundant')})")
            add("")
        idx = fused.get("index") or {}
        if idx:
            add("| document | index |")
            add("|---|---|")
            for d, v in sorted(idx.items(), key=lambda kv: -kv[1])[:50]:
                add(f"| `{d}` | {v:+.3f} |")
            add("")
        cal = fused.get("calibration") or {}
        if cal.get("status") == "fitted":
            add(f"Calibration: isotonic, n={cal['n']}, residual SD {cal['residual_sd']:.2f} pp, "
                f"Spearman {cal['spearman']:.3f}, score at {cal['threshold']}% = {cal['threshold_score']:.3f}")
            add("")

    led = state.get("ledger") or {}
    if led.get("scans") is not None:
        add("## S4 real scans (ground truth)")
        add("")
        add(f"Scans recorded: {led['scans']} | chain integrity: {led['integrity']['ok']} | "
            f"certification needs {led['rule']['cert_scans']} all-pass scans")
        add("")
        if led.get("summary"):
            add("| variant@account | n | passes | rate | 95 % interval | decision |")
            add("|---|---|---|---|---|---|")
            for key, s in led["summary"].items():
                lo, hi = s["wilson"]
                add(
                    f"| `{key}` | {s['n']} | {s['passes']} | {s['pass_rate']:.2f} | "
                    f"[{lo:.2f}, {hi:.2f}] | {s['verdict']['decision']} |"
                )
            add("")
        if led.get("flag_census"):
            add(f"Flag census: {led['flag_census']}")
            add("")

    plan_block = state.get("plan")
    if plan_block:
        add("## Budgeted plan")
        add("")
        add("```json")
        import json as _json

        add(_json.dumps(plan_block, indent=2))
        add("```")
        add("")

    return "\n".join(lines) + "\n"
