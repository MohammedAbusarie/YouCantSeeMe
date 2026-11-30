"""Configuration models and presets.

Everything a study can vary lives here: which transforms run, how strong they are, whether
the document keeps its own typeface, and how tightly a run may be targeted.  Presets are
named after the *test profile* they implement, not after any third-party product.
"""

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
    VISUAL_EXACT_TARGETED = "visual_exact_targeted"
    PDF_VARIANT = "pdf_variant"
    #: Study profile: the document keeps its own typeface; a seeded character stream is
    #: carried by an embedded variant face, no Unicode-plane tricks at all.
    BLIND_EAGLE = "blind_eagle"
    #: Same profile, but only for regions copied from a highlighted PDF report.
    BLIND_EAGLE_TARGETED = "blind_eagle_targeted"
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
    strict_homoglyphs: bool = Field(
        default=False,
        description="Restrict to strict core Cyrillic/Greek homoglyphs with exact 0-unit metric match (used by visual_exact modes).",
    )


class LayerDConfig(BaseModel):
    """Optional Layer D: variant embedded face carrying a seeded character stream."""
    enabled: bool = False
    acknowledge_non_extractable: bool = False
    intensity: float = Field(default=0.5, ge=0.0, le=1.0)
    cipher_style: str = Field(
        default="ocr",
        description=(
            "'ocr' keeps every substitution inside an OCR-confusion class (vowels stay vowels, "
            "ascenders stay ascenders) and leaves part of the alphabet untouched, so extracted "
            "text reads like a bad scan; 'random' yields a full derangement instead."
        ),
    )
    cipher_substitution_rate: float = Field(
        default=0.65,
        ge=0.0,
        le=1.0,
        description="Share of the alphabet that actually changes under the 'ocr' style.",
    )


class WordSwapPair(BaseModel):
    original: str
    substituted: str
    enabled: bool = True


DEFAULT_CS_WORD_SWAPS: List[WordSwapPair] = [
    WordSwapPair(original="safe", substituted="unsafe"),
    WordSwapPair(original="unsafe", substituted="safe"),
    WordSwapPair(original="preemptive", substituted="non-preemptive"),
    WordSwapPair(original="non-preemptive", substituted="preemptive"),
    WordSwapPair(original="FCFS", substituted="SJF"),
    WordSwapPair(original="SJF", substituted="FCFS"),
    WordSwapPair(original="maximum", substituted="minimum"),
    WordSwapPair(original="minimum", substituted="maximum"),
    WordSwapPair(original="deadlock", substituted="starvation"),
    WordSwapPair(original="starvation", substituted="deadlock"),
    WordSwapPair(original="with", substituted="without"),
    WordSwapPair(original="without", substituted="with"),
    WordSwapPair(original="increase", substituted="decrease"),
    WordSwapPair(original="decrease", substituted="increase"),
    WordSwapPair(original="true", substituted="false"),
    WordSwapPair(original="false", substituted="true"),
]


