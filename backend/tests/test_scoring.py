"""Rubric scorer: deterministic, cipher-free, calibrated to human/AI bands."""

from __future__ import annotations

from blindeyes.scoring import score_text

HUMAN = (
    "We ran instance segmentation offline, during training only. The token head injects a key "
    "bias into both final blocks and OPS supervises the occluded parts directly; together they "
    "calibrate token attention. Results move by 1.9 mAP in the ablation, which is small next to "
    "the 8.3 mAP gap to the reproduced baseline. Two runs disagreed on seed 3, so we report the "
    "median of four."
)

MACHINE = (
    "Furthermore, it is crucial to leverage a comprehensive and robust framework. Moreover, "
    "this approach not only improves accuracy but also provides a seamless and holistic "
    "solution. Overall, the results underscore the pivotal role of meticulous design."
)

# Latin letter -> Cyrillic look-alike (the classic "humanizer" substitution pass)
HOMOGLYPHS = {
    ord("o"): chr(0x043E),
    ord("e"): chr(0x0435),
    ord("a"): chr(0x0430),
    ord("c"): chr(0x0441),
    ord("p"): chr(0x0440),
    ord("x"): chr(0x0445),
    ord("A"): chr(0x0410),
    ord("E"): chr(0x0415),
}


def test_human_prose_scores_below_machine_prose() -> None:
    human = score_text(HUMAN)
    machine = score_text(MACHINE)
    assert human.composite < machine.composite
    assert human.composite < 60
    assert machine.metrics.stock_terms >= 4


def test_integrity_dimension_is_about_the_file_not_the_writing() -> None:
    clean = score_text(HUMAN)
    assert clean.dimensions["integrity"] == 0.0

    dirty = score_text(HUMAN.translate(HOMOGLYPHS))
    assert dirty.metrics.mixed_script_letters > 50
    assert dirty.dimensions["integrity"] > 40
    assert dirty.composite > clean.composite


def test_invisible_characters_raise_integrity() -> None:
    dirty = score_text(HUMAN.replace("bias", "bi" + chr(0x200B) + "as", 1))
    assert dirty.metrics.invisible_chars == 1
    assert dirty.dimensions["integrity"] > 0
