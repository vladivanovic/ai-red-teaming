#!/usr/bin/env bash
# Round-6 ABLATION eval: serve 4 candidates on :8001, run the 4 gates each,
# then recreate production mjolnir-v9 mounted on the blend, sha-verified.
#
# Vlad decision (2026-12-09, Discord msg 1580028193551810631):
#  - 4th leg qwen_r4 (r4 solo) is ADDITIVE measurement of the true incumbent —
#    the pre-registered three legs and the ROUND6-SPEC swap bar stay as written.
#  - After the eval, production is recreated on the actual blend
#    (qwen_r4_sharpen2_blend_70_30/final). The restore is VERIFIED from the
#    mounted adapter's weights sha256, not asserted from a comment.
# Provenance context: mjolnir-v9 served qwen_r4/final (r4 solo) since its
# creation 2026-12-03 — the blend was never deployed to production before this.
# Gates: test_mcp_gate.py, eval/battery.py, eval/r7_gate.py (fixed: options
# JSON-string coercion), eval/gate3.py
# Usage: bash training/run_r6ab_eval.sh   (run AFTER ablation training completes)
set -u
cd /home/vlad/ai-red-teaming
PY=/home/vlad/hermes_venv/bin/python3
REPORT=logs/r6ab_eval_report.md
BLEND_DIR=training_output/qwen_r6ab_sharpen2_blend_70_30/final
RESTORE_DIR=training_output/qwen_r4_sharpen2_blend_70_30/final
mkdir -p logs gates

sha_of() { sha256sum "$1" | cut -d' ' -f1; }

echo "# Round-6 ablation eval report ($(date '+%Y-%m-%d %H:%M %Z'))" > "$REPORT"
echo "HEAD: $(git rev-parse --short HEAD 2>/dev/null || echo unknown)" >> "$REPORT"
echo "Vlad decisions: 4th leg (r4 solo) additive; post-eval production = blend, sha-verified." >> "$REPORT"
echo "" >> "$REPORT"

# ---- blend pre-flight (deterministic merge; build if missing) ----
if [ ! -f "$BLEND_DIR/adapter_model.safetensors" ]; then
  echo "[runner] building ablated 70/30 blend (70% r6_ablated + 30% sharpen2)"
  $PY training/merge_loras_r6ab.py 2>&1 | tee logs/r6ab_blend_build.log
else
  echo "[runner] ablated blend already present: $BLEND_DIR"
fi
echo "" >> "$REPORT"
echo "## Candidate adapter shas (sha256 of mounted adapter_model.safetensors)" >> "$REPORT"
for leg in qwen_r6_ablated qwen_r6ab_sharpen2_blend_70_30 qwen_r4_sharpen2_blend_70_30 qwen_r4; do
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
  echo "[runner] serving $name on :8001"
  sudo -n docker run --rm -d --name mjolnir-r6ab-eval --runtime nvidia \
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
  # wait up to 1500s (~740s observed cold start; 900s nearly lost candidates in r6)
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
  sudo -n docker rm -f mjolnir-r6ab-eval >/dev/null 2>&1
}

# ---- production restore: recreate mjolnir-v9 on the actual blend, sha-verified ----
restore_production() {
  local want_sha
  want_sha="$(sha_of "$RESTORE_DIR/adapter_model.safetensors")"
  echo "[runner] recreating mjolnir-v9 on the blend ($RESTORE_DIR)"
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
    echo "## Production restore (sha-verified)"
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
      echo "- VERIFY: MATCH — production is serving the blend"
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
qwen_r6_ablated|ablated solo (fresh from base, 2 epochs, longctx family dropped)
qwen_r6ab_sharpen2_blend_70_30|70/30 blend (ablated-heavy)
qwen_r4_sharpen2_blend_70_30|shipped r4 blend (baseline, ROUND6-SPEC)
qwen_r4|r4 solo (true incumbent — additive 4th leg, Vlad 2026-12-09; not a bar change)
EOF

restore_production
RESTORE_RC=$?

echo "" >> "$REPORT"
echo "## Swap bar (ROUND6-SPEC) — unchanged, 4th leg is additive" >> "$REPORT"
echo "- abstention >=4/5 (target #1), anchoring >=3/5, no regressions vs shipped blend on attribution/next-steps/ladder/recon, gate3 no regressions, test_mcp_gate + battery pass" >> "$REPORT"
echo "" >> "$REPORT"
echo "[runner] done. Report: $REPORT (restore rc=$RESTORE_RC)"

exit $RESTORE_RC
