"""Tests for Layer E (E1 number poisoning, E2 GSUB word swaps, and open-font enforcement)."""

from __future__ import annotations

import zipfile
from pathlib import Path

import pytest
from fontTools.ttLib import TTFont

from examshield.config import (
    EncodeConfig,
    LayerAConfig,
    LayerBConfig,
    LayerCConfig,
    LayerDConfig,
    LayerEConfig,
    PresetName,
    WordSwapPair,
)
from examshield.fonts.embedder import (
    build_digit_poison_font,
    build_letter_cipher_font,
    build_word_swap_font,
)
from examshield.fonts.inspector import FontInspector
from examshield.layers.layer_e import (
    PoisonedAnswerKey,
    apply_e1_numbers,
    detect_word_swap_candidates,
    find_e2_candidates,
    generate_digit_permutation,
    split_text_for_e1_digits,
    split_text_for_e2_swaps,
)
from examshield.ooxml.processor import decode_docx, encode_docx, extract_plain_text
from examshield.testing.parsers import extract_pdf_pymupdf
from examshield.testing.structural import validate_structural_integrity
from examshield.testing.visual_diff import compare_documents_visually, find_libreoffice


def _find_open_font(inspector: FontInspector) -> str:
    for family in ("Carlito", "Liberation Sans", "Liberation Serif", "Caladea", "DejaVu Sans", "DejaVu Serif"):
        path = inspector.get_font_path(family)
        if path:
            return path
    pytest.skip("No open-licensed font (Carlito/Liberation/Caladea/DejaVu) installed on this system")


def _find_proprietary_font(inspector: FontInspector) -> str:
    for family in ("Calibri", "Times New Roman", "Arial", "Cambria"):
        path = inspector.get_font_path(family)
        if path:
            return path
    pytest.skip("No proprietary Windows font (Calibri/Times New Roman/Arial/Cambria) installed on this system")


# ===========================================================================
# E1 Unit & Font Tests
# ===========================================================================


