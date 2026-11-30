"""Tests for similarity, token bloat, normalization resistance, and Section 8b robustness cleaners."""

from __future__ import annotations

import random

from blindeyes.config import LayerAConfig, LayerBConfig, LayerCConfig
from blindeyes.layers.layer_a import apply_layer_a
from blindeyes.layers.layer_b import apply_layer_b
from blindeyes.layers.layer_c import apply_layer_c
from blindeyes.metrics.cleaners import (
    CLEANER_REGISTRY,
    REQUIRED_STRONG_ROUTES,
    build_recovery_matrix,
    run_robustness_cleaner_suite,
)
from blindeyes.metrics.normalization import (
    compute_normalization_resistance,
    confusable_skeleton,
    normalize_nfkc,
    strip_default_ignorables,
)
from blindeyes.metrics.similarity import (
    char_error_rate,
    char_ngram_jaccard,
    compute_similarity_metrics,
    exact_match_rate,
    levenshtein_similarity,
    winnowing_shingle_similarity,
    word_overlap,
    word_recovery_rate,
)
from blindeyes.metrics.tokens import TEXT_FIELD_LIMIT, compute_token_metrics

SAMPLE_TEXT = (
    "Compare preemptive Shortest Job First scheduling with non-preemptive First-Come "
    "First-Served scheduling and determine whether the current allocation matrix is safe "
    "or leads to deadlock and starvation across concurrent operating system processes."
)

HOMOGLYPHS = {
    "a": "\u0430",
    "c": "\u0441",
    "e": "\u0435",
    "o": "\u043E",
    "p": "\u0440",
    "x": "\u0445",
    "s": "\u0455",
    "i": "\u0456",
}


def _encode_abc(text: str) -> str:
    rng_a = random.Random(42)
    rng_b = random.Random(43)
    rng_c = random.Random(44)
    cfg_a = LayerAConfig(enabled=True, intensity=1.0, chunk_mode="nested", min_word_length=2)
    cfg_b = LayerBConfig(enabled=True, intensity=0.8, selectors_per_letter=2)
    cfg_c = LayerCConfig(enabled=True, intensity=0.8, enable_homoglyphs=True, enable_zero_width=True, zero_width_rate=0.6)

    def inner(chunk: str) -> str:
        step_c = apply_layer_c(chunk, cfg_c, rng_c, verified_homoglyphs=HOMOGLYPHS)
        step_b, _ = apply_layer_b(step_c, cfg_b, rng_b, verified_ignorables=["\u200E"])
        return step_b

    return apply_layer_a(text, cfg_a, rng_a, inner_transform=inner)


# ===========================================================================
# Similarity Metrics
# ===========================================================================


class TestSimilarityMetrics:
    def test_identical_vs_encoded_similarity(self) -> None:
        same = compute_similarity_metrics(SAMPLE_TEXT, SAMPLE_TEXT)
        assert same["exact_match_rate"] == 1.0
        assert same["word_overlap"] == 1.0
        assert same["char_ngram_jaccard"] == 1.0
        assert same["winnowing_shingle_similarity"] == 1.0
        assert same["levenshtein_similarity"] == 1.0
        assert same["word_recovery_rate"] == 1.0
        assert same["char_error_rate"] == 0.0

        encoded = _encode_abc(SAMPLE_TEXT)
        diff = compute_similarity_metrics(SAMPLE_TEXT, encoded)
        assert diff["exact_match_rate"] < 0.25
        assert diff["word_overlap"] < 0.25
        assert diff["char_ngram_jaccard"] < 0.20
        assert diff["winnowing_shingle_similarity"] < 0.20
        assert diff["levenshtein_similarity"] < 0.85
        assert diff["char_error_rate"] > 0.20

    def test_individual_similarity_functions_edge_cases(self) -> None:
        assert exact_match_rate("", "") == 1.0
        assert exact_match_rate("hello world", "") == 0.0
        assert word_overlap("a b c", "a b c") == 1.0
        assert char_ngram_jaccard("abcdef", "uvwxyz", n=5) == 0.0
        assert winnowing_shingle_similarity("operating systems document", "operating systems document") == 1.0
        assert levenshtein_similarity("document", "document") == 1.0
        assert char_error_rate("page", "xxxx") == 1.0
        assert char_error_rate("page", "pxxx") == 0.75
        assert word_recovery_rate("deadlock avoidance", "deadlock avoidance") == 1.0


# ===========================================================================
# Token Bloat Metrics
# ===========================================================================


class TestTokenMetrics:
    def test_token_bloat_all_tokenizers_and_field_warning(self) -> None:
        encoded = _encode_abc(SAMPLE_TEXT)
        tok = compute_token_metrics(SAMPLE_TEXT, encoded)

        assert "cl100k_base" in tok["tokenizers"]
        assert "o200k_base" in tok["tokenizers"]
        assert "p50k_base" in tok["tokenizers"]
        assert "r50k_base" in tok["tokenizers"]

        assert tok["cl100k_after"] > tok["cl100k_before"]
        assert tok["cl100k_bloat"] > 2.0
        assert tok["o200k_bloat"] > 2.0
        assert tok["secondary_bloat"] > 2.0
        assert tok["char_expansion_ratio"] > 1.5
        assert tok["text_field_warning"] is False

        # Trigger 65,535-char LMS TEXT field warning
        huge = "a" * (TEXT_FIELD_LIMIT + 10)
        tok_huge = compute_token_metrics("a" * 100, huge)
        assert tok_huge["text_field_warning"] is True


