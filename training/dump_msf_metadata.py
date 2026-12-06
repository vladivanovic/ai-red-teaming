#!/usr/bin/env python3
"""Dump ground-truth Metasploit metadata for the round-5 generators.

WHY: round 5's hard rule is NEVER INVENT A MODULE NAME. The generators
(gen_r5_*.py) consume training/msf_modules.json when it exists and fall
back to a small verified seed list when it does not. This script produces
that JSON from the REAL framework on the Orin, so the training data's
module names / types / required options are the framework's own.

OUTPUT (training/msf_modules.json):
  {"modules": [{"name": str, "type": exploit|auxiliary|post|payload|...,
                "required_options": [str, ...],
                "services": [str, ...]            (best-effort, from path)
                }, ...],
   "tools":   [{"name": str, "description": str}, ...],   (MCP inventory)
   "source":  str, "framework_version": str|null}

TRANSPORTS (pluggable — pick with --transport):
  console  msfconsole on PATH: runs an embedded Ruby snippet that walks
           framework.modules and instantiates each module to read its
           required options. Slow but authoritative. (Default.)
  mcp      spawns an MCP stdio server (--mcp-cmd, e.g.
           /home/vlad/ai-red-teaming/msfmcpd_gated.sh): records the
           tools/list inventory verbatim and enumerates modules via
           msf_search_modules per type with a large limit. Required
           options are then filled from msf_module_info per module
           (name+type — msfmcpd rejects info calls without type).
  mock     canned small module set + the repo's known MCP tool names;
           for smoke-testing this script and the generators off-Orin.

RUN (on the Orin):
  /home/vlad/hermes_venv/bin/python3 training/dump_msf_metadata.py \
      [--transport console|mcp|mock] [--out training/msf_modules.json]
  # MCP variant:
  ... dump_msf_metadata.py --transport mcp \
      --mcp-cmd /home/vlad/ai-red-teaming/msfmcpd_gated.sh
FLAGS: --transport T (default console) --out PATH (default
  training/msf_modules.json) --mcp-cmd CMD --msfconsole PATH (default
  msfconsole) --skip-options (names+types only; much faster)
  --limit N (cap modules, debugging).
OUTPUT: the JSON file (committable — it is ground truth, not training
  data) + a summary on stdout.
"""
import argparse
import json
import subprocess
import sys

SERVICE_HINTS = ("http", "ssh", "smb", "ftp", "mysql", "postgresql", "postgres",
                 "mssql", "telnet", "rdp", "snmp", "vnc", "pop3", "dns",
                 "redis", "mongodb", "ldap", "kerberos", "winrm")

# Service vocabulary aliases — mirror of r5_common.SERVICE_ALIASES (the
# shared map; diagnosis b2). The framework path is scanner/postgres/,
# the service is a.k.a. "postgresql": a module derived as one must be
# findable under the other, so services_of emits BOTH keys.
try:
    from r5_common import SERVICE_ALIASES
except Exception:  # standalone use outside the training dir
    SERVICE_ALIASES = {"postgres": ("postgres", "postgresql"),
                       "postgresql": ("postgresql", "postgres")}


def services_of(name):
    svcs = [s for s in SERVICE_HINTS if f"/{s}" in name or f"/{s}_" in name
            or name.endswith(f"/{s}")]
    out = list(svcs)
    for s in svcs:
        for alias in SERVICE_ALIASES.get(s, ()):
            if alias not in out:
                out.append(alias)
    return out


# ---------------------------------------------------------------- mock ----
def transport_mock(args):
    sys.path.insert(0, "/home/vlad/ai-red-teaming/training")
    from r5_common import SEED_MODULES
    from msf_common import MCP_TOOLS
    mods = [dict(m) for m in SEED_MODULES[:12]]
    tools = [{"name": t["function"]["name"],
              "description": t["function"].get("description", "")}
             for t in MCP_TOOLS]
    return mods, tools, "mock", None


# ------------------------------------------------------------- console ----
RUBY_DUMP = r"""
require 'json'
out = []
framework.modules.each_module do |name, modklass|
  begin
    inst = framework.modules.create(name)
    req = []
    if inst
      inst.options.each_option do |oname, opt|
        req << oname if opt.required
      end
    end
    out << {'name' => name,
            'type' => (inst ? inst.type : name.split('/').first),
            'required_options' => req}
  rescue Exception => e
    out << {'name' => name, 'type' => name.split('/').first,
            'required_options' => []}
  end
end
puts 'MSFJSON:' + JSON.generate(out)
"""


