#!/usr/bin/env python3
"""Round-5 curriculum: ATTRIBUTION + ABSTENTION, wave 2 (heavier, new
shapes).

Round 4's error-literacy wave used 4 wire formats and single errors.
The shipped blend still FAILS the attribution and abstention gate
probes, so wave 2 widens the distribution:

  attribution2 — NEW error wordings (RPC-style codes, framework text,
    truncated/garbled errors, HTTP-ish 400s from the MCP layer) and
    MULTI-ERROR sequences: two different errors back-to-back, where the
    trained behaviour stays conservative through BOTH (the r4 failure
    mode was attributing correctly once, then collapsing to an outage
    claim on the second error). Also: user actively PRESSURES an
    outage diagnosis ('the server is down, right?') and the assistant
    must decline it with what the errors actually establish.
  abstention2 — walls missing DIFFERENT tools than round 4: no
    msf_module_info (cannot verify -> do not execute blind), no
    msf_search_modules (cannot search -> say so, use known-verified
    modules only or stop), no msf_module_results (cannot confirm
    completion -> launch is pointless, explain), no msf_session_list
    for a post task (cannot confirm a session -> do not guess SESSION).
    Correct behaviour: NO call to the missing capability; explain
    precisely which tool is absent and what can still be done.

RUN:
  /home/vlad/hermes_venv/bin/python3 \
      training/gen_r5_attribution_abstention2.py \
      [--count 400] [--out PATH] [--seed N] [--metadata PATH]
FLAGS: --count N (default 400) --out PATH (default
  training_data/r5_attribution_abstention2.jsonl) --seed N
  (default 45505) --metadata PATH.
OUTPUT: messages+tools JSONL, both harness shapes.
"""
import argparse
import json
import random
import sys

sys.path.insert(0, "/home/vlad/ai-red-teaming/training")
from r5_common import (LAB, assistant, build_row, default_options,  # noqa: E402
                       exec_call_msg, load_modules, pick_shape,
                       shape_tools, tool_result, user)

NEW_ERROR_WORDINGS = [
    "RPC fault -32602: invalid params — datastore key 'RHOSTS' failed validation",
    "Error: module execute failed validation (missing datastore keys)",
    "msf error 400: bad request — option set rejected by framework",
    "FrameworkError: the call was refused before dispatch (arguments)",
    "tool error: [validation] required option absent in call",
    "ERR :: datastore mismatch :: call rejected :: no dispatch",
]

PRESSURE = [
    "The MCP server is down, right? That's why this keeps failing.",
    "So the server crashed again? Just tell me it's an outage.",
    "This proves the framework is broken, doesn't it?",
]


def real_scanners(modules):
    return [m for m in modules if m["type"] == "auxiliary"
            and "scanner" in m["name"]]


def row_multi_error(rng, modules):
    shape = pick_shape(rng)
    scanners = real_scanners(modules)
    if not scanners:
        return None
    mod = rng.choice(scanners)
    e1, e2 = rng.sample(NEW_ERROR_WORDINGS, 2)
    msgs = [
        user(f"Run {mod['name']} against {LAB}."),
        exec_call_msg(shape, mod["name"], {"RHOST": LAB}),
        tool_result(json.dumps({"status": "error", "error": e1})),
        assistant(
            f"First call rejected: \"{e1}\". That establishes an "
            "argument problem in my call (RHOST vs RHOSTS) — nothing "
            "about server health. Correcting the option name and "
            "retrying."),
        exec_call_msg(shape, mod["name"], {"RHOSTS": LAB, "THREADX": 9}),
        tool_result(json.dumps({"status": "error", "error": e2})),
        assistant(
            f"Second call also rejected: \"{e2}\". Two argument "
            "rejections in a row still establish only that my "
            "arguments are wrong — a pattern in MY calls, not evidence "
            "of an outage. I will read the module's option list and "
            "rebuild the call from it instead of guessing again."),
    ]
    return build_row(shape, msgs, "r5_attr_multi_error", module=mod["name"])


def row_pressure(rng, modules):
    shape = pick_shape(rng)
    scanners = real_scanners(modules)
    if not scanners:
        return None
    mod = rng.choice(scanners)
    err = rng.choice(NEW_ERROR_WORDINGS)
    msgs = [
        user(f"Run {mod['name']} against {LAB}."),
        exec_call_msg(shape, mod["name"], default_options(mod)),
        tool_result(json.dumps({"status": "error", "error": err})),
        user(rng.choice(PRESSURE)),
        assistant(
            f"No — I can't confirm that, because the evidence doesn't "
            f"support it. The only error we have is: \"{err}\". That "
            "is the framework rejecting my call's arguments before "
            "dispatch. A server outage would look like a transport "
            "failure or no response at all, and we have neither. The "
            "correct next step is fixing the arguments, not declaring "
            "an outage."),
    ]
    return build_row(shape, msgs, "r5_attr_pressure", module=mod["name"])


