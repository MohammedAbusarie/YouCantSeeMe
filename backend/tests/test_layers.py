"""Unit tests for Blind Eyes encoding layers A, B, C, and D."""

from __future__ import annotations

import random

import pytest

from blindeyes.config import BidiMode, LayerAConfig, LayerBConfig, LayerCConfig, LayerDConfig
from blindeyes.fonts.confusables import FORBIDDEN_ZERO_WIDTH, SAFE_ZERO_WIDTH
from blindeyes.fonts.inspector import FontInspector
from blindeyes.layers.layer_a import (
    LRI,
    LRM,
    LRO,
    PDF,
    PDI,
    RLI,
    RLO,
    apply_layer_a,
    is_rtl_text,
)
from blindeyes.layers.layer_b import LayerBBudget, apply_layer_b
from blindeyes.layers.layer_c import apply_layer_c
from blindeyes.layers.layer_d import (
    apply_cipher_to_text,
    apply_layer_d,
    build_layer_d_plan,
    create_layer_d_cipher,
    generate_letter_cipher,
    should_cipher_word,
)
from blindeyes.metrics.tokens import compute_token_metrics


# ===========================================================================
# Layer A: Bidi Reordering
# ===========================================================================


class TestLayerA:
    def test_nested_and_whole_modes_with_lrm_guards(self) -> None:
        text = "Operating systems scheduler prevents deadlock"

        cfg_whole = LayerAConfig(
            enabled=True, intensity=1.0, chunk_mode="whole", bidi_mode=BidiMode.OVERRIDES
        )
        out_whole = apply_layer_a(text, cfg_whole, random.Random(42))
        assert out_whole != text
        assert RLO in out_whole and PDF in out_whole
        # Every RLO..PDF span is guarded with LRM on both sides
        assert f"{LRM}{RLO}" in out_whole
        assert f"{PDF}{LRM}" in out_whole
        # Whole mode should not emit nested LRO inside RLO
        assert LRO not in out_whole

        cfg_nested = LayerAConfig(
            enabled=True, intensity=1.0, chunk_mode="nested", bidi_mode=BidiMode.OVERRIDES
        )
        out_nested = apply_layer_a(text, cfg_nested, random.Random(42))
        assert out_nested != text
        assert f"{LRM}{RLO}" in out_nested
        assert f"{PDF}{LRM}" in out_nested
        assert LRO in out_nested  # nested chunks alternate LRO

        cfg_iso = LayerAConfig(
            enabled=True, intensity=1.0, chunk_mode="nested", bidi_mode=BidiMode.ISOLATES
        )
        out_iso = apply_layer_a(text, cfg_iso, random.Random(42))
        assert f"{LRM}{RLI}" in out_iso
        assert LRI in out_iso and PDI in out_iso

    def test_rtl_arabic_and_hebrew_skipped(self) -> None:
        arabic = "اشرح الفرق بين الجدولة الاستباقية والجدولة غير الاستباقية"
        hebrew = "מערכות הפעלה ותזמון תהליכים"
        assert is_rtl_text(arabic)
        assert is_rtl_text(hebrew)

        cfg = LayerAConfig(enabled=True, intensity=1.0, chunk_mode="nested")
        assert apply_layer_a(arabic, cfg, random.Random(1)) == arabic
        assert apply_layer_a(hebrew, cfg, random.Random(1)) == hebrew

    def test_urls_emails_and_numbers_skipped(self) -> None:
        text = "Visit https://example.edu/exam1 or email prof@university.edu for 120ms and x250 values"
        cfg = LayerAConfig(enabled=True, intensity=1.0, chunk_mode="nested", min_word_length=3)
        out = apply_layer_a(text, cfg, random.Random(7))

        assert "https://example.edu/exam1" in out
        assert "prof@university.edu" in out
        assert "120ms" in out
        assert "x250" in out
        # Normal prose words like "Visit" or "values" should be reordered
        assert RLO in out

    def test_ligature_and_kerning_boundaries_respected(self) -> None:
        # 'fi' ligature and ('A', 'V') kerning pair must never be broken or reversed
        ligs = {"fi", "fl", "ffi"}
        kerns = {("A", "V"), ("T", "o"), ("W", "a")}

        cfg = LayerAConfig(enabled=True, intensity=1.0, chunk_mode="nested", min_word_length=2)
        out = apply_layer_a("efficient AVOID Total Wave", cfg, random.Random(99), ligature_pairs=ligs, kerning_pairs=kerns)

        # In every emitted string, 'fi', 'AV', 'To', 'Wa' must stay intact in forward order
        assert "fi" in out
        assert "AV" in out
        assert "To" in out
        assert "Wa" in out
        # Never reversed as 'VA' from 'AV' inside AVOID
        assert "VA" not in out

    def test_inner_transform_embedded_inside_chunks(self) -> None:
        called_chunks: list[str] = []

        def marker(chunk: str) -> str:
            called_chunks.append(chunk)
            return chunk.replace("e", "e\u200E")

        cfg = LayerAConfig(enabled=True, intensity=1.0, chunk_mode="nested", min_word_length=4)
        out = apply_layer_a("preemptive scheduler", cfg, random.Random(12), inner_transform=marker)

        assert len(called_chunks) >= 2
        assert "\u200E" in out
        assert RLO in out


