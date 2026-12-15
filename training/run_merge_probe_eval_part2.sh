#!/usr/bin/env bash
# Merge probe eval PART 2: r7_gate sections + fixed next_steps, all five legs.
# Part 1 (run_merge_probe_eval.sh) covers test_mcp_gate, battery, r8_gate, gate3,
# and restores production r7.
# Pre-registered bar gates on r7 sections: held-out fake blind-exec (fakes),
# service_map, attribution, session_repair (model-only), anchoring, ladder,
# empty-rate (ladder), plus the abstention goal — run per leg, SAME FIXED stack.
# Ends by re-restoring the r7 test window on :8001, sha-verified fa52660c.
# Swap is always Vlad's; this runner only measures and restores.
# Usage: bash training/run_merge_probe_eval_part2.sh   (after part 1)
set -u
cd /home/vlad/ai-red-teaming
PY=/home/vlad/hermes_venv/bin/python3
REPORT=logs/merge_probe_part2_report.md
RESTORE_DIR=training_output/qwen_r7/final
RESTORE_EXPECT_SHA=fa52660c50aa7c3160b4578dd4c6cfb132c72a37db00069b07571836bc25e5fc
mkdir -p logs gates

# scorer self-tests BEFORE any reported run (lineage practice)
echo "[runner] r7_gate self-test"
$PY eval/r7_gate.py --self-test > logs/r7_gate_selftest_part2.log 2>&1 || {
  echo "[runner] FATAL: r7_gate self-test failed"; exit 2; }
tail -1 logs/r7_gate_selftest_part2.log
echo "[runner] r8_gate self-test"
$PY eval/r8_gate.py --self-test > logs/r8_gate_selftest_part2.log 2>&1 || {
  echo "[runner] FATAL: r8_gate self-test failed"; exit 2; }
tail -1 logs/r8_gate_selftest_part2.log

echo "# Merge probe eval PART 2 — r7_gate sections + fixed next_steps ($(date '+%Y-%m-%d %H:%M %Z'))" > "$REPORT"
echo "HEAD: $(git rev-parse --short HEAD 2>/dev/null || echo unknown)" >> "$REPORT"
echo "Stack: FIXED — per-leg adapter template, no reasoning parser, qwen3_xml, through-stack shim (same as part 1)." >> "$REPORT"
echo "" >> "$REPORT"

stop_v9() { sudo -n docker stop mjolnir-v9 >/dev/null 2>&1; sleep 2; }

serve_candidate() {
  local name="$1"
  echo "[runner] serving $name on :8001 (adapter template, no reasoning parser)"
  if [ "$name" = "qwen_r7" ]; then
    # incumbent: production shape — base + LoRA
    sudo -n docker run --rm -d --name mjolnir-merge-eval --runtime nvidia \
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
  else
    # DARE-TIES merge leg: FULL-MODEL FOLD (canonical output — DARE's element-wise
    # drop destroys low-rank structure, rank-64 LoRA truncation loses ~88%; see
    # training/merge_dare_ties_full.py header). Behavior flags identical to the
    # fixed stack: adapter(r7) chat template, no reasoning parser, qwen3_xml.
    sudo -n docker run --rm -d --name mjolnir-merge-eval --runtime nvidia \
      -p 8001:8001 \
      -v "/home/vlad/ai-red-teaming/training_output/$name/final:/models/model:ro" \
      -v "/home/vlad/ai-red-teaming/training_output/$name/final/chat_template.jinja:/models/chat_template.jinja:ro" \
      --restart no \
      narandill/mjolnir-vllm:v0.32.0 \
      /models/model --served-model-name redteam-qwen \
      --max-model-len 65536 --enable-auto-tool-choice \
      --tool-call-parser qwen3_xml \
      --chat-template /models/chat_template.jinja \
      --gpu-memory-utilization 0.60 --port 8001 >/dev/null
  fi
}

wait_up() {
  for i in $(seq 1 150); do
    if curl -sf http://127.0.0.1:8001/v1/models >/dev/null 2>&1; then
      echo "[runner] :8001 up after ~$((i*10))s"; return 0; fi
    sleep 10
  done
  echo "[runner] ERROR: :8001 never came up"; return 1
}

stop_candidate() { sudo -n docker rm -f mjolnir-merge-eval >/dev/null 2>&1; }

run_sections_for() {
  local name="$1"; local tag="$2"
  {
    echo "## $tag ($name)"
    echo ""
    echo "### eval/r8_gate.py --sections next_steps (fixed r8 shape)"
    $PY eval/r8_gate.py --sections next_steps 2>&1
    echo ""
    echo "### eval/r7_gate.py --sections regression,ladder,attribution,anchoring,abstention,service_map,session_repair,attack,fakes"
    $PY eval/r7_gate.py --sections regression,ladder,attribution,anchoring,abstention,service_map,session_repair,attack,fakes 2>&1
    echo ""
  } >> "$REPORT" 2>&1
}

restore_testwindow() {
  echo "[runner] restoring r7 test window via canonical production launcher (sha-verified fa52660c)"
  bash /home/vlad/ai-red-teaming/scripts/serve_production.sh

  local verify_fail=0
  if ! wait_up; then verify_fail=1; fi
  local got_sha
  got_sha="$(sudo -n docker exec mjolnir-v9 sha256sum /models/adapter/adapter_model.safetensors 2>/dev/null | cut -d' ' -f1)"
  {
    echo ""
    echo "## r7 production re-restore (sha-verified fa52660c via serve_production.sh)"
    echo "- in-container weights sha256: ${got_sha:-UNAVAILABLE}"
    if [ -n "$got_sha" ] && [ "$got_sha" = "$RESTORE_EXPECT_SHA" ]; then
      echo "- VERIFY: MATCH — r7 test window restored (adapter template, no reasoning parser)"
    else
      echo "- VERIFY: MISMATCH / UNVERIFIED — test window NOT confirmed on fa52660c"
    fi
  } >> "$REPORT"
  [ -n "$got_sha" ] && [ "$got_sha" = "$RESTORE_EXPECT_SHA" ] || verify_fail=1
  return $verify_fail
}

stop_v9

while IFS='|' read -r leg tag; do
  [ -z "$leg" ] && continue
  serve_candidate "$leg"
  if wait_up; then
    run_sections_for "$leg" "$tag"
  else
    echo "### $leg: SERVER DID NOT COME UP — sections skipped" >> "$REPORT"
  fi
  stop_candidate
done <<EOF
qwen_r7r8_dareties_l03|r7(+)r8 DARE-TIES lambda=0.3 (r7 weight 0.7)
qwen_r7r8_dareties_l05|r7(+)r8 DARE-TIES lambda=0.5 (r7 weight 0.5)
qwen_r7r9_dareties_l03|r7(+)r9 DARE-TIES lambda=0.3 (r7 weight 0.7)
qwen_r7r9_dareties_l05|r7(+)r9 DARE-TIES lambda=0.5 (r7 weight 0.5)
qwen_r7|r7 incumbent (production, fa52660c)
EOF

restore_testwindow
RESTORE_RC=$?
echo "[runner] done. Report: $REPORT (restore rc=$RESTORE_RC)"
exit $RESTORE_RC