# ===========================================================================
# Normalization Resistance
# ===========================================================================


class TestNormalizationResistance:
    def test_normalization_helpers_and_resistance_comparison(self) -> None:
        assert normalize_nfkc("\uFB01le") == "file"
        assert strip_default_ignorables("a\u200Eb\u2060c\uFE00d") == "abcd"
        assert confusable_skeleton("\u0430\u0435\u043E\u0441") == "aeoc"

        # Layer C alone is vulnerable to strip + confusable_skeleton (honest reporting!)
        c_only = apply_layer_c(
            SAMPLE_TEXT,
            LayerCConfig(enabled=True, intensity=1.0, enable_homoglyphs=True, enable_zero_width=True, zero_width_rate=0.8),
            random.Random(1),
            verified_homoglyphs=HOMOGLYPHS,
        )
        norm_c = compute_normalization_resistance(SAMPLE_TEXT, c_only)
        assert norm_c["combined_word_recovery"] > 0.8

        # Layer A+B+C survives NFKC + strip_ignorables + confusable_skeleton because Bidi chunks stay permuted!
        abc = _encode_abc(SAMPLE_TEXT)
        norm_abc = compute_normalization_resistance(SAMPLE_TEXT, abc)
        assert norm_abc["combined_word_recovery"] < 0.20
        assert norm_abc["resistance_score"] > 0.80


# ===========================================================================
# Section 8b Robustness Cleaner Suite & Recovery Matrix
# ===========================================================================


class TestRobustnessCleanerSuite:
    def test_routes_1_to_13_chains_and_strong_preset(self) -> None:
        abc = _encode_abc(SAMPLE_TEXT)
        suite = run_robustness_cleaner_suite(SAMPLE_TEXT, abc)

        # All deterministic routes 1-7 + 3 chains + routes 8-13 present
        for cid in CLEANER_REGISTRY:
            assert cid in suite.results
            assert suite.results[cid].status == "ok"

        for cid in REQUIRED_STRONG_ROUTES:
            assert cid in suite.results
            assert suite.results[cid].status == "ok"

        # Route 9 (Google Docs) is not_run unless manual text supplied
        assert suite.results["route_9_google_docs"].status == "not_run"
        # Route 12 (LLM) is strictly opt-in -> not_run by default
        assert suite.results["route_12_llm"].status == "not_run"
        # Route 13 (Screenshot -> OCR / Vision LLM) is always honestly not_protected
        assert suite.results["route_13_ocr_vision"].status == "not_protected"
        assert suite.results["route_13_ocr_vision"].passed is False

        # Chain amplification metadata populated
        for chain_id in ("chain_inv_unidecode_nfkc", "chain_inv_skeleton_plag", "chain_ftfy_ascii_plag"):
            ch = suite.results[chain_id]
            assert ch.chain_steps is not None and len(ch.chain_steps) == 3
            assert ch.best_single_step_recovery is not None
            assert ch.chain_amplification is not None

        # Strong A+B+C encoding should pass the < 20% recovery bar across all required routes!
        assert suite.strong_preset_passed is True, f"Strong preset failed: {suite.failure_reasons}"
        assert suite.max_evaluated_recovery < 0.20

    def test_recovery_matrix_across_layer_combinations(self) -> None:
        a_only = apply_layer_a(
            SAMPLE_TEXT,
            LayerAConfig(enabled=True, intensity=1.0, chunk_mode="nested", min_word_length=2),
            random.Random(1),
        )
        b_only, _ = apply_layer_b(
            SAMPLE_TEXT,
            LayerBConfig(enabled=True, intensity=1.0, selectors_per_letter=2),
            random.Random(2),
            verified_ignorables=["\u200E"],
        )
        c_only = apply_layer_c(
            SAMPLE_TEXT,
            LayerCConfig(enabled=True, intensity=1.0, enable_homoglyphs=True, enable_zero_width=True),
            random.Random(3),
            verified_homoglyphs=HOMOGLYPHS,
        )
        abc = _encode_abc(SAMPLE_TEXT)

        lm = build_recovery_matrix(
            SAMPLE_TEXT,
            {"A_only": a_only, "B_only": b_only, "C_only": c_only, "A+B+C": abc},
        )
        assert lm["layers"] == ["A_only", "B_only", "C_only", "A+B+C"]
        assert len(lm["rows"]) >= 12
        # B_only leaks ~100% under Route 5 (strip invisibles), while A+B+C resists it (< 20%)
        assert lm["matrix"]["route_5_strip_invisibles"]["B_only"] > 90.0
        assert lm["matrix"]["route_5_strip_invisibles"]["A+B+C"] < 20.0
        assert lm["layer_summary"]["A+B+C"]["strong_preset_passed"] is True
