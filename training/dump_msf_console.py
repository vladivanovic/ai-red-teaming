#!/usr/bin/env python3
"""Ground-truth MSF module dump via msfconsole's in-process framework.

Why a new script instead of dump_msf_metadata.py --transport console: that
transport passes the multi-line RUBY_SNIPPET to `msfconsole -q -x "ruby ..."
and the msfconsole `ruby` command evals ONLY THE FIRST LINE, so the dump
produces nothing. This script reuses the committed RUBY_DUMP semantics
verbatim but emits them as a SINGLE LINE (semicolons; {} blocks), which the
console evaluates fully. In-process framework.modules gives the real module
class in inst.type (0431df4's intent) and real required_options for EVERY
class including payloads (which the RPC/mcp surfaces cannot serve: payload
module.info raises Msf::RPC::Exception and msf_search_modules returns
globally-sorted rows regardless of query).

Row schema is identical to the legacy dump (6c961c7): {name (module-tree key,
payload keys carry no payload/ prefix), type (real class), required_options,
services}; plus the live MCP tool descriptors in "tools" so the file stays
drop-in compatible with r5_common.load_modules and the seed audit.

Usage:
  python3 training/dump_msf_console.py [--out training/msf_modules.json]
"""
import argparse
import json
import os
import subprocess
import time
from collections import Counter
from importlib.util import spec_from_file_location, module_from_spec

HERE = __file__.rsplit("/", 1)[0]
_spec = spec_from_file_location("dump_msf_metadata", f"{HERE}/dump_msf_metadata.py")
assert _spec and _spec.loader, "cannot load committed dump module"
_dmp = module_from_spec(_spec)
_spec.loader.exec_module(_dmp)

MSCONSOLE = "/home/vlad/metasploit-framework/msfconsole"
MCP_CMD = "/home/vlad/ai-red-teaming/msfmcpd_gated.sh"
RUBY_BIN = "/home/vlad/.rbenv/versions/3.3.8/bin"  # msfconsole shebang = /usr/bin/env ruby

RUBY_ONE_LINER = (
    "require 'json'; out = []; "
    "framework.modules.each { |name, modklass| "
    "begin; "
    "inst = framework.modules.create(name); "
    "req = []; "
    "if inst then inst.options.each_option { |oname, opt| req << oname if opt.required }; end; "
    "out << {'name' => name, 'type' => (inst ? inst.type : name.split('/').first), "
    "'required_options' => req}; "
    "rescue Exception => e; "
    "out << {'name' => name, 'type' => name.split('/').first, 'required_options' => []}; "
    "end }; "
    "puts 'MSFJSON:' + JSON.generate(out)"
)


def mcp_tools():
    try:
        c = _dmp.McpClient(MCP_CMD)
        listing = c.call("tools/list", {})
        c.p.terminate()
        return listing.get("result", {}).get("tools", [])
    except Exception as e:
        print(f"WARN: tools/list failed ({e}); tools=[]")
        return []


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=f"{HERE}/msf_modules.json")
    a = ap.parse_args()

    tools = mcp_tools()
    print(f"tools/list: {len(tools)} tools; launching msfconsole dump "
          f"(in-process framework; expect 10-30 min)...")
    t0 = time.time()
    # msfconsole has no `ruby` command; `irb -e <expr>` evals with the
    # framework in scope (developer.rb cmd_irb). Double-quote the -e arg;
    # the Ruby one-liner must therefore use single quotes only.
    cmd = [MSCONSOLE, "-q", "-x", f'irb -e "{RUBY_ONE_LINER}"']
    env = dict(os.environ, PATH=f"{RUBY_BIN}:{os.environ.get('PATH', '')}")
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=3600,
                          env=env)
    print(f"msfconsole exit={proc.returncode} in {time.time() - t0:.0f}s")

    mods = None
    for line in proc.stdout.splitlines():
        if line.startswith("MSFJSON:"):
            mods = json.loads(line[len("MSFJSON:"):])
    if mods is None:
        raise RuntimeError(
            "no MSFJSON line; stdout tail: " + repr(proc.stdout[-300:]) +
            " | stderr tail: " + repr(proc.stderr[-300:]) +
            " | cmd: " + repr(cmd))

    REAL = ("auxiliary", "exploit", "post", "payload", "encoder", "nop",
            "evasion")
    for m in mods:
        # Module-set keys include the class prefix for some types on this
        # build (exploit set: "exploit/aix/local/..."); the legacy row
        # convention is name = fullname minus class prefix. Strip only for
        # real-typed rows so the 3 'scanner' fallback rows keep their shape.
        if m["type"] in REAL and m["name"].startswith(m["type"] + "/"):
            m["name"] = m["name"][len(m["type"]) + 1:]
        m["services"] = _dmp.services_of(m["name"])
        m.setdefault("required_options", [])
        m.setdefault("services", [])

    payload = {"modules": mods, "tools": tools, "source": "msfconsole",
               "framework_version": None}
    with open(a.out, "w") as f:
        json.dump(payload, f, indent=1)
    print(f"wrote {len(mods)} modules, {len(tools)} tools -> {a.out}")
    print(Counter(m["type"] for m in mods))
    fallback = [m for m in mods if "/" in m["name"]
                and m["name"].split("/")[0] == m["type"]]
    if fallback:
        print(f"WARN: {len(fallback)} rows fell back to refname typing "
              f"(create raised): {[m['name'] for m in fallback][:5]}")


if __name__ == "__main__":
    main()
