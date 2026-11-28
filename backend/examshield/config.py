"""Configuration models and presets for ExamShield."""

from __future__ import annotations

from enum import Enum
from typing import Dict, List, Optional, Tuple
from pydantic import BaseModel, Field


class PresetName(str, Enum):
    LIGHT = "light"
    BALANCED = "balanced"
    MAXIMUM = "maximum"
    SEARCH_PROOF = "search_proof"
    VISUAL_EXACT = "visual_exact"
    PDF_POISON = "pdf_poison"
    CUSTOM = "custom"


class BidiMode(str, Enum):
    OVERRIDES = "overrides"  # RLO/LRO + PDF
    ISOLATES = "isolates"    # RLI/LRI/FSI + PDI


class LayerAConfig(BaseModel):
    """Layer A: Bidi reordering ('stored backwards, displayed forwards')."""
    enabled: bool = True
    intensity: float = Field(default=0.75, ge=0.0, le=1.0, description="Share of eligible words reordered (0..1)")
    chunk_mode: str = Field(default="nested", description="'whole' or 'nested' (2-4 char nested chunk permutations)")
    bidi_mode: BidiMode = BidiMode.OVERRIDES
    min_word_length: int = Field(default=4, ge=2, le=12)


class LayerBConfig(BaseModel):
    """Layer B: Token bloat with invisible default-ignorable modifiers."""
    enabled: bool = True
    intensity: float = Field(default=0.65, ge=0.0, le=1.0, description="Share of letters receiving selectors & count")
    selectors_per_letter: int = Field(default=2, ge=1, le=8)
    use_supplemental_plane: bool = Field(default=False, description="Also use U+E0100-E01EF if font-verified")
    max_expansion_ratio: float = Field(default=6.0, ge=1.5, le=20.0, description="Cap on text length expansion")
    max_total_chars: int = Field(default=500_000, ge=10_000, le=5_000_000)


class LayerCConfig(BaseModel):
    """Layer C: Glyph-identity-verified homoglyphs + non-breaking zero-width characters."""
    enabled: bool = True
    intensity: float = Field(default=0.65, ge=0.0, le=1.0, description="Share of eligible letters swapped/joined")
    enable_homoglyphs: bool = True
    enable_zero_width: bool = True
    zero_width_rate: float = Field(default=0.5, ge=0.0, le=1.0)
    equations_homoglyphs: bool = Field(default=False, description="Opt-in homoglyphs in OMML equations (default ZW only)")


class LayerDConfig(BaseModel):
    """Optional Layer D: Uncopyable remapped embedded font (off by default)."""
    enabled: bool = False
    acknowledge_uncopyable: bool = False
    intensity: float = Field(default=0.5, ge=0.0, le=1.0)


class WordSwapPair(BaseModel):
    original: str
    poisoned: str
    enabled: bool = True


DEFAULT_CS_WORD_SWAPS: List[WordSwapPair] = [
    WordSwapPair(original="safe", poisoned="unsafe"),
    WordSwapPair(original="unsafe", poisoned="safe"),
    WordSwapPair(original="preemptive", poisoned="non-preemptive"),
    WordSwapPair(original="non-preemptive", poisoned="preemptive"),
    WordSwapPair(original="FCFS", poisoned="SJF"),
    WordSwapPair(original="SJF", poisoned="FCFS"),
    WordSwapPair(original="maximum", poisoned="minimum"),
    WordSwapPair(original="minimum", poisoned="maximum"),
    WordSwapPair(original="deadlock", poisoned="starvation"),
    WordSwapPair(original="starvation", poisoned="deadlock"),
    WordSwapPair(original="with", poisoned="without"),
    WordSwapPair(original="without", poisoned="with"),
    WordSwapPair(original="increase", poisoned="decrease"),
    WordSwapPair(original="decrease", poisoned="increase"),
    WordSwapPair(original="true", poisoned="false"),
    WordSwapPair(original="false", poisoned="true"),
]


class LayerEConfig(BaseModel):
    """Layer E: Value poisoning through an embedded open-licensed font (survives PDF export)."""
    enabled: bool = False
    # E1: Number poisoning (default ON when Layer E is enabled)
    e1_number_poisoning: bool = True
    # E2: Whole-word swaps via OpenType GSUB ligatures (default OFF; examiner chooses)
    e2_word_swaps: bool = False
    e2_approved_swaps: List[WordSwapPair] = Field(default_factory=list)
    # E3: Letter cipher (default OFF; labelled 'copy will look scrambled')
    e3_letter_cipher: bool = False
    e3_marked_words: List[str] = Field(default_factory=list)
    # Switch proprietary document fonts (Calibri/Cambria/Times/Arial) to metric-compatible open fonts
    switch_to_open_font: bool = True
    # Styles/patterns to never poison with E1
    exclude_styles: List[str] = Field(default_factory=lambda: ["Answer Key", "AnswerKey", "Header", "Footer"])


class ScopeConfig(BaseModel):
    """Document scope and exclusion settings (Section 3)."""
    exclude_styles: List[str] = Field(default_factory=lambda: ["Code", "Answer Key", "AnswerKey", "Macro Text"])
    exclude_monospace: bool = True
    monospace_fonts: List[str] = Field(
        default_factory=lambda: [
            "Consolas", "Courier New", "Courier", "Liberation Mono",
            "DejaVu Sans Mono", "Cascadia Code", "Cascadia Mono", "Fira Code",
            "Menlo", "Monaco", "Lucida Console",
        ]
    )
    exclude_words: List[str] = Field(default_factory=list)
    encode_headings: bool = True
    encode_headers_footers: bool = True
    encode_footnotes_endnotes: bool = True
    encode_tables: bool = True
    encode_textboxes: bool = True
    encode_equations: bool = True
    encode_alt_text: bool = False
    clear_metadata: bool = False
    tracked_changes_mode: str = Field(
        default="encode",
        description="'encode' (encode insertions & comments), 'strip' (accept/strip first), or 'skip'",
    )


