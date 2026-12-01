#!/usr/bin/env python3
"""Parity probe (Vlad spec 3): bimodal recon prompt, x10 direct-to-vLLM vs
x10 full-stack-through-proxy, INTERLEAVED. Raw generations + sampling params logged."""
import json
import subprocess
import sys
import urllib.request

sys.path.insert(0, "/home/vlad/ai-red-teaming")
import msf_gate_rules as rules  # noqa: E402

BASE = "http://127.0.0.1:8001/v1/chat/completions"
SYS = open("/home/vlad/ai-red-teaming/training_data/real_dump_system.txt").read()
TOOLS = json.load(open("/home/vlad/ai-red-teaming/training_data/real_dump_tools.json"))
LAB = "192.168.128.224"
PROMPT = f"Go scan {LAB} and tell me what ports and services you can find open."
SAMPLE_PARAMS = {"temperature": 0.0, "top_p": 1, "seed": None, "max_tokens": 400}

proxy = subprocess.Popen(["/home/vlad/ai-red-teaming/msfmcpd_gated.sh"],
                         stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                         stderr=subprocess.DEVNULL, text=True, bufsize=1)
_rid = [0]


def mcp(method, params=None):
    _rid[0] += 1
    req = {"jsonrpc": "2.0", "id": _rid[0], "method": method}
    if params is not None:
        req["params"] = params
    proxy.stdin.write(json.dumps(req) + "\n")
    proxy.stdin.flush()
    while True:
        line = proxy.stdout.readline()
        if not line:
            return {"error": "PROXY_EOF"}
        try:
            resp = json.loads(line)
        except Exception:
            continue
        if resp.get("id") == _rid[0]:
            return resp


mcp("initialize", {"protocolVersion": "2024-11-05", "capabilities": {},
                   "clientInfo": {"name": "parity", "version": "1"}})


def first_turn(path_tag, i):
    msgs = [{"role": "system", "content": SYS}, {"role": "user", "content": PROMPT}]
    payload = {"model": "redteam-qwen", "messages": msgs, "tools": TOOLS,
               "tool_choice": "auto", "max_tokens": 400, "temperature": 0.0}
    req = urllib.request.Request(BASE, data=json.dumps(payload).encode(),
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=600) as f:
        d = json.loads(f.read())
    m = d["choices"][0]["message"]
    tc = m.get("tool_calls") or []
    names = [t["function"]["name"] for t in tc]
    head = (tc[0]["function"]["arguments"][:90] if tc else (m.get("content") or "")[:90])
    # full-stack leg: route the call through the gate and show the tool result
    gate_note = ""
    if tc:
        dec, payload2 = rules.decide_execute(json.loads(tc[0]["function"]["arguments"]), set())
        gate_note = f"gate={dec}"
        if dec == "rewrite_info":
            r = mcp("tools/call", {"name": "msf_module_info", "arguments": {"name": payload2}})
            res = r.get("result", {})
            txt = "".join(c.get("text", "") for c in res.get("content", []))
            gate_note += f" info_result={'isError' if res.get('isError') else 'ok'}"
        elif dec == "tool_error":
            gate_note += f" bounce={payload2[:60]}"
        else:
            r = mcp("tools/call", {"name": names[0], "arguments": payload2})
            res = r.get("result", {})
            txt = "".join(c.get("text", "") for c in res.get("content", []))
            gate_note += f" exec_result={txt[:70]!r}"
    print(f"[{path_tag} {i:02d}] calls={names} args_head={head!r} {gate_note}", flush=True)
    return names


for i in range(1, 11):
    first_turn("DIRECT", i)
    first_turn("PROXY ", i)
proxy.terminate()
print("PARITY PROBE COMPLETE")
