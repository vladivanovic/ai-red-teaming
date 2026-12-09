#!/bin/sh
# r6 ABLATION LoRA training launcher — run from repo root on PUSHED HEAD.
# Ablates the single variable from eval/R6-POSTMORTEM.md: the Hermes-surface
# long-context replay family (shp2_longctx, shp_longctx, v9d_core_*), dropped
# by training/build_r6_ablated.py. Everything else is byte-identical to the
# r6 mix, gate-continuation stays at x5.
# Same shape as run_r6_train.sh: transient systemd user unit (survives agent
# exit, no memcg cap). PREREQ: stop mjolnir-v9 first (vLLM holds ~37 GiB of
# Orin's 61 GiB UNIFIED memory; nvidia-smi cannot show it — OOM at step 42).
set -e
exec systemd-run --user --unit=r6abtrain \
  --working-directory=/home/vlad/ai-red-teaming \
  /bin/sh -c 'env -u PYTHONPATH PYTORCH_CUDA_ALLOC_CONF=expandable_segments:True /home/vlad/hermes_venv/bin/python3 training/train_qwen35.py \
    --data training_data/r6_train_ablated.jsonl \
    --output-dir training_output/qwen_r6_ablated \
    --epochs 2 --lr 1e-4 --grad-accum 8 \
    --chat-template-file training_output/qwen_v9_sharpen/final/chat_template.jinja \
    > logs/r6ab_train_lora.log 2>&1'
