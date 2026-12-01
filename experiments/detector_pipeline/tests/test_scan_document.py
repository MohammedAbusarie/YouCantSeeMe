"""Scanning a single document: paragraph extraction, scoring, and prediction."""

from __future__ import annotations

import zipfile
from pathlib import Path

import pytest

from pipeline import stages, textio
from pipeline.detectors import build
from pipeline.guard import IsolationGuard

PARAS = [
    "We reran the calibration four times and the third run disagreed with the second by two points.",
    "Nobody in the group could explain the gap, so we kept the more conservative estimate instead.",
    "Two reviewers asked for the same ablation and neither asked for the experiment that would settle it.",
]

DOC_XML = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>'
    + "".join(f"<w:p><w:r><w:t>{p}</w:t></w:r></w:p>" for p in PARAS)
    + "</w:body></w:document>"
)


def _docx(path: Path) -> Path:
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("[Content_Types].xml", "<Types/>")
        zf.writestr("word/document.xml", DOC_XML)
    return path


def test_docx_paragraph_list_keeps_one_entry_per_paragraph(tmp_path: Path):
    p = _docx(tmp_path / "a.docx")
    paras = textio.docx_paragraph_list(p)
    assert len(paras) == 3
    assert paras[0].startswith("We reran the calibration")
    assert all("\n" not in x for x in paras)


def test_document_paragraphs_dispatches_by_suffix(tmp_path: Path):
    p = _docx(tmp_path / "a.docx")
    assert len(textio.document_paragraphs(p)) == 3
    t = tmp_path / "a.txt"
    t.write_text("\n".join(PARAS), encoding="utf-8")
    assert len(textio.document_paragraphs(t)) == 3


def test_scan_without_surrogate_returns_raw_values(tmp_path: Path, runs_dir: Path):
    p = _docx(tmp_path / "clean.docx")
    guard = IsolationGuard(runs_dir / "run")
    guard.dir()
    dets, _ = build(battery="free")
    res = stages.stage_scan_document(str(p), dets, guard, variant="untampered", min_words=5)
    assert res["paragraphs_total"] == 3
    assert res["paragraphs_scored"] == 3
    assert "expected_flagged_share" not in res
    assert "no fitted mimic" in str(res["note"])
    assert (guard.root / "untampered_scores.csv").exists()


def test_scan_with_surrogate_predicts_and_ranks(tmp_path: Path, runs_dir: Path):
    p = _docx(tmp_path / "clean.docx")
    guard = IsolationGuard(runs_dir / "run")
    guard.dir()
    dets, _ = build(battery="free")
    mimic = {
        "status": "fitted",
        "detectors": [d.name for d in dets],
        "medians": [0.0] * len(dets),
        "weights": {d.name: 0.1 for d in dets},
        "centres": [0.0] * len(dets),
        "scales": [1.0] * len(dets),
        "intercept": 0.0,
    }
    res = stages.stage_scan_document(str(p), dets, guard, variant="untampered", surrogate_model=mimic, min_words=5)
    assert 0.0 <= res["expected_flagged_share"] <= 1.0
    assert res["saturated_share"] is not None
    assert len(res["top_paragraphs"]) == 3
    assert all(0.0 <= t["probability"] <= 1.0 for t in res["top_paragraphs"])
    # the riskiest paragraph must come first
    probs = [t["probability"] for t in res["top_paragraphs"]]
    assert probs == sorted(probs, reverse=True)


def test_scan_respects_min_words_and_limit(tmp_path: Path, runs_dir: Path):
    p = _docx(tmp_path / "clean.docx")
    guard = IsolationGuard(runs_dir / "run")
    guard.dir()
    dets, _ = build(battery="free", names=["provenance_risk", "encoding_anomaly"])
    res = stages.stage_scan_document(str(p), dets, guard, variant="v", min_words=5, limit=2)
    assert res["paragraphs_scored"] == 2


def test_render_scan_mentions_share_and_previews(tmp_path: Path, runs_dir: Path):
    p = _docx(tmp_path / "clean.docx")
    guard = IsolationGuard(runs_dir / "run")
    guard.dir()
    dets, _ = build(battery="free", names=["provenance_risk"])
    mimic = {"status": "fitted", "detectors": ["provenance_risk"], "medians": [0.0],
             "centres": [0.0], "scales": [1.0],
             "weights": {"provenance_risk": 1.0}, "intercept": -2.0}
    res = stages.stage_scan_document(str(p), dets, guard, variant="untampered",
                                     surrogate_model=mimic, min_words=5)
    text = stages.render_scan(res)
    assert "expected flagged share" in text
    assert "paragraphs 3 total" in text
