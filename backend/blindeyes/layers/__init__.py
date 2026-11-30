"""Blind Eyes encoding layers A through E."""

from .layer_a import LRI, LRO, PDF, PDI, RLI, RLM, RLO, apply_layer_a, is_rtl_char, is_rtl_text
from .layer_b import LayerBBudget, apply_layer_b
from .layer_c import apply_layer_c
from .layer_d import (
    LayerDPlan,
    apply_cipher_to_text,
    build_layer_d_plan,
    generate_letter_cipher,
    should_cipher_word,
)
from .layer_e import (
    ArithmeticComparison,
    LayerEPlan,
    SubstitutionMap,
    SubstitutionRecord,
    WordSwapCandidate,
    build_layer_e_plan,
    detect_word_swap_candidates,
    generate_digit_permutation,
    substitute_number_str,
    split_text_for_e1_digits,
    split_text_for_e2_swaps,
    split_text_for_e3_cipher,
)

__all__ = [
    # Layer A
    "LRO",
    "RLO",
    "PDF",
    "LRI",
    "RLI",
    "PDI",
    "RLM",
    "apply_layer_a",
    "is_rtl_char",
    "is_rtl_text",
    # Layer B
    "LayerBBudget",
    "apply_layer_b",
    # Layer C
    "apply_layer_c",
    # Layer D
    "LayerDPlan",
    "apply_cipher_to_text",
    "build_layer_d_plan",
    "generate_letter_cipher",
    "should_cipher_word",
    # Layer E
    "ArithmeticComparison",
    "LayerEPlan",
    "SubstitutionMap",
    "SubstitutionRecord",
    "WordSwapCandidate",
    "build_layer_e_plan",
    "detect_word_swap_candidates",
    "generate_digit_permutation",
    "substitute_number_str",
    "split_text_for_e1_digits",
    "split_text_for_e2_swaps",
    "split_text_for_e3_cipher",
]
