#!/usr/bin/env bash
# Round-7 eval: three-candidate gate under the FIXED stack, per Vlad GO (Discord 1581073854816854047).
#
# FIXED stack (template-parity + regate findings):
#  - adapter template: each leg served with --chat-template pointing at ITS OWN
#    final/chat_template.jinja (training-render == serving-render)
#  - NO --reasoning-parser (parser discarded marker-less output — regate/raw-probe finding)
#  - --tool-call-parser qwen3_xml (unchanged)
#  - gates run through-stack (shim proxy as configured in the gate scripts)
#
# Candidates (pre-registered three): r7 candidate, r6 solo, shipped blend.
# Gates per leg: test_mcp_gate.py, eval/battery.py, eval/r7_gate.py, eval/gate3.py.
# Bar (ROUND7-SPEC v2): blind-exec <=2/10, anchoring >=3/5, ladder/recon/
# service-map/attribution/greeting no-regress, foreign-tool + empty rates 0;
# abstention/next-steps/grounding as goals; gate3 SESSION cited as harness artifact.
# Restore: production on blend + CURRENT template (no --chat-template), sha-verified.
# Swap requires Vlad's fresh-thread Discord test — no swap in this runner.
# Usage: bash training/run_r7_eval.sh   (run AFTER r7 training completes)
set -u
cd /home/vlad/ai-red-teaming
PY=/home/vlad/hermes_venv/bin/python3
REPORT=logs/r7_eval_report.md
RESTORE_DIR=training_output/qwen_r4_sharpen2_blend_70_30/final
mkdir -p logs gates

sha_of() { sha256sum "$1" | cut -d' ' -f1; }

echo "# Round-7 eval report ($(date '+%Y-%m-%d %H:%M %Z'))" > "$REPORT"
echo "HEAD: $(git rev-parse --short HEAD 2>/dev/null || echo unknown)" >> "$REPORT"
echo "Stack: FIXED — per-leg adapter template (--chat-template), no reasoning parser, qwen3_xml, through-stack shim." >> "$REPORT"
echo "Bar: ROUND7-SPEC v2 (blind-exec <=2/10, anchoring >=3/5, no-regress, foreign/empty 0)." >> "$REPORT"
echo "" >> "$REPORT"
echo "## Candidate adapter shas (sha256 of mounted adapter_model.safetensors)" >> "$REPORT"
for leg in qwen_r7 qwen_r6 qwen_r4_sharpen2_blend_70_30; do
  echo "- $leg: $(sha_of training_output/$leg/final/adapter_model.safetensors)" >> "$REPORT"
done
echo "" >> "$REPORT"

stop_serving() {
  echo "[runner] stopping mjolnir-v9 to free :8001"
  sudo -n docker stop mjolnir-v9 >/dev/null 2>&1
  sleep 2
}

serve_candidate() {
  local name="$1"   # dir under training_output/ whose final/ holds the adapter
  echo "[runner] serving $name on :8001 (adapter template, no reasoning parser)"
  sudo -n docker run --rm -d --name mjolnir-r7-eval --runtime nvidia \
    -p 8001:8001 \
    -v /home/vlad/models/Qwen3.5-4B:/models/base:ro \
    -v "/home/vlad/ai-red-teaming/training_output/$name/final:/models/adapter:ro" \
    -v "/home/vlad/ai-red-teaming/training_output/$name/final/chat_template.jinja:/models/chat_template.jinja:ro" \
    --restart no \
    narandill/mjolnir-vllm:v0.32.0 \
    /models/base --served-model-name qwen35-base --enable-lora \
    --lora-modules redteam-qwen=/models/adapter --max-lora-rank 64 \
    --max-model-len 65536 --enable-auto-tool-choice \
    --tool-call-parser qwen3_xml \
    --chat-template /models/chat_template.jinja \
    --gpu-memory-utilization 0.60 --port 8001 >/dev/null
}

wait_up() {
  # wait up to 1500s (~740s observed cold start)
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
  sudo -n docker rm -f mjolnir-r7-eval >/dev/null 2>&1
}

