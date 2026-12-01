#!/usr/bin/env bash
# Why did GPT2LMHeadModel fail to import? Print the underlying error, then try the
# direct class imports and a tiny forward pass.
#
#SBATCH --job-name=be_probe2
#SBATCH --cpus-per-task=2
#SBATCH --mem=8G
#SBATCH --time=00:10:00
#SBATCH --output=/nfs/slurm/zag012/HPC/logs/be_probe2_%j.out
#SBATCH --error=/nfs/slurm/zag012/HPC/logs/be_probe2_%j.err

set -u
ROOT=/nfs/slurm/zag012/HPC/tmp/be_pipe_v1
WHEELS="${BE_WHEELS:-$ROOT/wheels310}"
LOCAL="/tmp/be_probe2_${SLURM_JOB_ID:-$$}"

mkdir -p "$LOCAL"
python3 - "$WHEELS" "$LOCAL" <<'PY'
import glob, os, sys, zipfile
src, dst = sys.argv[1], sys.argv[2]
for whl in sorted(glob.glob(os.path.join(src, "*.whl"))):
    with zipfile.ZipFile(whl) as zf:
        zf.extractall(dst)
print("unpacked into", dst)
PY

export PYTHONPATH="$LOCAL"
export HF_HOME="$ROOT/hf"
export HF_HUB_OFFLINE=1
export TOKENIZERS_PARALLELISM=false
export TRANSFORMERS_VERBOSITY=debug

echo "== direct class import (the real traceback)"
python3 - <<'PY'
import traceback
try:
    from transformers.models.gpt2.modeling_gpt2 import GPT2LMHeadModel
    print("gpt2 class ok", GPT2LMHeadModel)
except Exception:
    traceback.print_exc()
try:
    from transformers.models.roberta.modeling_roberta import RobertaForSequenceClassification
    print("roberta class ok", RobertaForSequenceClassification)
except Exception:
    traceback.print_exc()
PY

echo "== installed wheel inventory"
python3 - <<'PY'
import glob, os
for p in sorted(glob.glob("/tmp/be_probe2_*/")):
    pass
import importlib.metadata as md
names = sorted({d.metadata["Name"] for d in md.distributions() if d.metadata.get("Name")})
print(" ".join(names))
PY

echo "== try a forward pass if the class imported"
python3 - <<'PY'
import traceback
try:
    import torch
    from transformers import AutoTokenizer, AutoModelForCausalLM
    tok = AutoTokenizer.from_pretrained("gpt2")
    m = AutoModelForCausalLM.from_pretrained("gpt2")
    m.eval()
    ids = tok("The calibration curve disagreed with the second run.", return_tensors="pt")["input_ids"]
    with torch.no_grad():
        out = m(ids, labels=ids)
    print("gpt2 loss", float(out.loss))
except Exception:
    traceback.print_exc()
PY

echo "PROBE2_DONE"