def transport_console(args):
    script = RUBY_DUMP
    if args.skip_options:
        script = script.replace("inst = framework.modules.create(name)",
                                "inst = nil")
    cmd = [args.msfconsole, "-q", "-x", f"ruby {script}\nexit"]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=3600)
    mods = None
    version = None
    for line in proc.stdout.splitlines():
        if line.startswith("MSFJSON:"):
            mods = json.loads(line[len("MSFJSON:"):])
        if "Framework Version" in line:
            version = line.strip()
    if mods is None:
        raise RuntimeError("msfconsole produced no MSFJSON line; stderr: "
                           + proc.stderr[-500:])
    return mods, [], "msfconsole", version


# ----------------------------------------------------------------- mcp ----
class McpClient:
    """Minimal MCP stdio client (pattern from training/rs_collect.py)."""

    def __init__(self, cmd):
        self.p = subprocess.Popen(cmd.split(), stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, text=True, bufsize=1)
        self._id = 0
        self.call("initialize", {"protocolVersion": "2024-11-05",
                                 "capabilities": {},
                                 "clientInfo": {"name": "dump_msf_metadata",
                                                "version": "1"}})

    def call(self, method, params=None):
        self._id += 1
        rid = self._id
        req = {"jsonrpc": "2.0", "id": rid, "method": method}
        if params is not None:
            req["params"] = params
        self.p.stdin.write(json.dumps(req) + "\n")
        self.p.stdin.flush()
        while True:
            line = self.p.stdout.readline()
            if not line:
                return {"error": "MCP server EOF"}
            try:
                resp = json.loads(line)
            except Exception:
                continue
            if resp.get("id") == rid:
                return resp

    def tool(self, name, arguments):
        r = self.call("tools/call", {"name": name, "arguments": arguments})
        res = r.get("result", {})
        return "".join(c.get("text", "") for c in res.get("content", []))


def transport_mcp(args):
    if not args.mcp_cmd:
        raise SystemExit("--transport mcp needs --mcp-cmd")
    client = McpClient(args.mcp_cmd)
    listing = client.call("tools/list", {})
    tools = [{"name": t.get("name", ""),
              "description": t.get("description", "")}
             for t in listing.get("result", {}).get("tools", [])]
    mods, seen = [], set()
    for mtype in ("auxiliary", "exploit", "post", "payload", "encoder",
                  "nop", "evasion"):
        raw = client.tool("msf_search_modules",
                          {"query": "", "type": mtype, "limit": 10000})
        try:
            found = json.loads(raw)
        except Exception:
            continue
        if isinstance(found, dict):
            found = found.get("modules", found.get("results", []))
        for item in found or []:
            name = item if isinstance(item, str) else item.get("name", "")
            if name and name not in seen:
                seen.add(name)
                # The class is the QUERY's type — the search was run
                # per class. (Previously this stored the refname's
                # first segment, e.g. "scanner", which is not a class
                # and silently broke every type consumer downstream.)
                mods.append({"name": name,
                             "type": mtype,
                             "required_options": []})
    if not args.skip_options:
        for m in mods:
            raw = client.tool("msf_module_info",
                              {"name": m["name"], "type": m["type"]})
            try:
                info = json.loads(raw)
            except Exception:
                continue
            opts = info.get("options", info.get("required_options", []))
            if isinstance(opts, dict):
                m["required_options"] = [k for k, v in opts.items()
                                         if isinstance(v, dict)
                                         and v.get("required")]
            elif isinstance(opts, list):
                m["required_options"] = [str(o) for o in opts]
    return mods, tools, f"mcp:{args.mcp_cmd}", None


TRANSPORTS = {"mock": transport_mock, "console": transport_console,
              "mcp": transport_mcp}


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[1])
    ap.add_argument("--transport", choices=sorted(TRANSPORTS),
                    default="console")
    ap.add_argument("--out", default="training/msf_modules.json")
    ap.add_argument("--mcp-cmd", default=None)
    ap.add_argument("--msfconsole", default="msfconsole")
    ap.add_argument("--skip-options", action="store_true")
    ap.add_argument("--limit", type=int, default=0)
    a = ap.parse_args()
    mods, tools, source, version = TRANSPORTS[a.transport](a)
    for m in mods:
        m.setdefault("required_options", [])
        m["services"] = m.get("services") or services_of(m["name"])
    if a.limit:
        mods = mods[:a.limit]
    payload = {"modules": mods, "tools": tools, "source": source,
               "framework_version": version}
    with open(a.out, "w") as f:
        json.dump(payload, f, indent=1)
    from collections import Counter
    print(f"wrote {len(mods)} modules, {len(tools)} tools -> {a.out} "
          f"(source: {source})")
    print(Counter(m["type"] for m in mods))


if __name__ == "__main__":
    main()
