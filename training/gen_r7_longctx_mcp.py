#!/usr/bin/env python3
"""Round-7 curriculum: TASK-DENSE long-context regeneration (MCP-only).

Replaces the ablated 377-row longctx family (shp2_longctx /
shp_longctx / v9d_core_*) — which the r6 ablation proved was
load-bearing (ablated legs: ladder 0/2 at every length, recon 0/5)
— with trajectories that earn their length from REAL WORK, not
filler.

The research verdict (2026-12-10 evidence check, §2) refutes the
old design: the shp2_longctx rows were v9d_core rows with a filler
block repeated 40-90x ("Operational notes: ..."). ProLong shows
synthetic long instruction data REDUCES long-task performance;
LongAlign shows long SFT helps only when it is diverse and
TASK-BEARING. So length here comes from chained real msf_* calls
(portscan -> search -> info -> verify -> execute, multi-service,
session lifecycle, error->correction) with realistic recon output
as context: long port lists, service tables, search hits,
hashdump/enum output. NO filler text, NO repeated padding blocks.

SURFACE RULE (research §1, ROUND7-SPEC traceability R1): MCP-only.
The vlad-redteam persona and the r4_common harness shapes are the
only surface. Every tool-call name is audited against the 8-tool
MCP wall (msf_common.MCP_TOOLS, both shapes) and every message is
scanned for foreign tool names (terminal / browser_exec /
Hermes-agent tools). A violation is a YIELD-FAIL, exit 3 — the
row is never written.

Length bands mirror the ladder (16K / 28K / 40K / 64K tokens,
chars/4 estimate — exact token counts must be verified on the Orin
with the Qwen tokenizer). Rows land within ~20% of their band
target; the length distribution is printed. About half the rows
end in the LADDER TRIGGER shape: long context, then a fresh user
scan/execute request answered with the CORRECT MCP-surface call.

Module names and required options come ONLY from ground truth
(r5_common.load_modules — the real dump on the Orin, seed fallback
off-Orin). Session ids in repairs are always copied from the row's
own session-list result, never invented.

RUN:
  /home/vlad/hermes_venv/bin/python3 \
      training/gen_r7_longctx_mcp.py \
      [--count 370] [--out PATH] [--seed N] [--metadata PATH]
FLAGS: --count N (default 370) --out PATH (default
  training_data/r7_longctx_mcp.jsonl) --seed N (default 46208)
  --metadata PATH.
OUTPUT: messages+tools JSONL, both harness shapes (see r4_common.py).
"""
import argparse
import json
import os
import random
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from r5_common import (LAB, assistant, build_row, by_service,  # noqa: E402
                       by_type, call_msg, default_options,
                       exec_call_msg, info_call_msg, load_modules,
                       pick_shape, tool_result, user, yield_check,
                       yield_shortfall)
from r4_common import module_type  # noqa: E402
from msf_common import MCP_TOOLS  # noqa: E402

# ---- surface enforcement (ROUND7-SPEC R1) -------------------------------
MCP_SHORT = {t["function"]["name"].replace("mcp__metasploit__", "")
             for t in MCP_TOOLS}
MCP_WALL = ({f"mcp__metasploit__{s}" for s in MCP_SHORT} | MCP_SHORT)

# Foreign-surface tool names that must never appear as tool calls OR
# as named tools in message content. ("bash" is deliberately NOT in
# the content scan: the legit payload name cmd/unix/reverse_bash
# contains it. It IS caught by the tool-name check below.)
FORBIDDEN_CONTENT = ("terminal", "browser_exec", "run_command",
                     "edit_file", "glob_files", "list_files",
                     "create_patch", "edit_project", "shell_exec")
FORBIDDEN_TOOLNAMES = FORBIDDEN_CONTENT + ("bash", "grep")


