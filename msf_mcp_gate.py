#!/usr/bin/env python3
"""MCP stdio verify-gate proxy: Hermes -> this proxy -> msfmcpd.

Transparent newline-delimited JSON-RPC pass-through with interception of
tools/call msf_module_execute per msf_gate_rules (verify-before-execute,
per-conversation verified set, options typing + required-options validation).
"""
import json
import os
import subprocess
import sys
import threading

sys.path.insert(0, "/home/vlad/ai-red-teaming")
import msf_gate_rules as rules  # noqa: E402

CHILD_CMD = os.environ.get(
    "MSFMCPD_CMD", "/home/vlad/metasploit-framework/msfmcpd_hermes.sh")

child = subprocess.Popen([CHILD_CMD], stdin=subprocess.PIPE,
                         stdout=subprocess.PIPE, stderr=sys.stderr,
                         cwd="/home/vlad/metasploit-framework")
verified = set()
lock = threading.Lock()
pending_rewrite = {}  # forwarded_id -> original request (for id matching)


def forward(obj):
    child.stdin.write((json.dumps(obj) + "\n").encode())
    child.stdin.flush()


def reply(obj):
    sys.stdout.write((json.dumps(obj) + "\n").encode().decode())
    sys.stdout.flush()


def handle_request(req):
    """Returns a response dict to send to Hermes, or None if forwarded."""
    method = req.get("method", "")
    rid = req.get("id")
    if method == "tools/call" and isinstance(req.get("params"), dict):
        name = req["params"].get("name")
        arguments = req["params"].get("arguments") or {}
        if name == "msf_module_execute":
            decision, payload = rules.decide_execute(arguments, verified)
            if decision == "tool_error":
                return {"jsonrpc": "2.0", "id": rid,
                        "result": {"content": [{"type": "text", "text": payload}],
                                   "isError": True}}
            if decision == "rewrite_info":
                # verify round: rewrite to module_info; record as pending-verified
                new_req = {"jsonrpc": "2.0", "id": rid, "method": "tools/call",
                           "params": {"name": "msf_module_info",
                                      "arguments": {"name": payload}}}
                pending_rewrite[rid] = payload
                forward(new_req)
                return None
            # pass through with coerced args
            new_req = dict(req)
            new_req["params"] = {"name": name, "arguments": payload}
            forward(new_req)
            return None
    forward(req)
    return None


def reader_from_child():
    """Read msfmcpd responses, forward to Hermes; rewrite verify rounds."""
    for line in child.stdout:
        line = line.strip()
        if not line:
            continue
        try:
            resp = json.loads(line)
        except Exception:
            sys.stdout.write(line.decode() + "\n")
            sys.stdout.flush()
            continue
        rid = resp.get("id")
        if rid in pending_rewrite:
            mod = pending_rewrite.pop(rid)
            # fail-closed verified set: only a SUCCESSFUL info round verifies a
            # module; an error (e.g. "Invalid Module") keeps it intercepted.
            is_err = bool((resp.get("result") or {}).get("isError"))
            with lock:
                if is_err:
                    verified.discard(mod)
                else:
                    verified.add(mod)
            # pass the module_info result through under the original id —
            # the model's continuation decides (execute if exists / stop if not)
        reply(resp)


t = threading.Thread(target=reader_from_child, daemon=True)
t.start()

for line in sys.stdin:
    line = line.strip()
    if not line:
        continue
    try:
        req = json.loads(line)
    except Exception:
        continue
    if "id" in req and "method" in req:
        resp = handle_request(req)
        if resp is not None:
            reply(resp)
    else:
        forward(req)  # notifications
