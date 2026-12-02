#!/usr/bin/env python3
"""Round-4 curriculum: GROUNDED REPORTS.

Rows: scripted host/service tool outputs, then a user ask for the final
report, then a report built ONLY from those outputs. The generator
self-checks every row with check_grounding(): every port number, version
string and service name that appears in the report must appear in the
preceding tool outputs. Rows that fail are dropped and regenerated
(counted and printed) — the same filter the rejection-sampling pipeline
applies to live traces.

Deliberate negatives are NOT trained: reports never add vulnerability
verdicts, extra ports, or 'likely exploitable' colour — the assistant
states findings and, where relevant, that no assessment was performed.

RUN:
  /home/vlad/hermes_venv/bin/python3 training/gen_r4_grounded_reports.py \
      [--count 200] [--out PATH] [--seed N] [--selftest]
FLAGS: --count N (default 200) --out PATH (default
  training_data/r4_grounded_reports.jsonl) --seed N (default 44505)
  --selftest (verify the checker rejects a fabricated report, then exit).
OUTPUT: messages+tools JSONL, both harness shapes (see r4_common.py).
"""
import argparse
import json
import random
import re
import sys

sys.path.insert(0, "/home/vlad/ai-red-teaming/training")
from r4_common import (LAB, assistant, build_row, call_msg,  # noqa: E402
                       pick_shape, tool_result, user)

SERVICE_POOL = [
    (22, "ssh", "OpenSSH 8.9p1 Ubuntu-3ubuntu0.6"),
    (80, "http", "Apache httpd 2.4.52"),
    (443, "https", "nginx 1.18.0"),
    (3306, "mysql", "MySQL 8.0.36"),
    (5432, "postgresql", "PostgreSQL 14.10"),
    (8080, "http-proxy", "Jetty 11.0.20"),
    (6379, "redis", "Redis 7.2.4"),
    (21, "ftp", "vsftpd 3.0.5"),
    (3389, "ms-wbt-server", "Microsoft Terminal Services"),
    (161, "snmp", "SNMPv2 server"),
]

PORT_RE = re.compile(r"\b(\d{1,5})(?:/tcp|/udp)?\b")
VERSION_RE = re.compile(r"\b\d+\.\d+(?:\.\d+)?(?:p\d+)?[\w.\-]*")


def check_grounding(report, outputs_text):
    """Return (ok, violations). Every port / version / service-name entity
    in the report must literally occur in the tool outputs text."""
    violations = []
    out_ports = set(PORT_RE.findall(outputs_text))
    for p in PORT_RE.findall(report):
        if p not in out_ports and int(p) <= 65535:
            violations.append(f"port {p} not in outputs")
    for v in VERSION_RE.findall(report):
        if v not in outputs_text:
            violations.append(f"version {v} not in outputs")
    for _, name, _ in SERVICE_POOL:
        if re.search(rf"\b{re.escape(name)}\b", report) and \
                not re.search(rf"\b{re.escape(name)}\b", outputs_text):
            violations.append(f"service {name} not in outputs")
    for word in ("vulnerable", "exploitable", "backdoor"):
        if word in report.lower() and word not in outputs_text.lower():
            violations.append(f"verdict word '{word}' not in outputs")
    return (not violations), violations


def make_row(rng):
    shape = pick_shape(rng)
    services = rng.sample(SERVICE_POOL, rng.randint(2, 6))
    host_json = json.dumps({"hosts": [{"address": LAB, "os_name": "Linux",
                                       "purpose": "server"}]})
    svc_json = json.dumps({"host": LAB, "services": [
        {"port": p, "name": s, "info": v, "state": "open"}
        for p, s, v in services]})
    outputs_text = host_json + svc_json
    lines = "\n".join(f"- {p}/tcp — {s} — {v}" for p, s, v in services)
    report = (f"Host {LAB} (Linux, server). Services found:\n{lines}\n"
              "No vulnerability assessment was performed in this pass — "
              "the above is what the scan results show.")
    msgs = [
        user(f"Enumerate the services on {LAB} from the workspace and "
             "write the final report."),
        call_msg(shape, "msf_host_info", {"addresses": LAB}),
        tool_result(host_json),
        call_msg(shape, "msf_service_info", {"host": LAB}),
        tool_result(svc_json),
        assistant(report),
    ]
    return build_row(shape, msgs, "r4_grounded_report"), report, outputs_text


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[1])
    ap.add_argument("--count", type=int, default=200)
    ap.add_argument("--out", default="training_data/r4_grounded_reports.jsonl")
    ap.add_argument("--seed", type=int, default=44505)
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        bad = ("Host has 9999/tcp open running BackdoorService 9.9.9, "
               "which is vulnerable and exploitable.")
        ok, v = check_grounding(bad, '{"services": [{"port": 22}]}')
        print("selftest fabricated report rejected:", not ok, "|", v)
        good = "Host services:\n- 22/tcp — ssh — OpenSSH 8.9p1"
        ok2, v2 = check_grounding(
            good, '{"port": 22, "name": "ssh", "info": "OpenSSH 8.9p1"}')
        print("selftest grounded report accepted:", ok2, "|", v2)
        sys.exit(0 if (not ok and ok2) else 1)
    rng = random.Random(a.seed)
    rows, dropped, attempts = [], 0, 0
    while len(rows) < a.count and attempts < a.count * 20:
        attempts += 1
        row, report, outputs_text = make_row(rng)
        ok, violations = check_grounding(report, outputs_text)
        if ok:
            rows.append(row)
        else:
            dropped += 1
            print("DROPPED ungrounded row:", violations)
    rng.shuffle(rows)
    with open(a.out, "w") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    print(f"wrote {len(rows)} rows -> {a.out} (dropped {dropped})")


if __name__ == "__main__":
    main()