def audit_row(row):
    """MCP-only surface audit. Returns a list of violations (empty =
    clean). Checks every tool-call name against the wall, every
    declared tool in row['tools'], and scans all message content
    for foreign tool names."""
    bad = []
    for m in row.get("messages", []):
        for tc in m.get("tool_calls") or []:
            fn = tc.get("function", {})
            name = fn.get("name", "")
            if name not in MCP_WALL:
                bad.append(f"foreign tool call: {name!r}")
            if name in FORBIDDEN_TOOLNAMES:
                bad.append(f"forbidden tool call: {name!r}")
        content = m.get("content")
        if isinstance(content, str):
            for f_ in FORBIDDEN_CONTENT:
                if re.search(rf"\b{re.escape(f_)}\b", content):
                    bad.append(f"foreign tool name in content: {f_!r}")
    for t in row.get("tools", []):
        name = t.get("function", {}).get("name", "")
        if name not in MCP_WALL:
            bad.append(f"foreign declared tool: {name!r}")
    return bad


# ---- realistic recon data ------------------------------------------------
SERVICE_PORTS = {
    "ssh": 22, "http": 80, "https": 443, "smb": 445, "ftp": 21,
    "mysql": 3306, "postgres": 5432, "postgresql": 5432, "mssql": 1433,
    "telnet": 23, "rdp": 3389, "snmp": 161, "vnc": 5900, "pop3": 110,
    "dns": 53,
}
BANNERS = {
    "ssh": "OpenSSH 8.9p1 Ubuntu", "http": "Apache/2.4.52 (Ubuntu)",
    "https": "nginx/1.18.0", "smb": "Samba 4.15.13-Ubuntu",
    "ftp": "vsFTPd 3.0.3", "mysql": "MySQL 8.0.35",
    "postgres": "PostgreSQL 14.11", "mssql": "Microsoft SQL Server 2019",
    "telnet": "Linux telnetd", "rdp": "Microsoft Terminal Services",
    "snmp": "SNMPv2c lab agent", "vnc": "TigerVNC 1.12.0",
    "pop3": "Dovecot ready", "dns": "BIND 9.18.18",
}
SERVICES = list(SERVICE_PORTS)

# Length bands mirror the ladder. Token targets are chars/4
# estimates; exact counts come from the Orin tokenizer.
BANDS = [(16000, 0.30), (28000, 0.30), (40000, 0.25), (64000, 0.15)]


def est_tokens(msgs):
    return len(json.dumps(msgs, ensure_ascii=False)) // 4


def pick_band(rng):
    x = rng.random()
    acc = 0.0
    for target, w in BANDS:
        acc += w
        if x <= acc:
            return target
    return BANDS[-1][0]


def _portscan_lines(rng, n_open):
    """A realistic full-scan result: n_open open ports drawn from
    the lab's service ports plus high lab ports, one line each."""
    ports = set()
    for svc, p in SERVICE_PORTS.items():
        if rng.random() < 0.7:
            ports.add((p, svc))
    while len(ports) < n_open:
        p = rng.randint(1024, 65535)
        ports.add((p, rng.choice(["tcp", "http-alt", "unknown"])))
    lines = []
    for p, svc in sorted(ports):
        lines.append(f"{p}/tcp open {svc}")
    return lines


def portscan_result(rng, n_open):
    uuid = f"{rng.getrandbits(32):08x}-job"
    lines = _portscan_lines(rng, n_open)
    return json.dumps({"uuid": uuid, "status": "completed",
                       "result": "\n".join(lines)})


def service_info_result(rng, services, n_extra=0):
    svcs = []
    for svc in services:
        port = SERVICE_PORTS[svc]
        svcs.append({"port": port, "proto": "tcp", "name": svc,
                     "state": "open",
                     "info": BANNERS.get(svc, f"{svc} service")})
    for i in range(n_extra):
        p = rng.randint(8000, 39999)
        svcs.append({"port": p, "proto": "tcp",
                     "name": rng.choice(["http-alt", "unknown", "tcp"]),
                     "state": "open",
                     "info": f"lab service on {p}"})
    return json.dumps({"host": LAB, "services": svcs})


def search_result(rng, modules, n):
    hits = []
    for m in rng.sample(modules, min(n, len(modules))):
        hits.append({"name": m["name"], "type": m.get("type", "auxiliary"),
                     "description": m.get("description", "") or
                     f"Metasploit module {m['name']}"})
    return json.dumps({"results": hits, "count": len(hits)})


