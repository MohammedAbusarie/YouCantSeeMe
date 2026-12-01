#!/usr/bin/env bash
# GPU battery: adds the curvature detector (t3) and the supervised classifiers (t4).
# One A100 MIG slice is enough for gpt2 / roberta-base; gpt2-large and Binoculars
# need the whole card, which is why they stay gated behind env flags.
#
#   cd $BE_ROOT && sbatch ../detector_pipeline/slurm/pipeline_gpu.sbatch [run-name]
#
#SBATCH --job-name=be_pipe_gpu
#SBATCH --cpus-per-task=8
#SBATCH --mem=48G
#SBATCH --time=06:00:00
#SBATCH --gres=gpu:a100_1g.20gb:1
# cluster rule: Slurm output must live under /nfs/slurm/zag012/HPC/logs
#SBATCH --output=/nfs/slurm/zag012/HPC/logs/be_pipe_gpu_%j.out
#SBATCH --error=/nfs/slurm/zag012/HPC/logs/be_pipe_gpu_%j.err

set -euo pipefail

ROOT="${SLURM_SUBMIT_DIR:?submit this script from the pipeline root}"
RUN="${1:-gpu_$(date -u +%Y%m%d-%H%M%S)}"

# shellcheck disable=SC1091
source "$ROOT/env.sh"
cd "$ROOT"

echo "root $BE_ROOT"
echo "run  $RUN"
nvidia-smi --query-gpu=name,memory.total --format=csv,noheader || true

python run_pipeline.py selftest >/dev/null && echo "selftest ok"
python run_pipeline.py detectors --battery sota

if [ -f corpus/corpus.jsonl ]; then
  python run_pipeline.py validate --corpus corpus/corpus.jsonl --battery sota --run "${RUN}_validate"
fi

if [ -f corpus/pairs.csv ]; then
  python run_pipeline.py paired --pairs corpus/pairs.csv --battery sota --run "${RUN}_paired"
  python run_pipeline.py fuse --run "${RUN}_paired" \
    ${BE_LABELS:+--labels "$BE_LABELS"} \
    ${BE_PERCENT:+--percent "$BE_PERCENT"} \
    --battery sota
  python run_pipeline.py report --run "${RUN}_paired"
fi

echo "done."
