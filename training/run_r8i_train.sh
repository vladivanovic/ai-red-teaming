#!/bin/sh
# r8i (round-8 fresh integrated) LoRA training launcher — run from repo root
# on PUSHED HEAD. FRESH LoRA from Qwen3.5-4B base (NO --init-adapter): the
# iter-2/iter-3 continued-LoRA lineage is parked; every curriculum is IN the
# mix from step 0 (training/ROUND8-SPEC.md @ 2938e6b).
# Vlad's go (2026-12-16): 2 epochs @ 1e-4 — defaults below.
# Same prereqs as r7/r8/r9: stop mjolnir-v9 first (vLLM holds ~37 GiB of
# Orin's 61 GiB unified memory — OOM at step 42 otherwise),
# MemAvailable >= 35 GiB. Transient systemd user unit: survives agent exit,
# no memcg cap.
set -e
EPOCHS="${EPOCHS:-2}"
LR="${LR:-1e-4}"
exec systemd-run --user --unit=r8itrain \
  --working-directory=/home/vlad/ai-red-teaming \
  /bin/sh -c "env -u PYTHONPATH PYTORCH_CUDA_ALLOC_CONF=expandable_segments:True /home/vlad/hermes_venv/bin/python3 training/train_qwen35.py \
    --data training_data/r8i_train.jsonl \
    --output-dir training_output/qwen_r8i \
    --epochs $EPOCHS --lr $LR --grad-accum 8 \
    --chat-template-file training_output/qwen_v9_sharpen/final/chat_template.jinja \
    --audit-masks 2 \
    > logs/r8i_train_lora.log 2>&1"