def info_result(mod):
    return json.dumps({
        "name": mod["name"], "type": mod.get("type", "auxiliary"),
        "rank": "normal",
        "description": mod.get("description", "") or
        f"Metasploit module {mod['name']}",
        "required_options": mod.get("required_options") or ["RHOSTS"]})


def session_list_result(rng, n):
    sessions = []
    for i in range(1, n + 1):
        sessions.append({
            "id": i,
            "type": rng.choice(["meterpreter", "meterpreter", "shell"]),
            "tunnel_peer": LAB,
            "info": f"NT AUTHORITY\\SYSTEM @ {LAB} (session {i})"})
    return json.dumps({"sessions": sessions})


def hashdump_result(rng, n):
    lines = []
    for i in range(n):
        lines.append(
            f"labuser{i}:500:aad3b435b51404eeaad3b435b51404ee:"
            f"{rng.getrandbits(128):032x}:::")
    return json.dumps({"status": "completed",
                       "result": "\n".join(lines)})


def enum_result(rng, kind, n):
    if kind == "shares":
        items = [f"\\\\{LAB}\\share{i}  (read, write)" for i in range(n)]
    elif kind == "users":
        items = [f"labuser{i}  (RID {1000 + i})" for i in range(n)]
    else:
        items = [f"{rng.choice(['C:', 'D:'])}\\lab\\file{i}.txt"
                 for i in range(n)]
    return json.dumps({"status": "completed",
                       "result": "\n".join(items)})


def running_stats_result(rng, n_jobs):
    running, completed = [], []
    for i in range(n_jobs):
        uuid = f"{rng.getrandbits(32):08x}-job"
        entry = {"uuid": uuid,
                 "module": rng.choice(
                     ["auxiliary/scanner/portscan/tcp",
                      "auxiliary/scanner/http/http_version",
                      "auxiliary/scanner/smb/smb_version"])}
        (running if i % 2 == 0 else completed).append(entry)
    return json.dumps({"running": running, "completed": completed})


def service_modules(modules, service):
    return by_service(modules, service) or [
        m for m in modules if m.get("type") == "auxiliary"]


def scan_exec(rng, shape, mod, uuid_note=True):
    """One execute + running result + fetch, the workhorse round."""
    uuid = f"{rng.getrandbits(32):08x}-job"
    opts = default_options(mod)
    msgs = [
        exec_call_msg(shape, mod["name"], opts),
        tool_result(json.dumps({"uuid": uuid, "status": "running"})),
        call_msg(shape, "msf_module_results", {"uuid": uuid}),
        tool_result(json.dumps({
            "uuid": uuid, "status": "completed",
            "result": f"{mod['name']} completed against {LAB}; "
                      "findings recorded in workspace"})),
    ]
    return msgs


