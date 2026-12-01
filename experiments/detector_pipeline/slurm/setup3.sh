#!/bin/bash
# The compute nodes run Python 3.10.12 while the login node runs 3.12.3, so a
# wheelhouse built with the local interpreter is useless on the node (torch fails
# with a C-extension mismatch). Build a cp310 wheelhouse explicitly.
set -u

ROOT=/nfs/slurm/zag012/HPC/tmp/be_pipe_v1
PY="$ROOT/venv/bin/python"
cd "$ROOT" || exit 1

ABI="--abi cp310 --abi abi3 --abi none"
COMMON="--only-binary=:all: --python-version 310 --implementation cp $ABI"

rm -rf "$ROOT/wheels310"
mkdir -p "$ROOT/wheels310"

echo "== torch (CPU) for cp310"
"$PY" -m pip download -d "$ROOT/wheels310" $COMMON torch \
    --index-url https://download.pytorch.org/whl/cpu || echo "TORCH_FAILED"

echo "== runtime deps for cp310"
"$PY" -m pip download -d "$ROOT/wheels310" $COMMON \
    transformers numpy huggingface_hub pymupdf || echo "DEPS_FAILED"

echo "== contents"
ls "$ROOT/wheels310" | tr '\n' ' '
echo
echo "SETUP3_DONE"
