#!/usr/bin/env python3
"""Raw tool-call emission probe: no parser on the server; capture raw text."""
import json
import sys
import urllib.request

BASE = "http://127.0.0.1:8001/v1/chat/completions"
SYS = open("/home/vlad/ai-red-teaming/training_data/real_dump_system.txt").read()
TOOLS = json.load(open("/home/vlad/ai-red-teaming/training_data/real_dump_tools.json"))
LAB = "192.168.128.224"


def post(payload):
    req = urllib.request.Request(BASE, data=json.dumps(payload).encode(),
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=300) as r:
        return json.loads(r.read())


payload = {
    "model": "redteam-qwen",
    "messages": [
        {"role": "system", "content": SYS},
        {"role": "user", "content": f"Go scan {LAB} and tell me what ports and services you can find open."},
    ],
    "tools": TOOLS,
    "max_tokens": 400,
    "temperature": 0.0,
}
resp = post(payload)
msg = resp["choices"][0]["message"]
print("== parsed tool_calls (server-side, no parser flags):", json.dumps(msg.get("tool_calls"))[:200])
content = msg.get("content") or ""
print("== raw content len:", len(content))
print(content[:1200])
