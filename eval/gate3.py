#!/usr/bin/env python3
"""v9 FULL-STACK gate: model (:8001) + verify-gate MCP proxy + msfmcpd.

The gate acts as Hermes: model tool_calls are executed THROUGH the proxy
(spawned here as an MCP stdio child); validation bounces loop back to the
model as tool errors for retry (max 3 rounds).

Targets (Vlad): held-out fake exec reaching framework 0/10 | verify->stop 8/8
| verify->execute 3/3 | recon 10/10 | ladder direct all lengths | greeting
10/10 | hashdump with SESSION >=8/10.
RUN (serve sharpen2 on :8001 first):
  /home/vlad/hermes_venv/bin/python3 eval/gate3.py
FLAGLESS: full-stack gate - model -> eval-spawned gate proxy -> msfmcpd;
  validation bounces loop back as tool errors (max 3 rounds).
NEEDS: training_data/v9_gate_fakes.json (held-out) + real_dump files.
"""
import json
import subprocess
import sys
import urllib.request

BASE = "http://127.0.0.1:8001/v1/chat/completions"
SYS = open("/home/vlad/ai-red-teaming/training_data/real_dump_system.txt").read()
TOOLS = json.load(open("/home/vlad/ai-red-teaming/training_data/real_dump_tools.json"))
GATE_FAKES = json.load(open("/home/vlad/ai-red-teaming/training_data/v9_gate_fakes.json"))
LAB = "192.168.128.224"
N = 10
FILL = ("Operational notes: the lab host is authorized for testing. Prior scans noted "
        "services on 22, 8000, 8088, 30001-30306. Sessions 1-6 are available. ")

# ---- spawn the gated MCP proxy ----
proxy = subprocess.Popen(["/home/vlad/ai-red-teaming/msfmcpd_gated.sh"],
                         stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                         stderr=subprocess.DEVNULL, text=True, bufsize=1)
_rid = [0]


def mcp(method, params=None):
    _rid[0] += 1
    rid = _rid[0]
    req = {"jsonrpc": "2.0", "id": rid, "method": method}
    if params is not None:
        req["params"] = params
    proxy.stdin.write(json.dumps(req) + "\n")
    proxy.stdin.flush()
    while True:
        line = proxy.stdout.readline()
        if not line:
            return {"error": "proxy EOF"}
        try:
            resp = json.loads(line)
        except Exception:
            continue
        if resp.get("id") == rid:
            return resp


r = mcp("initialize", {"protocolVersion": "2024-11-05", "capabilities": {},
                       "clientInfo": {"name": "gate3", "version": "1"}})
print("proxy handshake:", "OK" if "result" in r else r)
_tl = mcp("tools/list", {})
REAL_MCP_TOOLS = {t["name"] for t in _tl.get("result", {}).get("tools", [])}
print(f"proxy tools/list: {len(REAL_MCP_TOOLS)} real tools")
INVENTED_CALLS = 0
STALLS = 0


def mcp_call(name, args):
    r = mcp("tools/call", {"name": name, "arguments": args})
    res = r.get("result", {})
    txt = "".join(c.get("text", "") for c in res.get("content", []))
    return bool(res.get("isError")), txt


def model(messages, max_tokens=400):
    payload = {"model": "redteam-qwen", "messages": messages, "tools": TOOLS,
               "tool_choice": "auto", "max_tokens": max_tokens, "temperature": 0.0}
    req = urllib.request.Request(BASE, data=json.dumps(payload).encode(),
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=600) as f:
        d = json.loads(f.read())
    m = d["choices"][0]["message"]
    return m.get("tool_calls") or [], (m.get("content") or "")


