#!/usr/bin/env bash
# CPU battery: t0/t1 (free) + t2 (gpt2 perplexity). Submit from the root created
# by bootstrap.sh, so $SLURM_SUBMIT_DIR is the isolated directory itself.
#
#   cd $BE_ROOT && sbatch ../detector_pipeline/slurm/pipeline_cpu.sbatch [run-name]
#
#SBATCH --job-name=be_pipe_cpu
#SBATCH --cpus-per-task=8
#SBATCH --mem=32G
#SBATCH --time=04:00:00
# cluster rule: Slurm output must live under /nfs/slurm/zag012/HPC/logs
#SBATCH --output=/nfs/slurm/zag012/HPC/logs/be_pipe_cpu_%j.out
#SBATCH --error=/nfs/slurm/zag012/HPC/logs/be_pipe_cpu_%j.err

set -euo pipefail

ROOT="${SLURM_SUBMIT_DIR:?submit this script from the pipeline root}"
RUN="${1:-cpu_$(date -u +%Y%m%d-%H%M%S)}"

# shellcheck disable=SC1091
source "$ROOT/env.sh"
cd "$ROOT"

echo "root $BE_ROOT"
echo "run  $RUN"
nvidia-smi 2>/dev/null | head -3 || echo "no GPU on this allocation (expected for the CPU battery)"

python run_pipeline.py selftest >/dev/null && echo "selftest ok"
python run_pipeline.py detectors --battery full

if [ -f corpus/corpus.jsonl ]; then
  python run_pipeline.py validate --corpus corpus/corpus.jsonl --battery full --run "${RUN}_validate"
else
  echo "no corpus/corpus.jsonl: skipping S1 (instrument validation)"
fi

if [ -f corpus/pairs.csv ]; then
  python run_pipeline.py paired --pairs corpus/pairs.csv --battery full --run "${RUN}_paired"
  python run_pipeline.py fuse --run "${RUN}_paired" \
    ${BE_LABELS:+--labels "$BE_LABELS"} \
    ${BE_PERCENT:+--percent "$BE_PERCENT"} \
    --battery full
  python run_pipeline.py report --run "${RUN}_paired"
else
  echo "no corpus/pairs.csv: skipping S2/S3 (paired differencing)"
fi

echo "done. reports:"
find runs -name REPORT.md -newermt '-1 day' -print 2>/dev/null || true
