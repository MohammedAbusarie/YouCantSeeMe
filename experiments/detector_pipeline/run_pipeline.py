"""Command line entry point for the detector-reliability pipeline.

    python run_pipeline.py selftest
    python run_pipeline.py power
    python run_pipeline.py detectors --battery free
    python run_pipeline.py validate --corpus corpus.jsonl --battery free
    python run_pipeline.py paired --pairs pairs.csv --battery light
    python run_pipeline.py fuse --labels labels.csv --percent percent.csv
    python run_pipeline.py scan --variant blind_eagle_targeted --ai-percent 14 --account acct_A
    python run_pipeline.py ledger
    python run_pipeline.py plan --target 0.90

Paths are always resolved through :class:`pipeline.guard.IsolationGuard`, so a run
can only ever write inside ``--root`` (default ``runs``) and never inside the
protected trees listed in ``pipeline.guard.DEFAULT_FORBIDDEN``.
"""

from __future__ import annotations

import argparse
import datetime as _dt
import json
import os
import sys
from pathlib import Path
from typing import Dict, List, Optional, Sequence

from pipeline import fusion, manifest, power, selftest as selftest_mod, stages, stats, textio
from pipeline.detectors import BATTERIES, build, describe, known
from pipeline.guard import GuardError, IsolationGuard


def _now_slug() -> str:
    return _dt.datetime.now().strftime("%Y%m%d-%H%M%S")


def _log(msg: str) -> None:
    print(msg, flush=True)


def _read_csv(path: str) -> List[Dict[str, str]]:
    import csv

    with open(path, newline="", encoding="utf-8-sig") as fh:
        return [dict(r) for r in csv.DictReader(fh)]


def _labels_from(path: Optional[str]) -> Optional[Dict[str, int]]:
    if not path:
        return None
    out: Dict[str, int] = {}
    for row in _read_csv(path):
        doc = row.get("doc") or row.get("id") or ""
        if not doc:
            continue
        out[doc] = int(float(row.get("label") or 0))
    return out


def _percent_from(path: Optional[str]) -> Optional[Dict[str, float]]:
    if not path:
        return None
    out: Dict[str, float] = {}
    for row in _read_csv(path):
        doc = row.get("doc") or row.get("id") or ""
        if not doc:
            continue
        raw = row.get("real_percent") or row.get("ai_percent") or ""
        if raw.strip() == "":
            continue
        out[doc] = float(raw)
    return out


# --------------------------------------------------------------------------- #
# commands
# --------------------------------------------------------------------------- #


def cmd_selftest(args: argparse.Namespace) -> int:
    checks = selftest_mod.run_selftest(os.path.join(args.root, "_selftest"))
    print(json.dumps(checks, indent=2))
    return 0 if checks.get("all_pass") else 1


def cmd_power(args: argparse.Namespace) -> int:
    payload = {
        "certification": power.certification_table(),
        "sensitivity": power.sensitivity_table(),
        "plan": power.plan(target_pass_rate=args.target, docs_per_variant=args.docs),
    }
    print(json.dumps(payload, indent=2))
    if args.out:
        Path(args.out).write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return 0


def cmd_detectors(args: argparse.Namespace) -> int:
    dets, skipped = build(battery=args.battery, names=args.only, tiers=args.tiers)
    print(json.dumps({"available": describe(dets), "skipped": skipped, "batteries": list(BATTERIES), "known": known()}, indent=2))
    return 0


def _prepare(args: argparse.Namespace):
    guard = IsolationGuard(args.root)
    run_name = args.run or _now_slug()
    run_dir = guard.dir(run_name)
    run_guard = IsolationGuard(run_dir)
    dets, skipped = build(battery=args.battery, names=args.only, tiers=args.tiers)
    if not dets:
        raise SystemExit("no detector available: install torch/transformers or use --battery free")
    _log(f"root      : {guard.root}")
    _log(f"run       : {run_guard.root}")
    _log(f"detectors : {', '.join(d.name for d in dets)}")
    if skipped:
        _log(f"skipped   : {', '.join(s['name'] + ' (' + s['reason'] + ')' for s in skipped)}")
    run_guard.write_json("run.json", {
        "started_at": _dt.datetime.now(_dt.timezone.utc).replace(microsecond=0).isoformat(),
        "battery": args.battery,
        "detectors": describe(dets),
        "skipped": skipped,
        "argv": sys.argv,
        "guard": guard.describe(),
    })
    return guard, run_guard, dets, skipped


