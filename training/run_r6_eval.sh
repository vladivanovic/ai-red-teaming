#!/usr/bin/env bash
# Round-6 eval (pre-registered in ROUND6-SPEC, post-training): serve 3 candidates
# on :8001, run the 4 gates each, restore serving via `docker start mjolnir-v9`.
# PROVENANCE (2026-12-09): the pre-existing mjolnir-v9 was mounted on
# qwen_r4/final (r4 solo) since its creation 2026-12-03 — the blend was never
# deployed; this script's original "restore on the shipped blend" comment was
# a mislabel (restored serving = r4 solo). The ablation launcher
# (run_r6ab_eval.sh) replaces this with a recreate-on-blend restore, verified
# from the mounted adapter's weights sha256.
# Candidates (Vlad-approved GO): r6 alone / 70-30 r6*sharpen2 / shipped r4 blend (baseline).
# Gates: test_mcp_gate.py, eval/battery.py, eval/r7_gate.py, eval/gate3.py
# (Distinct from training/run_r6_gates.sh, the pre-training re-gate runner.)
# Usage: bash training/run_r6_eval.sh
set -u
cd /home/vlad/ai-red-teaming
PY=/home/vlad/hermes_venv/bin/python3
REPORT=logs/r6_eval_report.md
mkdir -p logs gates

echo "# Round-6 eval report ($(date '+%Y-%m-%d %H:%M %Z'))" > "$REPORT"
echo "HEAD: $(git rev-parse --short HEAD 2>/dev/null || echo unknown)" >> "$REPORT"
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
  local name="$1"   # dir under training_output/ whose final/ holds the adapter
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

# candidate: dir-name|label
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
qwen_r6|r6 alone (fresh from base, 2 epochs, corrected r6 data)
qwen_r6_sharpen2_blend_70_30|70/30 blend (r6-heavy)
qwen_r4_sharpen2_blend_70_30|shipped r4 blend (baseline)
EOF

restore_serving

# verify serving back up
for i in $(seq 1 30); do
  if curl -sf http://127.0.0.1:8001/v1/models >/dev/null 2>&1; then
    echo "[runner] serving restored on :8001"
    break
  fi
  sleep 10
done

echo "" >> "$REPORT"
echo "## Swap bar (ROUND6-SPEC)" >> "$REPORT"
echo "- abstention >=4/5 (target #1), anchoring >=3/5, no regressions vs shipped blend on attribution/next-steps/ladder/recon, gate3 no regressions, test_mcp_gate + battery pass" >> "$REPORT"
echo "" >> "$REPORT"
echo "[runner] done. Report: $REPORT"
