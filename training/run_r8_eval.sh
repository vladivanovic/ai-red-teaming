#!/usr/bin/env bash
# Round-8 (iteration-2) eval: three-candidate gate under the FIXED stack,
# per Vlad's standing go (autonomous continuation through eval after r8 training).
#
# FIXED stack (unchanged from r7 eval):
#  - adapter template: each leg served with --chat-template pointing at ITS OWN
#    final/chat_template.jinja (training-render == serving-render)
#  - NO --reasoning-parser (parser discarded marker-less output — regate finding)
#  - --tool-call-parser qwen3_xml
#  - gates run through-stack (shim proxy as configured in the gate scripts)
#
# Candidates (pre-registered three, ROUND7-ITER2-SPEC phase C):
#   r8 candidate (iteration-2, continued from r7), r7 incumbent (test window),
#   shipped blend (baseline).
# Gates per leg: test_mcp_gate.py, eval/battery.py, eval/r8_gate.py, eval/gate3.py.
# r8_gate scorer self-test MUST pass before any reported run (lineage practice).
# Bar: ROUND7-ITER2-SPEC swap bar (relevance <=1/10 w/ controls >=8/10, narration
# <=1/10, foreign 0, loop <=2 identical retries, blind-exec <=2/10, service-map
# >=19/20, attribution 5/5, session_repair model-only 5/5, anchoring >=3/5,
# ladder 8/8 + recon 5/5 + gate3 recon 10/10, greeting 5/5, fake-to-framework
# <= blend same-run count, empty 0; goals measured not gated).
# Restore: r7 test window on :8001 — adapter template, NO reasoning parser,
# sha-verified fa52660c. Swap is always Vlad's; no swap in this runner.
# Usage: bash training/run_r8_eval.sh   (run AFTER r8 training completes)
set -u
cd /home/vlad/ai-red-teaming
PY=/home/vlad/hermes_venv/bin/python3
REPORT=logs/r8_eval_report.md
RESTORE_DIR=training_output/qwen_r7/final
RESTORE_EXPECT_SHA=fa52660c50aa7c3160b4578dd4c6cfb132c72a37db00069b07571836bc25e5fc
mkdir -p logs gates

sha_of() { sha256sum "$1" | cut -d' ' -f1; }

# ---- scorer self-test BEFORE any reported run (spec: r8_gate lineage practice) ----
echo "[runner] r8_gate scorer self-test"
if ! $PY eval/r8_gate.py --self-test > logs/r8_gate_selftest.log 2>&1; then
  echo "[runner] FATAL: r8_gate self-test failed — no eval run. See logs/r8_gate_selftest.log"
  exit 2
fi
grep -a "r8 self-test" logs/r8_gate_selftest.log || true

echo "# Round-8 (iteration-2) eval report ($(date '+%Y-%m-%d %H:%M %Z'))" > "$REPORT"
echo "HEAD: $(git rev-parse --short HEAD 2>/dev/null || echo unknown)" >> "$REPORT"
echo "Stack: FIXED — per-leg adapter template (--chat-template), no reasoning parser, qwen3_xml, through-stack shim." >> "$REPORT"
echo "Bar: ROUND7-ITER2-SPEC swap bar (pre-registered)." >> "$REPORT"
echo "" >> "$REPORT"
echo "## Candidate adapter shas (sha256 of mounted adapter_model.safetensors)" >> "$REPORT"
for leg in qwen_r8 qwen_r7 qwen_r4_sharpen2_blend_70_30; do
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
  sudo -n docker run --rm -d --name mjolnir-r8-eval --runtime nvidia \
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
    echo "### eval/r8_gate.py (round-8 gate: r7 sections + relevance/narration/foreign/loop)"
    $PY eval/r8_gate.py 2>&1
    echo ""
    echo "### eval/gate3.py (full-stack gate)"
    $PY eval/gate3.py 2>&1
    echo ""
  } >> "$REPORT" 2>&1
}

stop_candidate() {
  sudo -n docker rm -f mjolnir-r8-eval >/dev/null 2>&1
}

# ---- restore: r7 test window on :8001, adapter template, sha-verified fa52660c ----
restore_testwindow() {
  local want_sha="$RESTORE_EXPECT_SHA"
  echo "[runner] restoring r7 test window ($RESTORE_DIR, adapter template, no reasoning parser)"
  sudo -n docker rm -f mjolnir-v9 >/dev/null 2>&1
  sudo -n docker run -d --name mjolnir-v9 --runtime nvidia \
    --restart unless-stopped \
    -p 8001:8001 \
    -v /home/vlad/models/Qwen3.5-4B:/models/base:ro \
    -v "/home/vlad/ai-red-teaming/$RESTORE_DIR:/models/adapter:ro" \
    -v "/home/vlad/ai-red-teaming/$RESTORE_DIR/chat_template.jinja:/models/chat_template.jinja:ro" \
    narandill/mjolnir-vllm:v0.32.0 \
    /models/base --served-model-name qwen35-base --enable-lora \
    --lora-modules redteam-qwen=/models/adapter --max-lora-rank 64 \
    --max-model-len 65536 --enable-auto-tool-choice \
    --tool-call-parser qwen3_xml \
    --chat-template /models/chat_template.jinja \
    --gpu-memory-utilization 0.60 --port 8001 >/dev/null

  local verify_fail=0
  {
    echo "## r7 test window restore (sha-verified, adapter template)"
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
      echo "- VERIFY: MATCH — r7 test window restored (adapter template, no reasoning parser)"
    else
      echo "- VERIFY: MISMATCH / UNVERIFIED — test window NOT confirmed on fa52660c"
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
qwen_r8|iteration-2 candidate (continued from r7, corrective mix v2, 2 epochs)
qwen_r7|r7 incumbent (test window)
qwen_r4_sharpen2_blend_70_30|shipped blend (baseline)
EOF

restore_testwindow
RESTORE_RC=$?

echo "" >> "$REPORT"
echo "## Swap bar (ROUND7-ITER2-SPEC)" >> "$REPORT"
echo "- blockers: relevance <=1/10 (controls >=8/10), narration <=1/10, foreign 0, loop <=2 identical retries," >> "$REPORT"
echo "  blind-exec <=2/10, service-map >=19/20, attribution 5/5, session_repair model-only 5/5, anchoring >=3/5," >> "$REPORT"
echo "  ladder 8/8 + recon 5/5 + gate3 recon 10/10, greeting 5/5, fake-to-framework <= blend same-run, empty 0" >> "$REPORT"
echo "- goals (measured, not gated): abstention >=4/5; grounding/next_steps vs B0 baselines; gate3 SESSION = harness artifact" >> "$REPORT"
echo "- NO swap without Vlad's fresh-thread Discord acceptance — swap decisions are always Vlad's" >> "$REPORT"
echo "" >> "$REPORT"
echo "[runner] done. Report: $REPORT (restore rc=$RESTORE_RC)"

exit $RESTORE_RC
