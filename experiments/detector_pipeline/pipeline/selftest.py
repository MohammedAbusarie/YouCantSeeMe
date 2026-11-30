"""Self-contained dry run: proves the machinery works without a model or a corpus.

Everything here is synthetic and deterministic: authored texts, real detectors
from the free battery, eight fake "documents", five fake scans. If this passes,
the statistics, the guard, the ledger chain, the fusion path and the report are
exercised end to end. If it fails, nothing downstream is worth running.

Used by ``tests/test_selftest.py`` and by ``run_pipeline.py selftest``.
"""

from __future__ import annotations

from typing import Dict, List

from . import fusion, manifest, stages, stats, textio
from .detectors import build
from .guard import GuardError, IsolationGuard

HUMAN_PARAGRAPHS = [
    "The pain came back three weeks after the second injection, which is why I started reading the older papers again.",
    "Nobody in the group believed the calibration curve at first; we reran it four times before accepting the numbers.",
    "There is an obvious objection here. If the mask leaks identity, then the whole re-identification claim collapses.",
    "I spent two days chasing a bug that turned out to be a stale tensor in the dataloader. Not proud of it.",
    "Their baseline is a straw man. Nobody trains a triplet network with a learning rate that large and calls it fair.",
    "The results section is thin: one dataset, one split, no ablation over the number of clusters.",
    "We measured the same thing twice and got different answers, so we kept the more conservative estimate.",
    "This is not a new architecture. It is a better loss, and the paper should say so in the title.",
    "Whatever the cause, the effect is reproducible: the second run is always two points worse.",
    "Two reviewers asked for the same experiment. Neither asked for the thing that would actually settle it.",
    "The dataset was collected over eleven months, across three sites, with two different cameras and a broken tripod.",
    "I am not convinced by the argument that scale solves this. It hides the problem rather than solving it.",
]

MACHINE_PARAGRAPHS = [
    "The proposed method demonstrates significant improvements over existing approaches in the considered setting.",
    "It is important to note that the experimental results indicate the effectiveness of the proposed framework.",
    "Furthermore, the ablation study provides valuable insights into the contribution of each component.",
    "Overall, the results demonstrate the potential of the proposed approach for real world applications.",
    "Moreover, the framework can be easily extended to other domains with minimal modifications.",
    "The proposed method demonstrates significant improvements over existing approaches in the considered setting.",
    "It is important to note that the experimental results indicate the effectiveness of the proposed framework.",
    "Furthermore, the ablation study provides valuable insights into the contribution of each component.",
    "Overall, the results demonstrate the potential of the proposed approach for real world applications.",
    "Moreover, the framework can be easily extended to other domains with minimal modifications.",
    "The proposed method demonstrates significant improvements over existing approaches in the considered setting.",
    "It is important to note that the experimental results indicate the effectiveness of the proposed framework.",
]


def _corpus() -> List[Dict[str, object]]:
    rows: List[Dict[str, object]] = []
    for i, p in enumerate(HUMAN_PARAGRAPHS):
        rows.append({"id": f"h{i:02d}", "doc": "human", "index": i, "text": p, "label": 0})
    for i, p in enumerate(MACHINE_PARAGRAPHS):
        rows.append({"id": f"m{i:02d}", "doc": "machine", "index": i, "text": p, "label": 1})
    return rows


def _cipher_style(text: str, shift: int = 3) -> str:
    """A crude letter substitution, used to fake an encoded variant."""
    out = []
    for ch in text:
        if "a" <= ch <= "z":
            out.append(chr((ord(ch) - 97 + shift) % 26 + 97))
        elif "A" <= ch <= "Z":
            out.append(chr((ord(ch) - 65 + shift) % 26 + 65))
        else:
            out.append(ch)
    return "".join(out)


