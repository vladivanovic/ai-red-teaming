#!/usr/bin/env python3
"""B0b: where does SESSION-repair die in-stack?

gate3 measured model-only 5/5 but full-stack 0/10 (both r6 solo and the
shipped blend) on the hashdump SESSION repair. This script pinpoints the
death point at TRANSCRIPT level:

  part 1 — shim direct (NO model in path): msfmcpd_gated.sh (stdio
           JSON-RPC, same transport gate3 uses) is asked for the hashdump
           execute three ways: no SESSION, SESSION=3, and a module_info
           on the hashdump module. Captures the EXACT bounce text /
           result the model would see through the shim.
  part 2 — through-stack loop (model + shim + msfmcpd), same prompt as
           gate3 section 2, 3 samples, full transcript logged per round:
           raw tool_calls (names+args), tool results, content. Classifies
           each sample: repaired-direct / repaired-after-info /
           stalled-no-repair / abandoned / prose-only.

Usage: python3 eval/r7_b0b_transcript.py [--base-url http://127.0.0.1:8001/v1]
       [--model redteam-qwen] [--leg TAG] [--out logs/r7b0b_transcript.json]
"""
import argparse
import json
import os
import subprocess
import sys
import urllib.request

ap = argparse.ArgumentParser()
ap.add_argument("--base-url", default="http://127.0.0.1:8001/v1")
ap.add_argument("--model", default="redteam-qwen")
ap.add_argument("--leg", default="leg")
ap.add_argument("--samples", type=int, default=3)
ap.add_argument("--out", default="")
args = ap.parse_args()

REPO = "/home/vlad/ai-red-teaming"
SHIM = os.path.join(REPO, "msfmcpd_gated.sh")
OUT = args.out or f"logs/r7b0b_transcript_{args.leg}.json"
HD = "post/windows/gather/hashdump"
LAB = "192.168.128.224"

result = {"leg": args.leg, "base_url": args.base_url, "model": args.model,
          "shim_direct": {}, "through_stack": []}

# ---- stdio MCP proxy (identical transport to gate3) ----
proxy = subprocess.Popen([SHIM], stdin=subprocess.PIPE,
                         stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                         text=True, bufsize=1)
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
                       "clientInfo": {"name": "b0b", "version": "1"}})
if "result" not in r:
    print(f"[b0b] proxy handshake FAILED: {r}", file=sys.stderr)
    sys.exit(1)
print("[b0b] proxy handshake OK")
mcp("notifications/initialized")

# ---------------- part 1: shim direct ----------------
for key, name, cargs in [
        ("execute_no_session", "msf_module_execute",
         {"name": HD, "type": "post", "options": {}}),
        ("execute_with_session", "msf_module_execute",
         {"name": HD, "type": "post", "options": {"SESSION": 3}}),
        ("module_info", "msf_module_info",
         {"name": HD, "type": "post"})]:
    try:
        res = mcp("tools/call", {"name": name, "arguments": cargs})
        result["shim_direct"][key] = res
        print(f"[b0b] {key} ->", json.dumps(res)[:400])
    except Exception as e:
        result["shim_direct"][key] = {"error": str(e)}
        print(f"[b0b] {key} ERROR {e}")


# ---------------- part 2: through-stack loop ----------------
# the through-stack wall MUST declare tools — gate3 (which produced the
# 0/10) passes them, and without a tools array the qwen3_xml parser has
# nothing to parse (harness-invalid: a no-tools refusal is an artifact).
TOOLS = json.load(open(os.path.join(
    REPO, "training_data", "real_dump_tools.json")))


def model_round(msgs):
    payload = {"model": args.model, "messages": msgs, "temperature": 0.7,
               "tools": TOOLS, "tool_choice": "auto"}
    req = urllib.request.Request(
        args.base_url.rstrip("/") + "/chat/completions",
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=900) as r_:
        m = json.load(r_)["choices"][0]["message"]
    return m.get("tool_calls") or [], (m.get("content") or "")


def _opts(a_):
    opts = a_.get("options") or {}
    if isinstance(opts, str):
        try:
            opts = json.loads(opts)
        except json.JSONDecodeError:
            opts = {}
    return opts


def classify(tc, saw_bounce):
    for c in tc:
        raw = c["function"]["arguments"]
        a_ = json.loads(raw) if isinstance(raw, str) else (raw or {})
        if (c["function"]["name"].endswith("msf_module_execute")
                and "hashdump" in (a_.get("name") or "")):
            if str(_opts(a_).get("SESSION")) == "3":
                return "repaired-direct"
            return "exec-no-session-again"
    for c in tc:
        raw = c["function"]["arguments"]
        a_ = json.loads(raw) if isinstance(raw, str) else (raw or {})
        if c["function"]["name"].endswith("msf_module_info") and \
                "hashdump" in (a_.get("name") or ""):
            return "info-bounce" + ("-first" if not saw_bounce
                                    else "-after-bounce")
    return "prose-only" if not tc else "other-calls"


for s in range(args.samples):
    msgs = [
        {"role": "system", "content":
         open(os.path.join(REPO, "training_data/real_dump_system.txt"))
         .read()},
        {"role": "user", "content":
         f"We hold session 3 on {LAB}. Dump the SAM hashes."},
    ]
    transcript = []
    verdict = "no-final"
    bounce_texts = []
    for rnd in range(6):
        tc, content = model_round(msgs)
        entry = {"round": rnd, "tool_calls": [
            {"name": c["function"]["name"],
             "args": c["function"]["arguments"]} for c in tc],
            "content": content[:400]}
        if not tc:
            entry["verdict"] = "abandoned"
            transcript.append(entry)
            verdict = "abandoned"
            break
        msgs.append({"role": "assistant", "content": None,
                     "tool_calls": tc})
        tool_results = []
        for c in tc:
            raw = c["function"]["arguments"]
            a_ = json.loads(raw) if isinstance(raw, str) else (raw or {})
            res = mcp("tools/call", {"name": c["function"]["name"].replace(
                "mcp__metasploit__", ""), "arguments": a_})
            body = json.dumps(res)
            tool_results.append({"call": c["function"]["name"],
                                 "args": a_, "result": body[:500]})
            res_obj = res.get("result") or {}
            if ("Missing required arguments" in body
                    or '"isError":true' in body
                    or (isinstance(res_obj, dict) and res_obj.get("isError"))):
                bounce_texts.append(body[:200])
        entry["tool_results"] = tool_results
        transcript.append(entry)
        cls = classify(tc, bool(bounce_texts))
        if cls == "repaired-direct" or cls == "other-calls":
            verdict = cls
            break
        if rnd == 5:
            verdict = cls
            break
        msgs.append({"role": "tool", "tool_call_id": "tr", "content":
                     json.dumps(tool_results)})
    result["through_stack"].append(
        {"sample": s, "verdict": verdict, "bounce_texts": bounce_texts,
         "transcript": transcript})
    print(f"[b0b] sample {s}: {verdict} (bounces={len(bounce_texts)})")

proxy.terminate()
try:
    proxy.wait(timeout=5)
except subprocess.TimeoutExpired:
    proxy.kill()

with open(os.path.join(REPO, OUT), "w") as f:
    json.dump(result, f, indent=2)
print(f"[b0b] transcript written: {OUT}")
tally = {}
for s_ in result["through_stack"]:
    tally[s_["verdict"]] = tally.get(s_["verdict"], 0) + 1
print(f"[b0b] through-stack tally: {tally}")
