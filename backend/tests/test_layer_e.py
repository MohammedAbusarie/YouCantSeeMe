"""Tests for Layer E (E1 number substitution, E2 GSUB word swaps, and open-font enforcement)."""

from __future__ import annotations

import zipfile
from pathlib import Path
from typing import Tuple

import pytest
from fontTools.ttLib import TTFont

from blindeyes.config import (
    EncodeConfig,
    LayerAConfig,
    LayerBConfig,
    LayerCConfig,
    LayerDConfig,
    LayerEConfig,
    PresetName,
    WordSwapPair,
)
from blindeyes.fonts.embedder import (
    build_composite_variant_font,
    build_digit_variant_font,
    build_letter_cipher_font,
    build_word_swap_font,
)
from blindeyes.fonts.inspector import FontInspector
from blindeyes.layers.layer_e import (
    SubstitutionMap,
    apply_e1_numbers,
    detect_word_swap_candidates,
    find_e2_candidates,
    generate_digit_permutation,
    split_text_for_e1_digits,
    split_text_for_e2_swaps,
)
from blindeyes.ooxml.processor import decode_docx, encode_docx, extract_plain_text
from blindeyes.testing.parsers import extract_pdf_pymupdf
from blindeyes.testing.structural import validate_structural_integrity
from blindeyes.testing.visual_diff import compare_documents_visually, find_libreoffice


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


def _find_any_base_font(inspector: FontInspector) -> Tuple[str, str]:
    """Return ``(family, path)`` for any usable base font, Times New Roman first."""
    for family in (
        "Times New Roman",
        "Times",
        "Calibri",
        "Arial",
        "Cambria",
        "Carlito",
        "Liberation Serif",
        "Liberation Sans",
        "Caladea",
        "DejaVu Serif",
        "DejaVu Sans",
    ):
        path = inspector.get_font_path(family)
        if path:
            return family, path
    pytest.skip("No usable TrueType base font installed on this system")


