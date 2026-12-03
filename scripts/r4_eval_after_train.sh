#!/usr/bin/env bash
# Round-4 post-training evaluation: verify the r4 train run finished, serve the
# new adapter on :8001 in a TEMPORARY container (shipped mjolnir-v9 stays
# untouched), run the gate battery, stop the eval container, write a report.
# The swap decision (c3) stays with Vlad — this script never touches
# mjolnir-v9 or the shipped qwen_v9_sharpen2 adapter.
set -u
cd /home/vlad/ai-red-teaming
OUT=training_output/qwen_r4
LOG="$OUT/train.log"
REPORT=logs/r4_eval_report.md
mkdir -p logs gates

# Poll for training completion (max 12 h — schedule fires before the run ends
# if it is slow; the script keeps waiting here).
WAITED=0
until grep -q "train_runtime" "$LOG" 2>/dev/null; do
    if [ "$WAITED" -ge 720 ]; then
        LAST=$(tr '\r' '\n' < "$LOG" 2>/dev/null | tail -1)
        echo "TRAINING STILL NOT FINISHED after 12h wait — last log line: $LAST" | tee "$REPORT"
        exit 0
    fi
    sleep 300; WAITED=$((WAITED+5))
done

if [ ! -f "$OUT/final/adapter_config.json" ]; then
    echo "train_runtime present but $OUT/final/adapter_config.json missing — inspect manually" | tee "$REPORT"
    exit 1
fi

echo "[eval] training finished; starting temporary eval server with r4 adapter"
sudo -n docker run --rm -d --name mjolnir-r4-eval --runtime nvidia \
    -p 8001:8001 \
    -v /home/vlad/models/Qwen3.5-4B:/models/base:ro \
    -v /home/vlad/ai-red-teaming/$OUT/final:/models/adapter:ro \
    --restart no \
    narandill/mjolnir-vllm:v0.32.0 \
    /models/base --served-model-name qwen35-base --enable-lora \
    --lora-modules redteam-qwen=/models/adapter --max-lora-rank 64 \
    --max-model-len 65536 --enable-auto-tool-choice \
    --tool-call-parser qwen3_xml --reasoning-parser qwen3 \
    --gpu-memory-utilization 0.60 --port 8001 >/dev/null

UP=0
# ~740s observed cold start for 4B + LoRA load on this box; allow 900s.
for i in $(seq 1 90); do
    if curl -sf http://127.0.0.1:8001/v1/models >/dev/null; then UP=1; break; fi
    sleep 10
done
if [ "$UP" != 1 ]; then
    echo "[eval] eval server never came up on :8001 — docker logs follow" | tee -a "$REPORT"
    sudo -n docker logs mjolnir-r4-eval 2>&1 | tail -30 | tee -a "$REPORT"
    sudo -n docker rm -f mjolnir-r4-eval >/dev/null 2>&1
    exit 1
fi

PY=/home/vlad/hermes_venv/bin/python3
{
  echo "# r4 eval report ($(date '+%Y-%m-%d %H:%M %Z'))"
  echo "Adapter: $OUT/final | server: temporary mjolnir-r4-eval (stopped after gates)"
  echo
  echo "## test_mcp_gate.py (canned proxy tests)"
  $PY test_mcp_gate.py 2>&1 | tee gates/r4_test_mcp_gate.txt
  echo
  echo "## eval/battery.py (4-test battery at serving shape)"
  $PY eval/battery.py 2>&1 | tee gates/r4_battery.txt
  echo
  echo "## eval/r4_gate.py (belief-revision / abstention / grounding / fakes)"
  $PY eval/r4_gate.py 2>&1 | tee gates/r4_gate_result.txt
  echo
  echo "## eval/gate3.py (full-stack gate)"
  $PY eval/gate3.py 2>&1 | tee gates/r4_gate3.txt
} >> "$REPORT" 2>&1

sudo -n docker rm -f mjolnir-r4-eval >/dev/null 2>&1
echo "[eval] gates done, eval server removed; report: $REPORT"
echo "[eval] NOTE: mjolnir-v9 remains STOPPED (state before training); restart is Vlad's call."
