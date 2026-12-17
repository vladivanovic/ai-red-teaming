#!/bin/sh
# r9b (round-9B) LoRA training launcher — run from repo root on PUSHED HEAD.
# FRESH LoRA from Qwen3.5-9B base (NO --init-adapter). Mix: r8i assembly
# + service_map x3 dose + r7 single-turn top-up (training/build_r9b_mix.py).
# Vlad's go (2026-12-17 "let's keep it going"): 2 epochs @ 1e-4 — defaults.
# Two-phase per train_qwen35.py's own gate: (1) --audit-masks 2 runs the
# assistant-mask audit and EXITS (exit 0 = mask sane; no training happens);
# (2) the real train runs only if the audit gate passed.
# Prereqs (r8 lesson): NO mjolnir container running (vLLM holds ~37 GiB of
# Orin's 61 GiB — OOM at step 42 otherwise), MemAvailable >= 35 GiB.
# Transient systemd user unit: survives agent exit, no memcg cap.
set -e
EPOCHS="${EPOCHS:-2}"
LR="${LR:-1e-4}"
MODEL=/home/vlad/models/Qwen3.5-9B
REVISION=c202236235762e1c871ad0ccb60c8ee5ba337b9a
TEMPLATE=training_output/qwen_v9_sharpen/final/chat_template.jinja
PY=/home/vlad/hermes_venv/bin/python3
RUN="env -u PYTHONPATH PYTORCH_CUDA_ALLOC_CONF=expandable_segments:True $PY training/train_qwen35.py"

# prereq 1: no serving container may hold the memory
RUNNING=$(sudo -n docker ps --format '{{.Names}}' 2>/dev/null | grep -c mjolnir || true)
[ "$RUNNING" = "0" ] || { echo "[prereq FAIL] mjolnir container(s) running: $RUNNING — stop serving first"; exit 3; }
# prereq 2: memory guard
AVAIL=$(awk '/MemAvailable/ {print int($2/1048576)}' /proc/meminfo)
[ "$AVAIL" -ge 35 ] || { echo "[prereq FAIL] MemAvailable ${AVAIL} GiB < 35"; exit 3; }
echo "[prereq] docker clean, MemAvailable ${AVAIL} GiB"

ARGS="--model $MODEL --revision $REVISION --data training_data/r9b_train.jsonl \
  --output-dir training_output/qwen_r9b --epochs $EPOCHS --lr $LR --grad-accum 8 \
  --chat-template-file $TEMPLATE"

# Phase 1: mask-audit launch gate (audits 2 rows, exits).
$RUN $ARGS --audit-masks 2 > logs/r9b_mask_audit.log 2>&1
grep -q "PASS: assistant masks look sane" logs/r9b_mask_audit.log \
  || { echo "[launch-gate] mask audit did not pass — aborting"; exit 2; }
echo "[launch-gate] mask audit PASS"
# Phase 2: real train (no --audit-masks).
exec systemd-run --user --unit=r9btrain \
  --working-directory=/home/vlad/ai-red-teaming \
  /bin/sh -c "$RUN $ARGS > logs/r9b_train_lora.log 2>&1"
