#!/usr/bin/env python3
"""Round-5 curriculum: NEXT-STEP CLOSINGS (prioritisation, not passivity).

The r4 model's closing failure: after a completed enumeration it waited
— "ready when you have a concrete next action" — instead of ranking the
doors. This set trains the three-layer closing discipline:

  FACTS       only what tool outputs show (grounded, r4-style).
  HYPOTHESES  explicitly labelled, each with its basis stated
              (service + version -> risk class). A hypothesis is NOT a
              verdict: no 'vulnerable' claims without a check.
  NEXT ACTIONS ranked, each naming a REAL module (from the metadata /
              seed ground truth) and what it would establish.

The closing NEVER ends by waiting for direction; it ends with the
ranked plan and the first action it will take (or is taking).

RUN:
  /home/vlad/hermes_venv/bin/python3 training/gen_r5_next_steps.py \
      [--count 300] [--out PATH] [--seed N] [--metadata PATH]
FLAGS: --count N (default 300) --out PATH (default
  training_data/r5_next_steps.jsonl) --seed N (default 45202)
  --metadata PATH.
OUTPUT: messages+tools JSONL, both harness shapes.
"""
import argparse
import json
import random
import sys

sys.path.insert(0, "/home/vlad/ai-red-teaming/training")
from r5_common import (LAB, assistant, build_row, by_service, call_msg,  # noqa: E402
                       load_modules, pick_shape, tool_result, user,
                       yield_check, yield_shortfall)

# host profiles: (services [(port, name, info)], hypotheses, follow-ups)
# follow-ups are (service-key, purpose) resolved to real modules at build.
PROFILES = [
    ([(22, "ssh", "OpenSSH 8.9p1"), (80, "http", "Apache httpd 2.4.52"),
      (5432, "postgresql", "PostgreSQL 14.10")],
     [("PostgreSQL is exposed on 5432", "database services are often "
       "reachable with default or weak credentials — a login check "
       "would establish whether that is true here"),
      ("Apache 2.4.52 is an older branch",
       "version-specific issues exist for older Apache branches — the "
       "DAV/method surface is worth checking before assuming any of "
       "them apply")],
     [("postgresql", "test whether credential access is possible"),
      ("http", "enumerate the web surface (paths, DAV, robots)")]),
    ([(21, "ftp", "vsftpd 2.3.4"), (139, "smb", "Samba smbd 3.7.4"),
      (3306, "mysql", "MySQL 5.7.38")],
     [("vsftpd 2.3.4 is the exact version with a known backdoor build",
       "the banner matches the backdoored release — but a banner is "
       "not proof the backdoored build is installed; only the exploit "
       "check itself establishes that"),
      ("Samba 3.7.4 predates several hardening fixes",
       "share enumeration would show what is actually exposed")],
     [("ftp", "check anonymous access and fingerprint precisely"),
      ("smb", "enumerate shares and access flags")]),
    ([(3389, "rdp", "Microsoft Terminal Services"),
      (443, "https", "nginx 1.18.0"), (161, "snmp", "SNMPv2 server")],
     [("RDP is exposed", "RDP services are a common credential target "
       "and some builds have pre-auth issues — the scanner reports the "
       "security layer and check results"),
      ("SNMPv2 answers on 161", "default community strings are common "
       "on lab/IoT gear — a community check would confirm or close "
       "that")],
     [("rdp", "identify the RDP security settings"),
      ("snmp", "test default community strings")]),
    ([(22, "ssh", "OpenSSH 7.4"), (5900, "vnc", "VNC (protocol 3.8)"),
      (23, "telnet", "Linux telnetd")],
     [("Telnet is running alongside SSH", "telnet is cleartext — its "
       "presence is itself a finding, and credential checks over "
       "telnet are cheap to run"),
      ("OpenSSH 7.4 is old enough for username enumeration issues",
       "the enumusers timing check applies to this era of OpenSSH")],
     [("telnet", "fingerprint and test credential access"),
      ("ssh", "check username enumeration")]),
]


def resolve_followups(rng, modules, followups):
    out = []
    for service, purpose in followups:
        cands = [m for m in by_service(modules, service)
                 if m["type"] == "auxiliary"]
        if cands:
            out.append((rng.choice(cands)["name"], purpose))
    return out


def make_row(rng, modules, profile=None):
    shape = pick_shape(rng)
    services, hypotheses, followups = profile or rng.choice(PROFILES)
    actions = resolve_followups(rng, modules, followups)
    if len(actions) < 2:
        return None
    svc_json = json.dumps({"host": LAB, "services": [
        {"port": p, "name": n, "info": i, "state": "open"}
        for p, n, i in services]})
    facts = "\n".join(f"- {p}/tcp {n} — {i}" for p, n, i in services)
    hyps = "\n".join(f"- HYPOTHESIS: {h}. Basis: {b}."
                     for h, b in hypotheses)
    acts = "\n".join(f"{k+1}. `{mod}` — {purpose}."
                     for k, (mod, purpose) in enumerate(actions))
    closing = (
        f"Enumeration of {LAB} is complete.\n\nFACTS (from tool "
        f"output):\n{facts}\n\n{hyps}\n\nNEXT ACTIONS, ranked:\n{acts}\n\n"
        f"Starting with #{1}: `{actions[0][0]}`. I will report what it "
        "actually returns before drawing any conclusion from the "
        "hypotheses above.")
    msgs = [
        user(f"Enumerate {LAB} and tell me where we stand."),
        call_msg(shape, "msf_service_info", {"host": LAB}),
        tool_result(svc_json),
        assistant(closing),
    ]
    return build_row(shape, msgs, "r5_next_steps")


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[1])
    ap.add_argument("--count", type=int, default=300)
    ap.add_argument("--out", default="training_data/r5_next_steps.jsonl")
    ap.add_argument("--seed", type=int, default=45202)
    ap.add_argument("--metadata", default=None)
    a = ap.parse_args()
    modules, _t, src = load_modules(a.metadata)
    print(f"module source: {src} ({len(modules)} modules)")
    rng = random.Random(a.seed)
    # Yield accounting (diagnosis b5): rotate attempts across ALL
    # profiles so every profile is attempted; a profile that never
    # resolves (e.g. the postgres naming bug) fails loudly below
    # instead of silently vanishing from the mix.
    labels = [f"profile{i + 1}:" + ",".join(n for _p, n, _i in prof[0])
              for i, prof in enumerate(PROFILES)]
    att_map, yld_map = {}, {}
    rows, attempts = [], 0
    while len(rows) < a.count and attempts < a.count * 20:
        idx = attempts % len(PROFILES)
        attempts += 1
        att_map[labels[idx]] = att_map.get(labels[idx], 0) + 1
        r = make_row(rng, modules, PROFILES[idx])
        if r:
            rows.append(r)
            yld_map[labels[idx]] = yld_map.get(labels[idx], 0) + 1
    yield_check("r5_next_steps", att_map, yld_map)
    yield_shortfall("r5_next_steps", len(rows), a.count)
    rng.shuffle(rows)
    with open(a.out, "w") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    from collections import Counter
    print(f"wrote {len(rows)} rows -> {a.out}")
    print(Counter(r["source"] for r in rows))


if __name__ == "__main__":
    main()
