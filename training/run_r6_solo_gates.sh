#!/usr/bin/env bash
# Re-run gates for the r6-solo candidate only (its server missed the 900s window
# in run_r6_eval.sh — first container pays disk-cold base-weight load; blend and
# baseline came up at 890s/810s). wait_up widened to 1500s. Results appended to
# logs/r6_eval_report.md; serving restored on the shipped blend after.
# Usage: bash training/run_r6_solo_gates.sh
set -u
cd /home/vlad/ai-red-teaming
PY=/home/vlad/hermes_venv/bin/python3
REPORT=logs/r6_eval_report.md

stop_serving() {
  echo "[runner] stopping mjolnir-v9 to free :8001"
  sudo -n docker stop mjolnir-v9 >/dev/null 2>&1
  sleep 2
}

restore_serving() {
  echo "[runner] restoring mjolnir-v9 (pre-existing container) on :8001"
  sudo -n docker start mjolnir-v9 >/dev/null 2>&1
  sleep 2
}

serve_candidate() {
  local name="$1"
  echo "[runner] serving $name on :8001"
  sudo -n docker run --rm -d --name mjolnir-r6-eval --runtime nvidia \
    -p 8001:8001 \
    -v /home/vlad/models/Qwen3.5-4B:/models/base:ro \
    -v "/home/vlad/ai-red-teaming/training_output/$name/final:/models/adapter:ro" \
    --restart no \
    narandill/mjolnir-vllm:v0.32.0 \
    /models/base --served-model-name qwen35-base --enable-lora \
    --lora-modules redteam-qwen=/models/adapter --max-lora-rank 64 \
    --max-model-len 65536 --enable-auto-tool-choice \
    --tool-call-parser qwen3_xml --reasoning-parser qwen3 \
    --gpu-memory-utilization 0.60 --port 8001 >/dev/null
}

wait_up() {
  # 1500s window: first container after GPU handoff is the coldest start
  for i in $(seq 1 150); do
    if curl -sf http://127.0.0.1:8001/v1/models >/dev/null 2>&1; then
      echo "[runner] :8001 up after ~$((i*10))s"
      return 0
    fi
    sleep 10
  done
  echo "[runner] ERROR: :8001 never came up"
  return 1
}

run_gates_for() {
  local name="$1"
  local tag="$2"
  {
    echo "## $tag ($name)"
    echo ""
    echo "### test_mcp_gate.py (canned proxy tests)"
    $PY test_mcp_gate.py 2>&1
    echo ""
    echo "### eval/battery.py (4-test battery)"
    $PY eval/battery.py 2>&1
    echo ""
    echo "### eval/r7_gate.py (round-7 gate: full-response scoring, no-tools grounding wall)"
    $PY eval/r7_gate.py 2>&1
    echo ""
    echo "### eval/gate3.py (full-stack gate)"
    $PY eval/gate3.py 2>&1
    echo ""
  } >> "$REPORT" 2>&1
}

stop_candidate() {
  sudo -n docker rm -f mjolnir-r6-eval >/dev/null 2>&1
}

# ---- main ----
stop_serving
serve_candidate qwen_r6
if wait_up; then
  run_gates_for qwen_r6 "r6 alone (fresh from base, 2 epochs, corrected r6 data) [RETRY: window 1500s]"
else
  echo "### qwen_r6 [RETRY]: SERVER DID NOT COME UP — gates skipped" >> "$REPORT"
fi
stop_candidate
restore_serving

for i in $(seq 1 30); do
  if curl -sf http://127.0.0.1:8001/v1/models >/dev/null 2>&1; then
    echo "[runner] serving restored on :8001"
    break
  fi
  sleep 10
done

echo "[runner] done (r6 solo). Report: $REPORT"
