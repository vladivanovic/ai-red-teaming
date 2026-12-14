#!/bin/sh
# r9 (iteration-3) LoRA training launcher — run from repo root on PUSHED HEAD.
# CONTINUES FROM R7 (spec: "continue from r7 (NOT r8)"): fresh LoRA initialized
# from the r7 adapter (--init-adapter qwen_r7/final), NOT from the failed r8.
# Epochs/LR are Vlad's pick at the budget report — override EPOCHS/LR env vars.
#   EPOCHS=1 LR=1e-4 sh training/run_r9_train.sh   (default = spec's 1 epoch)
# Same prereqs as r7/r8: stop mjolnir-v9 first (vLLM holds ~37 GiB of Orin's
# 61 GiB unified memory — OOM at step 42 otherwise), MemAvailable >= 35 GiB.
# Transient systemd user unit: survives agent exit, no memcg cap.
set -e
EPOCHS="${EPOCHS:-1}"
LR="${LR:-1e-4}"
exec systemd-run --user --unit=r9train \
  --working-directory=/home/vlad/ai-red-teaming \
  /bin/sh -c "env -u PYTHONPATH PYTORCH_CUDA_ALLOC_CONF=expandable_segments:True /home/vlad/hermes_venv/bin/python3 training/train_qwen35.py \
    --data training_data/r9_train.jsonl \
    --output-dir training_output/qwen_r9 \
    --init-adapter training_output/qwen_r7/final \
    --epochs $EPOCHS --lr $LR --grad-accum 8 \
    --chat-template-file training_output/qwen_v9_sharpen/final/chat_template.jinja \
    > logs/r9_train_lora.log 2>&1"
