"""OOXML processor tests across the 11-document regression corpus."""

from __future__ import annotations

import hashlib
import zipfile
from pathlib import Path
from typing import Dict, List

import pytest
from lxml import etree

from examshield.config import (
    EncodeConfig,
    LayerAConfig,
    LayerBConfig,
    LayerCConfig,
    LayerDConfig,
    LayerEConfig,
    PresetName,
    get_preset_config,
)
from examshield.layers.layer_a import RLO, is_rtl_text
from examshield.metrics.similarity import compute_similarity_metrics
from examshield.metrics.tokens import compute_token_metrics
from examshield.ooxml.processor import (
    DocxFormatError,
    decode_docx,
    encode_docx,
    extract_plain_text,
    inspect_docx,
)
from examshield.testing.corpus import CORPUS_BUILDERS
from examshield.testing.structural import validate_structural_integrity

W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
M_NS = "http://schemas.openxmlformats.org/officeDocument/2006/math"
XML_NS = "http://www.w3.org/XML/1998/namespace"

W_R = f"{{{W_NS}}}r"
W_RPR = f"{{{W_NS}}}rPr"
W_T = f"{{{W_NS}}}t"
M_T = f"{{{M_NS}}}t"
W_NOPROOF = f"{{{W_NS}}}noProof"
W_RFONTS = f"{{{W_NS}}}rFonts"
W_CS = f"{{{W_NS}}}cs"
W_SZCS = f"{{{W_NS}}}szCs"
XML_SPACE = f"{{{XML_NS}}}space"


def _collect_all_text_nodes(docx_path: Path) -> Dict[str, List[str]]:
    """Return {xml_part_name: [text_node_strings...]} for every w:t and m:t in the archive."""
    out: Dict[str, List[str]] = {}
    with zipfile.ZipFile(docx_path, "r") as zf:
        for name in sorted(zf.namelist()):
            if not name.startswith("word/") or not name.endswith(".xml"):
                continue
            root = etree.fromstring(zf.read(name))
            nodes = [el.text or "" for el in root.iter() if el.tag in (W_T, M_T)]
            if nodes:
                out[name] = nodes
    return out


CORPUS_FILENAMES = [name for name, _, _ in CORPUS_BUILDERS]


@pytest.mark.parametrize("filename", CORPUS_FILENAMES)
def test_corpus_inspect_encode_decode_and_structural_integrity(
    corpus_dir: Path, tmp_path: Path, filename: str
) -> None:
    """Every corpus document must inspect, encode, pass structural validation, and round-trip decode exactly."""
    src = corpus_dir / filename
    assert src.is_file()

    # 1. Inspect
    info = inspect_docx(str(src))
    assert info["paragraph_count"] > 0
    assert isinstance(info["fonts"], list)

    # 2. Encode with BALANCED preset (deterministic seed)
    cfg = get_preset_config(PresetName.BALANCED, seed=4242)
    enc_path = tmp_path / f"enc_{filename}"
    key_path = tmp_path / f"enc_{filename}.key.json"
    dec_path = tmp_path / f"dec_{filename}"

    enc_res = encode_docx(str(src), str(enc_path), cfg, key_path=str(key_path))
    assert enc_path.is_file()
    assert key_path.is_file()
    assert enc_res.runs_modified > 0
    assert enc_res.encoded_sha256 != enc_res.original_sha256

    # 3. Structural integrity (XML well-formedness, binary SHA-256, no hidden text)
    srep = validate_structural_integrity(str(src), str(enc_path), allow_added_fonts=False)
    assert srep.passed, f"Structural validation failed for {filename}: {srep.model_dump()}"

    # 4. Exact decode round-trip: decode(encode(x)) == x for EVERY text node
    dec_res = decode_docx(str(enc_path), str(key_path), str(dec_path))
    assert dec_path.is_file()
    assert dec_res.verified_hash_match is True
    assert dec_res.restored_text_nodes > 0

    orig_nodes = _collect_all_text_nodes(src)
    dec_nodes = _collect_all_text_nodes(dec_path)
    assert orig_nodes == dec_nodes, f"Decode round-trip mismatch in {filename}"


def test_binary_media_byte_identical(corpus_dir: Path, tmp_path: Path) -> None:
    """Embedded PNG images in word/media/* must remain byte-for-byte identical after encoding."""
    src = corpus_dir / "05_textboxes_and_images.docx"
    enc_path = tmp_path / "05_enc.docx"
    cfg = get_preset_config(PresetName.BALANCED, seed=101)
    encode_docx(str(src), str(enc_path), cfg)

    with zipfile.ZipFile(src, "r") as z_orig, zipfile.ZipFile(enc_path, "r") as z_enc:
        media_orig = [n for n in z_orig.namelist() if n.startswith("word/media/")]
        assert len(media_orig) >= 1
        for m in media_orig:
            assert hashlib.sha256(z_orig.read(m)).hexdigest() == hashlib.sha256(z_enc.read(m)).hexdigest()


def test_monospace_consolas_code_block_excluded_by_default(corpus_dir: Path, tmp_path: Path) -> None:
    """Code blocks in Consolas / Code style must remain untouched and copyable by default."""
    src = corpus_dir / "07_code_block_consolas.docx"
    enc_path = tmp_path / "07_enc.docx"
    cfg = get_preset_config(PresetName.BALANCED, seed=77)

    res = encode_docx(str(src), str(enc_path), cfg)
    assert res.skipped_excluded_runs > 0

    enc_text = extract_plain_text(str(enc_path))
    # Exact C code and shell commands must remain completely intact
    assert "#include <pthread.h>" in enc_text
    assert "static volatile int counter = 0;" in enc_text
    assert "gcc -O2 -pthread race_demo.c -o race_demo" in enc_text


