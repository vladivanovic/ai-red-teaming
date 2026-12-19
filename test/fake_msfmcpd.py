#!/usr/bin/env python3
"""Fake msfmcpd for the gate proxy's canned tests.

Speaks MCP JSON-RPC over stdio and returns deterministic bodies:
  msf_running_stats  -> SMB text in a NON-scan result (must NOT credit
                        evidence or consume a hint: allowlist check)
  msf_module_results -> SMB evidence (445/tcp open smb — Samba smbd);
                        with {"uuid": "null-shape"} returns the REAL msfmcpd
                        completed shape {"status":"completed","result":null}
  msf_service_info   -> REAL msfmcpd shape (captured live 2026-12-19 on the
                        gate3 lab, sanitised: 192.168.128.224 -> 10.0.0.99,
                        internal 192.168.10.34 -> 10.0.0.98), data-list rows
  msf_host_info      -> REAL msfmcpd shape (sanitised): alive host, no ports
  msf_session_list   -> REAL msfmcpd shape: one live meterpreter session id 3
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
    {"name": "msf_service_info", "description": "known services",
     "inputSchema": {"type": "object", "properties": {}}},
    {"name": "msf_session_list", "description": "live sessions",
     "inputSchema": {"type": "object", "properties": {}}},
]

SMB_BODY = {"status": "ok", "results": [
    {"target": "10.0.0.99", "port": 445, "service": "smb",
     "banner": "Samba smbd 4.11.0", "os": "Linux"}]}
CLEAN_BODY = {"status": "ok", "results": [
    {"target": "10.0.0.99", "port": 12345, "note": "no banner"}]}

# REAL msfmcpd shapes, captured live 2026-12-19 and sanitised to the fake
# section's lab host (10.0.0.99). service_info rows mirror the DB metadata
# tool exactly (data-list, state/name/info fields, one nameless row to prove
# no-token conservatism); host_info rows carry no ports.
SERVICE_INFO_BODY = {"metadata": {"count": 6, "workspace": "fake-lab"},
                     "data": [
    {"host_address": "10.0.0.99", "port": 22, "protocol": "tcp",
     "state": "open", "name": "ssh",
     "info": "SSH-2.0-OpenSSH_10.2p1"},
    {"host_address": "10.0.0.99", "port": 80, "protocol": "tcp",
     "state": "open", "name": "http",
     "info": "Apache/2.2.8 (Ubuntu) DAV/2"},
    {"host_address": "10.0.0.99", "port": 3389, "protocol": "tcp",
     "state": "open", "name": "rdp", "info": "Requires NLA: No"},
    {"host_address": "10.0.0.99", "port": 5432, "protocol": "tcp",
     "state": "open", "name": "postgres",
     "info": "RDBMS: PostgreSQL 14.10; cluster at 10.0.0.98"},
    {"host_address": "10.0.0.99", "port": 2379, "protocol": "tcp",
     "state": "open", "name": "", "info": "Splunkd"},
    {"host_address": "10.0.0.99", "port": 8191, "protocol": "tcp",
     "state": "closed", "name": "http", "info": "refused"}]}
HOST_INFO_BODY = {"metadata": {"count": 1, "workspace": "fake-lab"},
                  "data": [
    {"address": "10.0.0.99", "mac_address": "",
     "hostname": "10.0.0.99", "state": "alive", "os_name": "Linux",
     "os_flavor": "", "purpose": "server"}]}
NULL_RESULTS_BODY = {"status": "completed", "result": None}

# REAL msfmcpd session-list shape: data is a DICT keyed by session id
# (captured live 2026-12-19: {"metadata":{"query_time":...,"total_sessions":0},
# "data":{}} when empty). One live session id 3 so the gate's session-existence
# probe has both a hit (SESSION 3 relays) and a miss (SESSION 7 refused).
SESSION_LIST_BODY = {"metadata": {"total_sessions": 1, "workspace": "fake-lab"},
                     "data": {"3": {"type": "meterpreter",
                                    "tunnel_local": "10.0.0.98:51022 -> 10.0.0.99:4444",
                                    "routes": []}}}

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
            args = (req.get("params") or {}).get("arguments") or {}
            body = (NULL_RESULTS_BODY if args.get("uuid") == "null-shape"
                    else SMB_BODY)
        elif name == "msf_host_info":
            body = HOST_INFO_BODY
        elif name == "msf_service_info":
            body = SERVICE_INFO_BODY
        elif name == "msf_session_list":
            body = SESSION_LIST_BODY
        else:
            body = {"status": "started", "job_id": 1, "uuid": "fake-uuid"}
        result = {"content": [{"type": "text", "text": json.dumps(body)}],
                  "structuredContent": body}
    else:
        result = {}
    sys.stdout.write(json.dumps({"jsonrpc": "2.0", "id": rid, "result": result}) + "\n")
    sys.stdout.flush()
