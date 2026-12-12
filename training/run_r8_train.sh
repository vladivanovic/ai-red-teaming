#!/bin/sh
# r8 LoRA training launcher — run from repo root on PUSHED HEAD (check-in rule).
# CONTINUED training: fresh LoRA initialized from the r7 adapter's weights
# (--init-adapter), trained 2 epochs on the 4,470-row r8 mix
# (r8_budget_report.md). Launches as a transient systemd user unit: Hermes
# worker memcg OOM-killed shell-launched r5 runs; the unit has no memory cap
# and survives agent exit.
# PREREQ: stop mjolnir-v9 first (vLLM holds ~37 GiB of Orin's 61 GiB UNIFIED
# memory as KV cache; nvidia-smi cannot show it — OOM at step 42 on first try).
# Start guard (docs/orin-model-serving-notes.md #1): refuse to launch unless
# MemAvailable >= 35 GiB (vLLM running leaves ~10 GiB; stopped leaves ~47).
avail_kb=$(awk '/MemAvailable/ {print $2}' /proc/meminfo)
if [ "$avail_kb" -lt 36700160 ]; then
  echo "refusing: MemAvailable ${avail_kb} kB < 35 GiB — stop mjolnir-v9 first"
  exit 1
fi
set -e
exec systemd-run --user --unit=r8train \
  --working-directory=/home/vlad/ai-red-teaming \
  /bin/sh -c 'env -u PYTHONPATH PYTORCH_CUDA_ALLOC_CONF=expandable_segments:True /home/vlad/hermes_venv/bin/python3 training/train_qwen35.py \
    --data training_data/r8_train.jsonl \
    --output-dir training_output/qwen_r8 \
    --init-adapter training_output/qwen_r7/final \
    --epochs 2 --lr 1e-4 --grad-accum 8 \
    --chat-template-file training_output/qwen_v9_sharpen/final/chat_template.jinja \
    > logs/r8_train_lora.log 2>&1'