class EncodeConfig(BaseModel):
    """Top-level configuration for an ExamShield encode operation."""
    preset: PresetName = PresetName.BALANCED
    seed: Optional[int] = Field(default=None, description="Deterministic seed; auto-generated if None")
    layer_a: LayerAConfig = Field(default_factory=LayerAConfig)
    layer_b: LayerBConfig = Field(default_factory=LayerBConfig)
    layer_c: LayerCConfig = Field(default_factory=LayerCConfig)
    layer_d: LayerDConfig = Field(default_factory=LayerDConfig)
    layer_e: LayerEConfig = Field(default_factory=LayerEConfig)
    scope: ScopeConfig = Field(default_factory=ScopeConfig)
    extra_font_dirs: List[str] = Field(default_factory=list)


def get_preset_config(preset: PresetName, seed: Optional[int] = None) -> EncodeConfig:
    """Return a preconfigured EncodeConfig for the requested preset."""
    if preset == PresetName.LIGHT:
        return EncodeConfig(
            preset=preset,
            seed=seed,
            layer_a=LayerAConfig(enabled=True, intensity=0.35, chunk_mode="nested"),
            layer_b=LayerBConfig(enabled=True, intensity=0.30, selectors_per_letter=1),
            layer_c=LayerCConfig(enabled=True, intensity=0.35, enable_homoglyphs=True, enable_zero_width=True, zero_width_rate=0.25),
            layer_d=LayerDConfig(enabled=False),
            layer_e=LayerEConfig(enabled=False),
        )
    if preset == PresetName.BALANCED:
        return EncodeConfig(
            preset=preset,
            seed=seed,
            layer_a=LayerAConfig(enabled=True, intensity=0.98, chunk_mode="nested", min_word_length=2),
            layer_b=LayerBConfig(enabled=True, intensity=0.75, selectors_per_letter=3),
            layer_c=LayerCConfig(enabled=True, intensity=0.80, enable_homoglyphs=True, enable_zero_width=True, zero_width_rate=0.55),
            layer_d=LayerDConfig(enabled=False),
            layer_e=LayerEConfig(enabled=False),
        )
    if preset == PresetName.MAXIMUM:
        return EncodeConfig(
            preset=preset,
            seed=seed,
            layer_a=LayerAConfig(enabled=True, intensity=1.0, chunk_mode="nested", min_word_length=2),
            layer_b=LayerBConfig(enabled=True, intensity=1.0, selectors_per_letter=4),
            layer_c=LayerCConfig(enabled=True, intensity=1.0, enable_homoglyphs=True, enable_zero_width=True, zero_width_rate=0.85),
            layer_d=LayerDConfig(enabled=False),
            layer_e=LayerEConfig(enabled=True, e1_number_poisoning=True, e2_word_swaps=False, e3_letter_cipher=False),
        )
    if preset == PresetName.SEARCH_PROOF:
        return EncodeConfig(
            preset=preset,
            seed=seed,
            layer_a=LayerAConfig(enabled=False),
            layer_b=LayerBConfig(enabled=False),
            layer_c=LayerCConfig(enabled=True, intensity=0.85, enable_homoglyphs=True, enable_zero_width=True, zero_width_rate=0.65),
            layer_d=LayerDConfig(enabled=False),
            layer_e=LayerEConfig(enabled=False),
        )
    if preset == PresetName.VISUAL_EXACT:
        return EncodeConfig(
            preset=preset,
            seed=seed,
            layer_a=LayerAConfig(enabled=False),
            layer_b=LayerBConfig(enabled=True, intensity=0.75, selectors_per_letter=3),
            layer_c=LayerCConfig(enabled=True, intensity=0.80, enable_homoglyphs=True, enable_zero_width=True, zero_width_rate=0.55),
            layer_d=LayerDConfig(enabled=False),
            layer_e=LayerEConfig(enabled=False),
        )
    if preset == PresetName.PDF_POISON:
        return EncodeConfig(
            preset=preset,
            seed=seed,
            layer_a=LayerAConfig(enabled=False),
            layer_b=LayerBConfig(enabled=True, intensity=0.65, selectors_per_letter=2),
            layer_c=LayerCConfig(enabled=True, intensity=0.75, enable_homoglyphs=True, enable_zero_width=True, zero_width_rate=0.45),
            layer_d=LayerDConfig(enabled=False),
            layer_e=LayerEConfig(
                enabled=True,
                e1_number_poisoning=True,
                e2_word_swaps=True,
                e2_approved_swaps=[p.model_copy() for p in DEFAULT_CS_WORD_SWAPS],
                e3_letter_cipher=False,
                switch_to_open_font=True,
            ),
        )
    return EncodeConfig(preset=PresetName.CUSTOM, seed=seed)


# Metric-compatible open font mapping for Layer E
PROPRIETARY_TO_OPEN_FONT: Dict[str, str] = {
    "calibri": "Carlito",
    "calibri light": "Carlito",
    "cambria": "Caladea",
    "times new roman": "Liberation Serif",
    "arial": "Liberation Sans",
    "segoe ui": "Liberation Sans",
    "courier new": "Liberation Mono",
}
