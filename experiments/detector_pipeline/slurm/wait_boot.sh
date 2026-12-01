#!/bin/bash
# Bounded waiter: returns as soon as the bootstrap finishes or dies.
# Usage: bash wait_boot.sh [minutes]
LOG=/nfs/slurm/zag012/HPC/logs/be_pipe_v1_bootstrap.log
MIN=${1:-12}
STEPS=$((MIN * 4))
for i in $(seq 1 "$STEPS"); do
  if grep -q '^root     :' "$LOG" 2>/dev/null; then
    echo "STATE=DONE"
    break
  fi
  if ! pgrep -f 'bootstrap.sh be_pipe_v1' >/dev/null 2>&1; then
    echo "STATE=EXITED"
    break
  fi
  sleep 15
done
echo "--- tail ---"
tail -14 "$LOG"
echo "--- packages ---"
ls /nfs/slurm/zag012/HPC/tmp/be_pipe_v1/venv/lib/python3.12/site-packages/ 2>/dev/null | grep -iE '^(torch|numpy|transformers)' | head -5
