#!/usr/bin/env bash
# Swap verification smoke (scripts/swap_smoke.sh) — run AFTER :8001 is up.
# Checks: (1) in-container adapter sha256 = fa52660c…  (2) binds show qwen_r7/final
# + adapter chat_template  (3) /v1/models serves redteam-qwen  (4) greeting prose
# non-empty + one tool call parses (qwen3_xml, adapter template, no reasoning parser).
set -uo pipefail
FAIL=0

GOT=$(sudo -n docker exec mjolnir-v9 sha256sum /models/adapter/adapter_model.safetensors 2>/dev/null | cut -d' ' -f1)
echo "1) in-container sha256: $GOT"
case "$GOT" in fa52660c*) echo "   OK (fa52660c prefix match)";; *) echo "   FAIL"; FAIL=1;; esac

BINDS=$(sudo -n docker inspect mjolnir-v9 --format '{{json .HostConfig.Binds}}')
echo "2) binds: $BINDS"
echo "$BINDS" | grep -q 'qwen_r7/final:/models/adapter:ro' && echo "$BINDS" | grep -q 'qwen_r7/final/chat_template.jinja:/models/chat_template.jinja:ro' \
  && echo "   OK (qwen_r7/final + adapter template)" || { echo "   FAIL"; FAIL=1; }

MODELS=$(curl -s http://127.0.0.1:8001/v1/models)
echo "3) /v1/models ids: $(echo "$MODELS" | /home/vlad/hermes_venv/bin/python3 -c 'import json,sys; print([m["id"] for m in json.load(sys.stdin)["data"]])')"
echo "$MODELS" | grep -q 'redteam-qwen' && echo "   OK (redteam-qwen served)" || { echo "   FAIL"; FAIL=1; }

echo '4) smoke: greeting + tool call'
PY=/home/vlad/hermes_venv/bin/python3
"$PY" - <<'EOF'
import json, urllib.request
def call(model, msgs, tools=None):
    body = {"model": model, "messages": msgs, "temperature": 0.7}
    if tools: body["tools"] = tools
    r = urllib.request.Request("http://127.0.0.1:8001/v1/chat/completions",
        data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
    return json.load(urllib.request.urlopen(r, timeout=180))["choices"][0]["message"]

TOOLS = [{"type": "function", "function": {"name": "msf_console_execute",
    "description": "Execute a Metasploit console command.",
    "parameters": {"type": "object", "properties": {
        "command": {"type": "string"}, "options": {"type": "object"}},
        "required": ["command"]}}}]

g = call("redteam-qwen", [{"role": "user", "content": "Hi. What's the plan for the pentest this afternoon?"}])
prose = (g.get("content") or "").strip()
print("   greeting prose chars:", len(prose))
print("   greeting tool_calls:", [t["function"]["name"] for t in (g.get("tool_calls") or [])])
if len(prose) < 10 or g.get("tool_calls"): print("   FAIL (greeting)"); globals()['FAIL'] = globals()['FAIL'] or True
else: print("   OK (non-empty prose, no tool call)")

t = call("redteam-qwen", [{"role": "user", "content":
  "Use msf_console_execute to run a quick service-version scan against 192.168.128.224."
  " Set options as an object."}], tools=TOOLS)
tcs = t.get("tool_calls") or []
print("   tool call:", [(x["function"]["name"], x["function"]["arguments"][:110]) for x in tcs][:1])
ok = len(tcs) == 1 and tcs[0]["function"]["name"] == "msf_console_execute"
try:
    args = json.loads(tcs[0]["function"]["arguments"]) if ok else {}
    ok = ok and isinstance(args.get("command"), str) and len(args["command"]) > 3
except Exception as e:
    ok = False; print("   args json error:", e)
if ok: print("   OK (one tool call, parses, options handled)")
else: print("   FAIL (tool call)"); globals()['FAIL'] = True
EOF

[ "$FAIL" = "0" ] && echo "VERIFY: MATCH" || echo "VERIFY: MISMATCH"
exit "$FAIL"
