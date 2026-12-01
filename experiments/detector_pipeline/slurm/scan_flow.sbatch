#!/usr/bin/env bash
# One job, two steps:
#   1. refit the mimic from the existing scores (no models needed -- pure python)
#   2. scan the untampered master and the encoded variant through it
#
#   cd $BE_ROOT && sbatch slurm/scan_flow.sbatch [scores.csv] [files...]
#
# The refit is required because the first surrogate was fitted before the
# standardisation fix: its coefficients are on a standardised scale with no stored
# centres/scales, so its predictions saturated and it must be rebuilt.
#
#SBATCH --job-name=be_scanflow
#SBATCH --cpus-per-task=8
#SBATCH --mem=32G
#SBATCH --time=02:00:00
#SBATCH --output=/nfs/slurm/zag012/HPC/logs/be_scanflow_%j.out
#SBATCH --error=/nfs/slurm/zag012/HPC/logs/be_scanflow_%j.err

set -uo pipefail

ROOT="${SLURM_SUBMIT_DIR:?submit this script from the pipeline root}"
WHEELS="${BE_WHEELS:-$ROOT/wheels310}"
LOCAL="/tmp/be_flow_${SLURM_JOB_ID:-$$}"
SCORES="${1:-runs/sota1/scores.csv}"
shift || true
FILES=("$@")
if [ ${#FILES[@]} -eq 0 ]; then
  FILES=("corpus/clean_master.txt" "corpus/blind_eagle_targeted.txt")
fi

cd "$ROOT" || exit 1
echo "== job ${SLURM_JOB_ID:-local} on $(hostname)"
echo "== refit from $SCORES"
echo "== files ${FILES[*]}"

export PYTHONPATH="$ROOT"

echo
echo "===== step 1: refit the mimic (with the standardisation stored)"
python3 run_pipeline.py surrogate --from-scores "$SCORES" --run sota2
REFIT=$?
echo "refit exit $REFIT"
SURROGATE="$ROOT/runs/sota2/surrogate.json"
if [ ! -f "$SURROGATE" ]; then
  echo "refit produced no surrogate; aborting" >&2
  exit 2
fi
python3 - "$SURROGATE" <<'PY'
import json, sys
s = json.load(open(sys.argv[1], encoding="utf-8"))
print("surrogate verdict:", s.get("verdict"), "| auc", s.get("auc_oof"))
print("has centres/scales:", "centres" in s and "scales" in s)
print("detectors:", s.get("detectors"))
PY

echo
echo "===== step 2: unpack the runtime onto local disk"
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

python3 -c "import torch, transformers; print('torch', torch.__version__, '| transformers', transformers.__version__)"

for f in "${FILES[@]}"; do
  name=$(basename "$f"); name="${name%.*}"
  echo
  echo "===== scanning $f as '$name'"
  python3 run_pipeline.py scan-doc --path "$f" --variant "$name" \
      --surrogate "$SURROGATE" --run "scan_${name}" --min-words 25 --top 12 \
      || echo "scan failed for $f"
done

echo
echo "== done"