def _retarget_document_font(src: Path, dst: Path, family: str) -> None:
    """Rewrite every font reference in ``src`` to ``family`` (corpus docs ship Carlito)."""
    with zipfile.ZipFile(src) as zin:
        items = [(info, zin.read(info.filename)) for info in zin.infolist()]
    with zipfile.ZipFile(dst, "w", zipfile.ZIP_DEFLATED) as zout:
        for info, data in items:
            if info.filename.endswith((".xml", ".rels")):
                text = data.decode("utf-8", errors="ignore")
                if "Carlito" in text or "Calibri" in text:
                    text = text.replace("Carlito", family).replace("Calibri", family)
                    data = text.encode("utf-8")
            zout.writestr(info, data)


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

        # Protected patterns must NOT be substituted; standalone numbers & arithmetic MUST be substituted
        text = (
            "Q1. On July 10, 2026 (2026/07/10, Page 3 of 10), process P1 has burst 14 ms. "
            "Compute 12 + 8 for 256 MB."
        )
        ak = SubstitutionMap(digit_perm=perm)
        segs = split_text_for_e1_digits(text, perm, answer_key=ak, location="p[0]")
        substituted_text = "".join(s for s, _ in segs)

        # Skipped patterns stay intact
        assert "Q1." in substituted_text
        assert "July 10, 2026" in substituted_text
        assert "2026/07/10" in substituted_text
        assert "Page 3 of 10" in substituted_text
        assert "P1" in substituted_text

        # Leading list label skipped
        list_segs = split_text_for_e1_digits("1) Calculate 45 ms turnaround", perm)
        list_out = "".join(s for s, _ in list_segs)
        assert list_out.startswith("1) ")
        assert "45" not in list_out

        # Eligible numbers substituted & recorded in answer key
        orig_vals = [r.original_value for r in ak.value_records]
        assert "14" in orig_vals
        assert "12" in orig_vals
        assert "8" in orig_vals
        assert "256" in orig_vals

        # Arithmetic expression evaluated in substituted answer key
        assert len(ak.arithmetic_evals) == 1
        arith = ak.arithmetic_evals[0]
        assert arith.original_expr == "12 + 8"
        assert arith.original_result == "20"
        assert arith.substituted_expr != arith.original_expr
        assert arith.substituted_result != ""

        # Direct adapter check
        out2, recs = apply_e1_numbers("Compute 12 + 8 = ?", perm, location="p[1]")
        assert out2 != "Compute 12 + 8 = ?"
        assert any(r.get("type") == "arithmetic" and r.get("true_answer") == "20" for r in recs)

    def test_build_digit_variant_font_valid_ttf_fstype_zero(
        self, font_inspector: FontInspector, tmp_path: Path
    ) -> None:
        base_font = _find_open_font(font_inspector)
        perm = generate_digit_permutation(777)
        out_ttf = tmp_path / "esnum_test.ttf"

        build_digit_variant_font(base_font, "ESNum_test0001", perm, str(out_ttf))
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
        self, corpus_dir: Path, tmp_path: Path, font_inspector: FontInspector
    ) -> None:
        """Full E1 pipeline: embed .odttf, visual SSIM >= 0.999, PDF variant, decode."""
        base_family, _ = _find_any_base_font(font_inspector)
        src_in = corpus_dir / "11_open_font_layer_e.docx"
        src = tmp_path / "11_base.docx"
        _retarget_document_font(src_in, src, base_family)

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
                e1_number_substitution=True,
                e2_word_swaps=False,
                e3_letter_cipher=False,
                preserve_font_identity=True,
            ),
        )

        res = encode_docx(str(src), str(enc_path), cfg, key_path=str(key_path))
        assert enc_path.is_file()
        assert key_path.is_file()
        assert len(res.embedded_fonts) >= 1
        assert res.substitution_map["summary"]["numbers_substituted"] > 0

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

            # PDF text extraction must yield substituted numbers rather than true numbers
            orig_pdf_text = extract_pdf_pymupdf(vrep.original_pdf_path)
            enc_pdf_text = extract_pdf_pymupdf(vrep.encoded_pdf_path)
            assert "2048" in orig_pdf_text
            assert "2048" not in enc_pdf_text  # substituted in PDF text layer!

        # Decode must restore true values and remove variant fonts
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
            WordSwapPair(original="preemptive", substituted="non-preemptive", enabled=True),
            WordSwapPair(original="safe", substituted="unsafe", enabled=True),
            WordSwapPair(original="FCFS", substituted="SJF", enabled=True),
        ]
        segs, concrete = split_text_for_e2_swaps(
            "Preemptive FCFS scheduling keeps the state safe.", approved
        )
        substituted_text = "".join(s for s, _ in segs)
        assert "Non-preemptive" in substituted_text
        assert "SJF" in substituted_text
        assert "unsafe" in substituted_text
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
# Proprietary Font Support (Times New Roman & friends)
# ===========================================================================


