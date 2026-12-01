#!/usr/bin/env bash
# The first real measurement, run the fast way: the Python environment is unpacked
# from the NFS wheelhouse into the node's LOCAL disk at job start, so nothing writes
# 1.3 GB over NFS and the job does not depend on the shared venv (whose torch is
# broken: ModuleNotFoundError: torch._module 'torch._utils').
#
#   cd $BE_ROOT && sbatch slurm/surrogate_local.sbatch [run-name]
#
# Prerequisites, both on the login node (compute nodes have no internet):
#   python slurm/prefetch_hub.py         # warms $BE_ROOT/hf with the weights
#
# Env knobs: BE_LIMIT (paragraph cap), BE_ONLY (detector list), BE_MIN_WORDS.
#
#SBATCH --job-name=be_surr
#SBATCH --cpus-per-task=8
#SBATCH --mem=48G
#SBATCH --time=03:00:00
#SBATCH --output=/nfs/slurm/zag012/HPC/logs/be_surr_%j.out
#SBATCH --error=/nfs/slurm/zag012/HPC/logs/be_surr_%j.err

set -euo pipefail

ROOT="${SLURM_SUBMIT_DIR:?submit this script from the pipeline root}"
RUN="${1:-sota_$(date -u +%Y%m%d-%H%M%S)}"
LOCAL="/tmp/be_py_${SLURM_JOB_ID:-$$}"
LIMIT="${BE_LIMIT:-400}"
MIN_WORDS="${BE_MIN_WORDS:-25}"
ONLY="${BE_ONLY:-provenance_risk encoding_anomaly rubric burstiness mattr repetition nominalisation zipf_deviation ppl ppl_sigma roberta_openai}"

export HF_HOME="$ROOT/hf"
export TRANSFORMERS_CACHE="$ROOT/hf/transformers"
export HF_HUB_OFFLINE=1
export TOKENIZERS_PARALLELISM=false
export OMP_NUM_THREADS="${SLURM_CPUS_PER_TASK:-8}"
export PYTHONHASHSEED=0

echo "== job ${SLURM_JOB_ID:-local} on $(hostname)"
echo "== root $ROOT"
echo "== run  $RUN"
echo "== local python $LOCAL"

mkdir -p "$LOCAL"
python3 - "${BE_WHEELS:-$ROOT/wheels310}" "$LOCAL" <<'PY'
import glob
import os
import sys
import zipfile

src, dst = sys.argv[1], sys.argv[2]
wheels = sorted(glob.glob(os.path.join(src, "*.whl")))
for whl in wheels:
    with zipfile.ZipFile(whl) as zf:
        zf.extractall(dst)
print(f"unpacked {len(wheels)} wheels into {dst}")
PY

export PYTHONPATH="$LOCAL:$ROOT"
cd "$ROOT"

python3 - <<'PY'
import torch, transformers, numpy
print("torch", torch.__version__, "| transformers", transformers.__version__, "| numpy", numpy.__version__)
print("cuda available:", torch.cuda.is_available())
PY

echo
echo "== detectors that load in this environment"
python3 run_pipeline.py detectors --battery sota

if [ ! -f corpus/corpus.jsonl ]; then
  echo "missing corpus/corpus.jsonl" >&2
  exit 2
fi

echo
echo "== S5: mimic of the scanner's paragraph mask (leave-one-document-out)"
python3 run_pipeline.py surrogate --corpus corpus/corpus.jsonl --battery sota \
    --only $ONLY --limit "$LIMIT" --min-words "$MIN_WORDS" --run "$RUN"

echo
echo "== S6: rank the builds by predicted flag share"
python3 - "$ROOT" "$RUN" <<'PY'
import csv
import os
import sys

root, run = sys.argv[1], sys.argv[2]
src = os.path.join(root, "runs", run, "scores.csv")
dst = os.path.join(root, "runs", run, "variant_scores.csv")
mapping = {"clean": "clean", "homoglyph": "homoglyph", "cipher": "cipher_ocr"}
if not os.path.exists(src):
    print("no scores.csv; skipping ranking")
    raise SystemExit(0)
with open(src, newline="", encoding="utf-8") as fh, open(dst, "w", newline="", encoding="utf-8") as out:
    reader = csv.DictReader(fh)
    writer = csv.DictWriter(out, fieldnames=["variant", "doc", "id", "detector", "value"])
    writer.writeheader()
    for row in reader:
        variant = mapping.get(row["doc"])
        if variant is None:
            continue
        writer.writerow({"variant": variant, "doc": "manuscript_a", "id": row["id"],
                         "detector": row["detector"], "value": row["value"]})
print("wrote", dst)
PY

python3 run_pipeline.py redteam --scores "runs/$RUN/variant_scores.csv" --run "$RUN" || true

echo
echo "== artifacts in runs/$RUN"
ls -la "runs/$RUN" || true
echo "== DONE"