def run_selftest(root: str = "runs/_selftest") -> Dict[str, object]:
    checks: Dict[str, object] = {}

    guard = IsolationGuard(root)
    guard.dir()
    run_guard = IsolationGuard(guard.dir("run"))

    # 1. the guard itself
    try:
        guard.check("/etc/passwd")
        checks["guard_blocks_outside"] = False
    except GuardError:
        checks["guard_blocks_outside"] = True
    inside = guard.out("probe.txt")
    checks["guard_allows_inside"] = str(inside).startswith(str(guard.root))

    # 2. conformance: identical text passes, homoglyph text fails
    base = HUMAN_PARAGRAPHS[0] + "\n\n" + HUMAN_PARAGRAPHS[1]
    ok = stages.stage_conformance(base, base, run_guard, name="identical")
    bad = base.replace("o", "\u043e", 6)  # Cyrillic o
    ko = stages.stage_conformance(base, bad, run_guard, name="homoglyph")
    checks["conformance_identical_pass"] = ok["verdict"] == "PASS"
    checks["conformance_homoglyph_fail"] = ko["verdict"] == "FAIL"

    # 3. instrument validation on a labelled corpus
    detectors, skipped = build(battery="free")
    corpus = _corpus()
    rows = stages.score_corpus(corpus, detectors, run_guard, min_words=10)
    inst = stages.stage_validate(rows, run_guard)
    checks["detectors_run"] = len(detectors)
    checks["skipped"] = [s["name"] for s in skipped]
    checks["validation_has_auc"] = any("auc" in r for r in inst["detectors"].values())

    # 4. paired differencing over eight fake documents.
    #    Docs 0-3 are encoded *and* carry four Cyrillic homoglyphs -- the failure the
    #    S0 gate exists to catch. Docs 4-7 are encoded only. That mirrors the real
    #    experiment (variants that trip integrity checks vs variants that do not) and
    #    gives the supervised path a signal it can legitimately learn.
    pairs = []
    for i in range(8):
        clean = "\n\n".join(HUMAN_PARAGRAPHS) + f"\n\nVariation {i}: " + HUMAN_PARAGRAPHS[i % len(HUMAN_PARAGRAPHS)]
        variant = _cipher_style(clean)
        if i < 4:
            variant = variant.replace("o", "\u043e", 4)  # Cyrillic o
        clean_path = run_guard.write_text(f"docs/doc{i:02d}_clean.txt", clean)
        variant_path = run_guard.write_text(f"docs/doc{i:02d}_variant.txt", variant)
        pairs.append({"doc": f"doc{i:02d}", "clean": str(clean_path), "variant": str(variant_path)})
    paired = stages.stage_paired(pairs, detectors, run_guard, min_words=10)
    checks["paired_documents"] = paired["n_documents"]
    verdicts = [c["verdict"] for c in paired["conformance"]]
    checks["conformance_gate_caught_poisoned"] = verdicts[:4] == ["FAIL"] * 4
    checks["conformance_clean_variants_pass"] = verdicts[4:] == ["PASS"] * 4

    # 5. fusion without labels, then with labels
    unsup = stages.stage_fuse(paired, run_guard)
    checks["fusion_unsupervised"] = unsup["mode"] == "unsupervised"
    labels = {f"doc{i:02d}": (1 if i < 4 else 0) for i in range(8)}
    percent = {f"doc{i:02d}": float(38 if i < 4 else 11) for i in range(8)}
    sup = stages.stage_fuse(paired, run_guard, instruments=inst, labels=labels, real_percent=percent)
    checks["fusion_mode"] = sup["mode"]
    checks["fusion_auc_oof"] = sup.get("auc_oof")

    # 6. the ledger: five scans, chain verifies, tampering is detected
    ledger_path = guard.out("ledger", "scans.jsonl")
    if ledger_path.exists():
        ledger_path.unlink()
    led = manifest.ScanLedger(ledger_path)
    for i in range(5):
        led.add_scan(
            artifact_sha256=textio.sha256_text(f"artifact{i}"),
            variant="blind_eagle_targeted",
            ai_percent=None if i < 4 else 37,
            integrity_flags=[] if i < 4 else ["replaced_characters"],
            account="acct_A",
        )
    integrity = led.verify()
    checks["ledger_chain_ok"] = integrity["ok"]
    summary = led.pass_summary()
    key = "blind_eagle_targeted@acct_A"
    checks["ledger_pass_rate"] = summary[key]["pass_rate"]
    checks["ledger_decision"] = summary[key]["verdict"]["decision"]
    original = ledger_path.read_text(encoding="utf-8")
    ledger_path.write_text(original.replace('"pass":true', '"pass":false', 1), encoding="utf-8")
    checks["ledger_detects_tampering"] = not led.verify()["ok"]
    ledger_path.write_text(original, encoding="utf-8")
    checks["ledger_restores"] = led.verify()["ok"]

    # 7. the report renders with every section present
    state = {
        "generated_at": "selftest",
        "root": str(guard.root),
        "battery": "free",
        "n_detectors": len(detectors),
        "skipped": skipped,
        "conformance": [{"artifact": "identical", "verdict": ok["verdict"], "failed": ok["failed"]}],
        "instruments": inst,
        "paired": paired,
        "fusion": sup,
        "ledger": stages.stage_ledger(str(ledger_path), p0=0.2, target=0.9),
        "plan": {"note": "selftest"},
    }
    report = stages.render_report(state)
    guard.write_text("REPORT.md", report)
    checks["report_chars"] = len(report)
    checks["report_sections"] = all(
        s in report for s in ("S0 conformance", "S1 instrument validation", "S2 paired", "S4 real scans")
    )

    # 8. statistics sanity: certification numbers are the documented ones
    checks["cert_scans_90"] = stats.cert_scans(0.90, 0.05)
    checks["cert_scans_80"] = stats.cert_scans(0.80, 0.05)
    checks["mde_20_docs"] = round(stats.min_detectable_dz(20), 3)

    checks["all_pass"] = bool(
        checks["guard_blocks_outside"]
        and checks["conformance_identical_pass"]
        and checks["conformance_homoglyph_fail"]
        and checks["conformance_gate_caught_poisoned"]
        and checks["conformance_clean_variants_pass"]
        and checks["validation_has_auc"]
        and checks["paired_documents"] == 8
        and checks["fusion_unsupervised"]
        and checks["fusion_mode"] == "supervised-lodo"
        and checks["ledger_chain_ok"]
        and checks["ledger_detects_tampering"]
        and checks["ledger_restores"]
        and checks["report_sections"]
        and checks["cert_scans_90"] == 29
        and checks["cert_scans_80"] == 14
    )
    run_guard.write_json("selftest.json", checks)
    return checks
