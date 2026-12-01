"""Prefetch model weights on a node that has internet, before submitting a batch job.

Compute nodes on this cluster do not reach the internet, so any ``from_pretrained``
call inside an sbatch script fails unless the cache inside ``HF_HOME`` is already
warm. Run this on the login node once after bootstrap:

    source env.sh && python slurm/prefetch.py            # default set
    source env.sh && python slurm/prefetch.py --only gpt2

It prints, per repo, whether the weights are present and their size, so the batch
job can be checked against the same list.
"""

from __future__ import annotations

import argparse
import os
import sys
import time

#: default set: enough for t2 (perplexity), t3 (curvature) and one t4 classifier
DEFAULT = [
    ("gpt2", "causal"),
    ("roberta-base-openai-detector", "classifier"),
    ("Hello-SimpleAI/chatgpt-detector-roberta", "classifier"),
]


def _size_of_cache() -> int:
    root = os.environ.get("HF_HOME") or os.path.expanduser("~/.cache/huggingface")
    total = 0
    for base, _dirs, files in os.walk(root):
        for f in files:
            try:
                total += os.path.getsize(os.path.join(base, f))
            except OSError:
                pass
    return total


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", nargs="*", default=None, help="subset of repo ids")
    ap.add_argument("--skip-classifiers", action="store_true")
    args = ap.parse_args()

    try:
        from transformers import AutoModelForCausalLM, AutoModelForSequenceClassification, AutoTokenizer
    except Exception as exc:  # noqa: BLE001
        print(f"transformers missing: {exc}", file=sys.stderr)
        return 2

    wanted = [p for p in DEFAULT if not args.only or p[0] in args.only]
    if args.skip_classifiers:
        wanted = [p for p in wanted if p[1] != "classifier"]

    print(f"HF_HOME={os.environ.get('HF_HOME', '(unset)')}")
    for repo, kind in wanted:
        t0 = time.time()
        try:
            AutoTokenizer.from_pretrained(repo)
            if kind == "causal":
                AutoModelForCausalLM.from_pretrained(repo)
            else:
                AutoModelForSequenceClassification.from_pretrained(repo)
        except Exception as exc:  # noqa: BLE001
            print(f"FAIL {repo:<44} {type(exc).__name__}: {exc}")
            continue
        dt = time.time() - t0
        print(f"ok   {repo:<44} {kind:<10} {dt:6.1f}s")

    mb = _size_of_cache() / (1024 * 1024)
    print(f"cache size: {mb:,.0f} MB under {os.environ.get('HF_HOME', '~/.cache/huggingface')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
