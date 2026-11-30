"""The isolation contract: nothing may be written outside the run root."""

from __future__ import annotations

from pathlib import Path

import pytest

from pipeline.guard import DEFAULT_FORBIDDEN, GuardError, IsolationGuard


def test_rejects_absolute_path_outside_root(runs_dir: Path):
    guard = IsolationGuard(runs_dir)
    with pytest.raises(GuardError):
        guard.check("/etc/passwd")
    with pytest.raises(GuardError):
        guard.check("C:/Windows/System32/drivers/etc/hosts")


def test_rejects_parent_escape(runs_dir: Path):
    guard = IsolationGuard(runs_dir / "run")
    guard.dir()
    with pytest.raises(GuardError):
        guard.check("../../somewhere_else.txt")


def test_accepts_relative_inside(runs_dir: Path):
    guard = IsolationGuard(runs_dir)
    p = guard.out("a", "b", "c.txt")
    assert str(p).startswith(str(guard.root))
    assert p.parent.is_dir()


def test_protected_trees_are_refused_even_as_root(runs_dir: Path):
    protected = [p for p in DEFAULT_FORBIDDEN if p.startswith("/nfs")]
    if not protected:
        pytest.skip("no NFS paths configured on this platform")
    guard = IsolationGuard(runs_dir)
    with pytest.raises(GuardError):
        guard.check(protected[0] + "/anything")


def test_write_helpers_are_audited(runs_dir: Path):
    guard = IsolationGuard(runs_dir)
    guard.write_text("x.txt", "hello")
    guard.write_json("y.json", {"a": 1})
    guard.append_line("z.txt", "line")
    desc = guard.describe()
    assert desc["writes"] == 3
    assert desc["files_touched"] == 3
    assert (guard.root / "y.json").read_text(encoding="utf-8").strip().endswith("}")


def test_never_touches_a_sibling_tree(runs_dir: Path):
    """A guard rooted at one run must refuse paths in another run."""
    a = IsolationGuard(runs_dir / "run_a")
    a.dir()
    b = IsolationGuard(runs_dir / "run_b")
    b.dir()
    with pytest.raises(GuardError):
        a.check(str(b.root / "file.txt"))


def test_must_exist_flag(runs_dir: Path):
    with pytest.raises(GuardError):
        IsolationGuard(runs_dir / "nope", must_exist=True)
    ok = IsolationGuard(runs_dir, must_exist=True)
    assert ok.root == runs_dir.resolve()
