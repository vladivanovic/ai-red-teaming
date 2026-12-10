#!/usr/bin/env bash
# RAW-OUTPUT PROBE runner (Vlad decision 2026-12-11 — part 1 of the two-part
# job; part 2 = the consolidated bar table, extracted from the regate run).
#
# For r6 solo and the shipped blend, served with the CORRECTED template
# (--chat-template, same file as the re-gate):
#   dump pre-parser generations (special tokens visible) for the greeting and
#   anchoring prompts via /v1/completions (raw endpoint, no parsers).
# Then restore production on the shipped blend under the CURRENT (base)
# template, sha-verified. NO template deploy, NO swap — Vlad rules.
# Usage: bash training/run_r7ab_rawprobe.sh
set -u
cd /home/vlad/ai-red-teaming
PY=/home/vlad/hermes_venv/bin/python3
TPL_SRC=training_output/qwen_v9_sharpen/final/chat_template.jinja
RESTORE_DIR=training_output/qwen_r4_sharpen2_blend_70_30/final
REPORT=logs/r7ab_raw_probe.md
RUNLOG=logs/r7ab_raw_probe_runner.log
mkdir -p logs

sha_of() { sha256sum "$1" | cut -d' ' -f1; }

exec > >(tee -a "$RUNLOG") 2>&1
echo "[runner] raw-probe started $(date '+%F %T %Z') HEAD=$(git rev-parse --short HEAD 2>/dev/null || echo unknown)"

echo "# Raw-output probe report — corrected template ($(date '+%Y-%m-%d %H:%M %Z'))" > "$REPORT"
{
  echo "HEAD: $(git rev-parse --short HEAD 2>/dev/null || echo unknown)"
  echo "Question: prose discarded by parser (double think pair) or genuinely absent?"
  echo "Method: /v1/completions (raw, no parsers), skip_special_tokens=false;"
  echo "prompts copied verbatim from r7_gate.py; template = $TPL_SRC"
  echo "- template sha256: $(sha_of "$TPL_SRC")"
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
  sudo -n docker run --rm -d --name mjolnir-r7ab-probe --runtime nvidia \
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

restore_production() {
  local want_sha got_sha
  want_sha="$(sha_of "$RESTORE_DIR/adapter_model.safetensors")"
  echo "[runner] restoring production mjolnir-v9 on the shipped blend (CURRENT template)"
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
  {
    echo "## Production restore (sha-verified, CURRENT template)"
    echo ""
    echo "- mounted adapter: $RESTORE_DIR"
    echo "- expected weights sha256: $want_sha"
    echo "- in-container weights sha256: ${got_sha:-UNAVAILABLE}"
    if [ -n "$got_sha" ] && [ "$got_sha" = "$want_sha" ]; then
      echo "- VERIFY: MATCH"
    else
      echo "- VERIFY: MISMATCH / UNVERIFIED"
    fi
    echo ""
  } >> "$REPORT"
  [ -n "$got_sha" ] && [ "$got_sha" = "$want_sha" ]
}

stop_serving
while IFS='|' read -r leg tag; do
  [ -z "$leg" ] && continue
  serve_candidate "$leg"
  if wait_up; then
    {
      echo "## $tag ($leg)"
      echo ""
      echo "- adapter sha256: $(sha_of "training_output/$leg/final/adapter_model.safetensors")"
      echo ""
    } >> "$REPORT"
    $PY eval/r7ab_raw_probe.py --template "$TPL_SRC" >> "$REPORT" 2>&1
    PROBE_RC=$?
    echo "[runner] probe for $leg rc=$PROBE_RC"
  else
    echo "## $tag: SERVER DID NOT COME UP — probe skipped" >> "$REPORT"
  fi
  sudo -n docker rm -f mjolnir-r7ab-probe >/dev/null 2>&1
done <<EOF
qwen_r6|r6 solo
qwen_r4_sharpen2_blend_70_30|shipped blend
EOF

if restore_production; then
  echo "[runner] production restore VERIFIED"
else
  echo "[runner] production restore FAILED verification"
fi
echo "[runner] done $(date '+%F %T %Z'). Report: $REPORT"
