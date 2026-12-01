#!/usr/bin/env bash
# The first real measurement: perplexity + curvature + classifiers against the
# scanner's own paragraph mask, then the ranking loop over the three builds.
#
#   cd $BE_ROOT && sbatch slurm/surrogate.sbatch [run-name]
#
# Expects corpus/corpus.jsonl (id,doc,index,text,label) and a warm HF cache
# (run `python slurm/prefetch.py` on the login node first: compute nodes have no
# internet). Writes everything under $BE_ROOT/runs/<run-name>/.
#
#SBATCH --job-name=be_surrogate
#SBATCH --cpus-per-task=8
#SBATCH --mem=32G
#SBATCH --time=04:00:00
#SBATCH --output=/nfs/slurm/zag012/HPC/logs/be_surrogate_%j.out
#SBATCH --error=/nfs/slurm/zag012/HPC/logs/be_surrogate_%j.err

set -euo pipefail

ROOT="${SLURM_SUBMIT_DIR:?submit this script from the pipeline root}"
RUN="${1:-sota_$(date -u +%Y%m%d-%H%M%S)}"

# shellcheck disable=SC1091
source "$ROOT/env.sh"
cd "$ROOT"

echo "== root $BE_ROOT"
echo "== run  $RUN"
echo "== job  ${SLURM_JOB_ID:-local}"
python -c "import torch, transformers; print('torch', torch.__version__, '| transformers', transformers.__version__)"
python -c "import torch; print('cuda available:', torch.cuda.is_available())"

echo
echo "== detectors that actually load here"
python run_pipeline.py detectors --battery sota

if [ ! -f corpus/corpus.jsonl ]; then
  echo "missing corpus/corpus.jsonl -- nothing to score" >&2
  exit 2
fi

echo
echo "== S5: mimic of the scanner's paragraph mask (leave-one-document-out)"
python run_pipeline.py surrogate --corpus corpus/corpus.jsonl --battery sota --run "$RUN" --min-words 25

echo
echo "== S6: rank the three builds by predicted flag share"
python - <<'PY' "$RUN"
import csv, json, os, sys

run = sys.argv[1]
root = os.environ.get("BE_ROOT", ".")
src = os.path.join(root, "runs", run, "scores.csv")
dst = os.path.join(root, "runs", run, "variant_scores.csv")
if not os.path.exists(src):
    print("no scores.csv; skipping ranking")
    raise SystemExit(0)

mapping = {"clean": "clean", "homoglyph": "homoglyph", "cipher": "cipher_ocr"}
with open(src, newline="", encoding="utf-8") as fh, open(dst, "w", newline="", encoding="utf-8") as out:
    reader = csv.DictReader(fh)
    writer = csv.DictWriter(out, fieldnames=["variant", "doc", "id", "detector", "value"])
    writer.writeheader()
    for row in reader:
        variant = mapping.get(row["doc"])
        if variant is None:
            continue
        writer.writerow({
            "variant": variant,
            "doc": "manuscript_a",
            "id": row["id"],
            "detector": row["detector"],
            "value": row["value"],
        })
print("wrote", dst)
PY

python run_pipeline.py redteam --scores "runs/$RUN/variant_scores.csv" --run "$RUN" || true

echo
echo "== done. artifacts:"
ls -la "runs/$RUN" || true
