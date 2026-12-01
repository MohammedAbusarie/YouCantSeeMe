#!/bin/bash
# Warm the model cache from the login node without waiting for the NFS venv:
# unpack the wheelhouse into the node's local /tmp and use that interpreter.
# Downloading weights is network-bound work, not compute, so this stays off the
# compute nodes (which have no internet) and off any shared environment.
set -u

ROOT=/nfs/slurm/zag012/HPC/tmp/be_pipe_v1
LOCAL=/tmp/be_py_login

echo "== unpacking wheels into $LOCAL"
rm -rf "$LOCAL"
mkdir -p "$LOCAL"
python3 - "$ROOT/wheels" "$LOCAL" <<'PY'
import glob
import os
import sys
import zipfile

src, dst = sys.argv[1], sys.argv[2]
wheels = sorted(glob.glob(os.path.join(src, "*.whl")))
for whl in wheels:
    with zipfile.ZipFile(whl) as zf:
        zf.extractall(dst)
print(f"unpacked {len(wheels)} wheels")
PY

export PYTHONPATH="$LOCAL"
export HF_HOME="$ROOT/hf"
export HF_HUB_DISABLE_TELEMETRY=1
export TOKENIZERS_PARALLELISM=false

python3 -c "import huggingface_hub; print('hub', huggingface_hub.__version__)" || exit 1

echo "== downloading weights into $HF_HOME"
python3 "$ROOT/slurm/prefetch_hub.py"
RC=$?

echo "== cache"
du -sh "$HF_HOME" 2>/dev/null
echo "PREFETCH_DONE rc=$RC"