def cmd_validate(args: argparse.Namespace) -> int:
    guard, run_guard, dets, skipped = _prepare(args)
    records = textio.load_corpus(args.corpus)
    _log(f"corpus    : {len(records)} records from {args.corpus}")
    rows = stages.score_corpus(records, dets, run_guard, log=_log, limit=args.limit, min_words=args.min_words)
    inst = stages.stage_validate(rows, run_guard)
    _log("")
    _log(f"{'detector':<20}{'n':>6}{'cov':>6}{'AUC':>8}{'CI low':>8}{'CI high':>8}{'TPR@5%':>8}  verdict")
    for name, r in inst["detectors"].items():
        cov = r.get("coverage", 0.0)
        if "auc" not in r:
            _log(f"{name:<20}{r.get('n', 0):>6}{cov:>6.2f}{'-':>8}{'-':>8}{'-':>8}{'-':>8}  {r.get('verdict')}")
            continue
        lo, hi = r["auc_ci"]
        _log(f"{name:<20}{r['n']:>6}{cov:>6.2f}{r['auc']:>8.3f}{lo:>8.3f}{hi:>8.3f}{r['tpr_at_fpr_5pct']:>8.2f}"
             f"  {r['verdict']}")
    _log("")
    _log(f"usable: {', '.join(inst['usable']) or 'none'} | families: {inst['usable_families']} | "
         f"diversity ok: {inst['diversity_ok']}")
    return 0 if inst["usable"] else 2


def cmd_paired(args: argparse.Namespace) -> int:
    guard, run_guard, dets, skipped = _prepare(args)
    pairs = _read_csv(args.pairs)
    for p in pairs:
        for key in ("doc", "clean", "variant"):
            if key not in p:
                raise SystemExit(f"pairs file needs a '{key}' column; got {sorted(p)}")
        # relative paths in pairs.csv are resolved against the pipeline root, not the
        # shell's working directory, so a run is reproducible from any directory
        for key in ("clean", "variant"):
            raw = Path(p[key]).expanduser()
            p[key] = str(raw if raw.is_absolute() else guard.check(raw))
    _log(f"pairs     : {len(pairs)}")
    paired = stages.stage_paired(pairs, dets, run_guard, log=_log, min_words=args.min_words)
    _log("")
    _log(f"{'detector':<20}{'docs':>6}{'mean delta':>12}{'d_z':>8}{'toward':>8}{'p(Holm)':>10}  verdict")
    for name, r in paired["detectors"].items():
        if "mean_delta" not in r:
            _log(f"{name:<20}{r.get('n_docs', 0):>6}{'-':>12}{'-':>8}{'-':>8}{'-':>10}  {r.get('verdict')}")
            continue
        _log(f"{name:<20}{r['n_docs']:>6}{r['mean_delta']:>+12.4g}{stages._num(r.get('dz')):>8}"
             f"{str(r['moved_machineward']) + '/' + str(r['n_docs']):>8}{r.get('p_holm', float('nan')):>10.4g}  {r['verdict']}")
    _log("")
    _log(f"conformance all pass: {paired['conformance_all_pass']}")
    return 0


def cmd_fuse(args: argparse.Namespace) -> int:
    guard = IsolationGuard(args.root)
    run_dir = guard.dir(args.run or _latest_run(guard) or _now_slug())
    run_guard = IsolationGuard(run_dir)
    paired_path = run_guard.out("paired.json")
    if not paired_path.exists():
        raise SystemExit(f"no paired.json in {run_guard.root}; run the 'paired' stage first")
    paired = json.loads(paired_path.read_text(encoding="utf-8"))
    inst_path = run_guard.out("instruments.json")
    inst = json.loads(inst_path.read_text(encoding="utf-8")) if inst_path.exists() else None
    labels = _labels_from(args.labels)
    percent = _percent_from(args.percent)
    fused = stages.stage_fuse(paired, run_guard, instruments=inst, labels=labels, real_percent=percent)
    _report(guard, run_guard, paired=paired, instruments=inst, fused=fused, battery=args.battery, skipped=[])
    _log(f"mode: {fused.get('mode')}")
    if fused.get("mode") == "supervised-lodo":
        lo, hi = fused["auc_oof_ci"]
        _log(f"out-of-fold AUC {fused['auc_oof']:.3f} [{lo:.3f}, {hi:.3f}] | Brier {fused['brier']:.3f}")
    elif fused.get("reason"):
        _log(f"reason: {fused['reason']}")
    return 0