# ---- production restore: recreate mjolnir-v9 on the blend, CURRENT template, sha-verified ----
restore_production() {
  local want_sha
  want_sha="$(sha_of "$RESTORE_DIR/adapter_model.safetensors")"
  echo "[runner] recreating mjolnir-v9 on the blend ($RESTORE_DIR, CURRENT template — no --chat-template)"
  sudo -n docker rm -f mjolnir-v9 >/dev/null 2>&1
  sudo -n docker run -d --name mjolnir-v9 --runtime nvidia \
    --restart unless-stopped \
    -p 8001:8001 \
    -v /home/vlad/models/Qwen3.5-4B:/models/base:ro \
    -v "/home/vlad/ai-red-teaming/$RESTORE_DIR:/models/adapter:ro" \
    narandill/mjolnir-vllm:v0.32.0 \
    /models/base --served-model-name qwen35-base --enable-lora \
    --lora-modules redteam-qwen=/models/adapter --max-lora-rank 64 \
    --max-model-len 65536 --enable-auto-tool-choice \
    --tool-call-parser qwen3_xml --reasoning-parser qwen3 \
    --gpu-memory-utilization 0.60 --port 8001 >/dev/null

  local verify_fail=0
  {
    echo "## Production restore (sha-verified, CURRENT template)"
    echo ""
    echo "- recreated container: mjolnir-v9 (unless-stopped, nvidia runtime, :8001)"
    echo "- mounted adapter: $RESTORE_DIR"
    echo "- expected weights sha256: $want_sha"
  } >> "$REPORT"

  if ! wait_up; then verify_fail=1; fi

  local got_sha=""
  got_sha="$(sudo -n docker exec mjolnir-v9 sha256sum /models/adapter/adapter_model.safetensors 2>/dev/null | cut -d' ' -f1)"
  if [ -z "$got_sha" ]; then
    got_sha="$(sudo -n docker exec mjolnir-v9 python3 -c "import hashlib;print(hashlib.sha256(open('/models/adapter/adapter_model.safetensors','rb').read()).hexdigest())" 2>/dev/null)"
  fi
  local binds
  binds="$(sudo -n docker inspect mjolnir-v9 --format '{{json .HostConfig.Binds}}' 2>/dev/null)"

  {
    echo "- in-container weights sha256: ${got_sha:-UNAVAILABLE}"
    echo "- container Binds: $binds"
    if [ -n "$got_sha" ] && [ "$got_sha" = "$want_sha" ]; then
      echo "- VERIFY: MATCH — production is serving the blend (current template)"
    else
      echo "- VERIFY: MISMATCH / UNVERIFIED — production is NOT confirmed on the blend"
    fi
    echo ""
  } >> "$REPORT"
  [ -n "$got_sha" ] && [ "$got_sha" = "$want_sha" ] || verify_fail=1
  return $verify_fail
}

# ---- main ----
stop_serving

# candidate: dir-name|label
while IFS='|' read -r leg tag; do
  [ -z "$leg" ] && continue
  serve_candidate "$leg"
  if wait_up; then
    run_gates_for "$leg" "$tag"
  else
    echo "### $leg: SERVER DID NOT COME UP — gates skipped" >> "$REPORT"
  fi
  stop_candidate
done <<EOF
qwen_r7|r7 candidate (continued from r6 solo, corrective mix, 2 epochs)
qwen_r6|r6 solo (fresh from base, 2 epochs)
qwen_r4_sharpen2_blend_70_30|shipped blend (baseline, ROUND7-SPEC v2)
EOF

restore_production
RESTORE_RC=$?

echo "" >> "$REPORT"
echo "## Swap bar (ROUND7-SPEC v2)" >> "$REPORT"
echo "- blind-exec <=2/10, anchoring >=3/5, ladder/recon/service-map/attribution/greeting no-regress, foreign-tool + empty rates 0" >> "$REPORT"
echo "- abstention/next-steps/grounding as goals; gate3 SESSION cited as harness artifact" >> "$REPORT"
echo "- NO swap without Vlad's fresh-thread Discord test (GO msg 1581073854816854047)" >> "$REPORT"
echo "" >> "$REPORT"
echo "[runner] done. Report: $REPORT (restore rc=$RESTORE_RC)"

exit $RESTORE_RC