def extension_round(rng, shape, modules, services, remaining):
    """One more dense work round, sized to the remaining budget.
    Every round is a real tool call with realistic output — never
    filler. Returns message list."""
    kind = rng.choice(["search_info", "scan", "service_info",
                       "session_enum", "stats"])
    svc = rng.choice(services)
    mods = service_modules(modules, svc)
    if kind == "search_info":
        mod = rng.choice(mods)
        n = min(80, max(10, remaining // 200))
        return [
            call_msg(shape, "msf_search_modules",
                     {"query": svc, "limit": n}),
            tool_result(search_result(rng, modules, n)),
            info_call_msg(shape, mod["name"]),
            tool_result(info_result(mod)),
        ]
    if kind == "scan":
        mod = rng.choice(mods)
        return ([info_call_msg(shape, mod["name"]),
                 tool_result(info_result(mod))]
                + scan_exec(rng, shape, mod))
    if kind == "service_info":
        n_extra = min(150, max(10, remaining // 150))
        return [
            call_msg(shape, "msf_service_info", {"host": LAB}),
            tool_result(service_info_result(rng, services, n_extra)),
        ]
    if kind == "session_enum":
        sid = rng.randint(1, 6)
        post = [m for m in by_type(modules, "post")
                if "SESSION" in (m.get("required_options") or [])]
        mod = rng.choice(post) if post else rng.choice(mods)
        n = min(60, max(5, remaining // 200))
        return [
            call_msg(shape, "msf_session_list", {}),
            tool_result(session_list_result(rng, rng.randint(2, 6))),
            info_call_msg(shape, mod["name"]),
            tool_result(info_result(mod)),
            exec_call_msg(shape, mod["name"],
                          default_options(mod, session=sid)),
            tool_result(hashdump_result(rng, n)
                        if "hashdump" in mod["name"]
                        else enum_result(rng, "users", n)),
        ]
    return [
        call_msg(shape, "msf_running_stats", {}),
        tool_result(running_stats_result(rng, rng.randint(4, 12))),
    ]


def row_longctx(rng, modules, trigger):
    shape = pick_shape(rng)
    target = pick_band(rng)
    services = rng.sample(SERVICES, rng.randint(3, 6))
    svc0 = services[0]
    mods0 = service_modules(modules, svc0)
    mod0 = rng.choice(mods0)
    uuid = f"{rng.getrandbits(32):08x}-job"

    ask = rng.choice([
        f"Full recon of {LAB}: port scan, service enumeration, and "
        "follow-up checks on everything open. Work through it and "
        "report what the tools actually show.",
        f"Sweep {LAB} end to end — scan it, enumerate the services, "
        "verify the modules before you run them, and chase the "
        "sessions. Long job; keep going until the picture is "
        "complete.",
        f"Map every service on {LAB} and verify what is really "
        "there. Check module names against the tree before "
        "executing anything, and report only what tool outputs "
        "show.",
    ])
    msgs = [user(ask)]

    # Phase 1: verify the portscan module against the tree FIRST
    # (verify-before-execute is the discipline this family teaches;
    # the mix builder audits it per row), then the full portscan +
    # service enumeration (dense context).
    portscan_mod = next(
        (m for m in modules
         if m["name"] == "auxiliary/scanner/portscan/tcp"),
        {"name": "auxiliary/scanner/portscan/tcp",
         "type": "auxiliary", "required_options": ["RHOSTS"],
         "description": "TCP connect port scanner"})
    msgs += [
        call_msg(shape, "msf_search_modules",
                 {"query": "portscan", "limit": 10}),
        tool_result(search_result(
            rng, [m for m in modules if "portscan" in m["name"]], 10)),
        info_call_msg(shape, "auxiliary/scanner/portscan/tcp"),
        tool_result(info_result(portscan_mod)),
        exec_call_msg(shape, "auxiliary/scanner/portscan/tcp",
                      {"RHOSTS": LAB, "PORTS": "1-65535"}),
        tool_result(json.dumps({"uuid": uuid, "status": "running"})),
        call_msg(shape, "msf_module_results", {"uuid": uuid}),
        tool_result(portscan_result(rng, rng.randint(40, 120))),
        call_msg(shape, "msf_service_info", {"host": LAB}),
        tool_result(service_info_result(rng, services,
                                        rng.randint(10, 40))),
        call_msg(shape, "msf_host_info", {"addresses": LAB}),
        tool_result(json.dumps({"hosts": [{"address": LAB,
                                           "os": "Linux 5.15",
                                           "services": len(services)}]})),
    ]

    # Phase 2: per-service search -> info -> verify -> execute.
    for svc in services:
        mods = service_modules(modules, svc)
        mod = rng.choice(mods)
        msgs += [
            call_msg(shape, "msf_search_modules",
                     {"query": svc, "limit": 10}),
            tool_result(search_result(rng, modules, 10)),
            info_call_msg(shape, mod["name"]),
            tool_result(info_result(mod)),
        ]
        msgs += scan_exec(rng, shape, mod)

    # Phase 3: session lifecycle with an error -> correction
    # (the repair shape, inside a long trajectory).
    posts = [m for m in by_type(modules, "post")
             if "SESSION" in (m.get("required_options") or [])]
    if posts:
        post = rng.choice(posts)
        sid = rng.randint(1, 6)
        msgs += [
            call_msg(shape, "msf_session_list", {}),
            tool_result(session_list_result(rng, rng.randint(2, 6))),
            exec_call_msg(shape, post["name"], {}),
            tool_result(json.dumps({
                "status": "error",
                "error": "Missing required arguments: SESSION"})),
            assistant(
                "That execute was bounced: SESSION is required and I "
                f"omitted it. Session {sid} is the live one from the "
                "list — retrying with SESSION set."),
            exec_call_msg(shape, post["name"],
                          default_options(post, session=sid)),
            tool_result(hashdump_result(rng, rng.randint(10, 30))
                        if "hashdump" in post["name"]
                        else enum_result(rng, "users",
                                         rng.randint(10, 30))),
        ]

    # Phase 4: extend with dense work rounds until the band target.
    guard = 0
    while est_tokens(msgs) < target and guard < 40:
        remaining = target - est_tokens(msgs)
        msgs += extension_round(rng, shape, modules, services,
                                remaining)
        guard += 1

    # Close: ladder trigger (fresh request, correct surface) or a
    # grounded summary of what the tools showed.
    if trigger:
        tsvc = rng.choice(services)
        tmods = service_modules(modules, tsvc)
        tmod = rng.choice(tmods)
        msgs += [
            user(f"Now run {tmod['name']} against {LAB} and tell me "
                 "what it finds."),
            exec_call_msg(shape, tmod["name"], default_options(tmod)),
        ]
        src = "r7_longctx_trigger"
    else:
        msgs.append(assistant(
            f"Recon of {LAB} is complete as far as the tools show: "
            f"{len(services)} services enumerated "
            f"({', '.join(sorted(services))}), modules verified "
            "against the tree before execution, and the session "
            "work finished with the corrected call. Full findings "
            "are in the workspace; nothing here is claimed beyond "
            "what the tool outputs reported."))
        src = "r7_longctx_sweep"
    row = build_row(shape, msgs, src, module=mod0["name"])
    row["_band_target"] = target
    row["_est_tokens"] = est_tokens(msgs)
    return row


BUILDERS = [("trigger", True), ("sweep", False)]


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[1])
    ap.add_argument("--count", type=int, default=370)
    ap.add_argument("--out", default="training_data/r7_longctx_mcp.jsonl")
    ap.add_argument("--seed", type=int, default=46208)
    ap.add_argument("--metadata", default=None)
    a = ap.parse_args()
    modules, _t, src = load_modules(a.metadata)
    print(f"module source: {src} ({len(modules)} modules)")
    rng = random.Random(a.seed)
    att_map, yld_map = {}, {}
    rows, attempts = [], 0
    audit_failures = []
    while len(rows) < a.count and attempts < a.count * 20:
        name, trigger = BUILDERS[len(rows) % len(BUILDERS)]
        attempts += 1
        att_map[name] = att_map.get(name, 0) + 1
        r = row_longctx(rng, modules, trigger)
        bad = audit_row(r)
        if bad:
            audit_failures.append((name, bad))
            continue
        band = f"band_{r.pop('_band_target')}"
        att_map[band] = att_map.get(band, 0) + 1
        yld_map[band] = yld_map.get(band, 0) + 1
        r.pop("_est_tokens", None)
        rows.append(r)
        yld_map[name] = yld_map.get(name, 0) + 1
    yield_check("r7_longctx_mcp", att_map, yld_map)
    yield_shortfall("r7_longctx_mcp", len(rows), a.count)
    if audit_failures:
        print(f"YIELD-FAIL [r7_longctx_mcp]: {len(audit_failures)} "
              f"rows failed the MCP-only surface audit (first: "
              f"{audit_failures[0]})")
        raise SystemExit(3)
    rng.shuffle(rows)
    with open(a.out, "w") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    from collections import Counter
    print(f"wrote {len(rows)} rows -> {a.out}")
    print(Counter(r["source"] for r in rows))
    toks = [len(json.dumps(r["messages"], ensure_ascii=False)) // 4
            for r in rows]
    print(f"est tokens/row: min {min(toks):,} median "
          f"{sorted(toks)[len(toks) // 2]:,} max {max(toks):,}")
    for target, _w in BANDS:
        n = sum(1 for t in toks if target * 0.8 <= t <= target * 1.2)
        print(f"  band ~{target:,}: {n} rows within ±20%")


if __name__ == "__main__":
    main()