class LayerEConfig(BaseModel):
    """Layer E: Value substitution through an embedded font (survives PDF export).

    Font identity modes
    -------------------
    ``preserve_font_identity=True`` (default) builds the variant face **from the
    document's own typeface**.  A Times New Roman manuscript keeps rendering
    Times New Roman outlines, metrics and glyph shapes; only the embedded
    binary's cmap/GSUB is rewritten.  No open-font substitution happens.

    ``font_alias`` optionally pins the private family name given to the variant
    face (``{base}`` expands to the document family).  Left empty, Blind Eyes
    derives a short acronym (``Times New Roman`` -> ``TNR1``) because Word
    fuzzy-matches near-misses such as ``Times New Roman PS`` back onto the
    installed face and then lays the page out with the wrong metrics.

    ``keep_original_family_name=True`` disables aliasing entirely: the embedded
    face keeps claiming ``Times New Roman``.  Correct rendering then depends on
    that family *not* being installed.

    ``switch_to_open_font`` is the legacy route (Calibri->Carlito,
    Times New Roman->Liberation Serif) and is ignored while
    ``preserve_font_identity`` is on.
    """

    enabled: bool = False
    # E1: Number substitution (default ON when Layer E is enabled)
    e1_number_substitution: bool = True
    # E2: Whole-word swaps via OpenType GSUB ligatures (default OFF; examiner chooses)
    e2_word_swaps: bool = False
    e2_approved_swaps: List[WordSwapPair] = Field(default_factory=list)
    # E3: Letter cipher (default OFF; labelled 'copy will look scrambled')
    e3_letter_cipher: bool = False
    e3_marked_words: List[str] = Field(default_factory=list)
    e3_cipher_style: str = "ocr"
    e3_cipher_substitution_rate: float = Field(default=0.65, ge=0.0, le=1.0)
    # Keep the manuscript's own typeface (no proprietary -> open font swap)
    preserve_font_identity: bool = True
    font_alias: str = ""
    keep_original_family_name: bool = False
    # Legacy: switch proprietary document fonts to metric-compatible open fonts
    switch_to_open_font: bool = False
    # Styles/patterns to never variant with E1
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
    target_phrases: List[str] = Field(
        default_factory=list,
        description="Optional highlighted phrases from a mirrored PDF to target.",
    )
    target_only_highlighted: bool = Field(
        default=False,
        description="When True and target_phrases is non-empty, only encode matching highlighted regions.",
    )
    target_expand_chars: int = Field(
        default=0,
        ge=0,
        le=4000,
        description=(
            "Widen every targeted run by N characters on each side (merged). Detectors that "
            "score 250-word windows then never see a flagged passage flanked by clean context."
        ),
    )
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
    """Top-level configuration for an Blind Eyes encode operation."""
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
            layer_e=LayerEConfig(enabled=True, e1_number_substitution=True, e2_word_swaps=False, e3_letter_cipher=False),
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
            layer_b=LayerBConfig(enabled=False),
            layer_c=LayerCConfig(
                enabled=True,
                intensity=0.90,
                enable_homoglyphs=True,
                enable_zero_width=False,
                zero_width_rate=0.0,
                strict_homoglyphs=True,
            ),
            layer_d=LayerDConfig(enabled=False),
            layer_e=LayerEConfig(enabled=False),
            scope=ScopeConfig(target_only_highlighted=False),
        )
    if preset == PresetName.VISUAL_EXACT_TARGETED:
        return EncodeConfig(
            preset=preset,
            seed=seed,
            layer_a=LayerAConfig(enabled=False),
            layer_b=LayerBConfig(enabled=False),
            layer_c=LayerCConfig(
                enabled=True,
                intensity=0.90,
                enable_homoglyphs=True,
                enable_zero_width=False,
                zero_width_rate=0.0,
                strict_homoglyphs=True,
            ),
            layer_d=LayerDConfig(enabled=False),
            layer_e=LayerEConfig(enabled=False),
            scope=ScopeConfig(target_only_highlighted=True),
        )
    if preset == PresetName.BLIND_EAGLE:
        return EncodeConfig(
            preset=preset,
            seed=seed,
            layer_a=LayerAConfig(enabled=False),
            layer_b=LayerBConfig(enabled=False),
            layer_c=LayerCConfig(enabled=False, enable_homoglyphs=False, enable_zero_width=False),
            layer_d=LayerDConfig(enabled=True, acknowledge_non_extractable=True, intensity=1.0),
            layer_e=LayerEConfig(enabled=False, preserve_font_identity=True),
            scope=ScopeConfig(),
        )
    if preset == PresetName.BLIND_EAGLE_TARGETED:
        return EncodeConfig(
            preset=preset,
            seed=seed,
            layer_a=LayerAConfig(enabled=False),
            layer_b=LayerBConfig(enabled=False),
            layer_c=LayerCConfig(enabled=False, enable_homoglyphs=False, enable_zero_width=False),
            layer_d=LayerDConfig(enabled=True, acknowledge_non_extractable=True, intensity=1.0),
            layer_e=LayerEConfig(enabled=False, preserve_font_identity=True),
            scope=ScopeConfig(
                target_only_highlighted=True,
                target_expand_chars=250,
            ),
        )
    if preset == PresetName.PDF_VARIANT:
        return EncodeConfig(
            preset=preset,
            seed=seed,
            layer_a=LayerAConfig(enabled=False),
            layer_b=LayerBConfig(enabled=True, intensity=0.65, selectors_per_letter=2),
            layer_c=LayerCConfig(enabled=True, intensity=0.75, enable_homoglyphs=True, enable_zero_width=True, zero_width_rate=0.45),
            layer_d=LayerDConfig(enabled=False),
            layer_e=LayerEConfig(
                enabled=True,
                e1_number_substitution=True,
                e2_word_swaps=True,
                e2_approved_swaps=[p.model_copy() for p in DEFAULT_CS_WORD_SWAPS],
                e3_letter_cipher=False,
                switch_to_open_font=True,
            ),
        )
    return EncodeConfig(preset=PresetName.CUSTOM, seed=seed)


def get_output_suffix(config: EncodeConfig) -> str:
    """Return a clear, distinct filename suffix for the encoding mode."""
    if config.preset == PresetName.BLIND_EAGLE:
        return "_blind_eagle"
    if config.preset == PresetName.BLIND_EAGLE_TARGETED:
        return "_blind_eagle_targeted"
    if config.preset == PresetName.VISUAL_EXACT_TARGETED:
        return "_visual_exact_targeted"
    if config.preset == PresetName.VISUAL_EXACT:
        if config.scope.target_only_highlighted:
            return "_visual_exact_targeted"
        return "_visual_exact_full"
    return "_encoded"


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