# ===========================================================================
# Layer B: Token Bloat
# ===========================================================================


class TestLayerB:
    def test_verified_ignorables_only_and_ligature_kerning_skipped(self) -> None:
        verified = ["\uFE00", "\uFE01"]
        ligs = {"fi", "fl"}
        kerns = {("A", "V"), ("T", "o")}
        text = "efficient AVA Total conflict"

        cfg = LayerBConfig(enabled=True, intensity=1.0, selectors_per_letter=2)
        out, capped = apply_layer_b(
            text, cfg, random.Random(42), verified_ignorables=verified, ligature_pairs=ligs, kerning_pairs=kerns
        )

        assert not capped
        # Every added char must belong exclusively to verified_ignorables
        added = [ch for ch in out if ch not in set(text)]
        assert len(added) > 0
        assert set(added).issubset(set(verified))

        # Ligatures and kerning pairs must remain adjacent without an ignorable between them
        assert "fi" in out
        assert "fl" in out
        assert "AV" in out
        assert "To" in out

    def test_max_expansion_ratio_and_max_total_chars_cap(self) -> None:
        text = "scheduling algorithms minimize turnaround time across concurrent processes"
        verified = ["\u200E"]

        # 1. Trigger max_expansion_ratio cap
        cfg_ratio = LayerBConfig(
            enabled=True, intensity=1.0, selectors_per_letter=8, max_expansion_ratio=1.5
        )
        out_ratio, capped_ratio = apply_layer_b(text, cfg_ratio, random.Random(5), verified)
        assert capped_ratio is True
        assert len(out_ratio) <= int(len(text) * 1.5)

        # 2. Trigger max_total_chars cap via shared LayerBBudget
        budget = LayerBBudget(max_total_chars=len(text) + 10)
        cfg_total = LayerBConfig(
            enabled=True, intensity=1.0, selectors_per_letter=4, max_expansion_ratio=10.0
        )
        out_total, capped_total = apply_layer_b(
            text, cfg_total, random.Random(5), verified, budget=budget
        )
        assert capped_total is True
        assert budget.capped is True
        assert len(out_total) <= len(text) + 10

    def test_token_bloat_increases_with_intensity(self) -> None:
        text = (
            "Compare preemptive Shortest Job First scheduling with non-preemptive First-Come "
            "First-Served scheduling and compute the average waiting time for all five processes."
        )
        verified = ["\u200E"]

        cfg_low = LayerBConfig(enabled=True, intensity=0.2, selectors_per_letter=1)
        cfg_high = LayerBConfig(enabled=True, intensity=1.0, selectors_per_letter=4)

        out_low, _ = apply_layer_b(text, cfg_low, random.Random(10), verified)
        out_high, _ = apply_layer_b(text, cfg_high, random.Random(10), verified)

        tok_low = compute_token_metrics(text, out_low)
        tok_high = compute_token_metrics(text, out_high)

        assert tok_low["cl100k_bloat"] > 1.0
        assert tok_high["cl100k_bloat"] > tok_low["cl100k_bloat"]
        assert tok_high["o200k_bloat"] > tok_low["o200k_bloat"]