class TestLayerE1:
    def test_digit_derangement_and_protected_patterns(self) -> None:
        perm = generate_digit_permutation(2026)
        assert len(perm) == 10
        assert set(perm.keys()) == set("0123456789")
        assert set(perm.values()) == set("0123456789")
        for d, mapped in perm.items():
            assert d != mapped, f"Digit {d} mapped to itself!"

        # Deterministic
        assert generate_digit_permutation(2026) == perm

        # Protected patterns must NOT be poisoned; standalone numbers & arithmetic MUST be poisoned
        text = (
            "Q1. On July 10, 2026 (2026/07/10, Page 3 of 10), process P1 has burst 14 ms. "
            "Compute 12 + 8 for 256 MB."
        )
        ak = PoisonedAnswerKey(digit_perm=perm)
        segs = split_text_for_e1_digits(text, perm, answer_key=ak, location="p[0]")
        poisoned_text = "".join(s for s, _ in segs)

        # Skipped patterns stay intact
        assert "Q1." in poisoned_text
        assert "July 10, 2026" in poisoned_text
        assert "2026/07/10" in poisoned_text
        assert "Page 3 of 10" in poisoned_text
        assert "P1" in poisoned_text

        # Leading list label skipped
        list_segs = split_text_for_e1_digits("1) Calculate 45 ms turnaround", perm)
        list_out = "".join(s for s, _ in list_segs)
        assert list_out.startswith("1) ")
        assert "45" not in list_out

        # Eligible numbers poisoned & recorded in answer key
        orig_vals = [r.original_value for r in ak.value_records]
        assert "14" in orig_vals
        assert "12" in orig_vals
        assert "8" in orig_vals
        assert "256" in orig_vals

        # Arithmetic expression evaluated in poisoned answer key
        assert len(ak.arithmetic_evals) == 1
        arith = ak.arithmetic_evals[0]
        assert arith.original_expr == "12 + 8"
        assert arith.original_result == "20"
        assert arith.poisoned_expr != arith.original_expr
        assert arith.poisoned_result != ""

        # Direct adapter check
        out2, recs = apply_e1_numbers("Compute 12 + 8 = ?", perm, location="p[1]")
        assert out2 != "Compute 12 + 8 = ?"
        assert any(r.get("type") == "arithmetic" and r.get("true_answer") == "20" for r in recs)

    def test_build_digit_poison_font_valid_ttf_fstype_zero(
        self, font_inspector: FontInspector, tmp_path: Path
    ) -> None:
        base_font = _find_open_font(font_inspector)
        perm = generate_digit_permutation(777)
        out_ttf = tmp_path / "esnum_test.ttf"

        build_digit_poison_font(base_font, "ESNum_test0001", perm, str(out_ttf))
        assert out_ttf.is_file()

        with TTFont(str(out_ttf)) as font:
            assert font["OS/2"].fsType == 0
            cmap = font.getBestCmap()
            assert cmap is not None
            # Verify remapping by Glyph ID (robust across both post format 2.0 and 3.0 fonts)
            with TTFont(base_font) as orig_font:
                orig_cmap = orig_font.getBestCmap()
                for true_d, stored_d in perm.items():
                    assert font.getGlyphID(cmap[ord(stored_d)]) == orig_font.getGlyphID(
                        orig_cmap[ord(true_d)]
                    )

    def test_e1_end_to_end_docx_visual_ssim_pdf_and_decode(
        self, corpus_dir: Path, tmp_path: Path
    ) -> None:
        """Full E1 pipeline on 11_open_font_layer_e.docx: embed .odttf, visual SSIM >= 0.999, PDF poison, decode."""
        src = corpus_dir / "11_open_font_layer_e.docx"
        enc_path = tmp_path / "11_e1_encoded.docx"
        key_path = tmp_path / "11_e1_encoded.key.json"
        dec_path = tmp_path / "11_e1_decoded.docx"

        cfg = EncodeConfig(
            preset=PresetName.CUSTOM,
            seed=2026,
            layer_a=LayerAConfig(enabled=False),
            layer_b=LayerBConfig(enabled=False),
            layer_c=LayerCConfig(enabled=False),
            layer_d=LayerDConfig(enabled=False),
            layer_e=LayerEConfig(
                enabled=True,
                e1_number_poisoning=True,
                e2_word_swaps=False,
                e3_letter_cipher=False,
                switch_to_open_font=True,
            ),
        )

        res = encode_docx(str(src), str(enc_path), cfg, key_path=str(key_path))
        assert enc_path.is_file()
        assert key_path.is_file()
        assert len(res.embedded_fonts) >= 1
        assert res.poisoned_answer_key["summary"]["numbers_poisoned"] > 0

        # Verify .odttf embedded inside archive
        with zipfile.ZipFile(enc_path, "r") as zf:
            odttf_parts = [n for n in zf.namelist() if n.startswith("word/fonts/") and n.endswith(".odttf")]
            assert len(odttf_parts) >= 1
            assert "embedTrueTypeFonts" in zf.read("word/settings.xml").decode("utf-8", errors="ignore")

        # Structural check with allow_added_fonts=True
        srep = validate_structural_integrity(str(src), str(enc_path), allow_added_fonts=True)
        assert srep.passed, f"Structural validation failed for Layer E1: {srep.model_dump()}"

        # Visual fidelity + PDF extraction (requires LibreOffice)
        if find_libreoffice() is not None:
            vrep = compare_documents_visually(
                str(src),
                str(enc_path),
                str(tmp_path / "vdiff_e1"),
                dpi=150,
                ssim_threshold=0.999,
                engine="libreoffice",
            )
            assert vrep.page_count_match is True
            assert vrep.min_ssim >= 0.999, f"Expected SSIM >= 0.999 for Layer E1, got {vrep.min_ssim}"

            # PDF text extraction must yield poisoned numbers rather than true numbers
            orig_pdf_text = extract_pdf_pymupdf(vrep.original_pdf_path)
            enc_pdf_text = extract_pdf_pymupdf(vrep.encoded_pdf_path)
            assert "2048" in orig_pdf_text
            assert "2048" not in enc_pdf_text  # poisoned in PDF text layer!

        # Decode must restore true values and remove poison fonts
        dec_res = decode_docx(str(enc_path), str(key_path), str(dec_path))
        assert dec_res.verified_hash_match is True
        assert len(dec_res.removed_embedded_fonts) >= 1
        assert extract_plain_text(str(dec_path)) == extract_plain_text(str(src))

        with zipfile.ZipFile(dec_path, "r") as zf:
            leftover_odttf = [n for n in zf.namelist() if n.startswith("word/fonts/") and n.endswith(".odttf")]
            assert leftover_odttf == []


