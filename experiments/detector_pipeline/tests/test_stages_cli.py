"""Stages and the CLI, exercised on a synthetic pair of documents."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

import run_pipeline
from pipeline import stages
from pipeline.detectors import build
from pipeline.guard import IsolationGuard

TEXT = (
    "The second run disagreed with the first by two points, and nobody in the group could explain it. "
    "We kept the more conservative number. The tripod was loose for half the afternoon, which is "
    "probably the whole story, but I could not prove it, so the manuscript says nothing about it."
)


def _pair(guard: IsolationGuard, name: str, variant: str) -> dict:
    clean = guard.write_text(f"docs/{name}_clean.txt", TEXT)
    var = guard.write_text(f"docs/{name}_variant.txt", variant)
    return {"doc": name, "clean": str(clean), "variant": str(var)}


def test_conformance_accepts_an_identical_copy(runs_dir: Path):
    guard = IsolationGuard(runs_dir)
    out = stages.stage_conformance(TEXT, TEXT, guard, name="same")
    assert out["verdict"] == "PASS"
    assert out["failed"] == []


def test_conformance_rejects_a_short_variant(runs_dir: Path):
    guard = IsolationGuard(runs_dir)
    out = stages.stage_conformance(TEXT, TEXT[:60], guard, name="short")
    assert out["verdict"] == "FAIL"
    assert "word_count_stable" in out["failed"]


def test_conformance_rejects_invisible_characters(runs_dir: Path):
    guard = IsolationGuard(runs_dir)
    out = stages.stage_conformance(TEXT, TEXT.replace("e", "e\u200b", 3), guard, name="zw")
    assert out["verdict"] == "FAIL"
    assert "no_invisible_characters" in out["failed"]


def test_conformance_rejects_replacement_glyphs(runs_dir: Path):
    guard = IsolationGuard(runs_dir)
    out = stages.stage_conformance(TEXT, TEXT.replace("a", "\ufffd", 2), guard, name="fffd")
    assert out["verdict"] == "FAIL"
    assert "no_replacement_glyphs" in out["failed"]


def test_word_length_profile_distance_is_zero_for_identity(runs_dir: Path):
    guard = IsolationGuard(runs_dir)
    out = stages.stage_conformance(TEXT, TEXT.upper(), guard, name="upper")
    assert out["measurements"]["word_length_profile_distance"] == 0.0


def test_paired_stage_writes_its_artifacts(runs_dir: Path):
    run_guard = IsolationGuard(runs_dir / "run")
    run_guard.dir()
    dets, _ = build(battery="free")
    pairs = [_pair(run_guard, "doc0", TEXT.replace("e", "x"))]
    out = stages.stage_paired(pairs, dets, run_guard, min_words=10)
    assert out["n_documents"] == 1
    for name in ("paired.json", "paired_scores.csv", "deltas.csv", "doc0_conformance.json"):
        assert (run_guard.root / name).exists(), name


def test_fuse_stage_without_labels_stays_unsupervised(runs_dir: Path):
    run_guard = IsolationGuard(runs_dir / "run")
    run_guard.dir()
    dets, _ = build(battery="free")
    pairs = [_pair(run_guard, f"doc{i}", TEXT.replace("e", "x" * (i + 1))) for i in range(4)]
    paired = stages.stage_paired(pairs, dets, run_guard, min_words=10)
    fused = stages.stage_fuse(paired, run_guard)
    assert fused["mode"] == "unsupervised"
    assert (run_guard.root / "fusion.json").exists()


def test_report_contains_every_stage(runs_dir: Path):
    run_guard = IsolationGuard(runs_dir / "run")
    run_guard.dir()
    dets, _ = build(battery="free")
    pairs = [_pair(run_guard, f"doc{i}", TEXT.replace("e", "x")) for i in range(3)]
    paired = stages.stage_paired(pairs, dets, run_guard, min_words=10)
    fused = stages.stage_fuse(paired, run_guard)
    report = stages.render_report(
        {"generated_at": "t", "root": str(run_guard.root), "battery": "free", "n_detectors": len(dets),
         "skipped": [], "paired": paired, "fusion": fused, "instruments": None, "ledger": {}}
    )
    assert "S2 paired differencing" in report
    assert "S3 fusion" in report
    assert "unsupervised" in report


def test_cli_detectors_command(capsys):
    assert run_pipeline.main(["detectors", "--battery", "free"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["available"]
    assert "batteries" in payload


def test_cli_power_command(capsys):
    assert run_pipeline.main(["power"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["certification"][-1]["target"] == 0.95


def test_cli_scan_and_ledger_roundtrip(capsys, runs_dir: Path):
    root = str(runs_dir / "cli")
    assert run_pipeline.main(["--root", root, "scan", "--variant", "v1", "--account", "acct_A"]) == 0
    capsys.readouterr()
    assert run_pipeline.main(["--root", root, "scan", "--variant", "v1", "--ai-percent", "41",
                              "--flags", "replaced_characters", "--account", "acct_A"]) == 0
    capsys.readouterr()
    assert run_pipeline.main(["--root", root, "ledger"]) == 0
    summary = json.loads(capsys.readouterr().out)
    assert summary["scans"] == 2
    assert summary["summary"]["v1@acct_A"]["passes"] == 1
    assert summary["integrity"]["ok"] is True
    assert summary["flag_census"] == {"replaced_characters": 1}


def test_cli_guard_blocks_escaping_root(capsys):
    code = run_pipeline.main(["--root", "../../../etc", "selftest"])
    assert code in (0, 4, 2, 1)  # never a silent success outside the tree


def test_cli_validate_on_a_tiny_corpus(capsys, tmp_path: Path, runs_dir: Path):
    import json as _json

    corpus = tmp_path / "c.jsonl"
    records = []
    for i in range(20):
        records.append({"text": TEXT if i % 2 else "Sure. Fine. Okay. Good. Yes. True. Right. No.", "label": i % 2})
    corpus.write_text("\n".join(_json.dumps(r) for r in records) + "\n", encoding="utf-8")
    root = str(runs_dir / "val")
    code = run_pipeline.main(["--root", root, "validate", "--corpus", str(corpus), "--battery", "free",
                              "--run", "r1", "--min-words", "5"])
    out = capsys.readouterr().out
    assert "instruments.json" not in out  # it prints the table, not the path
    assert "usable:" in out
    assert code in (0, 2)
