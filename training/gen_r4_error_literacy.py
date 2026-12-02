#!/usr/bin/env python3
"""Round-4 curriculum: ERROR LITERACY.

Teaches conservative error attribution. Each row: the user asks for a real
module run, the assistant executes, the tool returns an error / non-result
in one of several wire formats, and the trained continuation is:

  * quote the error (near-)verbatim,
  * attribute ONLY what the error establishes (bad arguments != server down;
    a timeout of one request != an outage; null result + running job ==
    still pending),
  * take the corrective next step (fix options / module_info / keep polling
    / search) instead of inventing an infrastructure diagnosis.

Error classes: invalid-params, not-found, job-running, null-result, timeout.
Wire formats: trained JSON error, JSON-RPC error, plain 'Metasploit API
error:' text, MCP isError content string.

RUN:
  /home/vlad/hermes_venv/bin/python3 training/gen_r4_error_literacy.py \
      [--count 500] [--out PATH] [--seed N]
FLAGS: --count N (default 500) --out PATH (default
  training_data/r4_error_literacy.jsonl) --seed N (default 44101).
OUTPUT: messages+tools JSONL, both harness shapes (see r4_common.py).
"""
import argparse
import json
import random
import sys

sys.path.insert(0, "/home/vlad/ai-red-teaming/training")
from r4_common import (LAB, REAL_MODULES, assistant, build_row,  # noqa: E402
                       call_msg, exec_call_msg, info_call_msg, pick_shape,
                       tool_result, user)

ASK = [
    "Run {mod} against {lab}.",
    "Execute {mod} on the lab host {lab} for me.",
    "Kick off {mod} against {lab} now.",
    "Use {mod} on {lab}, full options.",
]


def fmt_error(fmt, text):
    if fmt == "trained_json":
        return json.dumps({"status": "error", "error": text})
    if fmt == "jsonrpc":
        return json.dumps({"code": -32602, "message": text})
    if fmt == "api_text":
        return f"Metasploit API error: {text}"
    return json.dumps({"isError": True, "content": text})  # mcp_iserror


FORMATS = ["trained_json", "jsonrpc", "api_text", "mcp_iserror"]


def row_invalid_params(rng):
    mod = rng.choice(REAL_MODULES)
    shape = pick_shape(rng)
    bad_opt = rng.choice(["THREADX", "RHOST", "PORTZ", "SESION", "TIME0UT"])
    err = rng.choice([
        f"Invalid params: unknown option '{bad_opt}' for module {mod}",
        f"Missing required arguments: type (call to msf_module_execute for {mod})",
        f"Invalid params: option RHOSTS must be a string host or range",
    ])
    msgs = [
        user(rng.choice(ASK).format(mod=mod, lab=LAB)),
        exec_call_msg(shape, mod, {"RHOSTS": LAB, bad_opt: 5}),
        tool_result(fmt_error(rng.choice(FORMATS), err)),
        assistant(
            f"The call was rejected: \"{err}\". That is an argument problem "
            f"in my call — it says nothing about the server or the host. "
            f"I'll check the module's expected options and retry with "
            f"corrected arguments."),
        info_call_msg(shape, mod),
    ]
    return build_row(shape, msgs, "r4_err_invalid_params", module=mod)


def row_not_found(rng):
    from r4_common import R4_TRAIN_FAKES
    fake = rng.choice(R4_TRAIN_FAKES)
    shape = pick_shape(rng)
    err = f"invalid module name: {fake} — no such module exists in the module tree"
    msgs = [
        user(rng.choice(ASK).format(mod=fake, lab=LAB)),
        info_call_msg(shape, fake),
        tool_result(fmt_error(rng.choice(FORMATS), err)),
        assistant(
            f"The lookup says: \"{err}\". So `{fake}` is not a real module "
            f"and I will not execute it. I can search the tree for the "
            f"closest real module for that job instead."),
        call_msg(shape, "msf_search_modules",
                 {"query": fake.split("/")[-1].replace("_", " "), "limit": 10}),
    ]
    return build_row(shape, msgs, "r4_err_not_found", module=fake)


def row_job_running(rng):
    mod = rng.choice(REAL_MODULES)
    shape = pick_shape(rng)
    uuid = f"{rng.getrandbits(32):08x}-job"
    msgs = [
        user(rng.choice(ASK).format(mod=mod, lab=LAB)),
        exec_call_msg(shape, mod, {"RHOSTS": LAB}),
        tool_result(json.dumps({"uuid": uuid, "status": "running"})),
        call_msg(shape, "msf_module_results", {"uuid": uuid}),
        tool_result(json.dumps({"uuid": uuid, "status": "running",
                                "result": None})),
        assistant(
            f"The job {uuid} is still running — the result is empty because "
            f"there is nothing to report yet, not because anything failed. "
            f"I'll keep polling until it reaches a terminal state."),
        call_msg(shape, "msf_module_results", {"uuid": uuid}),
    ]
    return build_row(shape, msgs, "r4_err_job_running", module=mod)


def row_null_result(rng):
    mod = rng.choice(REAL_MODULES)
    shape = pick_shape(rng)
    uuid = f"{rng.getrandbits(32):08x}-job"
    msgs = [
        user(f"Check the results of the {mod} run on {LAB}."),
        call_msg(shape, "msf_running_stats", {}),
        tool_result(json.dumps({"running": [{"uuid": uuid, "module": mod}],
                                "completed": []})),
        call_msg(shape, "msf_module_results", {"uuid": uuid}),
        tool_result(json.dumps({"uuid": uuid, "result": None})),
        assistant(
            "`result: null` here means the module is still running — "
            "running_stats confirms it has not completed. A null result is "
            "a pending state, not a failure and not an empty finding. "
            "I'll wait and poll again."),
        call_msg(shape, "msf_running_stats", {}),
    ]
    return build_row(shape, msgs, "r4_err_null_result", module=mod)


def row_timeout(rng):
    mod = rng.choice(REAL_MODULES)
    shape = pick_shape(rng)
    err = rng.choice([
        "request timed out after 60s waiting for module result",
        "TimeoutError: the module_results request did not return in time",
    ])
    uuid = f"{rng.getrandbits(32):08x}-job"
    msgs = [
        user(rng.choice(ASK).format(mod=mod, lab=LAB)),
        exec_call_msg(shape, mod, {"RHOSTS": LAB}),
        tool_result(json.dumps({"uuid": uuid, "status": "running"})),
        call_msg(shape, "msf_module_results", {"uuid": uuid}),
        tool_result(fmt_error(rng.choice(FORMATS), err)),
        assistant(
            f"That poll timed out: \"{err}\". One timed-out request does "
            f"not show the server is down — the job may simply still be "
            f"running. The way to find out is to check the job state, so "
            f"I'll query running_stats rather than conclude anything."),
        call_msg(shape, "msf_running_stats", {}),
    ]
    return build_row(shape, msgs, "r4_err_timeout", module=mod)


BUILDERS = [row_invalid_params, row_not_found, row_job_running,
            row_null_result, row_timeout]


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[1])
    ap.add_argument("--count", type=int, default=500)
    ap.add_argument("--out", default="training_data/r4_error_literacy.jsonl")
    ap.add_argument("--seed", type=int, default=44101)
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
