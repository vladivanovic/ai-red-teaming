#!/bin/sh
# r6 LoRA training launcher — run from repo root on PUSHED HEAD (check-in rule).
# Launches as a transient systemd user unit: Hermes worker memcg OOM-killed the
# shell-launched r5 runs; the unit has no memory cap and survives agent exit.
# Verify on origin before running:  git ls-remote origin refs/heads/round-6-corrected-data
# PREREQ: stop mjolnir-v9 first (vLLM holds ~37 GiB of Orin's 61 GiB UNIFIED
# memory as KV cache; nvidia-smi cannot show it — OOM at step 42 on first try).
set -e
exec systemd-run --user --unit=r6train \
  --working-directory=/home/vlad/ai-red-teaming \
  /bin/sh -c 'env -u PYTHONPATH PYTORCH_CUDA_ALLOC_CONF=expandable_segments:True /home/vlad/hermes_venv/bin/python3 training/train_qwen35.py \
    --data training_data/r6_train.jsonl \
    --output-dir training_output/qwen_r6 \
    --epochs 2 --lr 1e-4 --grad-accum 8 \
    --chat-template-file training_output/qwen_v9_sharpen/final/chat_template.jinja \
    > logs/r6_train_lora.log 2>&1'
