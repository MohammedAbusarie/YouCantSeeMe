"""Provenance: hash-chained run manifests and the real-scan ledger.

Two records matter in this project and they have different trust levels:

* **proxy runs** -- produced by us, cheap, repeatable, therefore they live in a
  plain append-only manifest keyed by artifact hash;
* **real scans** -- produced by a human submitting to Turnitin, expensive,
  irreversible and impossible to repeat on demand, therefore every one of them
  is written into a tamper-evident hash chain and never overwritten.

The chain is deliberately simple: each line carries ``prev`` = sha256 of the
previous line, so editing or dropping any historical scan breaks :meth:`verify`.
"""

from __future__ import annotations

import datetime as _dt
import hashlib
import json
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence

from . import stats


def _now() -> str:
    return _dt.datetime.now(_dt.timezone.utc).replace(microsecond=0).isoformat()


def _canonical(obj: object) -> str:
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


class HashChain:
    """Append-only JSONL where each record commits to the previous one."""

    GENESIS = "0" * 64

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)

    # -- io ---------------------------------------------------------------- #

    def records(self) -> List[Dict[str, object]]:
        if not self.path.exists():
            return []
        out: List[Dict[str, object]] = []
        for line in self.path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line:
                out.append(json.loads(line))
        return out

    def _tail_hash(self) -> str:
        rows = self.records()
        return str(rows[-1]["chain"]) if rows else self.GENESIS

    def append(self, payload: Dict[str, object]) -> Dict[str, object]:
        prev = self._tail_hash()
        body = dict(payload)
        body.setdefault("recorded_at", _now())
        body["prev"] = prev
        body["chain"] = hashlib.sha256((prev + _canonical(body)).encode("utf-8")).hexdigest()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8", newline="\n") as fh:
            fh.write(_canonical(body) + "\n")
        return body

    # -- integrity --------------------------------------------------------- #

    def verify(self) -> Dict[str, object]:
        rows = self.records()
        prev = self.GENESIS
        problems: List[str] = []
        for i, row in enumerate(rows):
            body = {k: v for k, v in row.items() if k != "chain"}
            if body.get("prev") != prev:
                problems.append(f"line {i + 1}: prev mismatch")
            expect = hashlib.sha256((prev + _canonical(body)).encode("utf-8")).hexdigest()
            if row.get("chain") != expect:
                problems.append(f"line {i + 1}: chain hash mismatch")
            prev = str(row.get("chain"))
        return {"records": len(rows), "ok": not problems, "problems": problems}


class ScanLedger(HashChain):
    """The ground truth: one record per human submission to the real detector.

    Required fields per scan: ``artifact_sha256``, ``variant``, ``ai_percent``
    (int or null when suppressed, i.e. shown as ``*%``), ``integrity_flags``
    (list of strings), ``account`` (a non-identifying label for the account
    configuration), ``submitted_at`` and optionally ``similarity_percent`` and
    ``notes``.
    """

    def add_scan(
        self,
        artifact_sha256: str,
        variant: str,
        ai_percent: Optional[int],
        integrity_flags: Sequence[str],
        account: str,
        similarity_percent: Optional[int] = None,
        ai_threshold: int = 20,
        notes: str = "",
        doc: str = "",
    ) -> Dict[str, object]:
        passed = (ai_percent is None or ai_percent < ai_threshold) and not integrity_flags
        return self.append(
            {
                "kind": "scan",
                "artifact_sha256": artifact_sha256,
                "variant": variant,
                "doc": doc,
                "ai_percent": ai_percent,
                "ai_threshold": ai_threshold,
                "ai_suppressed": ai_percent is None,
                "integrity_flags": list(integrity_flags),
                "similarity_percent": similarity_percent,
                "account": account,
                "pass": bool(passed),
                "notes": notes,
            }
        )

    # -- analysis ---------------------------------------------------------- #

    def scans(self, variant: Optional[str] = None, account: Optional[str] = None) -> List[Dict[str, object]]:
        rows = [r for r in self.records() if r.get("kind") == "scan"]
        if variant is not None:
            rows = [r for r in rows if r.get("variant") == variant]
        if account is not None:
            rows = [r for r in rows if r.get("account") == account]
        return rows

    def pass_summary(self, p0: float = 0.20, target: float = 0.90) -> Dict[str, object]:
        """Per (variant, account) pass rate with a sequential verdict attached."""
        out: Dict[str, object] = {}
        keys = sorted({(str(r["variant"]), str(r["account"])) for r in self.scans()})
        for variant, account in keys:
            rows = self.scans(variant=variant, account=account)
            n = len(rows)
            k = sum(1 for r in rows if r.get("pass"))
            out[f"{variant}@{account}"] = {
                "n": n,
                "passes": k,
                "pass_rate": (k / n) if n else float("nan"),
                "wilson": stats.wilson_interval(k, n),
                "verdict": stats.sequential_verdict(k, n, p0=p0, target=target),
                "ai_percents": [r.get("ai_percent") for r in rows],
                "flag_union": sorted({f for r in rows for f in r.get("integrity_flags") or []}),
            }
        return out

    def flag_census(self) -> Dict[str, int]:
        counts: Dict[str, int] = {}
        for r in self.scans():
            for f in r.get("integrity_flags") or []:
                counts[str(f)] = counts.get(str(f), 0) + 1
        return dict(sorted(counts.items(), key=lambda kv: -kv[1]))

    def account_matrix(self) -> Dict[str, Dict[str, int]]:
        """Which artifacts were flagged on which account -- account config matters."""
        out: Dict[str, Dict[str, int]] = {}
        for r in self.scans():
            art = str(r["artifact_sha256"])[:12]
            out.setdefault(art, {})
            out[art][str(r["account"])] = 0 if r.get("pass") else 1
        return out


class Manifest(HashChain):
    """Proxy-side provenance: which artifact was scored by which detector build."""

    def add_artifact(self, path: str, sha: str, kind: str, meta: Optional[Dict[str, object]] = None) -> Dict[str, object]:
        return self.append({"kind": "artifact", "path": str(path), "sha256": sha, "artifact_kind": kind, "meta": meta or {}})

    def add_score(
        self,
        artifact_sha256: str,
        detector: str,
        tier: str,
        value: Optional[float],
        extra: Optional[Dict[str, object]] = None,
        error: Optional[str] = None,
    ) -> Dict[str, object]:
        return self.append(
            {
                "kind": "score",
                "artifact_sha256": artifact_sha256,
                "detector": detector,
                "tier": tier,
                "value": value,
                "extra": extra or {},
                "error": error,
            }
        )

    def scores_for(self, artifact_sha256: str) -> Dict[str, Optional[float]]:
        return {
            str(r["detector"]): r.get("value")
            for r in self.records()
            if r.get("kind") == "score" and r.get("artifact_sha256") == artifact_sha256
        }


def index_by_hash(paths: Iterable[str]) -> Dict[str, str]:
    from .textio import sha256_file

    return {sha256_file(p): str(p) for p in paths}
