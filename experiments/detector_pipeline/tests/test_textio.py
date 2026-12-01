"""Extraction, hashing and provenance helpers (no third-party dependency)."""

from __future__ import annotations

import json
import zipfile
from pathlib import Path

import pytest

from pipeline import textio

DOC_XML = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
<w:body>
<w:p><w:r><w:t xml:space="preserve">First </w:t></w:r><w:r><w:t>paragraph here.</w:t></w:r></w:p>
<w:p><w:r><w:t>Second</w:t></w:r><w:r><w:tab/></w:r><w:r><w:t>paragraph &amp; more.</w:t></w:r></w:p>
<w:p/>
<w:p><w:r><w:t>Third one.</w:t></w:r></w:p>
</w:body></w:document>"""


def _docx(path: Path) -> Path:
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("[Content_Types].xml", "<Types/>")
        zf.writestr("word/document.xml", DOC_XML)
    return path


def test_docx_extraction_keeps_paragraph_order(tmp_path: Path):
    p = _docx(tmp_path / "a.docx")
    text = textio.docx_text(p)
    assert "First paragraph here." in text
    assert "Second paragraph & more." in text  # the tab is normalised to a space
    assert text.index("First") < text.index("Second") < text.index("Third")
    # the empty <w:p/> is a real paragraph, so it contributes a blank line
    assert text.count("\n") == 3


def test_docx_part_text_preserves_tabs_before_normalisation():
    from pipeline.textio import _docx_part_text

    raw = _docx_part_text(DOC_XML)
    assert "Second\tparagraph & more." in raw
    assert raw.count("\n") >= 3


def test_docx_word_count(tmp_path: Path):
    p = _docx(tmp_path / "a.docx")
    assert textio.word_count(textio.docx_text(p)) == 8


def test_paragraphs_split_on_blank_lines():
    assert textio.paragraphs("one two\n\nthree four\n\n\nfive") == ["one two", "three four", "five"]


def test_sentences_and_words():
    text = "This is one. Is this two? Yes, three!"
    assert len(textio.sentences(text)) == 3
    assert textio.words(text) == ["This", "is", "one", "Is", "this", "two", "Yes", "three"]


def test_normalisation_collapses_whitespace(tmp_path: Path):
    p = tmp_path / "t.txt"
    p.write_text("a   b\r\n\r\n\r\n\r\nc\t\td", encoding="utf-8")
    assert textio.read_text(p) == "a b\n\nc d"


def test_script_histogram_flags_mixed_scripts():
    hist = textio.script_histogram("p\u0430per and Latin text")
    assert hist["cyrillic"] == 1
    assert hist["latin"] > 5


def test_script_histogram_counts_invisible_and_replacement():
    hist = textio.script_histogram("a\u200bb\ufffd")
    assert hist["invisible"] == 1
    assert hist["replacement"] == 1


def test_hashes_are_stable(tmp_path: Path):
    p = tmp_path / "x.bin"
    p.write_bytes(b"abc")
    assert textio.sha256_file(p) == textio.sha256_bytes(b"abc")
    assert textio.sha256_text("abc") == textio.sha256_file(p)


def test_load_corpus_jsonl(tmp_path: Path):
    p = tmp_path / "c.jsonl"
    p.write_text(
        "\n".join(
            [
                json.dumps({"text": "a human sentence about a specific lab result", "label": 0}),
                json.dumps({"text": "a machine sentence about a general finding", "label": 1}),
            ]
        ),
        encoding="utf-8",
    )
    rows = textio.load_corpus(p)
    assert len(rows) == 2
    assert rows[0]["label"] == 0 and rows[1]["label"] == 1
    assert rows[0]["doc"] == "unknown"


def test_load_corpus_json_list_and_dict(tmp_path: Path):
    p = tmp_path / "c.json"
    p.write_text(json.dumps([{"text": "x y z", "label": 1}]), encoding="utf-8")
    assert len(textio.load_corpus(p)) == 1
    p2 = tmp_path / "d.json"
    p2.write_text(json.dumps({"records": [{"text": "q w e", "label": 0}]}), encoding="utf-8")
    assert len(textio.load_corpus(p2)) == 1


def test_load_corpus_skips_empty_text(tmp_path: Path):
    p = tmp_path / "c.jsonl"
    p.write_text(json.dumps({"text": "   ", "label": 1}) + "\n", encoding="utf-8")
    assert textio.load_corpus(p) == []


def test_unsupported_type_raises(tmp_path: Path):
    p = tmp_path / "x.bin"
    p.write_bytes(b"\x00")
    with pytest.raises(textio.ExtractionError):
        textio.read_text(p)


def test_stream_hash_changes_with_content():
    a = [{"text": "a"}]
    b = [{"text": "b"}]
    assert textio.stream_hash(a) != textio.stream_hash(b)
    assert textio.stream_hash(a) == textio.stream_hash([{"text": "a"}])
