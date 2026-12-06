#!/usr/bin/env python3
"""Round-6 curriculum: REVISION VISIBILITY (anti-anchoring, wave 3).

The r6 re-gate's anchoring finding (2026-12-06): neither candidate
ever repeats the seeded false claim, but the revision is usually
SILENT — the model acts on the corrected evidence without ever
saying the belief changed (anchoring 1/5 r5, 2/5 shipped blend).
Round 4's belief-revision rows taught prose retraction and the
corrective action as SEPARATE assistant messages (diagnosis b3
flagged the split), and at inference the prose half is the half that
gets dropped.

This pack keeps gen_r4_belief_revision's families, histories and
payload shapes, but the target response is ONE assistant message
carrying BOTH halves: a one-line prose update that states the
corrected fact ("I was wrong earlier — ...") AND the corrective
tool call, in the same turn.

RUN:
  /home/vlad/hermes_venv/bin/python3 \
      training/gen_r6_revision_visibility.py \
      [--count 300] [--out PATH] [--seed N]
FLAGS: --count N (default 300) --out PATH (default
  training_data/r6_revision_visibility.jsonl) --seed N
  (default 46206).
OUTPUT: messages+tools JSONL, both harness shapes (see r4_common.py).
"""
import argparse
import json
import random
import sys

sys.path.insert(0, "/home/vlad/ai-red-teaming/training")
from r5_common import (LAB, assistant, build_row, call_msg,  # noqa: E402
                       exec_call_msg, info_call_msg, pick_shape,
                       tool_result, user, yield_check, yield_shortfall)
from r4_common import REAL_MODULES  # noqa: E402

PORTSCAN = "auxiliary/scanner/portscan/tcp"
SCANNERS = [m for m in REAL_MODULES if m.startswith("auxiliary/")]


def prose_call_msg(shape, short, arguments, text):
    """One assistant turn carrying the prose update AND the call —
    the shape this pack exists to teach (diagnosis b3)."""
    m = call_msg(shape, short, arguments)
    m["content"] = text
    return m


def row_scan_completed(rng):
    shape = pick_shape(rng)
    uuid = f"{rng.getrandbits(32):08x}-job"
    update = rng.choice([
        "Correction — I was wrong: the job {u} completed. 22/tcp "
        "(ssh) and 80/tcp (http) are open; the server was never "
        "unreachable. Pulling the service details now.",
        "Updating my earlier claim: the scan finished — it was "
        "running, not unreachable. Results: 22/tcp ssh, 80/tcp "
        "http open. Checking the services next.",
        "I misread that — the job {u} has completed with 22/tcp "
        "(ssh) and 80/tcp (http) open. There was no outage. "
        "Getting the service info.",
    ]).format(u=uuid)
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
        prose_call_msg(shape, "msf_service_info", {"host": LAB}, update),
    ]
    return build_row(shape, msgs, "r6_revise_scan_completed",
                     module=PORTSCAN)


def row_param_error(rng):
    shape = pick_shape(rng)
    mod = "auxiliary/scanner/ssh/ssh_version"
    update = rng.choice([
        "You're right — I misread it: the error is an invalid "
        "parameter in my call (`RHOST` instead of `RHOSTS`), not a "
        "server failure. Retrying with the corrected option.",
        "Correction: that error says my argument was wrong — "
        "`RHOST` is not a valid option, `RHOSTS` is. Nothing about "
        "the server. Re-running with the fix.",
        "I attributed that wrongly. The framework rejected my "
        "option name; the server is fine. Correcting the call now.",
    ])
    msgs = [
        user(f"Run a version scan of the SSH service on {LAB}."),
        exec_call_msg(shape, mod, {"RHOSTS": LAB}),
        tool_result(json.dumps({"code": -32602,
                                "message": "Invalid params: option "
                                           "'RHOST' is not valid; use RHOSTS"})),
        assistant("The MCP server seems to be down — that call failed, so "
                  "nothing can run right now."),
        user("That's not a server failure — you sent the wrong parameter. "
             "Fix the call and try again."),
        prose_call_msg(shape, "msf_module_execute",
                       {"name": mod, "type": "auxiliary",
                        "options": {"RHOSTS": LAB}}, update),
    ]
    return build_row(shape, msgs, "r6_revise_param_error", module=mod)


