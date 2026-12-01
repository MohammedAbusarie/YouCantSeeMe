#!/usr/bin/env bash
# Scan one document (the untampered master, or any variant) and report what the
# mimic predicts about it. This is the "run the scan on the Word file" job.
#
#   cd $BE_ROOT && sbatch slurm/scan_docx.sbatch <variant-name> <text-or-docx> [more files...]
#
# The detectors only see text, so the uploaded artifact is the extracted text layer
# (one paragraph per line), not the 14 MB docx.
#
#SBATCH --job-name=be_scan
#SBATCH --cpus-per-task=8
#SBATCH --mem=32G
#SBATCH --time=01:30:00
#SBATCH --output=/nfs/slurm/zag012/HPC/logs/be_scan_%j.out
#SBATCH --error=/nfs/slurm/zag012/HPC/logs/be_scan_%j.err

set -uo pipefail

ROOT="${SLURM_SUBMIT_DIR:?submit this script from the pipeline root}"
WHEELS="${BE_WHEELS:-$ROOT/wheels310}"
LOCAL="/tmp/be_scan_${SLURM_JOB_ID:-$$}"
SURROGATE="${BE_SURROGATE:-$ROOT/runs/sota1/surrogate.json}"

FILES=("$@")
if [ ${#FILES[@]} -eq 0 ]; then
  FILES=("corpus/clean_master.txt")
fi

echo "== job ${SLURM_JOB_ID:-local} on $(hostname)"
echo "== root $ROOT"
echo "== files ${FILES[*]}"
echo "== surrogate $SURROGATE"

mkdir -p "$LOCAL"
python3 - "$WHEELS" "$LOCAL" <<'PY'
import glob, os, sys, zipfile
src, dst = sys.argv[1], sys.argv[2]
wheels = sorted(glob.glob(os.path.join(src, "*.whl")))
for whl in wheels:
    with zipfile.ZipFile(whl) as zf:
        zf.extractall(dst)
print(f"unpacked {len(wheels)} wheels")
PY

export PYTHONPATH="$LOCAL:$ROOT"
export HF_HOME="$ROOT/hf"
export HF_HUB_OFFLINE=1
export TOKENIZERS_PARALLELISM=false
export OMP_NUM_THREADS="${SLURM_CPUS_PER_TASK:-8}"

cd "$ROOT" || exit 1

python3 - <<'PY'
import torch, transformers
print("torch", torch.__version__, "| transformers", transformers.__version__)
PY

for f in "${FILES[@]}"; do
  name=$(basename "$f")
  name="${name%.*}"
  echo
  echo "===== scanning $f as variant '$name'"
  python3 run_pipeline.py scan-doc \
      --path "$f" \
      --variant "$name" \
      --surrogate "$SURROGATE" \
      --run "scan_${name}" \
      --min-words 25 || echo "scan failed for $f"
done

echo
echo "== done"
