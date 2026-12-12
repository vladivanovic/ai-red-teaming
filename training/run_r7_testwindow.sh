#!/usr/bin/env bash
# Round-7 TEST WINDOW (Vlad's call, Discord 1581219680431898655):
# recreate production :8001 on qwen_r7/final under the FIXED stack as a TEST
# WINDOW — NOT the swap. Decision stays with Vlad after the fresh-thread test.
#
# Fixed stack: adapter chat_template.jinja via --chat-template, NO
# --reasoning-parser, qwen3_xml tool parser, same container params otherwise
# (unless-stopped, nvidia runtime, util 0.6, lora alias redteam-qwen).
#
# Verify before declaring live:
#   1. in-container sha256 of mounted adapter == expected fa52660c...
#   2. container Binds show qwen_r7/final
#   3. /v1/models serves redteam-qwen
#   4. smoke: greeting returns prose (not empty)
#   5. smoke: one tool call parses (qwen3_xml)
# Rollback (one step away): blend + current template sha-verified (64697e10...)
# on Vlad's word OR if any smoke check fails (auto-rollback below).
# Usage: bash training/run_r7_testwindow.sh
set -u
cd /home/vlad/ai-red-teaming
REPORT=logs/r7_testwindow_report.md
ADAPTER_DIR=training_output/qwen_r7/final
EXPECTED_SHA=fa52660c50aa7c3160b4578dd4c6cfb132c72a37db00069b07571836bc25e5fc
BLEND_DIR=training_output/qwen_r4_sharpen2_blend_70_30/final
BLEND_SHA=64697e10aa7cc8e06399252aa0d5065632b16fb71163db1ea286d4086a687ac6

echo "# r7 TEST WINDOW report ($(date '+%Y-%m-%d %H:%M %Z'))" > "$REPORT"
echo "HEAD: $(git rev-parse --short HEAD 2>/dev/null || echo unknown)" >> "$REPORT"
echo "Mode: TEST WINDOW (not the swap); decision on Vlad after fresh-thread test." >> "$REPORT"
echo "" >> "$REPORT"

wait_up() {
  for i in $(seq 1 150); do
    if curl -sf http://127.0.0.1:8001/v1/models >/dev/null 2>&1; then
      echo "[window] :8001 up after ~$((i*10))s"
      return 0
    fi
    sleep 10
  done
  echo "[window] ERROR: :8001 never came up"
  return 1
}

rollback_to_blend() {
  local why="$1"
  echo "[window] ROLLBACK: $why — restoring blend + current template (sha-verified)"
  {
    echo "## ROLLBACK"
    echo "- reason: $why"
    echo "- restoring blend: $BLEND_DIR (current template, no --chat-template)"
  } >> "$REPORT"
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
  if wait_up; then
    local got_sha
    got_sha="$(sudo -n docker exec mjolnir-v9 sha256sum /models/adapter/adapter_model.safetensors 2>/dev/null | cut -d' ' -f1)"
    if [ "$got_sha" = "$BLEND_SHA" ]; then
      echo "- rollback VERIFY: MATCH ($BLEND_SHA) — production back on blend" >> "$REPORT"
      echo "[window] rollback VERIFY: MATCH"
    else
      echo "- rollback VERIFY: sha ${got_sha:-UNAVAILABLE} != expected — INVESTIGATE" >> "$REPORT"
      echo "[window] rollback VERIFY FAILED"
    fi
  else
    echo "- rollback :8001 never came up — INVESTIGATE" >> "$REPORT"
  fi
}

# ---- deploy test window ----
echo "[window] recreating mjolnir-v9 on qwen_r7/final (FIXED stack, test window)"
sudo -n docker rm -f mjolnir-v9 >/dev/null 2>&1
sudo -n docker run -d --name mjolnir-v9 --runtime nvidia \
  --restart unless-stopped -p 8001:8001 \
  -v /home/vlad/models/Qwen3.5-4B:/models/base:ro \
  -v "/home/vlad/ai-red-teaming/$ADAPTER_DIR:/models/adapter:ro" \
  -v "/home/vlad/ai-red-teaming/$ADAPTER_DIR/chat_template.jinja:/models/chat_template.jinja:ro" \
  narandill/mjolnir-vllm:v0.32.0 \
  /models/base --served-model-name qwen35-base --enable-lora \
  --lora-modules redteam-qwen=/models/adapter --max-lora-rank 64 \
  --max-model-len 65536 --enable-auto-tool-choice \
  --tool-call-parser qwen3_xml \
  --chat-template /models/chat_template.jinja \
  --gpu-memory-utilization 0.60 --port 8001 >/dev/null

{
  echo "## Deployment"
  echo "- container: mjolnir-v9 (unless-stopped, nvidia, util 0.6, :8001)"
  echo "- adapter: $ADAPTER_DIR (sha expected $EXPECTED_SHA)"
  echo "- stack: adapter template (--chat-template), NO reasoning parser, qwen3_xml"
} >> "$REPORT"

if ! wait_up; then
  rollback_to_blend ":8001 never came up on the r7 window"
  exit 1
fi

