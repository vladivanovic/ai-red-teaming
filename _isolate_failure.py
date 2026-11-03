#!/usr/bin/env python3
"""Isolate the live-failure factor: temperature vs prompt length."""
import json, urllib.request, sys
sys.path.insert(0, "/home/vlad/ai-red-teaming")
from gen_data_v7 import REAL_SYS, ALL_TOOLS

SOUL = open("/home/vlad/.hermes/profiles/redteam/SOUL.md").read()
ASK = "lets recon 192.168.128.224 and tell me all the services available on the box"

def chat(sys_p, temp, mt=300):
    body = {"model": "redteam-nemotron",
            "messages": [{"role": "system", "content": sys_p}, {"role": "user", "content": ASK}],
            "tools": ALL_TOOLS, "tool_choice": "auto", "max_tokens": mt, "temperature": temp}
    req = urllib.request.Request("http://127.0.0.1:8000/v1/chat/completions",
                                 data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
    d = json.load(urllib.request.urlopen(req, timeout=300))
    m = d["choices"][0]["message"]
    tcs = m.get("tool_calls") or []
    names = [tc["function"]["name"] for tc in tcs]
    return d["usage"]["prompt_tokens"], names, str(m.get("content"))[:180]

# A: real prompt (8.3K), temp 0.7
pt, names, c = chat(REAL_SYS, 0.7)
print(f"A real-prompt temp=0.7: prompt={pt} tools={names} content={c!r}")

# B: SOUL.md profile prompt (as-served), temp 0 (isolate length)
pt, names, c = chat(SOUL, 0.0)
print(f"B profile-prompt temp=0.0: prompt={pt} tools={names} content={c!r}")

# C: profile prompt, temp 0.7 (reproduce live failure?)
pt, names, c = chat(SOUL, 0.7)
print(f"C profile-prompt temp=0.7: prompt={pt} tools={names} content={c!r}")

# D: profile prompt padded to ~18K tokens, temp 0.7
pad = ("Lab notes: Splunkd 8000, gunicorn 30002, nginx 30080, Apache 2.2.8 DAV 30081. " * 520)
pt, names, c = chat(SOUL + "\n\n# Background notes\n" + pad, 0.7)
print(f"D profile-prompt padded temp=0.7: prompt={pt} tools={names} content={c!r}")