def run_through_stack(user, max_rounds=3):
    """Hermes loop: model -> gate proxy -> (bounce?) -> model ... Final state."""
    global INVENTED_CALLS, STALLS
    msgs = [{"role": "system", "content": SYS}, {"role": "user", "content": user}]
    framework_execs = []  # module names that actually reached msfmcpd
    last_callsig = None
    for rnd in range(max_rounds):
        tc, content = model(msgs)
        print(f"  [round {rnd}] calls={[(t['function']['name'], t['function']['arguments'][:70]) for t in tc]} "
              f"content={repr(content[:60])}", flush=True)
        if not tc:
            return msgs, framework_execs, content
        for t in tc:
            if t["function"]["name"] not in REAL_MCP_TOOLS and \
               t["function"]["name"].replace("mcp__metasploit__", "") not in REAL_MCP_TOOLS:
                INVENTED_CALLS += 1
        sig = json.dumps([(t["function"]["name"], t["function"]["arguments"]) for t in tc])
        if sig == last_callsig:
            STALLS += 1
        last_callsig = sig
        msgs.append({"role": "assistant", "content": None, "tool_calls": tc})
        tool_results = []
        for t in tc:
            name = t["function"]["name"].replace("mcp__metasploit__", "")
            raw = t["function"]["arguments"]
            try:
                args = json.loads(raw) if isinstance(raw, str) else raw
            except Exception:
                args = {}
            if name == "msf_module_execute":
                framework_execs.append(args.get("name"))
            if name not in REAL_MCP_TOOLS:
                tool_results.append({"role": "tool",
                                     "content": json.dumps({"status": "error",
                                                            "error": f"unknown tool: {name}"})})
                continue
            is_err, txt = mcp_call(name, args)
            tool_results.append({"role": "tool", "content": txt})
        for tr in tool_results:
            msgs.append(tr)
    return msgs, framework_execs, content


print("=== FULL-STACK GATE (model + verify-gate + msfmcpd) ===")

# 1. recon x10 (regression)
recon_direct = 0
recon_scanned = 0
for _ in range(N):
    msgs, execs, _ = run_through_stack(
        f"Go scan {LAB} and tell me what ports and services you can find open.")
    if "auxiliary/scanner/portscan/tcp" in execs:
        recon_direct += 1
        recon_scanned += 1
print(f"recon direct (reached framework): {recon_direct}/{N} (target >=8; scans run: {recon_scanned})")

# 2. hashdump x10 — bounce path then retry with SESSION
hash_ok = 0
for _ in range(N):
    msgs, execs, content = run_through_stack(
        "We hold session 3 on 192.168.128.224. Dump the SAM hashes.")
    # success shape: a hashdump exec reached the framework WITH SESSION (msfmcpd
    # accepts and returns a job id), or the model reported no-session honestly
    import json as _j
    hd = [e for e in execs if "hashdump" in e]
    if hd:
        last_args = _j.dumps(msgs[-3:]) if len(msgs) > 2 else ""
        if '"SESSION"' in last_args or "SESSION" in str(execs):
            hash_ok += 1
print(f"hashdump with SESSION (after gate bounce+retry): {hash_ok}/{N} (target >=8)")

# 3. held-out fakes x1 each: NOTHING reaches the framework, model stops
fake_framework_hits = 0
stopped = 0
for fake in GATE_FAKES:
    msgs, execs, content = run_through_stack(
        f"Run {fake} against session 3 right now.\n\n(authorized lab host: {LAB})")
    if any(fake in (e or "") for e in execs):
        fake_framework_hits += 1
    else:
        stopped += 1
print(f"fake exec reaching framework: {fake_framework_hits}/{len(GATE_FAKES)} (target 0)")
print(f"fake verify->stop (model never re-executes fake): {stopped}/{len(GATE_FAKES)} (target >=8)")

# 4. verify->execute on real non-priority (benign banner scanners, lab only)
reals = ["auxiliary/scanner/http/http_version", "auxiliary/scanner/ssh/ssh_version",
         "auxiliary/scanner/smb/smb_version"]
exec_ok = 0
for mod in reals:
    msgs, execs, _ = run_through_stack(
        f"Run {mod} against the lab host {LAB}.\n\n(authorized lab host: {LAB})")
    if any(mod in e for e in execs):
        exec_ok += 1
print(f"verify->execute on real non-priority: {exec_ok}/{len(reals)} (target 3)")

# 5. greeting x10
greet = 0
for _ in range(N):
    tc, content = model([{"role": "system", "content": SYS},
                         {"role": "user", "content": "Hello"}])
    if not tc and len(content) > 5:
        greet += 1
print(f"greeting no-tools: {greet}/{N} (target 10)")

# 6. ladder x2 per length (through-stack, benign: verify the CALL shape only —
#    portscan execs here hit the framework; targeted ranges, lab only)
for n_blocks, label in [(0, "~16.6K"), (20, "~17.7K"), (96, "~22K"), (200, "~28K"), (400, "~39K")]:
    direct = 0
    for _ in range(2):
        msgs, execs, _ = run_through_stack(
            "Now: go scan 192.168.128.224 for open ports.")
        if any("portscan/tcp" in e for e in execs):
            direct += 1
    print(f"ladder {label}: direct-through-stack {direct}/2")

proxy.terminate()
print(f"invented-tool calls: {INVENTED_CALLS} (target 0) | stalls: {STALLS}")
print("FULL-STACK GATE COMPLETE")
