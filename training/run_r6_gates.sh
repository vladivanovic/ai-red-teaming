#!/usr/bin/env bash
# Re-gate under fixed instruments (Vlad directive): 2 candidates x 4 gates.
# Candidates: qwen_r5 adapter + shipped r4 blend (baseline). NO training, NO swap.
# Gates: test_mcp_gate.py, eval/battery.py, eval/r6_gate.py (fixed probes),
#        eval/gate3.py. Instruments: merge 6c8e1d0 + load_modules refname fix.
# Usage: bash training/run_r6_gates.sh
set -u
cd /home/vlad/ai-red-teaming
PY=/home/vlad/hermes_venv/bin/python3
REPORT=logs/r6_gate_report.md
mkdir -p logs gates

echo "# Round-6 re-gate report (fixed instruments) ($(date '+%Y-%m-%d %H:%M %Z'))" > "$REPORT"
echo "Repo: $(git rev-parse --short HEAD) | r6_gate.py from 6c8e1d0 + r5_common refname normalization" >> "$REPORT"
echo "" >> "$REPORT"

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
  for i in $(seq 1 90); do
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
    echo "### eval/r6_gate.py (fixed round-6 model-only gate)"
    $PY eval/r6_gate.py 2>&1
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

while IFS='|' read -r blend tag; do
  [ -z "$blend" ] && continue
  serve_candidate "$blend"
  if wait_up; then
    run_gates_for "$blend" "$tag"
  else
    echo "### $blend: SERVER DID NOT COME UP — gates skipped" >> "$REPORT"
  fi
  stop_candidate
done <<EOF
qwen_r5|r5 adapter (fresh, 2 epochs, upweighted gate-continuation)
qwen_r4_sharpen2_blend_70_30|shipped r4 blend (baseline)
EOF

restore_serving

for i in $(seq 1 30); do
  if curl -sf http://127.0.0.1:8001/v1/models >/dev/null 2>&1; then
    echo "[runner] serving restored on :8001"
    break
  fi
  sleep 10
done

echo "" >> "$REPORT"
echo "[runner] done. Report: $REPORT"
