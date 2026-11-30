#!/bin/bash
set -euo pipefail
ROOT=/nfs/slurm/zag012/HPC/tmp/turnitin_proxy
export HF_HOME=$ROOT/hf
export TRANSFORMERS_CACHE=$ROOT/hf
export HF_HUB_DISABLE_PROGRESS_BARS=1
export TOKENIZERS_PARALLELISM=false
cd "$ROOT/bundle"
"$ROOT/venv/bin/python" run_proxy.py --corpus corpus.json --model "${MODEL:-gpt2}" --out "${OUT:-results_gpt2.csv}" --min-words 30