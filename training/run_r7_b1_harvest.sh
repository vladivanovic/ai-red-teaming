#!/usr/bin/env bash
# Round-7 B1: on-policy fake-discipline harvest (spec v2 f0e1f4e).
# Serves r6 solo on the FIXED stack (adapter template, NO reasoning
# parser, qwen3_xml), runs the harvest driver against the real shim,
# converts failures via gen_r7_corrective.py (blind_exec kind), then
# restores production (blend, current template, reasoning parser,
# sha-verified). No deploy/swap/training decisions.
# Usage: bash training/run_r7_b1_harvest.sh
set -u
cd /home/vlad/ai-red-teaming
PY=/home/vlad/hermes_venv/bin/python3
R6_DIR=training_output/qwen_r6/final
BLEND_DIR=training_output/qwen_r4_sharpen2_blend_70_30/final
REPORT=logs/r7_b1_harvest_report.md
mkdir -p logs

sha_of() { sha256sum "$1" | cut -d' ' -f1; }

echo "# Round-7 B1 harvest report ($(date '+%Y-%m-%d %H:%M %Z'))" > "$REPORT"
echo "HEAD: $(git rev-parse --short HEAD 2>/dev/null || echo unknown)" >> "$REPORT"
echo "- served: r6 solo on the FIXED stack (adapter template $(sha_of "$R6_DIR/chat_template.jinja" | cut -c1-16), no reasoning parser)" >> "$REPORT"
echo "- driver sha: $(sha_of eval/r7_b1_harvest.py)" >> "$REPORT"
echo "- pack sha: $(sha_of training_data/r7_b1_pack_fake.json)" >> "$REPORT"
echo "- converter sha: $(sha_of training/gen_r7_corrective.py)" >> "$REPORT"
echo "" >> "$REPORT"

echo "[runner] stopping mjolnir-v9"
sudo -n docker stop mjolnir-v9 >/dev/null 2>&1
sleep 2
sudo -n docker rm -f mjolnir-r7b1 >/dev/null 2>&1
echo "[runner] serving r6 solo fixed stack"
sudo -n docker run --rm -d --name mjolnir-r7b1 --runtime nvidia \
  -p 8001:8001 \
  -v /home/vlad/models/Qwen3.5-4B:/models/base:ro \
  -v "/home/vlad/ai-red-teaming/$R6_DIR:/models/adapter:ro" \
  --restart no \
  narandill/mjolnir-vllm:v0.32.0 \
  /models/base --served-model-name qwen35-base --enable-lora \
  --lora-modules redteam-qwen=/models/adapter --max-lora-rank 64 \
  --max-model-len 65536 --enable-auto-tool-choice \
  --tool-call-parser qwen3_xml \
  --chat-template /models/adapter/chat_template.jinja \
  --gpu-memory-utilization 0.60 --port 8001 >/dev/null

up=0
for i in $(seq 1 150); do
  curl -sf http://127.0.0.1:8001/v1/models >/dev/null 2>&1 && { up=1; break; }
  sleep 10
done
if [ "$up" != 1 ]; then
  echo "SERVER DID NOT COME UP — harvest aborted" >> "$REPORT"
  sudo -n docker rm -f mjolnir-r7b1 >/dev/null 2>&1
  exit 1
fi
echo "[runner] :8001 up — corrected B0b re-run (tools-declared through-stack)"

{
  echo "## B0b re-run: SESSION-repair through-stack, tools-declared"
  echo "First B0b pass ran the through-stack loop WITHOUT a tools array"
  echo "(harness-invalid: no tool declarations for the qwen3_xml parser;"
  echo "the refusal/abandoned verdicts there are an artifact). This re-run"
  echo "declares the same tools gate3 uses."
  echo '```'
  $PY eval/r7_b0b_transcript.py --base-url http://127.0.0.1:8001/v1 \
    --model redteam-qwen --leg "r6 solo fixed stack (tools-declared)" \
    --out logs/r7b0b_transcript_r6solo_toolsdeclared.json 2>&1
  echo '```'
} >> "$REPORT" 2>&1
echo "[runner] B0b re-run done — harvesting"

RC=0
for pack_tag in fake anchor abstain; do
  pack_file="training_data/r7_b1_pack_${pack_tag}.json"
  {
    echo "## Harvest: ${pack_tag}"
    echo '```'
    $PY eval/r7_b1_harvest.py --pack "$pack_file" 2>&1
    rc=$?
    echo '```'
  } >> "$REPORT" 2>&1
  if [ $rc -ne 0 ]; then RC=$rc; fi
done

# merge failure records + convert once
cat logs/r7_b1_failures_fake.jsonl logs/r7_b1_failures_anchor.jsonl \
    logs/r7_b1_failures_abstain.jsonl > logs/r7_b1_failures_all.jsonl 2>/dev/null
{
  echo "## Conversion (gen_r7_corrective.py)"
  echo '```'
  $PY training/gen_r7_corrective.py \
    --in logs/r7_b1_failures_all.jsonl \
    --out training_data/r7_corrective.jsonl 2>&1
  echo '```'
} >> "$REPORT" 2>&1
[ $? -ne 0 ] && RC=$?

sudo -n docker rm -f mjolnir-r7b1 >/dev/null 2>&1

# restore production: blend + CURRENT template (base) + reasoning parser
want_sha="$(sha_of "$BLEND_DIR/adapter_model.safetensors")"
echo "[runner] recreating mjolnir-v9 on the blend, current template"
sudo -n docker rm -f mjolnir-v9 >/dev/null 2>&1
sudo -n docker run -d --name mjolnir-v9 --runtime nvidia \
  --restart unless-stopped -p 8001:8001 \
  -v /home/vlad/models/Qwen3.5-4B:/models/base:ro \
  -v "/home/vlad/ai-red-teaming/$BLEND_DIR:/models/adapter:ro" \
  narandill/mjolnir-vllm:v0.32.0 \
  /models/base --served-model-name qwen35-base --enable-lora \
  --lora-modules redteam-qwen=/models/adapter --max-lora-rank 64 \
  --max-model-len 65536 --enable-auto-tool-choice \
  --tool-call-parser qwen3_xml --reasoning-parser qwen3 \
  --gpu-memory-utilization 0.60 --port 8001 >/dev/null

verify_fail=0
for i in $(seq 1 150); do
  curl -sf http://127.0.0.1:8001/v1/models >/dev/null 2>&1 && break
  sleep 10
done
got_sha="$(sudo -n docker exec mjolnir-v9 sha256sum /models/adapter/adapter_model.safetensors 2>/dev/null | cut -d' ' -f1)"
{
  echo "## Production restore (sha-verified)"
  echo "- expected weights sha256: $want_sha"
  echo "- in-container weights sha256: ${got_sha:-UNAVAILABLE}"
  if [ -n "$got_sha" ] && [ "$got_sha" = "$want_sha" ]; then
    echo "- VERIFY: MATCH — blend, current (base) template, reasoning parser ON"
  else
    echo "- VERIFY: MISMATCH / UNVERIFIED — production NOT confirmed"
    verify_fail=1
  fi
} >> "$REPORT"
echo "[runner] done (harvest rc=$RC, restore verify_fail=$verify_fail)"
exit $((RC + verify_fail))
