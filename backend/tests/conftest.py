"""Shared pytest fixtures for the ExamShield test suite."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

# Ensure `backend/` is importable regardless of pytest invocation directory.
BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from examshield.fonts.inspector import FontInspector
from examshield.testing.corpus import CORPUS_BUILDERS, generate_corpus


@pytest.fixture(scope="session")
def font_inspector() -> FontInspector:
    """Session-scoped FontInspector so system font scanning runs once."""
    return FontInspector()


@pytest.fixture(scope="session")
def corpus_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Return path to the 11-document regression corpus (reusing repo corpus_docs if complete)."""
    repo_corpus = BACKEND_DIR.parent / "corpus_docs"
    expected = [name for name, _, _ in CORPUS_BUILDERS]
    if repo_corpus.is_dir() and all((repo_corpus / name).is_file() for name in expected):
        return repo_corpus

    gen_dir = tmp_path_factory.mktemp("examshield_corpus")
    generate_corpus(str(gen_dir), overwrite=True)
    return gen_dir
