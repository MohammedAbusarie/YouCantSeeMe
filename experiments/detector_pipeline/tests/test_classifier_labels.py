"""Classifier label resolution: the machine class must be found by name."""

from __future__ import annotations

from pipeline.detectors.models import ChatGptDetector, OpenAIDetector


class _Cfg:
    def __init__(self, mapping):
        self.id2label = mapping


class _Model:
    def __init__(self, mapping):
        self.config = _Cfg(mapping)


def test_openai_detector_picks_fake_not_real():
    det = OpenAIDetector()
    model = _Model({0: "fake", 1: "real"})
    assert det._resolve_label(model) == 0


def test_openai_detector_survives_reversed_mapping():
    det = OpenAIDetector()
    model = _Model({0: "real", 1: "fake"})
    assert det._resolve_label(model) == 1


def test_chatgpt_detector_picks_chatgpt():
    det = ChatGptDetector()
    model = _Model({0: "human", 1: "ChatGPT"})
    assert det._resolve_label(model) == 1


def test_fallback_prefers_a_machine_like_name():
    det = OpenAIDetector()
    model = _Model({0: "LABEL_0", 1: "machine_generated"})
    assert det._resolve_label(model) == 1


def test_fallback_is_index_one_when_nothing_matches():
    det = OpenAIDetector()
    model = _Model({0: "a", 1: "b"})
    assert det._resolve_label(model) == 1