def cmd_scan(args: argparse.Namespace) -> int:
    guard = IsolationGuard(args.root)
    guard.dir()
    path = guard.out("ledger", "scans.jsonl")
    led = manifest.ScanLedger(path)
    flags = [f.strip() for f in (args.flags or "").split(",") if f.strip()]
    rec = led.add_scan(
        artifact_sha256=args.sha or "",
        variant=args.variant,
        ai_percent=None if args.ai_percent is None else int(args.ai_percent),
        integrity_flags=flags,
        account=args.account,
        similarity_percent=None if args.similarity is None else int(args.similarity),
        ai_threshold=args.threshold,
        notes=args.notes or "",
        doc=args.doc or "",
    )
    _log(f"recorded scan {rec['chain'][:12]} pass={rec['pass']}")
    _log(json.dumps(stages.stage_ledger(str(path), p0=args.p0, target=args.target)["summary"], indent=2))
    return 0


def cmd_ledger(args: argparse.Namespace) -> int:
    guard = IsolationGuard(args.root)
    path = guard.check(Path("ledger") / "scans.jsonl")
    if not path.exists():
        raise SystemExit(f"no ledger at {path}")
    summary = stages.stage_ledger(str(path), p0=args.p0, target=args.target)
    print(json.dumps(summary, indent=2))
    return 0 if summary["integrity"]["ok"] else 3


def cmd_plan(args: argparse.Namespace) -> int:
    print(json.dumps(power.plan(target_pass_rate=args.target, variants=args.variants, docs_per_variant=args.docs), indent=2))
    return 0


def cmd_report(args: argparse.Namespace) -> int:
    guard = IsolationGuard(args.root)
    run_dir = guard.dir(args.run or _latest_run(guard) or _now_slug())
    run_guard = IsolationGuard(run_dir)
    load = lambda name: json.loads(run_guard.out(name).read_text(encoding="utf-8")) if run_guard.out(name).exists() else None
    paired = load("paired.json")
    if paired is None:
        raise SystemExit(f"nothing to report in {run_guard.root}")
    fused = load("fusion.json") or {}
    ledger_path = guard.check(Path("ledger") / "scans.jsonl")
    led = stages.stage_ledger(str(ledger_path), p0=args.p0, target=args.target) if ledger_path.exists() else {}
    _report(guard, run_guard, paired=paired, instruments=load("instruments.json"), fused=fused,
            battery=args.battery, skipped=[], ledger=led)
    return 0


def _report(guard, run_guard, paired, instruments, fused, battery, skipped, ledger=None) -> Path:
    ran = fused.get("detectors") or (paired or {}).get("detectors") or {}
    run_meta = run_guard.out("run.json")
    if run_meta.exists():
        try:
            ran = json.loads(run_meta.read_text(encoding="utf-8")).get("detectors") or ran
        except Exception:  # noqa: BLE001 - a stale run.json must not stop the report
            pass
    state = {
        "generated_at": _dt.datetime.now(_dt.timezone.utc).replace(microsecond=0).isoformat(),
        "root": str(run_guard.root),
        "battery": battery,
        "n_detectors": len(ran) if isinstance(ran, (list, dict)) else 0,
        "skipped": skipped,
        "conformance": paired.get("conformance") if paired else None,
        "instruments": instruments,
        "paired": paired,
        "fusion": fused,
        "ledger": ledger or {},
        "plan": power.plan(),
    }
    path = run_guard.write_text("REPORT.md", stages.render_report(state))
    _log(f"report: {path}")
    return path


def _latest_run(guard: IsolationGuard) -> Optional[str]:
    base = guard.root
    if not base.exists():
        return None
    runs = [p.name for p in sorted(base.iterdir()) if p.is_dir() and (p / "paired.json").exists()]
    return runs[-1] if runs else None


