"""FastAPI TestClient integration tests for Blind Eyes REST API."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from blindeyes.api.app import create_app
from blindeyes.config import PresetName, get_preset_config
from blindeyes.ooxml.processor import extract_plain_text


@pytest.fixture()
def client(tmp_path: Path) -> TestClient:
    app = create_app(workspace_dir=str(tmp_path / "api_sessions"))
    with TestClient(app) as tc:
        yield tc


def test_health_and_presets(client: TestClient) -> None:
    r_health = client.get("/api/health")
    assert r_health.status_code == 200
    body = r_health.json()
    assert body["status"] == "ok"
    assert isinstance(body["libreoffice"], bool)
    assert isinstance(body["word"], bool)
    assert "version" in body

    r_presets = client.get("/api/presets")
    assert r_presets.status_code == 200
    p_body = r_presets.json()
    for name in ("light", "balanced", "maximum", "search_proof"):
        assert name in p_body["presets"]
    assert len(p_body["default_cs_word_swaps"]) > 0
    assert "calibri" in p_body["proprietary_to_open_font"]
    assert len(p_body["honest_limitations"]) > 0


def test_upload_rejects_encrypted_or_corrupt_docx(client: TestClient) -> None:
    fake_ole2 = b"\xD0\xCF\x11\xE0\xA1\xB1\x1A\xE1" + b"\x00" * 256
    r = client.post(
        "/api/upload",
        files=[("files", ("encrypted.docx", fake_ole2, "application/vnd.openxmlformats-officedocument.wordprocessingml.document"))],
    )
    assert r.status_code == 400


def test_full_api_session_lifecycle(
    client: TestClient, corpus_dir: Path, tmp_path: Path
) -> None:
    src = corpus_dir / "01_basic_exam_calibri.docx"
    orig_bytes = src.read_bytes()
    orig_text = extract_plain_text(str(src))

    # 1. POST /api/upload
    r_up = client.post(
        "/api/upload",
        files=[
            (
                "files",
                (
                    src.name,
                    orig_bytes,
                    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                ),
            )
        ],
    )
    assert r_up.status_code == 200, r_up.text
    up_data = r_up.json()
    session_id = up_data["session_id"]
    assert len(up_data["files"]) == 1
    file_id = up_data["files"][0]["file_id"]
    assert up_data["files"][0]["inspection"]["paragraph_count"] > 0

    # 2. POST /api/sessions/{id}/encode
    cfg = get_preset_config(PresetName.BALANCED, seed=2026)
    r_enc = client.post(
        f"/api/sessions/{session_id}/encode",
        json=cfg.model_dump(),
    )
    assert r_enc.status_code == 200, r_enc.text
    enc_data = r_enc.json()
    assert enc_data["file_id"] == file_id
    assert enc_data["encode_result"]["runs_modified"] > 0
    assert enc_data["similarity"]["exact_match_rate"] < 0.30
    assert enc_data["tokens"]["cl100k_bloat"] > 1.5
    assert "normalization" in enc_data

    # 3. POST /api/sessions/{id}/test
    r_test = client.post(
        f"/api/sessions/{session_id}/test",
        json={"file_id": file_id, "include_recovery_matrix": True, "run_visual_if_missing": False},
    )
    assert r_test.status_code == 200, r_test.text
    test_data = r_test.json()
    assert test_data["structural"]["passed"] is True
    assert "robustness" in test_data
    assert "recovery_matrix" in test_data and test_data["recovery_matrix"] is not None
    assert "parsers" in test_data

    # 4. GET /api/sessions/{id}/download/{file_id}/encoded|key|accessible|report_html|report_json
    r_dl_enc = client.get(f"/api/sessions/{session_id}/download/{file_id}/encoded")
    assert r_dl_enc.status_code == 200
    encoded_bytes = r_dl_enc.content
    assert len(encoded_bytes) > 1000
    assert encoded_bytes != orig_bytes

    r_dl_key = client.get(f"/api/sessions/{session_id}/download/{file_id}/key")
    assert r_dl_key.status_code == 200
    key_bytes = r_dl_key.content
    key_json = json.loads(key_bytes.decode("utf-8"))
    assert "seed" in key_json

    r_dl_acc = client.get(f"/api/sessions/{session_id}/download/{file_id}/accessible")
    assert r_dl_acc.status_code == 200
    assert r_dl_acc.content == orig_bytes

    r_dl_html = client.get(f"/api/sessions/{session_id}/download/{file_id}/report_html")
    assert r_dl_html.status_code == 200
    assert "<html" in r_dl_html.text.lower()

    r_dl_json = client.get(f"/api/sessions/{session_id}/download/{file_id}/report_json")
    assert r_dl_json.status_code == 200
    assert "structural" in r_dl_json.json()

    # 5. POST /api/decode & GET /api/decode/{restore_id}
    r_dec = client.post(
        "/api/decode",
        files={
            "encoded_file": (
                "01_basic_exam_calibri_encoded.docx",
                encoded_bytes,
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            ),
            "key_file": ("01_basic_exam_calibri_encoded.key.json", key_bytes, "application/json"),
        },
    )
    assert r_dec.status_code == 200, r_dec.text
    dec_data = r_dec.json()
    assert dec_data["verified_hash_match"] is True
    restore_url = dec_data["download_url"]

    r_dl_restored = client.get(restore_url)
    assert r_dl_restored.status_code == 200
    restored_path = tmp_path / "restored_from_api.docx"
    restored_path.write_bytes(r_dl_restored.content)
    assert extract_plain_text(str(restored_path)) == orig_text

    # 6. DELETE /api/sessions/{id}
    r_del = client.delete(f"/api/sessions/{session_id}")
    assert r_del.status_code == 200
    assert r_del.json()["status"] == "deleted"

    # Subsequent session download must return 404
    r_after = client.get(f"/api/sessions/{session_id}/download/{file_id}/encoded")
    assert r_after.status_code == 404
