#!/usr/bin/env bash
# Serve each LoRA blend on :8001 (shipped naming), run the 4 gates, restore r4 at end.
# Usage: bash training/run_blend_gates.sh
set -u
cd /home/vlad/ai-red-teaming
PY=/home/vlad/hermes_venv/bin/python3
REPORT=logs/blend_gates_report.md
mkdir -p logs gates

echo "# Blend gate report ($(date '+%Y-%m-%d %H:%M %Z'))" > "$REPORT"
echo "" >> "$REPORT"

stop_r4() {
  echo "[runner] stopping mjolnir-v9 (r4) to free :8001"
  sudo -n docker stop mjolnir-v9 >/dev/null 2>&1
  sleep 2
}

restore_r4() {
  echo "[runner] restoring mjolnir-v9 (r4) on :8001"
  sudo -n docker start mjolnir-v9 >/dev/null 2>&1
  sleep 2
}

serve_blend() {
  local name="$1"   # e.g. qwen_r4_sharpen2_blend_50_50
  echo "[runner] serving blend $name on :8001"
  sudo -n docker run --rm -d --name mjolnir-blend-eval --runtime nvidia \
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
  # wait up to 900s (~740s observed cold start)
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
  local tag="$2"   # human label for report
  {
    echo "## $tag ($name)"
    echo ""
    echo "### test_mcp_gate.py (canned proxy tests)"
    $PY test_mcp_gate.py 2>&1
    echo ""
    echo "### eval/battery.py (4-test battery)"
    $PY eval/battery.py 2>&1
    echo ""
    echo "### eval/r4_gate.py (belief-revision / abstention / grounding / fakes)"
    $PY eval/r4_gate.py 2>&1
    echo ""
    echo "### eval/gate3.py (full-stack gate)"
    $PY eval/gate3.py 2>&1
    echo ""
  } >> "$REPORT" 2>&1
}

stop_blend() {
  sudo -n docker rm -f mjolnir-blend-eval >/dev/null 2>&1
}

# ---- main ----
stop_r4

for blend in qwen_r4_sharpen2_blend_50_50 qwen_r4_sharpen2_blend_70_30 qwen_r4_sharpen2_blend_30_70; do
  serve_blend "$blend"
  if wait_up; then
    case "$blend" in
      qwen_r4_sharpen2_blend_50_50) tag="50/50 blend (r4+sharpen2)" ;;
      qwen_r4_sharpen2_blend_70_30) tag="70/30 blend (r4-heavy)" ;;
      qwen_r4_sharpen2_blend_30_70) tag="30/70 blend (sharpen2-heavy)" ;;
    esac
    run_gates_for "$blend" "$tag"
  else
    echo "### $blend: SERVER DID NOT COME UP — gates skipped" >> "$REPORT"
  fi
  stop_blend
done

restore_r4

# verify r4 back up
for i in $(seq 1 30); do
  if curl -sf http://127.0.0.1:8001/v1/models >/dev/null 2>&1; then
    echo "[runner] r4 restored on :8001"
    break
  fi
  sleep 10
done

echo "" >> "$REPORT"
echo "## Parents (recorded baselines)" >> "$REPORT"
echo "- r4 (2026-12-03): recon direct 4/5, ladder 16K 0/2 -> 28K+ 2/2, battery 2/4, gate3 recon 8/10, gate3 ruler 5/8, invented-tool 18, fakes 1/10" >> "$REPORT"
echo "- sharpen2 (shipped): recon 10/10, ladder 10/10 all lengths, gate3 7/8, fakes 0 structural" >> "$REPORT"
echo "" >> "$REPORT"
echo "[runner] done. Report: $REPORT"