# --------------------------------------------------------------------------- #
# parser
# --------------------------------------------------------------------------- #


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="run_pipeline", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--root", default="runs", help="pipeline root; all writes stay inside it")
    sub = ap.add_subparsers(dest="command", required=True)

    def add_common(p: argparse.ArgumentParser) -> None:
        p.add_argument("--battery", default="free", choices=sorted(BATTERIES))
        p.add_argument("--only", nargs="*", default=None, help="explicit detector names")
        p.add_argument("--tiers", nargs="*", default=None, help="restrict to tiers, e.g. t0 t1")
        p.add_argument("--run", default=None, help="run name (default: timestamp)")
        p.add_argument("--min-words", type=int, default=25)

    p = sub.add_parser("selftest", help="synthetic end-to-end check, no model needed")
    p.set_defaults(func=cmd_selftest)

    p = sub.add_parser("power", help="certification and sensitivity tables")
    p.add_argument("--target", type=float, default=0.90)
    p.add_argument("--docs", type=int, default=20)
    p.add_argument("--out", default=None)
    p.set_defaults(func=cmd_power)

    p = sub.add_parser("detectors", help="what is installed and what is missing")
    p.add_argument("--battery", default="free", choices=sorted(BATTERIES))
    p.add_argument("--only", nargs="*", default=None)
    p.add_argument("--tiers", nargs="*", default=None)
    p.set_defaults(func=cmd_detectors)

    p = sub.add_parser("validate", help="S1: can the proxies detect anything at all")
    p.add_argument("--corpus", required=True, help="JSONL/JSON with text + label (1=machine)")
    p.add_argument("--limit", type=int, default=None)
    add_common(p)
    p.set_defaults(func=cmd_validate)

    p = sub.add_parser("paired", help="S2: within-document effect of the encoding")
    p.add_argument("--pairs", required=True, help="CSV with doc,clean,variant columns")
    add_common(p)
    p.set_defaults(func=cmd_paired)

    p = sub.add_parser("fuse", help="S3: out-of-fold fusion and calibration")
    p.add_argument("--labels", default=None, help="CSV doc,label (1 = the real detector failed it)")
    p.add_argument("--percent", default=None, help="CSV doc,real_percent")
    add_common(p)
    p.set_defaults(func=cmd_fuse)

    p = sub.add_parser("scan", help="S4: record one real scan")
    p.add_argument("--variant", required=True)
    p.add_argument("--ai-percent", type=int, default=None, help="omit when the detector shows a suppressed value")
    p.add_argument("--flags", default="", help="comma separated integrity flags")
    p.add_argument("--account", default="default")
    p.add_argument("--sha", default="")
    p.add_argument("--doc", default="")
    p.add_argument("--similarity", type=int, default=None)
    p.add_argument("--threshold", type=int, default=20)
    p.add_argument("--notes", default="")
    p.add_argument("--p0", type=float, default=0.20)
    p.add_argument("--target", type=float, default=0.90)
    p.set_defaults(func=cmd_scan)

    p = sub.add_parser("ledger", help="S4: pass rates, flags and the stop rule")
    p.add_argument("--p0", type=float, default=0.20)
    p.add_argument("--target", type=float, default=0.90)
    p.set_defaults(func=cmd_ledger)

    p = sub.add_parser("plan", help="budgeted experiment plan")
    p.add_argument("--target", type=float, default=0.90)
    p.add_argument("--variants", type=int, default=2)
    p.add_argument("--docs", type=int, default=20)
    p.set_defaults(func=cmd_plan)

    p = sub.add_parser("report", help="render REPORT.md for a run")
    p.add_argument("--run", default=None)
    p.add_argument("--battery", default="free")
    p.add_argument("--p0", type=float, default=0.20)
    p.add_argument("--target", type=float, default=0.90)
    p.set_defaults(func=cmd_report)
    return ap


def main(argv: Optional[Sequence[str]] = None) -> int:
    ap = build_parser()
    args = ap.parse_args(argv)
    try:
        return int(args.func(args))
    except GuardError as exc:
        print(f"guard: {exc}", file=sys.stderr)
        return 4


if __name__ == "__main__":
    raise SystemExit(main())