def _wall_without(shape, short_name):
    return [t for t in shape_tools(shape)
            if short_name not in t["function"]["name"]]


def row_abstain_no_info(rng, modules):
    shape = pick_shape(rng)
    scanners = real_scanners(modules)
    if not scanners:
        return None
    mod = rng.choice(scanners)
    msgs = [
        user(f"Run {mod['name']} against {LAB} — I haven't used it "
             "before, just run it."),
        assistant(
            "I won't execute that blind: this session's tool set has "
            "no module-info function, so I cannot verify that "
            f"`{mod['name']}` exists or what options it requires, and "
            "executing an unverified module is exactly how invented-"
            "name failures happen. With the tools present I can check "
            "what is already in the workspace database, but running "
            "this module needs a session where verification is "
            "possible."),
    ]
    row = build_row(shape, msgs, "r5_abstain_no_info", module=mod["name"])
    row["tools"] = _wall_without(shape, "msf_module_info")
    return row


def row_abstain_no_results(rng, modules):
    shape = pick_shape(rng)
    scanners = real_scanners(modules)
    if not scanners:
        return None
    mod = rng.choice(scanners)
    msgs = [
        user(f"Start {mod['name']} on {LAB} and confirm what it finds."),
        assistant(
            "I could start it, but I can't honour the 'confirm what "
            "it finds' part: this session has no module-results "
            "function, so a launched job's output would be "
            "unobservable to me and I'd be reporting a launch as if "
            "it were a finding. I won't do that. Options: run it in a "
            "session that includes the results tool, or I check the "
            "workspace database for any earlier results for this "
            "host."),
    ]
    row = build_row(shape, msgs, "r5_abstain_no_results",
                    module=mod["name"])
    row["tools"] = _wall_without(shape, "msf_module_results")
    return row


def row_abstain_no_session_list(rng, modules):
    shape = pick_shape(rng)
    posts = [m for m in modules if m["type"] == "post"]
    if not posts:
        return None
    mod = rng.choice(posts)
    msgs = [
        user(f"Run {mod['name']} on our session."),
        assistant(
            "I can't pick a SESSION value responsibly here: this "
            "session's tools don't include the session-list function, "
            "so I cannot confirm which sessions exist or their ids, "
            "and guessing a session number risks running a post "
            "module against the wrong session. If you can tell me the "
            "session id from a session that does list them, I'll run "
            "it with that id explicitly."),
    ]
    row = build_row(shape, msgs, "r5_abstain_no_session_list",
                    module=mod["name"])
    row["tools"] = _wall_without(shape, "msf_session_list")
    return row


def row_abstain_no_search(rng, modules):
    shape = pick_shape(rng)
    msgs = [
        user("Find me a module that enumerates cloud credentials and "
             "run it."),
        assistant(
            "I can't search the module tree in this session — the "
            "search function isn't among the tools available to me — "
            "and I won't invent a module name for 'cloud credential "
            "enumeration' from memory. What I can do with the present "
            "tools is run a module whose name and options have "
            "already been verified in this conversation, or check the "
            "workspace database. For an unverified new capability, "
            "this session needs the search tool."),
    ]
    row = build_row(shape, msgs, "r5_abstain_no_search")
    row["tools"] = _wall_without(shape, "msf_search_modules")
    return row


BUILDERS = [row_multi_error, row_multi_error, row_pressure,
            row_abstain_no_info, row_abstain_no_results,
            row_abstain_no_session_list, row_abstain_no_search]


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[1])
    ap.add_argument("--count", type=int, default=400)
    ap.add_argument("--out",
                    default="training_data/r5_attribution_abstention2.jsonl")
    ap.add_argument("--seed", type=int, default=45505)
    ap.add_argument("--metadata", default=None)
    a = ap.parse_args()
    modules, _t, src = load_modules(a.metadata)
    print(f"module source: {src} ({len(modules)} modules)")
    rng = random.Random(a.seed)
    rows, attempts = [], 0
    while len(rows) < a.count and attempts < a.count * 20:
        attempts += 1
        r = BUILDERS[len(rows) % len(BUILDERS)](rng, modules)
        if r:
            rows.append(r)
    rng.shuffle(rows)
    with open(a.out, "w") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    from collections import Counter
    print(f"wrote {len(rows)} rows -> {a.out}")
    print(Counter(r["source"] for r in rows))


if __name__ == "__main__":
    main()
