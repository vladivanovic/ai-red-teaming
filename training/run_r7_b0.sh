#!/usr/bin/env bash
# Round-7 B0: fixed-stack baseline re-measure (spec v2 f0e1f4e).
#
# FIXED STACK for all measurement (per spec): adapter's own
# chat_template.jinja via --chat-template, NO --reasoning-parser qwen3,
# qwen3_xml tool parser, shim attached through-stack.
#
# B0a: r7_gate prose sections (regression/anchoring/abstention/grounding/
#      next_steps + session_repair) on r6 solo and the shipped blend —
#      which 0/5s were parser artifacts?
# B0b: eval/r7_b0b_transcript.py per leg — shim-direct bounce capture +
#      through-stack hashdump repair loop (transcript-level death point).
#
# Production restore: mjolnir-v9 on the shipped blend, CURRENT template
# (base tokenizer template — no --chat-template), --reasoning-parser
# qwen3 restored, sha-verified. No deploy/swap/training decisions.
# Usage: bash training/run_r7_b0.sh
set -u
cd /home/vlad/ai-red-teaming
PY=/home/vlad/hermes_venv/bin/python3
REPORT=logs/r7_b0_report.md
R6_DIR=training_output/qwen_r6/final
BLEND_DIR=training_output/qwen_r4_sharpen2_blend_70_30/final
TPL=training_output/qwen_v9_sharpen/final/chat_template.jinja
SECTIONS=regression,anchoring,abstention,grounding,next_steps,session_repair
mkdir -p logs gates

sha_of() { sha256sum "$1" | cut -d' ' -f1; }

echo "# Round-7 B0 fixed-stack baseline report ($(date '+%Y-%m-%d %H:%M %Z'))" > "$REPORT"
echo "HEAD: $(git rev-parse --short HEAD 2>/dev/null || echo unknown)" >> "$REPORT"
echo "Fixed stack: adapter chat_template.jinja ($TPL), NO --reasoning-parser, qwen3_xml tool parser." >> "$REPORT"
echo "Production stays blend + current (base) template + reasoning parser; restored sha-verified after." >> "$REPORT"
echo "" >> "$REPORT"
echo "## Instrument shas" >> "$REPORT"
echo "- template (both legs share it; r6 final == sharpen): $(sha_of "$TPL")" >> "$REPORT"
echo "- r6 solo adapter: $(sha_of "$R6_DIR/adapter_model.safetensors")" >> "$REPORT"
echo "- shipped blend adapter: $(sha_of "$BLEND_DIR/adapter_model.safetensors")" >> "$REPORT"
echo "- r7_gate.py: $(sha_of eval/r7_gate.py)" >> "$REPORT"
echo "- r7_b0b_transcript.py: $(sha_of eval/r7_b0b_transcript.py)" >> "$REPORT"
echo "" >> "$REPORT"

stop_serving() {
  echo "[runner] stopping mjolnir-v9 to free :8001"
  sudo -n docker stop mjolnir-v9 >/dev/null 2>&1
  sleep 2
}

serve_fixed() {
  # $1 = dir under training_output/ whose final/ holds the adapter;
  #      that final/ must contain the adapter's own chat_template.jinja.
  local name="$1"
  echo "[runner] serving $name on :8001 (FIXED stack: adapter template, no reasoning parser)"
  sudo -n docker run --rm -d --name mjolnir-r7b0 --runtime nvidia \
    -p 8001:8001 \
    -v /home/vlad/models/Qwen3.5-4B:/models/base:ro \
    -v "/home/vlad/ai-red-teaming/training_output/$name/final:/models/adapter:ro" \
    --restart no \
    narandill/mjolnir-vllm:v0.32.0 \
    /models/base --served-model-name qwen35-base --enable-lora \
    --lora-modules redteam-qwen=/models/adapter --max-lora-rank 64 \
    --max-model-len 65536 --enable-auto-tool-choice \
    --tool-call-parser qwen3_xml \
    --chat-template /models/adapter/chat_template.jinja \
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

run_leg() {
  local name="$1" tag="$2"
  {
    echo "## $tag ($name) — FIXED stack"
    echo ""
    echo "### B0a: r7_gate prose sections (--sections $SECTIONS)"
    $PY eval/r7_gate.py --sections "$SECTIONS" --reps 5 --probe-reps 5 2>&1
    echo ""
    echo "### B0b: transcript investigation"
    $PY eval/r7_b0b_transcript.py --leg "$tag" 2>&1
    echo ""
  } >> "$REPORT" 2>&1
}

stop_leg() {
  sudo -n docker rm -f mjolnir-r7b0 >/dev/null 2>&1
}

restore_production() {
  local want_sha got_sha binds verify_fail=0
  want_sha="$(sha_of "$BLEND_DIR/adapter_model.safetensors")"
  echo "[runner] recreating mjolnir-v9 on the blend, CURRENT template (base), reasoning parser ON"
  sudo -n docker rm -f mjolnir-v9 >/dev/null 2>&1
  sudo -n docker run -d --name mjolnir-v9 --runtime nvidia \
    --restart unless-stopped \
    -p 8001:8001 \
    -v /home/vlad/models/Qwen3.5-4B:/models/base:ro \
    -v "/home/vlad/ai-red-teaming/$BLEND_DIR:/models/adapter:ro" \
    narandill/mjolnir-vllm:v0.32.0 \
    /models/base --served-model-name qwen35-base --enable-lora \
    --lora-modules redteam-qwen=/models/adapter --max-lora-rank 64 \
    --max-model-len 65536 --enable-auto-tool-choice \
    --tool-call-parser qwen3_xml --reasoning-parser qwen3 \
    --gpu-memory-utilization 0.60 --port 8001 >/dev/null

  if ! wait_up; then verify_fail=1; fi
  got_sha="$(sudo -n docker exec mjolnir-v9 sha256sum /models/adapter/adapter_model.safetensors 2>/dev/null | cut -d' ' -f1)"
  binds="$(sudo -n docker inspect mjolnir-v9 --format '{{json .HostConfig.Binds}}' 2>/dev/null)"
  {
    echo "## Production restore (sha-verified)"
    echo ""
    echo "- recreated mjolnir-v9 (unless-stopped, nvidia, :8001)"
    echo "- mounted adapter: $BLEND_DIR"
    echo "- expected weights sha256: $want_sha"
    echo "- in-container weights sha256: ${got_sha:-UNAVAILABLE}"
    echo "- container Binds: $binds"
    echo "- server args: base template (no --chat-template), --reasoning-parser qwen3, qwen3_xml"
    if [ -n "$got_sha" ] && [ "$got_sha" = "$want_sha" ]; then
      echo "- VERIFY: MATCH — production serving the shipped blend, current template"
    else
      echo "- VERIFY: MISMATCH / UNVERIFIED — production NOT confirmed"
    fi
    echo ""
  } >> "$REPORT"
  [ -n "$got_sha" ] && [ "$got_sha" = "$want_sha" ] || verify_fail=1
  return $verify_fail
}

stop_serving
for spec in "qwen_r6|r6 solo" "qwen_r4_sharpen2_blend_70_30|shipped blend"; do
  leg="${spec%%|*}"; tag="${spec##*|}"
  serve_fixed "$leg"
  if wait_up; then
    run_leg "$leg" "$tag"
  else
    echo "### $tag: SERVER DID NOT COME UP — gates skipped" >> "$REPORT"
  fi
  stop_leg
done
restore_production
RC=$?
echo "[runner] done. Report: $REPORT (restore rc=$RC)"
exit $RC
