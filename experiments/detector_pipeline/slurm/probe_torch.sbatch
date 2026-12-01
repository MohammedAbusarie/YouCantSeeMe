#!/usr/bin/env bash
# Ten-minute smoke test: unpack the wheelhouse onto local disk, import torch, load
# the two tokenizers from the offline cache. If this passes, the long job can run.
#
#SBATCH --job-name=be_probe
#SBATCH --cpus-per-task=2
#SBATCH --mem=8G
#SBATCH --time=00:10:00
#SBATCH --output=/nfs/slurm/zag012/HPC/logs/be_probe_%j.out
#SBATCH --error=/nfs/slurm/zag012/HPC/logs/be_probe_%j.err

set -x
ROOT=/nfs/slurm/zag012/HPC/tmp/be_pipe_v1
WHEELS="${BE_WHEELS:-$ROOT/wheels310}"
LOCAL="/tmp/be_probe_${SLURM_JOB_ID:-$$}"

echo "host $(hostname) job ${SLURM_JOB_ID:-none}"
echo "root $ROOT"
echo "wheels $WHEELS"

mkdir -p "$LOCAL" || exit 1
python3 - "$WHEELS" "$LOCAL" <<'PY'
import glob
import os
import sys
import zipfile

src, dst = sys.argv[1], sys.argv[2]
wheels = sorted(glob.glob(os.path.join(src, "*.whl")))
for whl in wheels:
    with zipfile.ZipFile(whl) as zf:
        zf.extractall(dst)
print("unpacked", len(wheels), "wheels into", dst)
PY

export PYTHONPATH="$LOCAL"
export HF_HOME="$ROOT/hf"
export HF_HUB_OFFLINE=1
export TOKENIZERS_PARALLELISM=false

python3 -c "import sys; print('python', sys.version.split()[0])"
python3 -c "import torch; print('torch', torch.__version__); print('cuda', torch.cuda.is_available())"
python3 -c "import transformers; print('transformers', transformers.__version__)"

python3 - <<'PY'
from transformers import AutoTokenizer
for repo in ("gpt2", "roberta-base-openai-detector"):
    tok = AutoTokenizer.from_pretrained(repo)
    print("tokenizer ok:", repo, type(tok).__name__)
PY

python3 - <<'PY'
import torch
from transformers import AutoModelForCausalLM, AutoModelForSequenceClassification

m = AutoModelForCausalLM.from_pretrained("gpt2")
m.eval()
enc = m  # keep a reference so the load is not optimised away
print("gpt2 params:", sum(p.numel() for p in m.parameters()))
c = AutoModelForSequenceClassification.from_pretrained("roberta-base-openai-detector")
c.eval()
print("classifier labels:", c.config.id2label)
PY

echo "PROBE_DONE"