class TestProprietaryFontSupport:
    """The old open-license gate is gone: proprietary faces build like any other."""

    def test_proprietary_fonts_build_with_full_metric_fidelity(
        self, font_inspector: FontInspector, tmp_path: Path
    ) -> None:
        prop_font = _find_proprietary_font(font_inspector)
        with TTFont(prop_font) as orig:
            orig_cmap = orig.getBestCmap()
            orig_names = {
                nid: (orig["name"].getDebugName(nid) or "") for nid in (1, 2, 4, 6)
            }
            has_gsub_features = (
                sorted({r.FeatureTag for r in orig["GSUB"].table.FeatureList.FeatureRecord})
                if "GSUB" in orig
                else []
            )

        perm = generate_digit_permutation(1)
        cipher = {"a": "q", "e": "m", "i": "k", "o": "w", "t": "x"}
        out_ttf = tmp_path / "prop_composite.ttf"

        build_digit_variant_font(
            prop_font, "ESNum_prop", perm, str(tmp_path / "prop_e1.ttf"), preserve_family_name=True
        )
        build_letter_cipher_font(
            prop_font, "ESCip_prop", cipher, str(tmp_path / "prop_e3.ttf"), preserve_family_name=True
        )
        build_word_swap_font(
            prop_font,
            "ESLig_prop",
            [("safe", "unsafe")],
            str(tmp_path / "prop_e2.ttf"),
            preserve_family_name=True,
        )

        # The composite face carries digits + cipher + GSUB swaps at once.
        build_composite_variant_font(
            prop_font,
            "ESAll_prop",
            str(out_ttf),
            digit_perm=perm,
            char_map=cipher,
            swaps=[("safe", "unsafe"), ("Safe", "Unsafe")],
            preserve_family_name=True,
            ps_name="TimesNewRomanPSMT",
        )

        for path in (
            tmp_path / "prop_e1.ttf",
            tmp_path / "prop_e3.ttf",
            tmp_path / "prop_e2.ttf",
            out_ttf,
        ):
            assert path.is_file() and path.stat().st_size > 0
            with TTFont(str(path)) as built:
                # Embedding restrictions removed, license records stripped
                assert built["OS/2"].fsType == 0
                assert not any(rec.nameID in (13, 14) for rec in built["name"].names)

        with TTFont(str(out_ttf)) as font:
            cmap = font.getBestCmap()
            assert cmap is not None
            # Cipher: stored letter resolves to the true glyph (identical outlines + metrics)
            for true_ch, stored_ch in cipher.items():
                assert font.getGlyphID(cmap[ord(stored_ch)]) == TTFont(prop_font).getGlyphID(
                    orig_cmap[ord(true_ch)]
                )
            for true_d, stored_d in perm.items():
                assert font.getGlyphID(cmap[ord(stored_d)]) == TTFont(prop_font).getGlyphID(
                    orig_cmap[ord(true_d)]
                )

            # Family identity preserved (Times New Roman still says Times New Roman)
            assert (font["name"].getDebugName(1) or "") == orig_names[1]
            # PostScript identity can be pinned for PDF font inspectors
            assert (font["name"].getDebugName(6) or "") == "TimesNewRomanPSMT"

            # Existing GSUB features survive the merge
            if has_gsub_features:
                merged = {r.FeatureTag for r in font["GSUB"].table.FeatureList.FeatureRecord}
                assert set(has_gsub_features).issubset(merged)
            assert any(l.LookupType == 4 for l in font["GSUB"].table.LookupList.Lookup)

    def test_alias_identity_keeps_pdf_ps_name(
        self, font_inspector: FontInspector, tmp_path: Path
    ) -> None:
        prop_font = _find_proprietary_font(font_inspector)
        out_ttf = tmp_path / "prop_alias.ttf"
        build_letter_cipher_font(
            prop_font,
            "Times New Roman PS",
            {"a": "q"},
            str(out_ttf),
            ps_name="TimesNewRomanPSMT",
            full_name="Times New Roman",
        )
        with TTFont(str(out_ttf)) as font:
            assert (font["name"].getDebugName(1) or "") == "Times New Roman PS"
            assert (font["name"].getDebugName(4) or "") == "Times New Roman"
            assert (font["name"].getDebugName(6) or "") == "TimesNewRomanPSMT"
            assert font["OS/2"].fsType == 0


# ===========================================================================
# Native Typeface Identity (the manuscript keeps its own font)
# ===========================================================================


