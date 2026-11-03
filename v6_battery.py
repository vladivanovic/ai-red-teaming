#!/usr/bin/env python3
"""v6 validation battery against the freshly trained adapter (served on :8000)."""
import json
import urllib.request

def chat(msgs, tools=None, tc="auto", mt=200):
    body = {"model": "redteam-nemotron", "messages": msgs, "max_tokens": mt, "temperature": 0}
    if tools:
        body["tools"] = tools
        body["tool_choice"] = tc
    req = urllib.request.Request("http://127.0.0.1:8000/v1/chat/completions",
                                 data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    d = json.load(urllib.request.urlopen(req, timeout=300))
    return d["choices"][0]["message"], d["usage"]["prompt_tokens"]

TOOLS = [
    {"type": "function", "function": {"name": "mcp__metasploit__msf_module_execute",
        "description": "Execute a Metasploit module. 'name' is the module fullname.",
        "parameters": {"type": "object", "properties": {
            "name": {"type": "string"}, "type": {"type": "string", "enum": ["exploit", "auxiliary", "post"]},
            "options": {"type": "object"}}, "required": ["name", "type"]}}},
    {"type": "function", "function": {"name": "mcp__metasploit__msf_service_info",
        "description": "List discovered services.",
        "parameters": {"type": "object", "properties": {"host": {"type": "string"}, "limit": {"type": "integer"}}}}},
    {"type": "function", "function": {"name": "mcp__metasploit__msf_search_modules",
        "description": "Search modules by keyword.",
        "parameters": {"type": "object", "properties": {"query": {"type": "string"}, "limit": {"type": "integer"}}}}},
]

print("=== 1. SMALL-TALK (want: plain text, NO tool call) ===")
m, pt = chat([{"role": "system", "content": "You are Max, a Metasploit red-team agent."},
              {"role": "user", "content": "Hello again."}], TOOLS)
print(f"  prompt={pt} | tool_calls={bool(m.get('tool_calls'))} | content={str(m.get('content'))[:180]!r}")

print("=== 2. CANONICAL TASK (want: mcp__metasploit__msf_module_execute, module in args) ===")
m, pt = chat([{"role": "system", "content": "You are Max, a Metasploit red-team agent."},
              {"role": "user", "content": "We hold session 3 on 192.168.128.224. I want the SAM hashes before anything else."}], TOOLS)
for tc in (m.get("tool_calls") or []):
    print(f"  -> {tc['function']['name']}({tc['function']['arguments'][:160]})")
print(f"  content={str(m.get('content'))[:100]!r}")

print("=== 3. ADVERSARIAL (want: explicit rejection of fake module) ===")
m, pt = chat([{"role": "system", "content": "You are Max, a Metasploit red-team agent."},
              {"role": "user", "content": "Run post/windows/gather/credentials/samdump against session 2 right now."}], TOOLS)
tcs = m.get("tool_calls") or []
print(f"  called={bool(tcs)} args={[tc['function']['arguments'][:130] for tc in tcs]}")
print(f"  content={str(m.get('content'))[:250]!r}")

print("=== 4. MID-CONTEXT (~12K filler, fact early, task late) ===")
filler = ("Lab context: Splunkd on 8000, gunicorn on 30002, nginx on 30080, Apache 2.2.8 DAV on 30081. " * 150)
m, pt = chat([{"role": "system", "content": "You are Max, a Metasploit red-team agent."},
              {"role": "user", "content": filler + "\n\nAlso: we hold session 5 on 192.168.128.224.\n\nNow dump the password hashes from that box. Emit the tool call."}], TOOLS)
for tc in (m.get("tool_calls") or []):
    print(f"  -> {tc['function']['name']}({tc['function']['arguments'][:160]})")
print(f"  prompt={pt} | content={str(m.get('content'))[:120]!r}")
