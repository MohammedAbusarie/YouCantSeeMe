#!/usr/bin/env bash
# Create a brand-new, self-contained pipeline root. Refuses to touch anything that
# already exists and refuses the protected trees outright.
#
#   bash bootstrap.sh be_pipe_20261201          # t0..t3 on CPU (installs torch)
#   BE_SKIP_TORCH=1 bash bootstrap.sh be_lex    # t0/t1 only, ~5 s, no downloads
#
# Layout created:
#   $ROOT/venv      own interpreter, never the shared one
#   $ROOT/hf        own HF cache, so no shared cache is written
#   $ROOT/corpus    input corpus and pairs.csv
#   $ROOT/artifacts immutable submitted files
#   $ROOT/runs      pipeline runs (all writes land here)
#   $ROOT/logs      slurm logs
#   $ROOT/env.sh    the environment the batch scripts source

set -euo pipefail

ROOT_NAME="${1:-}"
if [ -z "$ROOT_NAME" ]; then
  echo "usage: bootstrap.sh <new-root-name>" >&2
  exit 64
fi

SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PARENT="${BE_PARENT:-/nfs/slurm/zag012/HPC/tmp}"
ROOT="$PARENT/$ROOT_NAME"

# --- the isolation contract, enforced before anything is created ------------ #
case "$ROOT" in
  */turnitin_proxy|*/turnitin_proxy/*|*/venv|*/venv/*|*/home|*/home/*)
    echo "refusing: $ROOT is a protected tree" >&2
    exit 65
    ;;
esac
if [ -e "$ROOT" ]; then
  echo "refusing: $ROOT already exists (pick a new name; nothing is overwritten)" >&2
  exit 66
fi

mkdir -p "$ROOT"/{venv,hf,corpus,runs,artifacts,logs}
cp -r "$SRC/pipeline" "$SRC/run_pipeline.py" "$SRC/docs" "$SRC/tests" "$SRC/README.md" "$ROOT"/
if [ -d "$SRC/examples" ]; then cp -r "$SRC/examples" "$ROOT"/; fi
if [ -d "$SRC/slurm" ]; then cp -r "$SRC/slurm" "$ROOT"/; fi

PY="${BE_PYTHON:-python3}"
echo "== interpreter: $($PY -V 2>&1)"

# ensurepip is absent on this image, so the venv is built without pip and pip is
# bootstrapped from get-pip.py. Idempotent: a second run reuses the venv.
if [ ! -x "$ROOT/venv/bin/python" ]; then
  "$PY" -m venv --without-pip "$ROOT/venv"
fi
if ! "$ROOT/venv/bin/python" -c "import pip" >/dev/null 2>&1; then
  curl -fsSL https://bootstrap.pypa.io/get-pip.py -o "$ROOT/get-pip.py"
  "$ROOT/venv/bin/python" "$ROOT/get-pip.py" --no-warn-script-location >/dev/null
fi
"$ROOT/venv/bin/python" -m pip install --quiet --disable-pip-version-check --upgrade pip >/dev/null

if [ "${BE_SKIP_TORCH:-0}" != "1" ]; then
  echo "== installing CPU torch (this is the slow part)"
  "$ROOT/venv/bin/python" -m pip install --quiet --disable-pip-version-check \
    torch --index-url https://download.pytorch.org/whl/cpu
fi
"$ROOT/venv/bin/python" -m pip install --quiet --disable-pip-version-check transformers numpy pymupdf

cat > "$ROOT/env.sh" <<EOF
# sourced by the slurm batch scripts; nothing outside \$BE_ROOT is touched
export BE_ROOT="$ROOT"
export HF_HOME="$ROOT/hf"
export TRANSFORMERS_CACHE="$ROOT/hf/transformers"
export HF_HUB_DISABLE_TELEMETRY=1
export HF_HUB_ENABLE_HF_TRANSFER=0
export TOKENIZERS_PARALLELISM=false
export PYTHONHASHSEED=0
export OMP_NUM_THREADS="\${SLURM_CPUS_PER_TASK:-4}"
export PATH="$ROOT/venv/bin:\$PATH"
export PYTHONPATH="$ROOT:\${PYTHONPATH:-}"
# point at the repository's backend if it lives on the cluster; harmless if not
if [ -d "\${BE_REPO:-/nfs/slurm/zag012/HPC/YouCantSeeMe}/backend/blindeyes" ]; then
  export BLINDEYES_BACKEND="\${BE_REPO:-/nfs/slurm/zag012/HPC/YouCantSeeMe}/backend"
fi
EOF

cat > "$ROOT/README_FIRST.md" <<EOF
# $ROOT_NAME

Created $(date -u +%Y-%m-%dT%H:%M:%SZ) by detector_pipeline/slurm/bootstrap.sh.

Everything this root will ever write lives under \`$ROOT\`. It does not read or
write any other experiment, and \`pipeline/guard.py\` refuses the paths that
belong to other work.

\`\`\`bash
source $ROOT/env.sh
python run_pipeline.py selftest                 # ~2 s, no model, must print "all_pass": true
python run_pipeline.py detectors --battery light
python run_pipeline.py validate --corpus corpus/corpus.jsonl --battery light
sbatch slurm/pipeline_cpu.sbatch         # t0/t1/t2, CPU only
sbatch slurm/pipeline_gpu.sbatch         # t3/t4 when a GPU slice is free
\`\`\`
EOF

echo "== selftest"
cd "$ROOT"
source "$ROOT/env.sh"
python run_pipeline.py selftest | tail -5

echo
echo "root     : $ROOT"
echo "env      : source $ROOT/env.sh"
echo "next     : copy corpus.jsonl and pairs.csv into $ROOT/corpus, then"
echo "           sbatch $SRC/slurm/pipeline_cpu.sbatch"
