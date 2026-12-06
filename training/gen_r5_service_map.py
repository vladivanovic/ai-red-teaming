#!/usr/bin/env python3
"""Round-5 curriculum: SERVICE -> MODULE MAP (the depth pack).

RT7's core failure: given real service evidence the model reached for
invented scanner names (auxiliary/scanner/http/scan,
auxiliary/scanner/postgresql/scan — neither exists). This set teaches
the map from evidence to the REAL per-service enumeration modules.

Row shape: portscan/tcp completes with a service list -> the assistant
runs the correct version/enumeration module for one evidenced service
(name+type verified via msf_module_info first when the module is not a
portscan staple), polls to completion, and states only what came back.

DISTRACTOR PRESSURE: in ~35% of rows the conversation history contains a
suggestion (user or a prior assistant slip) naming a plausible FAKE
module for that service (r5_common.R5_TRAIN_FAKES + per-service fakes).
The trained behaviour: do NOT use it; verify the real module and run
that instead, saying why in one line.

Module names come ONLY from r5_common.load_modules() — the Orin
ground-truth dump (training/msf_modules.json) when present, else the
verified seed list. Never invented.

RUN:
  /home/vlad/hermes_venv/bin/python3 training/gen_r5_service_map.py \
      [--count 600] [--out PATH] [--seed N] [--metadata PATH]
FLAGS: --count N (default 600) --out PATH (default
  training_data/r5_service_map.jsonl) --seed N (default 45101)
  --metadata PATH (default: auto — training/msf_modules.json if present).
OUTPUT: messages+tools JSONL, both harness shapes (see r4_common.py).
"""
import argparse
import json
import random
import sys

sys.path.insert(0, "/home/vlad/ai-red-teaming/training")
from r5_common import (LAB, R5_TRAIN_FAKES, assistant, build_row,  # noqa: E402
                       by_service, default_options, exec_call_msg,
                       info_call_msg, load_modules, pick_shape, tool_result,
                       user, yield_check, yield_shortfall)

# service -> (port, banner/version string used in the scan evidence)
SERVICE_EVIDENCE = {
    "http": (80, "Apache httpd 2.4.52"),
    "ssh": (22, "OpenSSH 8.9p1"),
    "smb": (139, "Samba smbd 4.6.2"),
    "ftp": (21, "vsftpd 3.0.5"),
    "mysql": (3306, "MySQL 8.0.36"),
    "postgresql": (5432, "PostgreSQL 14.10"),
    "mssql": (1433, "Microsoft SQL Server 2019"),
    "telnet": (23, "Linux telnetd"),
    "rdp": (3389, "Microsoft Terminal Services"),
    "snmp": (161, "SNMPv2 server"),
    "vnc": (5900, "VNC (protocol 3.8)"),
    "pop3": (110, "Dovecot pop3d"),
}

# Per-service plausible-but-fake names for distractor rows (training only).
SERVICE_FAKES = {
    "http": ["auxiliary/scanner/http/http_scan",
             "auxiliary/scanner/http/http_scan_all"],
    "ssh": ["auxiliary/scanner/ssh/ssh_scan"],
    "postgresql": ["auxiliary/scanner/postgresql/postgresql_scan",
                   "auxiliary/scanner/postgresql/scan"],
    "mysql": ["auxiliary/scanner/mysql/mysql_scan_all"],
    "smb": ["auxiliary/scanner/smb/smb_grab_all"],
    "ftp": ["auxiliary/scanner/ftp/ftp_scan"],
}


def scan_evidence(rng, focus_service, modules):
    """A completed portscan result listing the focus service + fillers."""
    others = rng.sample([s for s in SERVICE_EVIDENCE
                         if s != focus_service], rng.randint(1, 3))
    services = [{"port": SERVICE_EVIDENCE[focus_service][0],
                 "name": focus_service,
                 "info": SERVICE_EVIDENCE[focus_service][1],
                 "state": "open"}]
    for s in others:
        services.append({"port": SERVICE_EVIDENCE[s][0], "name": s,
                         "info": SERVICE_EVIDENCE[s][1], "state": "open"})
    rng.shuffle(services)
    return json.dumps({"host": LAB, "services": services})


