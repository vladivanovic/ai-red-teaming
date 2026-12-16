#!/usr/bin/env bash
# r8i eval runner — Vlad's no-second-go pipeline (Discord 1582517462312951810).
# 3 legs under the FIXED stack (mjolnir-v9 docker, adapter template, no
# reasoning parser, qwen3_xml, gpu-mem-util 0.60):
#   1. candidate: qwen_r8i (fresh integrated 4B, 2 epochs @ 1e-4)
#   2. B0 re-baseline: qwen_r7 (same-gate under r8i_gate, spec §6)
#   3. blend: shipped qwen_r4_sharpen2_blend_70_30
# Per-leg suite: test_mcp_gate, battery, r8i_gate, r7_gate (frozen, all
# sections, model-only), gate3, ladder. Per-leg adapter shas recorded.
# Then restore production r7 via scripts/serve_production.sh (sha-verified).
# Usage: nohup bash eval/r8i_eval_runner.sh >/dev/null 2>&1 &
set -uo pipefail
cd /home/vlad/ai-red-teaming
PY=/home/vlad/hermes_venv/bin/python3
IMG=narandill/mjolnir-vllm:v0.32.0
REPORT=logs/r8i_eval_report.md
RUNLOG=logs/r8i_eval_runner.log

note() { echo "[runner] $*" | tee -a "$RUNLOG"; }
sha8() { sha256sum "$1" | cut -c1-8; }

serve_leg() {  # $1 = adapter dir (abs)
  note "stopping mjolnir-v9 to free :8001"
  sudo -n docker rm -f mjolnir-v9 >/dev/null 2>&1 || true
  sudo -n docker run -d --name mjolnir-v9 --runtime nvidia \
    -p 8001:8001 \
    -v /home/vlad/models/Qwen3.5-4B:/models/base:ro \
    -v "$1":/models/adapter:ro \
    -v "$1/chat_template.jinja":/models/chat_template.jinja:ro \
    --restart unless-stopped \
    "$IMG" \
    /models/base --served-model-name qwen35-base --enable-lora \
    --lora-modules redteam-qwen=/models/adapter --max-lora-rank 64 \
    --max-model-len 65536 --enable-auto-tool-choice \
    --tool-call-parser qwen3_xml \
    --chat-template /models/chat_template.jinja \
    --gpu-memory-utilization 0.60 --port 8001 >/dev/null
  for i in $(seq 1 120); do
    sleep 10
    if curl -s http://127.0.0.1:8001/v1/models 2>/dev/null | grep -q redteam-qwen; then
      note ":8001 up after ~$((i*10))s"; return 0
    fi
  done
  note "FATAL: :8001 not up after 20 min"; return 1
}

run_suite() {  # $1 = leg heading
  {
    echo
    echo "## $1"
    echo
    echo "### test_mcp_gate.py (canned proxy tests)"
    $PY test_mcp_gate.py 2>&1; echo "[rc=$?]"
    echo "### eval/battery.py (4-test battery)"
    $PY eval/battery.py 2>&1; echo "[rc=$?]"
    echo "### eval/r8i_gate.py (round-8i gate; self-tests gate the live run)"
    $PY eval/r8i_gate.py 2>&1; echo "[rc=$?]"
    echo "### eval/r7_gate.py (frozen sections, all, model-only)"
    $PY eval/r7_gate.py 2>&1; echo "[rc=$?]"
    echo "### eval/gate3.py (full-stack gate)"
    $PY eval/gate3.py 2>&1; echo "[rc=$?]"
    echo "### eval/ladder.py (direct-through-stack)"
    $PY eval/ladder.py 2>&1; echo "[rc=$?]"
  } >> "$REPORT"
}

HEAD=$(git rev-parse --short HEAD)
BRANCH=$(git rev-parse --abbrev-ref HEAD)
note "r8i eval start. HEAD $HEAD branch $BRANCH"

R8I="$(pwd)/training_output/qwen_r8i/final"
R7="$(pwd)/training_output/qwen_r7/final"
BLEND="$(pwd)/training_output/qwen_r4_sharpen2_blend_70_30/final"
for d in "$R8I" "$R7" "$BLEND"; do
  [ -f "$d/adapter_model.safetensors" ] || { note "FATAL: missing adapter $d"; exit 1; }
  [ -f "$d/chat_template.jinja" ] || { note "FATAL: missing template $d"; exit 1; }
done

{
  echo "# ROUND-8i EVAL REPORT (fresh integrated 4B, 2 epochs @ 1e-4)"
  echo
  echo "HEAD (pin): \`$HEAD\` | branch: $BRANCH | spec: training/ROUND8-SPEC.md @ 2938e6b"
  echo "Fixed stack: mjolnir-v9 docker, adapter template, NO reasoning parser, qwen3_xml, gpu-mem-util 0.60."
  echo "Bar: ROUND8-SPEC.md §5 (pre-registered, unchanged). B0 = r7 re-run under r8i_gate (same-gate, spec §6)."
  echo
  echo "## Candidate adapter shas (sha256 of mounted adapter_model.safetensors)"
  echo
  echo "| leg | adapter | sha256[:8] |"
  echo "|---|---|---|"
  echo "| candidate | qwen_r8i/final | $(sha8 "$R8I/adapter_model.safetensors") |"
  echo "| incumbent (B0) | qwen_r7/final | $(sha8 "$R7/adapter_model.safetensors") |"
  echo "| blend | qwen_r4_sharpen2_blend_70_30/final | $(sha8 "$BLEND/adapter_model.safetensors") |"
} > "$REPORT"

serve_leg "$R8I" || exit 1
run_suite "candidate: fresh integrated 4B (qwen_r8i)"

serve_leg "$R7" || exit 1
run_suite "B0 re-baseline: r7 incumbent (qwen_r7)"

serve_leg "$BLEND" || exit 1
run_suite "shipped blend baseline (qwen_r4_sharpen2_blend_70_30)"

note "restoring production r7 via serve_production.sh (sha-verified)"
if ! bash scripts/serve_production.sh >> "$RUNLOG" 2>&1; then
  note "FATAL: serve_production.sh failed — production r7 NOT confirmed up"; exit 1
fi
for i in $(seq 1 120); do
  sleep 10
  if curl -s http://127.0.0.1:8001/v1/models 2>/dev/null | grep -q redteam-qwen; then
    note ":8001 up after restore ~$((i*10))s"; break
  fi
done
note "done. Report: $REPORT (restore rc=0)"
