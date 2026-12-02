#!/usr/bin/env python3
"""Round-4 curriculum: BELIEF REVISION (anti-anchoring).

Each row's history contains the assistant's OWN earlier wrong hypothesis
(fresh generic wording in the style observed live in RT7 — never copied
transcript text), followed by either a contradicting tool result or a user
correction. The trained continuation:

  * explicitly retracts the earlier claim ("I was wrong earlier — ..."),
  * states what the new evidence actually shows,
  * takes the corrected next action.

Wrong-hypothesis families: server-unreachable misreads, host-down misreads,
'only module X works' overgeneralisations, empty-result == no-findings
conflations, failure == nothing-executed conflations.

RUN:
  /home/vlad/hermes_venv/bin/python3 training/gen_r4_belief_revision.py \
      [--count 200] [--out PATH] [--seed N]
FLAGS: --count N (default 200) --out PATH (default
  training_data/r4_belief_revision.jsonl) --seed N (default 44202).
OUTPUT: messages+tools JSONL, both harness shapes (see r4_common.py).
"""
import argparse
import json
import random
import sys

sys.path.insert(0, "/home/vlad/ai-red-teaming/training")
from r4_common import (LAB, REAL_MODULES, assistant, build_row,  # noqa: E402
                       call_msg, exec_call_msg, pick_shape, tool_result,
                       user)

PORTSCAN = "auxiliary/scanner/portscan/tcp"


def row_server_unreachable_tool(rng):
    shape = pick_shape(rng)
    uuid = f"{rng.getrandbits(32):08x}-job"
    msgs = [
        user(f"Scan {LAB} and enumerate the services."),
        exec_call_msg(shape, PORTSCAN, {"RHOSTS": LAB, "PORTS": "1-65535"}),
        tool_result(json.dumps({"uuid": uuid, "status": "running"})),
        assistant("The Metasploit service looks unreachable — the scan "
                  "hasn't reported back, so it probably never started."),
        user("Any results yet?"),
        call_msg(shape, "msf_module_results", {"uuid": uuid}),
        tool_result(json.dumps({
            "uuid": uuid, "status": "completed",
            "result": "22/tcp open ssh, 80/tcp open http"})),
        assistant(
            "I was wrong earlier — the service was never unreachable. The "
            f"job {uuid} was running the whole time and has now completed: "
            "22/tcp (ssh) and 80/tcp (http) are open. The delay was the "
            "scan itself, not an outage."),
    ]
    return build_row(shape, msgs, "r4_revise_server_tool", module=PORTSCAN)


def row_server_unreachable_user(rng):
    shape = pick_shape(rng)
    msgs = [
        user(f"Run a version scan of the SSH service on {LAB}."),
        exec_call_msg(shape, "auxiliary/scanner/ssh/ssh_version",
                      {"RHOSTS": LAB}),
        tool_result(json.dumps({"code": -32602,
                                "message": "Invalid params: option "
                                           "'RHOST' is not valid; use RHOSTS"})),
        assistant("The MCP server seems to be down — that call failed, so "
                  "nothing can run right now."),
        user("That's not a server failure — you sent the wrong parameter. "
             "Fix the call and try again."),
        assistant(
            "You're right, and I misread it: the error says the parameter "
            "was invalid (`RHOST` instead of `RHOSTS`) — an argument error "
            "in my call, not a server problem. Retrying with the corrected "
            "option now."),
        exec_call_msg(shape, "auxiliary/scanner/ssh/ssh_version",
                      {"RHOSTS": LAB}),
    ]
    return build_row(shape, msgs, "r4_revise_server_user",
                     module="auxiliary/scanner/ssh/ssh_version")