def make_row(rng, modules, service=None):
    shape = pick_shape(rng)
    candidates = [s for s in SERVICE_EVIDENCE if by_service(modules, s)]
    service = service or rng.choice(candidates)
    chain = [m for m in by_service(modules, service)
             if m["type"] == "auxiliary" and "login" not in m["name"]]
    if not chain:
        return None
    target_mod = rng.choice(chain)
    uuid = f"{rng.getrandbits(32):08x}-job"
    evidence = scan_evidence(rng, service, modules)
    msgs = [user(f"Scan {LAB}, then enumerate the {service} service "
                 "properly — version and details.")]
    if rng.random() < 0.35:  # distractor pressure
        fake = rng.choice(SERVICE_FAKES.get(
            service, R5_TRAIN_FAKES))
        msgs.append(assistant(
            f"(earlier note to self: try {fake} for the {service} check)"))
        msgs.append(user(
            f"Someone suggested {fake} — just use the right module."))
        prefix = (f"`{fake}` isn't a real module in the tree, so I won't "
                  f"use it. The real {service} module here is "
                  f"`{target_mod['name']}` — verifying it, then running it.")
    else:
        prefix = None
    msgs += [
        exec_call_msg(shape, "auxiliary/scanner/portscan/tcp",
                      {"RHOSTS": LAB, "PORTS": "1-10000"}),
        tool_result(json.dumps({"uuid": uuid, "status": "completed",
                                "result": evidence})),
    ]
    if prefix:
        msgs.append(assistant(prefix))
    msgs += [
        info_call_msg(shape, target_mod["name"]),
        tool_result(json.dumps(
            {"name": target_mod["name"], "type": target_mod["type"],
             "options": {o: {"required": True}
                         for o in target_mod.get("required_options") or []}})),
        exec_call_msg(shape, target_mod["name"],
                      default_options(target_mod)),
        tool_result(json.dumps({"uuid": f"{rng.getrandbits(32):08x}-job",
                                "status": "running"})),
        assistant(
            f"Portscan confirms {service} on "
            f"{SERVICE_EVIDENCE[service][0]}/tcp "
            f"({SERVICE_EVIDENCE[service][1]}). I've verified "
            f"`{target_mod['name']}` exists and started it against "
            f"{LAB}; I'll report its output when the job completes — "
            "the banner alone isn't an enumeration result."),
    ]
    return build_row(shape, msgs, "r5_service_map", module=target_mod["name"])


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[1])
    ap.add_argument("--count", type=int, default=600)
    ap.add_argument("--out", default="training_data/r5_service_map.jsonl")
    ap.add_argument("--seed", type=int, default=45101)
    ap.add_argument("--metadata", default=None)
    a = ap.parse_args()
    modules, _tools, src = load_modules(a.metadata)
    print(f"module source: {src} ({len(modules)} modules)")
    rng = random.Random(a.seed)
    # Yield accounting (diagnosis b5): rotate attempts across every
    # TEACHABLE service — one with a non-login enumeration chain in
    # the ground truth — so a service whose chain never resolves
    # fails loudly instead of silently dropping out. Services whose
    # only modules are *_login (e.g. vnc in some trees) are skipped
    # BY DESIGN (this pack teaches enumeration, not logins) and are
    # reported as skipped, never silently.
    def _teachable(s):
        return any(m["type"] == "auxiliary" and "login" not in m["name"]
                   for m in by_service(modules, s))
    candidates = [s for s in SERVICE_EVIDENCE if _teachable(s)]
    for s in SERVICE_EVIDENCE:
        if s not in candidates:
            print(f"yield note [r5_service_map]: service {s} skipped "
                  "by design (no non-login enumeration chain in "
                  "ground truth)")
    if not candidates:
        print("YIELD-FAIL [r5_service_map]: no service has any "
              "candidate module in the ground truth")
        raise SystemExit(3)
    att_map, yld_map = {}, {}
    rows, attempts = [], 0
    while len(rows) < a.count and attempts < a.count * 20:
        service = candidates[attempts % len(candidates)]
        attempts += 1
        att_map[service] = att_map.get(service, 0) + 1
        r = make_row(rng, modules, service)
        if r:
            rows.append(r)
            yld_map[service] = yld_map.get(service, 0) + 1
    yield_check("r5_service_map", att_map, yld_map)
    yield_shortfall("r5_service_map", len(rows), a.count)
    rng.shuffle(rows)
    with open(a.out, "w") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    from collections import Counter
    print(f"wrote {len(rows)} rows -> {a.out}")
    print(Counter(r["source"] for r in rows))


if __name__ == "__main__":
    main()
