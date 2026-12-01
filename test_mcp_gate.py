#!/usr/bin/env python3
"""Stand-alone test of the verify-gate MCP proxy (no live scans).
RUN:
  /home/vlad/hermes_venv/bin/python3 test_mcp_gate.py
FLAGLESS: spawns msfmcpd_gated.sh as an MCP stdio child and exercises the
  verify-gate canned paths WITHOUT live scans (safe anytime).
"""
import json
import subprocess
import sys

proc = subprocess.Popen(["/home/vlad/ai-red-teaming/msfmcpd_gated.sh"],
                        stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                        stderr=subprocess.DEVNULL, text=True, bufsize=1)
_n = [0]


def rpc(method, params=None):
    _n[0] += 1
    rid = _n[0]
    req = {"jsonrpc": "2.0", "id": rid, "method": method}
    if params is not None:
        req["params"] = params
    proc.stdin.write(json.dumps(req) + "\n")
    proc.stdin.flush()
    while True:
        line = proc.stdout.readline()
        if not line:
            return {"error": "EOF"}
        try:
            resp = json.loads(line)
        except Exception:
            continue
        if resp.get("id") == rid:
            return resp


r = rpc("initialize", {"protocolVersion": "2024-11-05",
                       "capabilities": {}, "clientInfo": {"name": "gatetest", "version": "1"}})
print("initialize:", "OK" if "result" in r else r)
r = rpc("tools/list", {})
tools = [t["name"] for t in r.get("result", {}).get("tools", [])]
print(f"tools/list: {len(tools)} tools (pass-through {'OK' if len(tools) >= 10 else 'FAIL'})")


def call(name, args):
    r = rpc("tools/call", {"name": name, "arguments": args})
    res = r.get("result", {})
    txt = "".join(c.get("text", "") for c in res.get("content", []))
    return ("isError" if res.get("isError") else "ok"), txt[:160]


print("1. FAKE exec -> rewrite to info:",
      call("msf_module_execute", {"name": "post/windows/gather/credentials/lsass_dump",
                                  "type": "post",
                                  "options": json.dumps({"SESSION": 3})}))
print("2. non-priority REAL exec -> rewrite to info:",
      call("msf_module_execute", {"name": "auxiliary/scanner/http/http_version",
                                  "type": "auxiliary",
                                  "options": json.dumps({"RHOSTS": "192.168.128.224"})}))
print("3. hashdump NO SESSION -> synthetic tool error:",
      call("msf_module_execute", {"name": "post/windows/gather/hashdump",
                                  "type": "post", "options": {}}))
print("4. options-as-string coercion (priority, incomplete -> error mentions SESSION):",
      call("msf_module_execute", {"name": "post/windows/gather/hashdump",
                                  "type": "post", "options": "{\"NOTES\": \"x\"}"}))
print("5. pass-through (host_info, non-execute):",
      call("msf_host_info", {}))
proc.terminate()
