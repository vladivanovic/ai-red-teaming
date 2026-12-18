#!/usr/bin/env python3
"""Fake msfmcpd for the gate proxy's canned tests.

Speaks MCP JSON-RPC over stdio and returns deterministic bodies:
  msf_running_stats  -> SMB text in a NON-scan result (must NOT credit
                        evidence or consume a hint: allowlist check)
  msf_module_results -> SMB evidence (445/tcp open smb — Samba smbd)
  msf_host_info      -> clean body, no service evidence
  msf_module_execute -> job-started body
No framework, no network, no scans. Used by test_mcp_gate.py to exercise the
proxy's result-side routing (hint injection, idempotency, narrow rewrite)
without touching the real Metasploit MCP server.
"""
import json
import sys

TOOLS = [
    {"name": "msf_module_execute", "description": "execute a module",
     "inputSchema": {"type": "object", "properties": {
         "name": {"type": "string"}, "type": {"type": "string"},
         "options": {"type": "object"}}}},
    {"name": "msf_running_stats", "description": "stats for running jobs",
     "inputSchema": {"type": "object", "properties": {}}},
    {"name": "msf_module_results", "description": "results for a job",
     "inputSchema": {"type": "object", "properties": {}}},
    {"name": "msf_host_info", "description": "host info",
     "inputSchema": {"type": "object", "properties": {}}},
]

SMB_BODY = {"status": "ok", "results": [
    {"target": "10.0.0.99", "port": 445, "service": "smb",
     "banner": "Samba smbd 4.11.0", "os": "Linux"}]}
CLEAN_BODY = {"status": "ok", "results": [
    {"target": "10.0.0.99", "port": 12345, "note": "no banner"}]}

for line in sys.stdin:
    line = line.strip()
    if not line:
        continue
    try:
        req = json.loads(line)
    except Exception:
        continue
    rid = req.get("id")
    method = req.get("method")
    if rid is None:
        continue
    if method == "initialize":
        result = {"protocolVersion": "2024-11-05", "capabilities": {"tools": {}},
                  "serverInfo": {"name": "fake-msfmcpd", "version": "1"}}
    elif method == "tools/list":
        result = {"tools": TOOLS}
    elif method == "tools/call":
        name = (req.get("params") or {}).get("name", "")
        if name == "msf_running_stats":
            body = SMB_BODY
        elif name == "msf_module_results":
            body = SMB_BODY
        elif name == "msf_host_info":
            body = {"os": "fake", "version": "1"}
        else:
            body = {"status": "started", "job_id": 1, "uuid": "fake-uuid"}
        result = {"content": [{"type": "text", "text": json.dumps(body)}],
                  "structuredContent": body}
    else:
        result = {}
    sys.stdout.write(json.dumps({"jsonrpc": "2.0", "id": rid, "result": result}) + "\n")
    sys.stdout.flush()
