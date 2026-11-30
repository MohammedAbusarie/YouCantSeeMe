"""Provenance: the hash chain must detect any edit, insertion or deletion."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from pipeline import manifest


def _ledger(path: Path, n: int = 4) -> manifest.ScanLedger:
    led = manifest.ScanLedger(path)
    for i in range(n):
        led.add_scan(
            artifact_sha256=f"sha{i}",
            variant="v1",
            ai_percent=None if i < n - 1 else 44,
            integrity_flags=[] if i < n - 1 else ["replaced_characters"],
            account="acct",
            doc=f"doc{i}",
        )
    return led


def test_chain_verifies_and_links(tmp_path: Path):
    path = tmp_path / "scans.jsonl"
    led = _ledger(path)
    rows = led.records()
    assert len(rows) == 4
    assert rows[0]["prev"] == manifest.HashChain.GENESIS
    for prev, cur in zip(rows, rows[1:]):
        assert cur["prev"] == prev["chain"]
    assert led.verify()["ok"]


def test_pass_flag_follows_threshold_and_flags(tmp_path: Path):
    led = _ledger(tmp_path / "scans.jsonl")
    rows = led.scans()
    assert all(r["pass"] for r in rows[:-1])
    assert not rows[-1]["pass"]


def test_edit_is_detected(tmp_path: Path):
    path = tmp_path / "scans.jsonl"
    led = _ledger(path)
    text = path.read_text(encoding="utf-8")
    path.write_text(text.replace('"ai_percent":null', '"ai_percent":9', 1), encoding="utf-8")
    report = led.verify()
    assert not report["ok"]
    assert any("chain hash" in p or "prev" in p for p in report["problems"])


def test_deletion_is_detected(tmp_path: Path):
    path = tmp_path / "scans.jsonl"
    led = _ledger(path)
    lines = path.read_text(encoding="utf-8").splitlines()
    path.write_text("\n".join([lines[0], lines[2]]) + "\n", encoding="utf-8")
    assert not led.verify()["ok"]


def test_summary_counts_and_verdict(tmp_path: Path):
    led = _ledger(tmp_path / "scans.jsonl", n=5)
    summary = led.pass_summary()
    entry = summary["v1@acct"]
    assert entry["n"] == 5
    assert entry["passes"] == 4
    assert entry["pass_rate"] == pytest.approx(0.8)
    assert "replaced_characters" in entry["flag_union"]
    assert entry["verdict"]["decision"] in ("certified", "continue", "rejected")


def test_flag_census_and_account_matrix(tmp_path: Path):
    path = tmp_path / "scans.jsonl"
    led = manifest.ScanLedger(path)
    led.add_scan("aa", "v1", None, [], "acct_A")
    led.add_scan("aa", "v1", 61, ["replaced_characters"], "acct_B")
    led.add_scan("bb", "v1", None, [], "acct_A")
    assert led.flag_census() == {"replaced_characters": 1}
    matrix = led.account_matrix()
    assert matrix["aa"]["acct_A"] == 0
    assert matrix["aa"]["acct_B"] == 1
    assert "acct_B" not in matrix["bb"]


def test_manifest_records_scores(tmp_path: Path):
    m = manifest.HashChain(tmp_path / "manifest.jsonl")
    assert m.verify()["ok"]
    m.append({"kind": "artifact", "sha256": "x"})
    m.append({"kind": "score", "artifact_sha256": "x", "detector": "ppl", "value": 12.5})
    assert m.verify()["ok"]
    assert m.records()[1]["prev"] == m.records()[0]["chain"]


def test_records_are_json_lines(tmp_path: Path):
    path = tmp_path / "scans.jsonl"
    _ledger(path, n=2)
    for line in path.read_text(encoding="utf-8").splitlines():
        assert json.loads(line)["kind"] == "scan"