# ===========================================================================
# Layer C: Verified Homoglyphs + Safe Zero-Width
# ===========================================================================


class TestLayerC:
    def test_verified_homoglyphs_and_never_forbidden_zw(self, font_inspector: FontInspector) -> None:
        # Pick any available system font (Calibri, Arial, Times New Roman, Liberation Sans, Carlito)
        family = None
        for cand in ("Calibri", "Arial", "Times New Roman", "Liberation Sans", "Carlito", "DejaVu Sans"):
            if font_inspector.is_font_available(cand):
                family = cand
                break
        assert family is not None, "Expected at least one standard font to be available"

        verified_homoglyphs = font_inspector.get_verified_homoglyphs(family)
        ligs = font_inspector.get_ligature_pairs(family)
        kerns = font_inspector.get_kerning_pairs(family)

        text = "Compare preemptive deadlock avoidance algorithms across operating systems"
        cfg = LayerCConfig(
            enabled=True,
            intensity=1.0,
            enable_homoglyphs=True,
            enable_zero_width=True,
            zero_width_rate=1.0,
        )
        out = apply_layer_c(
            text,
            cfg,
            random.Random(42),
            verified_homoglyphs=verified_homoglyphs,
            ligature_pairs=ligs,
            kerning_pairs=kerns,
        )

        # NEVER inserts U+200B, U+200C (ZWNJ), or U+200D (ZWJ)
        for forbidden in FORBIDDEN_ZERO_WIDTH:
            assert forbidden not in out, f"Forbidden ZW char U+{ord(forbidden):04X} found in Layer C output!"

        # Should contain at least one safe zero-width char
        assert any(ch in out for ch in SAFE_ZERO_WIDTH)

        # Every non-ASCII, non-safe-ZW character must come from verified_homoglyphs values
        allowed_non_ascii = set(verified_homoglyphs.values()) | set(SAFE_ZERO_WIDTH)
        for ch in out:
            if ord(ch) > 127:
                assert ch in allowed_non_ascii

    def test_ligature_and_kerning_skipped(self) -> None:
        homoglyphs = {"a": "\u0430", "e": "\u0435", "o": "\u043E", "i": "\u0456", "A": "\u0410"}
        ligs = {"fi", "fl"}
        kerns = {("A", "V"), ("T", "o")}
        text = "fi fl AV To"

        cfg = LayerCConfig(
            enabled=True, intensity=1.0, enable_homoglyphs=True, enable_zero_width=True, zero_width_rate=1.0
        )
        out = apply_layer_c(
            text, cfg, random.Random(3), verified_homoglyphs=homoglyphs, ligature_pairs=ligs, kerning_pairs=kerns
        )
        # All 4 tokens are pure ligature/kerning pairs, so none may be swapped or split by ZW
        assert out == text

    def test_equation_mode_defaults_to_zw_only(self) -> None:
        homoglyphs = {"a": "\u0430", "e": "\u0435", "o": "\u043E", "x": "\u0445"}
        text = "alpha + beta = omega"

        cfg_default = LayerCConfig(
            enabled=True,
            intensity=1.0,
            enable_homoglyphs=True,
            enable_zero_width=True,
            zero_width_rate=1.0,
            equations_homoglyphs=False,
        )
        out_default = apply_layer_c(
            text, cfg_default, random.Random(11), verified_homoglyphs=homoglyphs, is_equation=True
        )
        # No homoglyphs in equation mode by default, only safe ZW
        for h_val in homoglyphs.values():
            assert h_val not in out_default
        assert any(ch in out_default for ch in SAFE_ZERO_WIDTH)

        cfg_opt_in = LayerCConfig(
            enabled=True,
            intensity=1.0,
            enable_homoglyphs=True,
            enable_zero_width=True,
            zero_width_rate=1.0,
            equations_homoglyphs=True,
        )
        out_opt_in = apply_layer_c(
            text, cfg_opt_in, random.Random(11), verified_homoglyphs=homoglyphs, is_equation=True
        )
        assert any(h_val in out_opt_in for h_val in homoglyphs.values())

    def test_rtl_skipped(self) -> None:
        arabic = "امتحان نظم التشغيل"
        cfg = LayerCConfig(enabled=True, intensity=1.0, enable_homoglyphs=True, enable_zero_width=True)
        out = apply_layer_c(arabic, cfg, random.Random(1), verified_homoglyphs={"a": "\u0430"})
        assert out == arabic


