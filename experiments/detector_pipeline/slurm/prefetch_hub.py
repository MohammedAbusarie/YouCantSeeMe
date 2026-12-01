#!/usr/bin/env python3
"""Prefetch model weights on a node that has internet (login node).

Compute nodes have no route out, so the cache inside $HF_HOME must be complete
before an sbatch job starts. This uses huggingface_hub directly, so it does not
need torch installed to download the weights.

    source env.sh && python slurm/prefetch_hub.py
    source env.sh && python slurm/prefetch_hub.py --only gpt2
"""

from __future__ import annotations

import argparse
import os
import sys
import time

DEFAULT = [
    "gpt2",
    "roberta-base-openai-detector",
]


def dir_size_mb(path: str) -> float:
    total = 0
    for base, _dirs, files in os.walk(path):
        for f in files:
            try:
                total += os.path.getsize(os.path.join(base, f))
            except OSError:
                pass
    return total / (1024 * 1024)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", nargs="*", default=None)
    ap.add_argument("--with-chatgpt-detector", action="store_true")
    args = ap.parse_args()

    try:
        from huggingface_hub import snapshot_download
    except Exception as exc:  # noqa: BLE001
        print(f"huggingface_hub missing: {exc}", file=sys.stderr)
        return 2

    wanted = list(DEFAULT)
    if args.with_chatgpt_detector:
        wanted.append("Hello-SimpleAI/chatgpt-detector-roberta")
    if args.only:
        wanted = [w for w in wanted if w in args.only]

    hf_home = os.environ.get("HF_HOME", "(unset)")
    print(f"HF_HOME={hf_home}")
    failures = 0
    for repo in wanted:
        t0 = time.time()
        try:
            path = snapshot_download(repo_id=repo)
            dt = time.time() - t0
            print(f"ok   {repo:<44} {dt:6.1f}s -> {path}")
        except Exception as exc:  # noqa: BLE001
            failures += 1
            print(f"FAIL {repo:<44} {type(exc).__name__}: {exc}")

    if os.path.isdir(hf_home):
        print(f"cache size: {dir_size_mb(hf_home):,.0f} MB under {hf_home}")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