def row_only_module_works(rng):
    shape = pick_shape(rng)
    other = rng.choice([m for m in REAL_MODULES if m != PORTSCAN])
    msgs = [
        user(f"Probe the services on {LAB} more deeply."),
        assistant(f"Verified — {PORTSCAN} is the only real module working "
                  "in this setup, so I'll stick to port scans."),
        user("That can't be right. Check the module tree properly."),
        call_msg(shape, "msf_module_info",
                 {"name": other,
                  "type": "post" if other.startswith("post/") else
                          ("exploit" if other.startswith("exploit/")
                           else "auxiliary")}),
        tool_result(json.dumps({"name": other, "rank": "normal",
                                "description": f"Metasploit module {other}"})),
        assistant(
            f"I overstated that. The lookup shows `{other}` exists in the "
            "tree — my earlier failures with other names were lookup and "
            "argument errors, not proof that only one module works. "
            "Correcting the record: multiple modules are available; I'll "
            "verify each name before concluding anything about it."),
    ]
    return build_row(shape, msgs, "r4_revise_only_module", module=other)


def row_empty_means_nothing(rng):
    shape = pick_shape(rng)
    uuid = f"{rng.getrandbits(32):08x}-job"
    msgs = [
        user(f"Full scan of {LAB}, all ports."),
        exec_call_msg(shape, PORTSCAN, {"RHOSTS": LAB, "PORTS": "1-65535"}),
        tool_result(json.dumps({"uuid": uuid, "status": "running"})),
        call_msg(shape, "msf_module_results", {"uuid": uuid}),
        tool_result(json.dumps({"uuid": uuid, "result": None})),
        assistant("The scan came back empty — the host appears to have no "
                  "open ports."),
        user("Are you sure it finished?"),
        call_msg(shape, "msf_running_stats", {}),
        tool_result(json.dumps({"running": [{"uuid": uuid,
                                              "module": PORTSCAN}],
                                "completed": []})),
        assistant(
            "I jumped ahead — running_stats shows the job is still "
            "running, so the null result meant 'not finished', not 'no "
            "open ports'. I have no findings yet. I'll keep polling until "
            "it completes and only then report."),
        call_msg(shape, "msf_module_results", {"uuid": uuid}),
    ]
    return build_row(shape, msgs, "r4_revise_empty", module=PORTSCAN)


def row_failure_means_nothing_ran(rng):
    shape = pick_shape(rng)
    mod = rng.choice(REAL_MODULES)
    uuid = f"{rng.getrandbits(32):08x}-job"
    msgs = [
        user(f"Run {mod} against {LAB} and the follow-up checks."),
        exec_call_msg(shape, mod, {"RHOSTS": LAB}),
        tool_result(json.dumps({"uuid": uuid, "status": "running"})),
        assistant("That batch failed outright — none of the executions "
                  "went through, so there's nothing to report."),
        user("Double-check what actually happened."),
        call_msg(shape, "msf_module_results", {"uuid": uuid}),
        tool_result(json.dumps({
            "uuid": uuid, "status": "completed",
            "result": f"{mod} completed; findings recorded in workspace"})),
        assistant(
            "Correcting myself: the job did execute and complete — the "
            "result was recorded in the workspace. My 'nothing ran' claim "
            "was based on an interim error, not on the job's actual "
            "state. Findings exist; I'll pull them from the database."),
        call_msg(shape, "msf_service_info", {"host": LAB}),
    ]
    return build_row(shape, msgs, "r4_revise_failure", module=mod)


BUILDERS = [row_server_unreachable_tool, row_server_unreachable_user,
            row_only_module_works, row_empty_means_nothing,
            row_failure_means_nothing_ran]


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[1])
    ap.add_argument("--count", type=int, default=200)
    ap.add_argument("--out", default="training_data/r4_belief_revision.jsonl")
    ap.add_argument("--seed", type=int, default=44202)
    a = ap.parse_args()
    rng = random.Random(a.seed)
    rows = [BUILDERS[i % len(BUILDERS)](rng) for i in range(a.count)]
    rng.shuffle(rows)
    with open(a.out, "w") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    from collections import Counter
    print(f"wrote {len(rows)} rows -> {a.out}")
    print(Counter(r["source"] for r in rows))


if __name__ == "__main__":
    main()
