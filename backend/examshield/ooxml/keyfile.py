"""Deterministic keyfile model and I/O for ExamShield encode/decode roundtrips."""

from __future__ import annotations

import gzip
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field

from examshield.config import EncodeConfig


class TextNodeRecord(BaseModel):
    """Exact original text and xml:space state for a modified XML text node or attribute."""

    part_name: str
    node_type: str  # "w:t", "m:t", or "wp:docPr/@descr"
    index: int  # 0-based ordinal in document order within the encoded XML part
    original_text: str
    had_xml_space: bool = False
    original_xml_space: Optional[str] = None


class RprRecord(BaseModel):
    """Snapshot of a run's original <w:rPr> prior to encoding."""

    part_name: str
    run_index: int  # 0-based ordinal of <w:r> (or <m:r>) in document order in the encoded XML
    run_tag: str = "w:r"  # "w:r" or "m:r"
    had_rpr: bool
    original_rpr_xml: Optional[str] = None


class EmbeddedFontRecord(BaseModel):
    """Metadata required to cleanly remove Layer D/E embedded fonts during decode."""

    font_family: str
    added_parts: List[str] = Field(default_factory=list)
    original_font_table_b64: Optional[str] = None
    original_font_table_rels_b64: Optional[str] = None
    original_doc_rels_b64: Optional[str] = None
    original_content_types_b64: Optional[str] = None


class LayerEMetadata(BaseModel):
    """Metadata for Layer E (and optional Layer D) poisoning and answer-key auditing."""

    digit_perm: Dict[str, str] = Field(default_factory=dict)
    swaps: List[Dict[str, Any]] = Field(default_factory=list)
    e1_records: List[Dict[str, Any]] = Field(default_factory=list)
    e2_records: List[Dict[str, Any]] = Field(default_factory=list)
    e3_records: List[Dict[str, Any]] = Field(default_factory=list)
    poisoned_answer_key: Dict[str, Any] = Field(default_factory=dict)
    layer_d_cipher: Dict[str, str] = Field(default_factory=dict)
    open_font_switches: Dict[str, str] = Field(default_factory=dict)


class KeyFile(BaseModel):
    """Complete deterministic keyfile enabling lossless text and formatting restoration."""

    version: str = "1.0"
    seed: int
    config: EncodeConfig
    original_sha256: str
    encoded_sha256: str
    created_at: str = Field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )
    text_map: List[TextNodeRecord] = Field(default_factory=list)
    modified_rpr_records: List[RprRecord] = Field(default_factory=list)
    embedded_fonts_added: List[EmbeddedFontRecord] = Field(default_factory=list)
    part_backups_b64: Dict[str, str] = Field(
        default_factory=dict,
        description="Base64 original bytes for auxiliary parts modified by font-switch or metadata clearing",
    )
    layer_e_metadata: LayerEMetadata = Field(default_factory=LayerEMetadata)


def save_keyfile(key: KeyFile, path: str) -> str:
    """Serialize a KeyFile to disk (supports plain JSON or .gz compressed JSON)."""
    out_path = Path(path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    payload = key.model_dump_json(indent=2).encode("utf-8")
    if out_path.suffix.lower() == ".gz":
        with gzip.open(out_path, "wb") as gz:
            gz.write(payload)
    else:
        out_path.write_bytes(payload)
    return str(out_path)


def load_keyfile(path: str) -> KeyFile:
    """Load and validate a KeyFile from disk (supports plain JSON or .gz compressed JSON)."""
    in_path = Path(path)
    if not in_path.exists():
        raise FileNotFoundError(f"Keyfile not found: {path}")
    raw = in_path.read_bytes()
    if in_path.suffix.lower() == ".gz" or raw[:2] == b"\x1f\x8b":
        raw = gzip.decompress(raw)
    return KeyFile.model_validate_json(raw.decode("utf-8"))