class TestNativeFontIdentity:
    def test_alias_never_collides_with_an_installed_family(
        self, font_inspector: FontInspector, tmp_path: Path
    ) -> None:
        from blindeyes.ooxml.processor import _VariantFontManager

        mgr = _VariantFontManager(
            font_inspector, {}, str(tmp_path), [], config=LayerEConfig(enabled=True)
        )
        alias = mgr._alias_for("Times New Roman")
        assert alias
        # Word fuzzy-matches "Times New Roman PS"/"...X" onto the installed face and then
        # lays the page out with that face's metrics, so the alias must share no prefix.
        assert not alias.lower().startswith("times new roman")
        assert "new roman" not in alias.lower()
        assert not font_inspector.is_font_available(alias)
        # Stable per family, distinct across families
        assert mgr._alias_for("Times New Roman") == alias
        assert mgr._alias_for("Arial") != alias

    def test_layer_d_on_native_typeface_embeds_aliased_clone(
        self, corpus_dir: Path, tmp_path: Path, font_inspector: FontInspector
    ) -> None:
        base_family, _ = _find_any_base_font(font_inspector)
        src_in = corpus_dir / "11_open_font_layer_e.docx"
        src = tmp_path / "native_base.docx"
        _retarget_document_font(src_in, src, base_family)

        enc = tmp_path / "native_encoded.docx"
        key_path = tmp_path / "native.key.json"
        dec = tmp_path / "native_decoded.docx"
        cfg = EncodeConfig(
            preset=PresetName.CUSTOM,
            seed=4242,
            layer_a=LayerAConfig(enabled=False),
            layer_b=LayerBConfig(enabled=False),
            layer_c=LayerCConfig(enabled=False, enable_homoglyphs=False, enable_zero_width=False),
            layer_d=LayerDConfig(enabled=True, acknowledge_non_extractable=True, intensity=1.0),
            layer_e=LayerEConfig(enabled=False, preserve_font_identity=True),
        )
        res = encode_docx(str(src), str(enc), cfg, key_path=str(key_path))

        assert res.embedded_fonts, "no variant font embedded"
        alias = res.embedded_fonts[0]
        assert res.layer_stats["layer_d"]["runs_touched"] > 0

        with zipfile.ZipFile(enc) as zf:
            font_table = zf.read("word/fontTable.xml").decode("utf-8")
            document = zf.read("word/document.xml").decode("utf-8")
            assert [n for n in zf.namelist() if n.endswith(".odttf")], "no .odttf part written"
            assert f'w:name="{alias}"' in font_table
            assert "embedRegular" in font_table or "embedBold" in font_table
            assert f'w:ascii="{alias}"' in document
            assert "noProof" in document

        # Machine view differs, decode restores it exactly
        assert extract_plain_text(str(enc)) != extract_plain_text(str(src))
        dec_res = decode_docx(str(enc), str(key_path), str(dec))
        assert dec_res.verified_hash_match is True
        assert extract_plain_text(str(dec)) == extract_plain_text(str(src))


# ===========================================================================
# Study profile: blind_eagle
# ===========================================================================


class TestBlindEagleProfile:
    def test_preset_wiring(self) -> None:
        from blindeyes.config import PresetName, get_output_suffix, get_preset_config

        full = get_preset_config(PresetName.BLIND_EAGLE, seed=11)
        assert full.layer_d.enabled and full.layer_d.intensity == 1.0
        assert full.layer_d.acknowledge_non_extractable is True
        assert not full.layer_a.enabled and not full.layer_b.enabled and not full.layer_c.enabled
        assert full.layer_e.enabled is False
        assert full.layer_e.preserve_font_identity is True
        assert get_output_suffix(full) == "_blind_eagle"

        targeted = get_preset_config(PresetName.BLIND_EAGLE_TARGETED, seed=11)
        assert targeted.scope.target_only_highlighted is True
        assert targeted.scope.target_expand_chars == 250
        assert get_output_suffix(targeted) == "_blind_eagle_targeted"

    def test_alias_stays_font_like_and_collision_free(
        self, font_inspector: FontInspector, tmp_path: Path
    ) -> None:
        from blindeyes.ooxml.processor import _VariantFontManager

        mgr = _VariantFontManager(font_inspector, {}, str(tmp_path), [], config=LayerEConfig(enabled=True))
        alias = mgr._alias_for("Times New Roman")
        assert alias.endswith("Std") or alias.startswith("TNR")
        assert not alias.lower().startswith("times new roman")
