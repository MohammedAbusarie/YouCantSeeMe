#!/bin/bash
# Rebuild the root the fast way:
#   * a small NFS venv that only carries pip, transformers, numpy, hub, pymupdf
#   * a wheelhouse on NFS, so a compute job can install torch into a LOCAL-disk venv
#     in seconds instead of writing 1.3 GB over NFS
# Everything stays inside $ROOT. Nothing else on the cluster is touched.
set -u

ROOT=/nfs/slurm/zag012/HPC/tmp/be_pipe_v1
cd "$ROOT" || exit 1

echo "== stopping the slow NFS install (own processes only)"
pkill -f 'bootstrap.sh be_pipe_v1' 2>/dev/null
pkill -f "$ROOT/venv/bin/python -m pip install" 2>/dev/null
sleep 2
pgrep -af 'pip install' | head -3

echo "== resetting the venv (no torch on NFS)"
rm -rf "$ROOT/venv" "$ROOT/wheels"
python3 -m venv --without-pip "$ROOT/venv" || exit 1
"$ROOT/venv/bin/python" "$ROOT/get-pip.py" --no-warn-script-location >/dev/null 2>&1
"$ROOT/venv/bin/python" -m pip --version || exit 1

echo "== wheelhouse: torch (CPU) and friends"
"$ROOT/venv/bin/python" -m pip download -d "$ROOT/wheels" torch \
    --index-url https://download.pytorch.org/whl/cpu || echo "TORCH_DOWNLOAD_FAILED"
"$ROOT/venv/bin/python" -m pip download -d "$ROOT/wheels" transformers numpy huggingface_hub pymupdf \
    || echo "DEPS_DOWNLOAD_FAILED"

echo "== small packages into the NFS venv (fast)"
"$ROOT/venv/bin/python" -m pip install --quiet transformers numpy huggingface_hub pymupdf \
    || echo "SMALL_INSTALL_FAILED"

echo "== wheelhouse contents"
ls -la "$ROOT/wheels" | head -20
du -sh "$ROOT/wheels" 2>/dev/null

echo "== SETUP2_DONE"