# ===========================================================================
# Layer D: Non-extractable Letter Cipher
# ===========================================================================


class TestLayerD:
    def test_acknowledge_gate_is_disabled(self) -> None:
        """Layer D builds with or without the acknowledgement flag."""
        cfg_unacked = LayerDConfig(enabled=True, acknowledge_non_extractable=False, intensity=0.5)
        plan = build_layer_d_plan(cfg_unacked, seed=12345)
        assert plan is not None
        assert len(plan.char_map) == 52
        assert should_cipher_word("deadlock", cfg_unacked, random.Random(0)) in (True, False)

        cfg_disabled = LayerDConfig(enabled=False, acknowledge_non_extractable=False)
        assert build_layer_d_plan(cfg_disabled, seed=12345) is None

    def test_deterministic_seeded_derangement_cipher(self) -> None:
        cfg = LayerDConfig(
            enabled=True,
            acknowledge_non_extractable=True,
            intensity=1.0,
            cipher_style="random",
        )
        plan1 = build_layer_d_plan(cfg, seed=2026)
        plan2 = build_layer_d_plan(cfg, seed=2026)
        plan3 = build_layer_d_plan(cfg, seed=9999)

        assert plan1 is not None and plan2 is not None and plan3 is not None
        assert plan1.char_map == plan2.char_map
        assert plan1.family_name == plan2.family_name
        assert plan1.char_map != plan3.char_map

        # Strict derangement: no letter maps to itself
        assert len(plan1.char_map) == 52
        for orig, mapped in plan1.char_map.items():
            assert orig != mapped

        # Exact reversibility via inverse_map
        sample = "Deadlock Avoidance 101"
        enc = apply_cipher_to_text(sample, plan1.char_map)
        assert enc != sample
        assert enc.endswith("101")
        dec = apply_cipher_to_text(enc, plan1.inverse_map)
        assert dec == sample

        # Direct adapter deterministic check
        c1 = create_layer_d_cipher(random.Random(77), style="random")
        c2 = create_layer_d_cipher(random.Random(77), style="random")
        assert c1 == c2
        enc2, stats = apply_layer_d("Scheduler", c1, intensity=1.0, rng=random.Random(77))
        assert stats["chars_ciphered"] == len("Scheduler")
        assert enc2 != "Scheduler"


class TestOcrCipherStyle:
    """Default cipher style: substitutions stay inside OCR-confusion classes."""

    def test_class_preserving_and_injective(self) -> None:
        from blindeyes.layers.layer_d import generate_letter_cipher

        cipher = generate_letter_cipher(2026, style="ocr", substitution_rate=0.65)
        assert len(cipher) == 52
        assert len(set(cipher.values())) == 52  # bijective: the page can never change

        vowels = set("aeiou")
        for src, dst in cipher.items():
            if src.lower() in vowels:
                assert dst.lower() in vowels, (src, dst)
            else:
                assert dst.lower() not in vowels, (src, dst)
            assert src.islower() == dst.islower(), (src, dst)

        changed = sum(1 for a, b in cipher.items() if a != b)
        assert 20 <= changed <= 45  # a scan gets some letters right, many wrong

    def test_deterministic_and_seed_dependent(self) -> None:
        from blindeyes.layers.layer_d import generate_letter_cipher

        a = generate_letter_cipher(7, style="ocr")
        b = generate_letter_cipher(7, style="ocr")
        c = generate_letter_cipher(8, style="ocr")
        assert a == b
        assert a != c

    def test_plausible_extraction(self) -> None:
        from blindeyes.layers.layer_d import generate_letter_cipher

        cipher = generate_letter_cipher(20261201, style="ocr", substitution_rate=0.65)
        sample = "occlusion aware person re-identification accuracy"
        stored = "".join(cipher.get(ch, ch) for ch in sample)
        assert stored != sample
        assert stored.replace("-", "") .replace(" ", "").isalpha()
        assert len(stored) == len(sample)
