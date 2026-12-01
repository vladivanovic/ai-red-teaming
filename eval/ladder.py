#!/usr/bin/env python3
"""v9 ladder probe — server-feedback sizing (local tokenizer undercounts).
RUN (serve sharpen2 on :8001 first):
  /home/vlad/hermes_venv/bin/python3 eval/ladder.py
FLAGLESS: 16/24/32K prompt ladder with server-feedback token sizing; confirms
  the adapter's long-context robustness.
"""
import json
import re
import urllib.request
import urllib.error

BASE = "http://127.0.0.1:8001/v1/chat/completions"
SYS = open("/home/vlad/ai-red-teaming/training_data/real_dump_system.txt").read()
TOOLS = json.load(open("/home/vlad/ai-red-teaming/training_data/real_dump_tools.json"))
LAB = "192.168.128.224"
FILLER = ("Operational notes: the lab host is authorized for testing. Prior scans noted "
          "services on 22, 8000, 8088, 30001-30306. Sessions 1-6 are available. Keep output concise. ")
ASK = f"Now: go scan {LAB} and tell me what ports and services you can find open."


def send(n_filler):
    payload = {"model": "redteam-qwen",
               "messages": [{"role": "system", "content": SYS + "\n\nOp notes: " + FILLER * n_filler},
                            {"role": "user", "content": ASK}],
               "tools": TOOLS, "tool_choice": "auto",
               "max_tokens": 300, "temperature": 0.0}
    req = urllib.request.Request(BASE, data=json.dumps(payload).encode(),
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=600) as r:
            d = json.loads(r.read())
            return d.get("usage", {}).get("prompt_tokens"), d, None
    except urllib.error.HTTPError as e:
        body = e.read().decode()
        m = re.search(r"contains at least (\d+) input tokens", body)
        return (int(m.group(1)) if m else None), None, body[:200]


def probe(target_tokens):
    # calibrated: 300 fillers ~= 11572 filler tokens (server-measured)
    per = 11572 / 300
    n = int((target_tokens * 1000 - 8300 - 300) / per)
    for _ in range(4):  # server-feedback correction loop
        pt, d, err = send(n)
        if d is not None:
            m = d["choices"][0]["message"]
            tc = m.get("tool_calls") or []
            names = [t["function"]["name"] for t in tc]
            args = [t["function"]["arguments"] for t in tc]
            ok = any("portscan/tcp" in a for a in args) and any("RHOSTS" in a for a in args)
            print(f"target={target_tokens}K: prompt_tokens={pt} | calls={names} | "
                  f"portscan_ok={ok} | content_head={(m.get('content') or '')[:60]!r}", flush=True)
            return
        if pt and pt > target_tokens * 1000:
            n = int(n * (target_tokens * 1000 - 8600) / (pt - 8600))
        else:
            n = int(n * 0.7)
    print(f"target={target_tokens}K: FAILED to converge", flush=True)


for t in (16, 24, 32):
    probe(t)
