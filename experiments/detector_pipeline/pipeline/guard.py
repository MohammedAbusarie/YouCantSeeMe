"""Isolation guard: the pipeline physically cannot write outside its own root.

The requirement that produced this module: the cluster holds the owner's other
experiments and other people's experiments, and none of them may be touched --
not written, not read, not enumerated. So the guard does three things:

1. every path the pipeline uses is resolved and must land inside ``root``;
2. a hard deny-list of foreign prefixes is checked *before* the root check, so a
   mis-typed ``--root`` that happens to contain a protected tree still fails;
3. writes are centralised in :meth:`IsolationGuard.write_text` /
   :meth:`IsolationGuard.write_json`, which is what the stages actually call.

Nothing else in the package opens a file for writing.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Iterable, List, Optional, Tuple

# Absolute paths that must never be written, whatever the root is. These are the
# trees that belong to the owner's earlier runs and to other cluster users.
DEFAULT_FORBIDDEN: Tuple[str, ...] = (
    "/nfs/slurm/zag012/HPC/tmp/turnitin_proxy",
    "/nfs/slurm/zag012/venv",
    "/nfs/slurm/zag012/HPC/corpus",
    "/nfs/slurm/zag012/HPC/outputs",
    "/nfs/slurm/zag012/HPC/paper",
    "/nfs/slurm/zag012/home",
    "/home",
    "/Users",
)


class GuardError(RuntimeError):
    """Raised when a path would leave the pipeline's own directory."""


class IsolationGuard:
    """Owns one directory tree and refuses everything else."""

    def __init__(
        self,
        root: str | os.PathLike[str],
        forbidden: Optional[Iterable[str]] = None,
        must_exist: bool = False,
    ) -> None:
        self._root = Path(root).expanduser()
        if must_exist and not self._root.is_dir():
            raise GuardError(f"root does not exist: {self._root}")
        self._forbidden: List[Path] = [Path(p) for p in (forbidden or DEFAULT_FORBIDDEN)]
        self._root_resolved = self._root.resolve() if self._root.exists() else self._normalise(self._root)
        self._audit: List[Tuple[str, str]] = []

    # -- path handling ----------------------------------------------------- #

    @staticmethod
    def _normalise(p: Path) -> Path:
        """Resolve as far as the path exists, without requiring it to exist."""
        parts: List[str] = []
        cur = p
        while not cur.exists() and cur != cur.parent:
            parts.append(cur.name)
            cur = cur.parent
        base = cur.resolve()
        return base.joinpath(*reversed(parts)) if parts else base

    def _is_forbidden(self, target: Path) -> Optional[Path]:
        for bad in self._forbidden:
            bad_n = self._normalise(bad)
            try:
                target.relative_to(bad_n)
            except ValueError:
                continue
            return bad_n
        return None

    def check(self, path: str | os.PathLike[str]) -> Path:
        """Resolve ``path`` and assert it is a safe, in-root location."""
        p = Path(path).expanduser()
        target = self._normalise(p if p.is_absolute() else self._root / p)
        bad = self._is_forbidden(target)
        if bad is not None:
            raise GuardError(f"refusing to touch protected tree {bad} (wanted {target})")
        try:
            target.relative_to(self._root_resolved)
        except ValueError:
            raise GuardError(f"refusing to leave pipeline root {self._root_resolved}: {target}")
        return target

    def dir(self, *parts: str) -> Path:
        d = self.check(Path(*parts) if parts else self._root)
        d.mkdir(parents=True, exist_ok=True)
        return d

    def out(self, *parts: str) -> Path:
        """A file path whose parent directory is created, still inside the root."""
        if not parts:
            raise GuardError("out() needs a file name")
        p = self.check(Path(*parts))
        p.parent.mkdir(parents=True, exist_ok=True)
        return p

    # -- the only write paths ---------------------------------------------- #

    def write_text(self, rel: str, text: str) -> Path:
        p = self.out(rel)
        self._audit.append(("write", str(p)))
        p.write_text(text, encoding="utf-8", newline="\n")
        return p

    def write_bytes(self, rel: str, blob: bytes) -> Path:
        p = self.out(rel)
        self._audit.append(("write", str(p)))
        p.write_bytes(blob)
        return p

    def write_json(self, rel: str, obj: object, indent: int = 2) -> Path:
        return self.write_text(rel, json.dumps(obj, indent=indent, sort_keys=False, ensure_ascii=False) + "\n")

    def append_line(self, rel: str, line: str) -> Path:
        p = self.out(rel)
        self._audit.append(("append", str(p)))
        with p.open("a", encoding="utf-8", newline="\n") as fh:
            fh.write(line.rstrip("\n") + "\n")
        return p

    # -- reporting --------------------------------------------------------- #

    @property
    def root(self) -> Path:
        return self._root_resolved

    @property
    def audit(self) -> Tuple[Tuple[str, str], ...]:
        return tuple(self._audit)

    def describe(self) -> dict:
        touched = sorted({p for _, p in self._audit})
        return {
            "root": str(self._root_resolved),
            "forbidden_count": len(self._forbidden),
            "forbidden": [str(self._normalise(p)) for p in self._forbidden],
            "files_touched": len(touched),
            "writes": len(self._audit),
        }
