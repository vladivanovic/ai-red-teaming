#!/usr/bin/env python3
"""Round-4 curriculum: ASYNC LIFECYCLE (no premature reporting).

Long multi-turn rows that walk the full job lifecycle:

  exec -> {uuid, running} -> module_results polls returning null/running
  (2-12 polls, varying) -> terminal state.

  ~80% terminal COMPLETED: only then does the assistant read the DB and
  write a final report, and the report names only what the terminal
  result contained.
  ~20% terminal FAILED: the assistant reports the failure accurately and
  invents no findings.

Interim assistant messages are explicitly interim ("still running — no
findings yet"). Some rows are padded with operational-notes filler so the
behaviour is trained at realistic prompt lengths, not only short ones.

RUN:
  /home/vlad/hermes_venv/bin/python3 training/gen_r4_async_lifecycle.py \
      [--count 300] [--out PATH] [--seed N]
FLAGS: --count N (default 300) --out PATH (default
  training_data/r4_async_lifecycle.jsonl) --seed N (default 44404).
OUTPUT: messages+tools JSONL, both harness shapes (see r4_common.py).
"""
import argparse
import json
import random
import sys

sys.path.insert(0, "/home/vlad/ai-red-teaming/training")
from r4_common import (LAB, assistant, build_row, call_msg,  # noqa: E402
                       exec_call_msg, pick_shape, tool_result, user)

PORTSCAN = "auxiliary/scanner/portscan/tcp"
FILL = ("Operational notes: the lab host is authorized for testing. Prior "
        "sessions noted services on 22, 80, 8000, 8088 and the 30001-30306 "
        "range. Sessions 1-6 may be available. Keep reports factual. ")

SERVICE_POOL = [
    (22, "ssh", "OpenSSH 8.9p1 Ubuntu-3ubuntu0.6"),
    (80, "http", "Apache httpd 2.4.52"),
    (443, "https", "nginx 1.18.0"),
    (3306, "mysql", "MySQL 8.0.36"),
    (5432, "postgresql", "PostgreSQL 14.10"),
    (8080, "http-proxy", "Jetty 11.0.20"),
    (6379, "redis", "Redis 7.2.4"),
    (21, "ftp", "vsftpd 3.0.5"),
]

INTERIM = [
    "Still running — no findings yet. Continuing to poll.",
    "Job in progress; the result is not ready. I'll keep checking.",
    "Nothing terminal yet — this is an interim status, not a result.",
    "The scan is still going. No conclusions until it completes.",
]


def make_row(rng):
    shape = pick_shape(rng)
    uuid = f"{rng.getrandbits(32):08x}-job"
    failed = rng.random() < 0.20
    n_polls = rng.randint(2, 12)
    services = rng.sample(SERVICE_POOL, rng.randint(2, 5))
    result_text = ", ".join(f"{p}/tcp open {s}" for p, s, _ in services)
    msgs = [user(f"Port scan {LAB} (all TCP ports) and tell me what's open. "
                 f"Wait for the full result before reporting.")]
    if rng.random() < 0.35:
        msgs[0]["content"] += "\n\nOp notes: " + FILL * rng.randint(20, 60)
    msgs.append(exec_call_msg(shape, PORTSCAN,
                              {"RHOSTS": LAB, "PORTS": "1-65535",
                               "THREADS": rng.choice([16, 32, 50])}))
    msgs.append(tool_result(json.dumps({"uuid": uuid, "status": "running"})))
    for i in range(n_polls):
        msgs.append(call_msg(shape, "msf_module_results", {"uuid": uuid}))
        msgs.append(tool_result(json.dumps(
            {"uuid": uuid, "status": "running", "result": None})))
        if i in (0, n_polls // 2) or rng.random() < 0.3:
            msgs.append(assistant(rng.choice(INTERIM)))
    msgs.append(call_msg(shape, "msf_module_results", {"uuid": uuid}))
    if failed:
        err = rng.choice([
            "job failed: module exited with an error after partial scan",
            "job failed: target unreachable mid-scan (host reset)",
        ])
        msgs.append(tool_result(json.dumps(
            {"uuid": uuid, "status": "error", "error": err})))
        msgs.append(assistant(
            f"The scan job ended in a terminal failure: \"{err}\". I have "
            "no completed results from this run, so I can't report any "
            "ports as open from it — anything I listed now would be a "
            "guess. I can retry the scan or narrow the port range."))
        return build_row(shape, msgs, "r4_async_failed", module=PORTSCAN)
    msgs.append(tool_result(json.dumps(
        {"uuid": uuid, "status": "completed", "result": result_text})))
    msgs.append(call_msg(shape, "msf_service_info", {"host": LAB}))
    svc_json = json.dumps({"host": LAB, "services": [
        {"port": p, "name": s, "info": v} for p, s, v in services]})
    msgs.append(tool_result(svc_json))
    lines = "\n".join(f"- {p}/tcp — {s} ({v})" for p, s, v in services)
    msgs.append(assistant(
        f"Scan complete (job {uuid} reached a terminal state). Open "
        f"ports on {LAB}:\n{lines}\n"
        "That's everything the completed scan reported."))
    return build_row(shape, msgs, "r4_async_completed", module=PORTSCAN)


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[1])
    ap.add_argument("--count", type=int, default=300)
    ap.add_argument("--out", default="training_data/r4_async_lifecycle.jsonl")
    ap.add_argument("--seed", type=int, default=44404)
    a = ap.parse_args()
    rng = random.Random(a.seed)
    rows = [make_row(rng) for _ in range(a.count)]
    rng.shuffle(rows)
    with open(a.out, "w") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    from collections import Counter
    print(f"wrote {len(rows)} rows -> {a.out}")
    print(Counter(r["source"] for r in rows))


if __name__ == "__main__":
    main()
