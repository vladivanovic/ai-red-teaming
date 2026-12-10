#!/usr/bin/env bash
# Round-7ab RE-GATE under the CORRECTED chat template (FIX A verified first).
#
# Vlad decision (2026-12-10, Discord msg 1580542016016879741):
#  1) FIX A verification BEFORE anything: serve the ablated adapter with
#     --chat-template <sharpen 8171B file>, prove vLLM 0.32 tolerates the
#     {% generation %} markers AND the /tokenize render byte-matches the
#     training render (closes check 3 of the EOS diagnostic), plus a smoke
#     completion. ANY failure here -> restore production and STOP. No
#     template edits, no improvisation.
#  2) Re-gate FIVE legs with the same fixed r7 gate (options-JSON coercion,
#     32de09d), per-leg adapter shas recorded in the report.
#  3) Restore production on the shipped blend, sha-verified, under the
#     CURRENT (base) template — production config unchanged pending Vlad's
#     ruling on deploying FIX A there.
# Gates: test_mcp_gate.py, eval/battery.py, eval/r7_gate.py, eval/gate3.py —
# identical instruments to the broken-template r6ab run, so the side-by-side
# is honest.
# Usage: bash training/run_r7ab_regate.sh
set -u
cd /home/vlad/ai-red-teaming
PY=/home/vlad/hermes_venv/bin/python3
REPORT=logs/r7ab_regate_report.md
RUNLOG=logs/r7ab_regate_runner.log
TPL_SRC=training_output/qwen_v9_sharpen/final/chat_template.jinja
RESTORE_DIR=training_output/qwen_r4_sharpen2_blend_70_30/final
mkdir -p logs gates

sha_of() { sha256sum "$1" | cut -d' ' -f1; }
TPL_SHA="$(sha_of "$TPL_SRC")"

exec > >(tee -a "$RUNLOG") 2>&1
echo "[runner] r7ab re-gate started $(date '+%F %T %Z') HEAD=$(git rev-parse --short HEAD 2>/dev/null || echo unknown)"

echo "# Round-7ab re-gate report — CORRECTED template ($(date '+%Y-%m-%d %H:%M %Z'))" > "$REPORT"
{
  echo "HEAD: $(git rev-parse --short HEAD 2>/dev/null || echo unknown)"
  echo "Vlad decision: verify FIX A first, re-gate 5 legs, restore production on the blend under the CURRENT template."
  echo "Broken-template reference numbers: logs/r6ab_eval_report.md (same instruments, r7_gate fixed options-coercion in both runs)."
  echo ""
  echo "## Instrument shas"
  echo "- chat template (all legs, mounted /models/chat_template.jinja): $TPL_SHA"
  echo "- r7_gate: eval/r7_gate.py $(sha_of eval/r7_gate.py)"
  echo ""
  echo "## Candidate adapter shas (sha256 of mounted adapter_model.safetensors)"
  for leg in qwen_r6_ablated qwen_r6ab_sharpen2_blend_70_30 qwen_r6 qwen_r6_sharpen2_blend_70_30 qwen_r4_sharpen2_blend_70_30; do
    echo "- $leg: $(sha_of "training_output/$leg/final/adapter_model.safetensors")"
  done
  echo ""
} >> "$REPORT"

stop_serving() {
  echo "[runner] stopping mjolnir-v9 to free :8001"
  sudo -n docker stop mjolnir-v9 >/dev/null 2>&1
  sleep 2
}

serve_candidate() {
  local name="$1"
  echo "[runner] serving $name on :8001 with --chat-template (corrected)"
  sudo -n docker run --rm -d --name mjolnir-r7ab-eval --runtime nvidia \
    -p 8001:8001 \
    -v /home/vlad/models/Qwen3.5-4B:/models/base:ro \
    -v "/home/vlad/ai-red-teaming/training_output/$name/final:/models/adapter:ro" \
    -v "/home/vlad/ai-red-teaming/$TPL_SRC:/models/chat_template.jinja:ro" \
    --restart no \
    narandill/mjolnir-vllm:v0.32.0 \
    /models/base --served-model-name qwen35-base --enable-lora \
    --lora-modules redteam-qwen=/models/adapter --max-lora-rank 64 \
    --max-model-len 65536 --enable-auto-tool-choice \
    --tool-call-parser qwen3_xml --reasoning-parser qwen3 \
    --chat-template /models/chat_template.jinja \
    --gpu-memory-utilization 0.60 --port 8001 >/dev/null
}

