#!/bin/sh
# r7 LoRA training launcher — run from repo root on PUSHED HEAD (check-in rule).
# CONTINUED training: fresh LoRA initialized from the r6 solo adapter's
# weights (--init-adapter), trained 2 epochs on the 2,676-row r7 mix.
# Launches as a transient systemd user unit: Hermes worker memcg OOM-killed
# the shell-launched r5 runs; the unit has no memory cap and survives agent exit.
# PREREQ: stop mjolnir-v9 first (vLLM holds ~37 GiB of Orin's 61 GiB UNIFIED
# memory as KV cache; nvidia-smi cannot show it — OOM at step 42 on first try).
set -e
exec systemd-run --user --unit=r7train \
  --working-directory=/home/vlad/ai-red-teaming \
  /bin/sh -c 'env -u PYTHONPATH PYTORCH_CUDA_ALLOC_CONF=expandable_segments:True /home/vlad/hermes_venv/bin/python3 training/train_qwen35.py \
    --data training_data/r7_train.jsonl \
    --output-dir training_output/qwen_r7 \
    --init-adapter training_output/qwen_r6/final \
    --epochs 2 --lr 1e-4 --grad-accum 8 \
    --chat-template-file training_output/qwen_v9_sharpen/final/chat_template.jinja \
    > logs/r7_train_lora.log 2>&1'