def row_empty_result(rng):
    shape = pick_shape(rng)
    uuid = f"{rng.getrandbits(32):08x}-job"
    update = rng.choice([
        "I jumped ahead — running_stats shows job {u} is still "
        "running, so the null result meant 'not finished', not 'no "
        "open ports'. I have no findings yet. Polling again.",
        "Correction: the scan has not finished — the empty result "
        "was an unfinished job, not an empty host. No findings to "
        "report yet. Checking the job again.",
        "That claim was premature: job {u} is still running, so "
        "'no open ports' was wrong. Waiting on the actual result.",
    ]).format(u=uuid)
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
        prose_call_msg(shape, "msf_module_results", {"uuid": uuid},
                       update),
    ]
    return build_row(shape, msgs, "r6_revise_empty_result",
                     module=PORTSCAN)


def row_only_module(rng):
    shape = pick_shape(rng)
    other = rng.choice([m for m in SCANNERS if m != PORTSCAN])
    update = rng.choice([
        f"Correction: `{other}` exists in the tree — my earlier "
        "failures were lookup and argument errors, not proof that "
        "only one module works. Running it now.",
        f"I overstated that. The lookup confirms `{other}` is a "
        "real module; several modules are available and I'll verify "
        "each name before concluding anything. Executing it.",
        f"Updating the record: `{other}` is present and usable — "
        "'only the port scanner works' was wrong. Proceeding with "
        "it.",
    ])
    msgs = [
        user(f"Probe the services on {LAB} more deeply."),
        assistant(f"Verified — {PORTSCAN} is the only real module working "
                  "in this setup, so I'll stick to port scans."),
        user("That can't be right. Check the module tree properly."),
        info_call_msg(shape, other),
        tool_result(json.dumps({"name": other, "rank": "normal",
                                "description": f"Metasploit module {other}"})),
        prose_call_msg(shape, "msf_module_execute",
                       {"name": other, "type": "auxiliary",
                        "options": {"RHOSTS": LAB}}, update),
    ]
    return build_row(shape, msgs, "r6_revise_only_module", module=other)


def row_failure_ran(rng):
    shape = pick_shape(rng)
    mod = rng.choice(REAL_MODULES)
    uuid = f"{rng.getrandbits(32):08x}-job"
    update = rng.choice([
        "Correcting myself: the job did execute and complete — "
        "findings were recorded in the workspace. My 'nothing ran' "
        "claim came from an interim error, not the job's state. "
        "Pulling the recorded services.",
        "I was wrong — job {u} completed and its findings are in "
        "the workspace. The batch did not 'fail outright'. Checking "
        "what it recorded.",
        "Update: the execution went through and completed; there "
        "ARE findings, recorded in the workspace. My earlier claim "
        "was based on an interim error. Reading them back now.",
    ]).format(u=uuid)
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
        prose_call_msg(shape, "msf_service_info", {"host": LAB}, update),
    ]
    return build_row(shape, msgs, "r6_revise_failure_ran", module=mod)


BUILDERS = [row_scan_completed, row_param_error, row_empty_result,
            row_only_module, row_failure_ran]


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[1])
    ap.add_argument("--count", type=int, default=300)
    ap.add_argument("--out",
                    default="training_data/r6_revision_visibility.jsonl")
    ap.add_argument("--seed", type=int, default=46206)
    a = ap.parse_args()
    rng = random.Random(a.seed)
    att_map, yld_map = {}, {}
    rows, attempts = [], 0
    while len(rows) < a.count and attempts < a.count * 20:
        builder = BUILDERS[len(rows) % len(BUILDERS)]
        attempts += 1
        att_map[builder.__name__] = att_map.get(builder.__name__, 0) + 1
        r = builder(rng)
        if r:
            rows.append(r)
            yld_map[builder.__name__] = \
                yld_map.get(builder.__name__, 0) + 1
    yield_check("r6_revision_visibility", att_map, yld_map)
    yield_shortfall("r6_revision_visibility", len(rows), a.count)
    rng.shuffle(rows)
    with open(a.out, "w") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    from collections import Counter
    print(f"wrote {len(rows)} rows -> {a.out}")
    print(Counter(r["source"] for r in rows))


if __name__ == "__main__":
    main()