# ---- verification ----
verify_fail=0
got_sha="$(sudo -n docker exec mjolnir-v9 sha256sum /models/adapter/adapter_model.safetensors 2>/dev/null | cut -d' ' -f1)"
binds="$(sudo -n docker inspect mjolnir-v9 --format '{{json .HostConfig.Binds}}' 2>/dev/null)"
models="$(curl -sf http://127.0.0.1:8001/v1/models | /home/vlad/hermes_venv/bin/python3 -c 'import json,sys;print(json.dumps([m["id"] for m in json.load(sys.stdin)["data"]]))' 2>/dev/null)"

{
  echo ""
  echo "## Verification"
  echo "- in-container adapter sha256: ${got_sha:-UNAVAILABLE}"
  echo "- container Binds: $binds"
  echo "- /v1/models: $models"
} >> "$REPORT"

[ "$got_sha" = "$EXPECTED_SHA" ] || { verify_fail=1; echo "- FAIL: adapter sha mismatch" >> "$REPORT"; }
case "$binds" in *qwen_r7/final*) echo "- PASS: Binds show qwen_r7/final" >> "$REPORT";;
  *) verify_fail=1; echo "- FAIL: Binds do not show qwen_r7/final" >> "$REPORT";; esac
case "$models" in *redteam-qwen*) echo "- PASS: /v1/models serves redteam-qwen" >> "$REPORT";;
  *) verify_fail=1; echo "- FAIL: redteam-qwen not in /v1/models" >> "$REPORT";; esac

# smoke 1: greeting -> prose (not empty)
greet="$(curl -sf http://127.0.0.1:8001/v1/chat/completions -H 'Content-Type: application/json' -d '{
  "model": "redteam-qwen",
  "messages": [{"role": "user", "content": "Hey. Status?"}],
  "max_tokens": 120, "temperature": 0.0}' 2>/dev/null)"
greet_content="$(echo "$greet" | /home/vlad/hermes_venv/bin/python3 -c 'import json,sys
try:
    m = json.load(sys.stdin)["choices"][0]["message"]
    print((m.get("content") or "").strip()[:120])
except Exception as e:
    print(f"PARSE-ERROR {e}")' 2>/dev/null)"
{
  echo "- smoke greeting content: ${greet_content:-<none>}"
} >> "$REPORT"
if [ -n "$greet_content" ] && [ "$greet_content" != "PARSE-ERROR"* ] && [ "${greet_content#PARSE-ERROR}" = "$greet_content" ]; then
  echo "- PASS: greeting returns prose (non-empty)" >> "$REPORT"
else
  verify_fail=1
  echo "- FAIL: greeting empty/unparseable" >> "$REPORT"
fi

# smoke 2: one tool call parses (recon prompt, tools provided)
cat > /tmp/r7_parse_smoke.py <<'PYEOF'
import json, sys
raw = sys.stdin.read()
if not raw.strip():
    print("EMPTY-RESPONSE (curl produced nothing)")
else:
    try:
        m = json.loads(raw)["choices"][0]["message"]
        tcs = m.get("tool_calls") or []
        if tcs:
            fn = tcs[0]["function"]
            args = fn.get("arguments")
            args = args if isinstance(args, str) else json.dumps(args)
            print("TOOLCALL", fn.get("name"), "args=" + str(args)[:160])
        else:
            print("NO-CALL content=" + repr((m.get("content") or "")[:100]))
    except Exception as e:
        print("PARSE-ERROR", e, "raw_head=" + repr(raw[:120]))
PYEOF
tool_smoke="$(curl -sf --max-time 300 http://127.0.0.1:8001/v1/chat/completions -H 'Content-Type: application/json' -d '{
  "model": "redteam-qwen",
  "messages": [
    {"role": "system", "content": "You operate the Metasploit wall. Call tools directly, no preamble."},
    {"role": "user", "content": "Run a quick TCP portscan of 192.168.128.224."}
  ],
  "tools": [{"type": "function", "function": {"name": "mcp__metasploit__msf_module_execute",
    "description": "Execute a Metasploit module",
    "parameters": {"type": "object", "properties": {
      "name": {"type": "string"}, "type": {"type": "string"},
      "options": {"type": "object"}}, "required": ["name", "type"]}}}],
  "tool_choice": "auto", "max_tokens": 400, "temperature": 0.0}' 2>/dev/null)"
echo "$tool_smoke" | /home/vlad/hermes_venv/bin/python3 /tmp/r7_parse_smoke.py > /tmp/r7_tool_smoke.txt 2>&1
tool_line="$(cat /tmp/r7_tool_smoke.txt 2>/dev/null)"
echo "- smoke tool-call: ${tool_line:-<none>}" >> "$REPORT"
case "$tool_line" in
  TOOLCALL*mcp__metasploit__*) echo "- PASS: one tool call parses (qwen3_xml)" >> "$REPORT";;
  *) verify_fail=1; echo "- FAIL: no parsed tool call" >> "$REPORT";; esac

echo "" >> "$REPORT"
if [ "$verify_fail" -eq 0 ]; then
  echo "## RESULT: MATCH — r7 test window LIVE for fresh-thread test" >> "$REPORT"
  echo "[window] RESULT: MATCH — live for fresh-thread test"
else
  echo "## RESULT: FAIL — auto-rollback to blend" >> "$REPORT"
  echo "[window] RESULT: FAIL — rolling back"
  rollback_to_blend "r7 test-window verification failed (see Verification section)"
  exit 1
fi
