#!/bin/sh
# r8i (round-8 fresh integrated) LoRA training launcher — run from repo root
# on PUSHED HEAD. FRESH LoRA from Qwen3.5-4B base (NO --init-adapter): the
# iter-2/iter-3 continued-LoRA lineage is parked; every curriculum is IN the
# mix from step 0 (training/ROUND8-SPEC.md @ 2938e6b).
# Vlad's go (2026-12-16): 2 epochs @ 1e-4 — defaults below.
# Two-phase per train_qwen35.py's own gate: (1) --audit-masks 2 runs the
# assistant-mask audit and EXITS (exit 0 = mask sane; no training happens in
# audit mode); (2) the real train runs only if the audit gate passed.
# Same prereqs as r7/r8/r9: stop mjolnir-v9 first (vLLM holds ~37 GiB of
# Orin's 61 GiB unified memory — OOM at step 42 otherwise),
# MemAvailable >= 35 GiB. Transient systemd user unit: survives agent exit,
# no memcg cap.
set -e
EPOCHS="${EPOCHS:-2}"
LR="${LR:-1e-4}"
PY=/home/vlad/hermes_venv/bin/python3
RUN="env -u PYTHONPATH PYTORCH_CUDA_ALLOC_CONF=expandable_segments:True $PY training/train_qwen35.py"
# Phase 1: mask-audit launch gate (audits 2 rows, exits).
$RUN --data training_data/r8i_train.jsonl \
     --output-dir training_output/qwen_r8i \
     --epochs $EPOCHS --lr $LR --grad-accum 8 \
     --chat-template-file training_output/qwen_v9_sharpen/final/chat_template.jinja \
     --audit-masks 2 > logs/r8i_mask_audit.log 2>&1
grep -q "PASS: assistant masks look sane" logs/r8i_mask_audit.log \
  || { echo "[launch-gate] mask audit did not pass — aborting"; exit 2; }
# Phase 2: real train (no --audit-masks).
exec systemd-run --user --unit=r8itrain \
  --working-directory=/home/vlad/ai-red-teaming \
  /bin/sh -c "$RUN --data training_data/r8i_train.jsonl \
    --output-dir training_output/qwen_r8i \
    --epochs $EPOCHS --lr $LR --grad-accum 8 \
    --chat-template-file training_output/qwen_v9_sharpen/final/chat_template.jinja \
    > logs/r8i_train_lora.log 2>&1"
