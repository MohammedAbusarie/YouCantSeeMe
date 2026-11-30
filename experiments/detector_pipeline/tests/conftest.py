import sys
from pathlib import Path

PACKAGE_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = PACKAGE_ROOT.parents[1]

for p in (str(PACKAGE_ROOT), str(REPO_ROOT / "backend")):
    if p not in sys.path:
        sys.path.insert(0, p)


import shutil

import pytest


@pytest.fixture(scope="session")
def package_root() -> Path:
    return PACKAGE_ROOT


@pytest.fixture()
def runs_dir(tmp_path: Path) -> Path:
    """An isolated, empty pipeline root per test, inside the package so the guard accepts it."""
    base = PACKAGE_ROOT / "runs" / "_pytest" / tmp_path.name
    shutil.rmtree(base, ignore_errors=True)
    base.mkdir(parents=True, exist_ok=True)
    return base
