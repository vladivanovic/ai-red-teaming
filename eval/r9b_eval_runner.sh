#!/usr/bin/env bash
# r9b eval runner — candidate leg only. B0 (r7) and blend numbers are ON
# RECORD from the r8i eval under the same frozen r8i_gate (spec §6: gate =
# r8i_gate with B0 r7 re-baseline already on record) — no re-run, shas
# recorded here for the verdict table.
# Stack: mjolnir-v9 docker, 9B BASE, adapter template, NO reasoning parser,
# qwen3_xml, gpu-mem-util 0.60, --port 8001 (bind-banner is filtered by
# mjolnir's log config — probe the port, don't trust logs; 9B boot ~660s).
# End state: 9B serving stays UP (Vlad took r7 out of the loop — 9B is the
# production direction; no serve_production restore).
# Usage: nohup bash eval/r9b_eval_runner.sh >/dev/null 2>&1 &
set -uo pipefail
cd /home/vlad/ai-red-teaming
PY=/home/vlad/hermes_venv/bin/python3
IMG=narandill/mjolnir-vllm:v0.32.0
REPORT=logs/r9b_eval_report.md
RUNLOG=logs/r9b_eval_runner.log

note() { echo "[$(date '+%H:%M:%S')] $*" | tee -a "$RUNLOG"; }
sha8() { sha256sum "$1" | cut -c1-8; }

serve_leg() {  # $1 = adapter dir (abs)
  note "stopping stale container to free :8001"
  sudo -n docker rm -f mjolnir-v9 >/dev/null 2>&1 || true
  sudo -n docker run -d --name mjolnir-v9 --runtime nvidia \
    -p 8001:8001 \
    -v /home/vlad/models/Qwen3.5-9B:/models/base:ro \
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
  for i in $(seq 1 150); do
    sleep 10
    if curl -s http://127.0.0.1:8001/v1/models 2>/dev/null | grep -q redteam-qwen; then
      note ":8001 up after ~$((i*10))s"; return 0
    fi
  done
  note "FATAL: :8001 not up after 25 min"; return 1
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
note "r9b eval start. HEAD $HEAD branch $BRANCH"

R9B="$(pwd)/training_output/qwen_r9b/final"
R7="$(pwd)/training_output/qwen_r7/final"
BLEND="$(pwd)/training_output/qwen_r4_sharpen2_blend_70_30/final"
for d in "$R9B" "$R7" "$BLEND"; do
  [ -f "$d/adapter_model.safetensors" ] || { note "FATAL: missing adapter $d"; exit 1; }
done

{
  echo "# ROUND-9B EVAL REPORT (Qwen3.5-9B fresh LoRA, 2 epochs @ 1e-4)"
  echo
  echo "HEAD (pin): \`$HEAD\` | branch: $BRANCH | spec: training/ROUND9B-SPEC.md @ $HEAD"
  echo "Fixed stack: mjolnir-v9 docker (v0.32.0), 9B base sha c2022362…, adapter template, NO reasoning parser, qwen3_xml, gpu-mem-util 0.60."
  echo "Bar: ROUND9B-SPEC.md §5 (pre-registered, verbatim = ROUND8-SPEC.md §5)."
  echo "B0 (r7) and blend: ON RECORD from the r8i eval under the same frozen r8i_gate — not re-run (spec §6)."
  echo
  echo "## Adapter shas (sha256[:8] of mounted adapter_model.safetensors)"
  echo
  echo "| leg | adapter | sha256[:8] | source |"
  echo "|---|---|---|---|"
  echo "| candidate | qwen_r9b/final | $(sha8 "$R9B/adapter_model.safetensors") | this run (9B base) |"
  echo "| incumbent (B0) | qwen_r7/final | $(sha8 "$R7/adapter_model.safetensors") | on record (r8i eval, same gate) |"
  echo "| blend | qwen_r4_sharpen2_blend_70_30/final | $(sha8 "$BLEND/adapter_model.safetensors") | on record (r8i eval, same gate) |"
} > "$REPORT"

serve_leg "$R9B" || exit 1
run_suite "candidate: Qwen3.5-9B fresh LoRA (qwen_r9b)"

note "done. Report: $REPORT — 9B serving left UP (r7 out of loop)"