def test_rtl_arabic_runs_skipped(corpus_dir: Path, tmp_path: Path) -> None:
    """Arabic RTL runs must be skipped while English prose is encoded."""
    src = corpus_dir / "08_mixed_arabic_english.docx"
    enc_path = tmp_path / "08_enc.docx"
    cfg = get_preset_config(PresetName.BALANCED, seed=88)

    res = encode_docx(str(src), str(enc_path), cfg)
    assert res.skipped_rtl_runs > 0

    orig_nodes = _collect_all_text_nodes(src)["word/document.xml"]
    enc_nodes = _collect_all_text_nodes(enc_path)["word/document.xml"]
    orig_rtl = [t for t in orig_nodes if is_rtl_text(t)]
    enc_rtl = [t for t in enc_nodes if is_rtl_text(t)]
    assert len(orig_rtl) > 0
    assert orig_rtl == enc_rtl


def test_noproof_bidi_cs_sync_and_xml_space_preserve(corpus_dir: Path, tmp_path: Path) -> None:
    """Encoded Layer A runs must have w:noProof, synced w:rFonts/@w:cs & w:szCs, and xml:space='preserve'."""
    src = corpus_dir / "01_basic_exam_calibri.docx"
    enc_path = tmp_path / "01_enc.docx"
    cfg = get_preset_config(PresetName.BALANCED, seed=55)
    encode_docx(str(src), str(enc_path), cfg)

    with zipfile.ZipFile(enc_path, "r") as zf:
        root = etree.fromstring(zf.read("word/document.xml"))

    layer_a_runs = 0
    for run in root.iter(W_R):
        t_elems = run.findall(W_T)
        run_text = "".join(t.text or "" for t in t_elems)
        if RLO in run_text:
            layer_a_runs += 1
            rpr = run.find(W_RPR)
            assert rpr is not None
            assert rpr.find(W_NOPROOF) is not None, "Missing w:noProof on encoded run"
            rfonts = rpr.find(W_RFONTS)
            assert rfonts is not None and rfonts.get(W_CS), "Missing w:rFonts/@w:cs on Layer A run"
            assert rpr.find(W_SZCS) is not None, "Missing w:szCs on Layer A run"
            for t in t_elems:
                if RLO in (t.text or ""):
                    assert t.get(XML_SPACE) == "preserve", "Missing xml:space='preserve' on modified w:t"

    assert layer_a_runs > 0


def test_encrypted_and_legacy_doc_rejected(tmp_path: Path) -> None:
    """Encrypted OLE2 .docx and legacy binary .doc files must raise DocxFormatError."""
    ole2_file = tmp_path / "encrypted.docx"
    ole2_file.write_bytes(b"\xD0\xCF\x11\xE0\xA1\xB1\x1A\xE1" + b"\x00" * 512)

    with pytest.raises(DocxFormatError):
        inspect_docx(str(ole2_file))

    with pytest.raises(DocxFormatError):
        encode_docx(str(ole2_file), str(tmp_path / "out.docx"), get_preset_config(PresetName.BALANCED))


def test_independent_layer_toggles_and_intensity_scaling(corpus_dir: Path, tmp_path: Path) -> None:
    """Each layer (A, B, C) works independently and higher intensity measurably affects metrics."""
    src = corpus_dir / "01_basic_exam_calibri.docx"
    orig_text = extract_plain_text(str(src))

    # Layer A only
    cfg_a = EncodeConfig(
        preset=PresetName.CUSTOM,
        seed=10,
        layer_a=LayerAConfig(enabled=True, intensity=1.0),
        layer_b=LayerBConfig(enabled=False),
        layer_c=LayerCConfig(enabled=False),
        layer_d=LayerDConfig(enabled=False),
        layer_e=LayerEConfig(enabled=False),
    )
    out_a = tmp_path / "a_only.docx"
    encode_docx(str(src), str(out_a), cfg_a)
    text_a = extract_plain_text(str(out_a))
    assert RLO in text_a
    assert compute_similarity_metrics(orig_text, text_a)["exact_match_rate"] < 0.5

    # Layer B only: low vs high intensity -> measurable token bloat increase
    cfg_b_low = EncodeConfig(
        preset=PresetName.CUSTOM,
        seed=10,
        layer_a=LayerAConfig(enabled=False),
        layer_b=LayerBConfig(enabled=True, intensity=0.2, selectors_per_letter=1),
        layer_c=LayerCConfig(enabled=False),
    )
    cfg_b_high = EncodeConfig(
        preset=PresetName.CUSTOM,
        seed=10,
        layer_a=LayerAConfig(enabled=False),
        layer_b=LayerBConfig(enabled=True, intensity=1.0, selectors_per_letter=4),
        layer_c=LayerCConfig(enabled=False),
    )
    out_b_low = tmp_path / "b_low.docx"
    out_b_high = tmp_path / "b_high.docx"
    encode_docx(str(src), str(out_b_low), cfg_b_low)
    encode_docx(str(src), str(out_b_high), cfg_b_high)

    tok_low = compute_token_metrics(orig_text, extract_plain_text(str(out_b_low)))
    tok_high = compute_token_metrics(orig_text, extract_plain_text(str(out_b_high)))
    assert tok_high["cl100k_bloat"] > tok_low["cl100k_bloat"] > 1.0

    # Layer C only (Search-Proof)
    cfg_c = get_preset_config(PresetName.SEARCH_PROOF, seed=10)
    out_c = tmp_path / "c_only.docx"
    encode_docx(str(src), str(out_c), cfg_c)
    text_c = extract_plain_text(str(out_c))
    assert RLO not in text_c
    assert compute_similarity_metrics(orig_text, text_c)["exact_match_rate"] < 0.6