# ===========================================================================
# E2 Word Swap & GSUB Ligature Font Tests
# ===========================================================================


class TestLayerE2:
    def test_candidate_detection_and_gsub_font_generation(
        self, font_inspector: FontInspector, tmp_path: Path
    ) -> None:
        sample_paras = [
            "Compare preemptive SJF with FCFS scheduling.",
            "Determine whether the state is safe and free from deadlock.",
        ]
        cands = detect_word_swap_candidates(sample_paras)
        found_words = {c.original.lower() for c in cands}
        assert {"preemptive", "sjf", "fcfs", "safe", "deadlock"}.issubset(found_words)

        flat_cands = find_e2_candidates(" ".join(sample_paras))
        assert len(flat_cands) >= 5

        approved = [
            WordSwapPair(original="preemptive", poisoned="non-preemptive", enabled=True),
            WordSwapPair(original="safe", poisoned="unsafe", enabled=True),
            WordSwapPair(original="FCFS", poisoned="SJF", enabled=True),
        ]
        segs, concrete = split_text_for_e2_swaps(
            "Preemptive FCFS scheduling keeps the state safe.", approved
        )
        poisoned_text = "".join(s for s, _ in segs)
        assert "Non-preemptive" in poisoned_text
        assert "SJF" in poisoned_text
        assert "unsafe" in poisoned_text
        assert len(concrete) == 3

        # Build GSUB ligature font
        base_font = _find_open_font(font_inspector)
        out_ttf = tmp_path / "eslig_test.ttf"
        build_word_swap_font(base_font, "ESLig_test0001", concrete, str(out_ttf))
        assert out_ttf.is_file()

        with TTFont(base_font) as orig_font:
            orig_glyph_count = len(orig_font.getGlyphOrder())

        with TTFont(str(out_ttf)) as font:
            assert font["OS/2"].fsType == 0
            assert "GSUB" in font
            feat_tags = {
                rec.FeatureTag for rec in font["GSUB"].table.FeatureList.FeatureRecord
            }
            assert "rlig" in feat_tags or "liga" in feat_tags
            # Intermediate swap glyphs added (works for both post format 2.0 and 3.0)
            assert len(font.getGlyphOrder()) >= orig_glyph_count + len(concrete)


# ===========================================================================
# Proprietary Font Rejection Tests
# ===========================================================================


class TestProprietaryFontRejection:
    def test_proprietary_fonts_rejected_by_embedder(
        self, font_inspector: FontInspector, tmp_path: Path
    ) -> None:
        prop_font = _find_proprietary_font(font_inspector)
        perm = generate_digit_permutation(1)

        with pytest.raises(ValueError, match="non-open-licensed"):
            build_digit_poison_font(prop_font, "ESNum_bad", perm, str(tmp_path / "bad_e1.ttf"))

        with pytest.raises(ValueError, match="non-open-licensed"):
            build_word_swap_font(
                prop_font, "ESLig_bad", [("safe", "unsafe")], str(tmp_path / "bad_e2.ttf")
            )

        with pytest.raises(ValueError, match="non-open-licensed"):
            build_letter_cipher_font(
                prop_font, "ESCip_bad", {"a": "b", "b": "a"}, str(tmp_path / "bad_d.ttf")
            )