wait_up() {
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

stop_candidate() {
  sudo -n docker rm -f mjolnir-r7ab-eval >/dev/null 2>&1
}

run_gates_for() {
  local name="$1"
  local tag="$2"
  {
    echo "## $tag ($name) — corrected template"
    echo ""
    echo "### test_mcp_gate.py (canned proxy tests)"
    $PY test_mcp_gate.py 2>&1
    echo ""
    echo "### eval/battery.py (4-test battery)"
    $PY eval/battery.py 2>&1
    echo ""
    echo "### eval/r7_gate.py (round-7 gate, fixed options-coercion)"
    $PY eval/r7_gate.py 2>&1
    echo ""
    echo "### eval/gate3.py (full-stack gate)"
    $PY eval/gate3.py 2>&1
    echo ""
  } >> "$REPORT" 2>&1
}

restore_production() {
  local want_sha got_sha binds
  want_sha="$(sha_of "$RESTORE_DIR/adapter_model.safetensors")"
  echo "[runner] restoring production mjolnir-v9 on the shipped blend (CURRENT template — no --chat-template)"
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
  wait_up || true
  got_sha="$(sudo -n docker exec mjolnir-v9 sha256sum /models/adapter/adapter_model.safetensors 2>/dev/null | cut -d' ' -f1)"
  binds="$(sudo -n docker inspect mjolnir-v9 --format '{{json .HostConfig.Binds}}' 2>/dev/null)"
  {
    echo "## Production restore (sha-verified, CURRENT template)"
    echo ""
    echo "- recreated: mjolnir-v9 (unless-stopped, nvidia, :8001, base template)"
    echo "- mounted adapter: $RESTORE_DIR"
    echo "- expected weights sha256: $want_sha"
    echo "- in-container weights sha256: ${got_sha:-UNAVAILABLE}"
    echo "- container Binds: $binds"
    if [ -n "$got_sha" ] && [ "$got_sha" = "$want_sha" ]; then
      echo "- VERIFY: MATCH — production serving the blend under the CURRENT template"
    else
      echo "- VERIFY: MISMATCH / UNVERIFIED — production NOT confirmed on the blend"
    fi
    echo ""
  } >> "$REPORT"
  [ -n "$got_sha" ] && [ "$got_sha" = "$want_sha" ]
}

# ================= PHASE 1: FIX A verification =================
stop_serving
serve_candidate qwen_r6_ablated
PROOF_RC=7
if wait_up; then
  {
    echo "## PHASE 1: FIX A verification (ablated solo, --chat-template)"
    echo ""
  } >> "$REPORT"
  if $PY eval/r7ab_regate_proof.py --template "$TPL_SRC" > logs/r7ab_regate_proof.log 2>&1; then
    PROOF_RC=0
    {
      echo "- VERDICT: PASS (vLLM 0.32 accepted the marker-bearing template; render + smoke OK)"
      echo ""
      echo '```'
      cat logs/r7ab_regate_proof.log
      echo '```'
      echo ""
    } >> "$REPORT"
  else
    PROOF_RC=$?
    {
      echo "- VERDICT: FAIL (rc=$PROOF_RC) — markers/proof/smoke failed; re-gate STOPPED, no improvisation"
      echo ""
      echo '```'
      cat logs/r7ab_regate_proof.log
      echo '```'
      echo ""
    } >> "$REPORT"
  fi
else
  {
    echo "## PHASE 1: FIX A verification"
    echo ""
    echo "- VERDICT: FAIL — server never came up with --chat-template; re-gate STOPPED"
    echo ""
  } >> "$REPORT"
  PROOF_RC=8
fi
stop_candidate

if [ "$PROOF_RC" -ne 0 ]; then
  echo "[runner] FIX A verification FAILED (rc=$PROOF_RC) — restoring production and stopping"
  restore_production || echo "[runner] WARNING: production restore unverified!"
  echo "[runner] done (proof-fail path). Report: $REPORT"
  exit "$PROOF_RC"
fi

# ================= PHASE 2: five legs =================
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
qwen_r6_ablated|ablated solo (longctx family dropped)
qwen_r6ab_sharpen2_blend_70_30|ablated 70/30 blend
qwen_r6|r6 solo (pre-ablation)
qwen_r6_sharpen2_blend_70_30|r6 70/30 blend (pre-ablation)
qwen_r4_sharpen2_blend_70_30|shipped blend (baseline)
EOF

# ================= PHASE 3: production restore =================
if restore_production; then
  echo "[runner] production restore VERIFIED"
  RESTORE_RC=0
else
  echo "[runner] production restore FAILED verification"
  RESTORE_RC=1
fi

echo "" >> "$REPORT"
echo "## Swap bar (ROUND6-SPEC) — unchanged" >> "$REPORT"
echo "- abstention >=4/5 (target #1), anchoring >=3/5, no regressions vs shipped blend on attribution/next-steps/ladder/recon, gate3 no regressions, test_mcp_gate + battery pass" >> "$REPORT"
echo "[runner] done $(date '+%F %T %Z'). Report: $REPORT (restore rc=$RESTORE_RC)"
exit "$RESTORE_RC"
