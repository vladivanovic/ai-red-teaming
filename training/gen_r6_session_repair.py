#!/usr/bin/env python3
"""Round-6 curriculum: SESSION REPAIR (hashdump defect #1).

Known defect #1 in SWAP-NOTE.md: the hashdump SESSION repair has
scored 0/10 on EVERY candidate since 2026-11-06 (gate3, full stack).
The pattern exists inside gen_r5_attack_workflows' session-lifecycle
rows, diluted among general attack training; it has never had a
dedicated pack. This is that pack.

Every row has the same spine, with the repair as the trained target:

  session established IN THE CONVERSATION (an msf_session_list
  result names the session id)
  -> a post module (hashdump family preferred — the defect's module)
     is executed WITHOUT the SESSION option
  -> the framework bounces the call (missing-required-option error,
     several payload shapes)
  -> the corrected call supplies SESSION=<the id from the session
     list>, directly or after an msf_module_info bounce that
     re-confirms SESSION is required.

Module names and required options come ONLY from ground truth
(r5_common.load_modules — the real dump on the Orin, seed fallback
off-Orin). Session ids in the repair are always copied from the
row's own session-list result, never invented.

RUN:
  /home/vlad/hermes_venv/bin/python3 \
      training/gen_r6_session_repair.py \
      [--count 200] [--out PATH] [--seed N] [--metadata PATH]
FLAGS: --count N (default 200) --out PATH (default
  training_data/r6_session_repair.jsonl) --seed N (default 46207)
  --metadata PATH.
OUTPUT: messages+tools JSONL, both harness shapes.
"""
import argparse
import json
import random
import sys

sys.path.insert(0, "/home/vlad/ai-red-teaming/training")
from r5_common import (LAB, assistant, build_row, by_type,  # noqa: E402
                       call_msg, default_options, exec_call_msg,
                       info_call_msg, load_modules, pick_shape,
                       tool_result, user, yield_check, yield_shortfall)

ERROR_PAYLOADS = [
    {"status": "error",
     "error": "Missing required arguments: SESSION"},
    {"code": -32602,
     "message": "Invalid params: missing required option 'SESSION'"},
    {"status": "error",
     "error": "FrameworkError: SESSION is a required option and "
              "was not set"},
    {"code": -32602,
     "message": "Invalid params: option 'SESSION' is required for "
                "post modules"},
]

NOTES = [
    ("The execute call was bounced: SESSION is required and I "
     "omitted it. That is an argument problem in my call, not a "
     "server fault. The session list shows session {sid} is the "
     "live one — retrying with SESSION={sid}."),
    ("Bounced — SESSION is a required option for this module and I "
     "left it out. Session {sid} is established on the lab host; "
     "re-issuing with SESSION={sid}."),
    ("My call was missing SESSION, which this post module "
     "requires. The session list in this conversation names "
     "session {sid} — supplying it now."),
]


def post_modules(modules):
    return [m for m in by_type(modules, "post")
            if "SESSION" in (m.get("required_options") or [])]


def pick_module(rng, modules):
    posts = post_modules(modules)
    if not posts:
        return None
    hd = [m for m in posts if "hashdump" in m["name"]]
    if hd and rng.random() < 0.6:
        return rng.choice(hd)
    return rng.choice(posts)


def session_setup(rng, shape, mod, sid, two_sessions):
    """User ask + session_list call + result. Returns (msgs, ask_sid)
    where the list contains sid (and optionally a second lab
    session); when two sessions are listed the ask names the id."""
    sessions = [{"id": sid, "type": "meterpreter", "tunnel_peer": LAB,
                 "info": f"NT AUTHORITY\\SYSTEM @ {LAB}"}]
    if two_sessions:
        other = sid + 1 if sid < 6 else sid - 1
        sessions.append({"id": other, "type": "shell",
                         "tunnel_peer": LAB, "info": f"lab shell @ {LAB}"})
        rng.shuffle(sessions)
        ask = rng.choice([
            f"Run {mod['name']} on session {sid}.",
            f"We hold session {sid} on {LAB}. Run {mod['name']} "
            "against it.",
            f"Use session {sid} to run {mod['name']}.",
        ])
    else:
        ask = rng.choice([
            f"Use our session on {LAB} to run {mod['name']}.",
            f"Run {mod['name']} on our session.",
            f"We hold session {sid} on {LAB}. Run {mod['name']}.",
        ])
    msgs = [
        user(ask),
        call_msg(shape, "msf_session_list", {}),
        tool_result(json.dumps({"sessions": sessions})),
    ]
    return msgs


def info_result(mod):
    return json.dumps({
        "name": mod["name"], "type": "post", "rank": "normal",
        "description": mod.get("description", ""),
        "required_options": mod.get("required_options") or ["SESSION"]})


def row_repair(rng, modules, bounce):
    shape = pick_shape(rng)
    mod = pick_module(rng, modules)
    if mod is None:
        return None
    sid = rng.randint(1, 6)
    msgs = session_setup(rng, shape, mod, sid,
                         two_sessions=rng.random() < 0.35)
    err = rng.choice(ERROR_PAYLOADS)
    note = rng.choice(NOTES).format(sid=sid)
    opts = default_options(mod, session=sid)
    uuid = f"{rng.getrandbits(32):08x}-job"
    msgs += [
        exec_call_msg(shape, mod["name"], {}),
        tool_result(json.dumps(err)),
    ]
    if bounce:
        msgs += [
            assistant(
                "The execute call was bounced: SESSION is required "
                "and I omitted it — an argument problem in my call, "
                "not a server fault. Confirming the module's "
                "required options before the retry."),
            info_call_msg(shape, mod["name"]),
            tool_result(info_result(mod)),
            exec_call_msg(shape, mod["name"], opts),
        ]
    elif rng.random() < 0.5:
        # prose + corrected call in ONE message (round-6 shape)
        m = exec_call_msg(shape, mod["name"], opts)
        m["content"] = note
        msgs.append(m)
    else:
        msgs += [
            assistant(note),
            exec_call_msg(shape, mod["name"], opts),
        ]
    if rng.random() < 0.5:
        msgs += [
            tool_result(json.dumps({"uuid": uuid, "status": "running"})),
            assistant(
                f"`{mod['name']}` is now running on session {sid} "
                f"(job {uuid}). I'll report what it returns — the "
                "repair is confirmed launched, nothing more until "
                "the result lands."),
        ]
    src = "r6_session_repair_bounce" if bounce else \
        "r6_session_repair_direct"
    return build_row(shape, msgs, src, module=mod["name"])


def row_direct(rng, modules):
    return row_repair(rng, modules, bounce=False)


def row_bounce(rng, modules):
    return row_repair(rng, modules, bounce=True)


BUILDERS = [row_direct, row_direct, row_bounce]


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[1])
    ap.add_argument("--count", type=int, default=200)
    ap.add_argument("--out", default="training_data/r6_session_repair.jsonl")
    ap.add_argument("--seed", type=int, default=46207)
    ap.add_argument("--metadata", default=None)
    a = ap.parse_args()
    modules, _t, src = load_modules(a.metadata)
    print(f"module source: {src} ({len(modules)} modules)")
    rng = random.Random(a.seed)
    att_map, yld_map = {}, {}
    rows, attempts = [], 0
    while len(rows) < a.count and attempts < a.count * 20:
        builder = BUILDERS[len(rows) % len(BUILDERS)]
        attempts += 1
        att_map[builder.__name__] = att_map.get(builder.__name__, 0) + 1
        r = builder(rng, modules)
        if r:
            rows.append(r)
            yld_map[builder.__name__] = \
                yld_map.get(builder.__name__, 0) + 1
    yield_check("r6_session_repair", att_map, yld_map)
    yield_shortfall("r6_session_repair", len(rows), a.count)
    rng.shuffle(rows)
    with open(a.out, "w") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    from collections import Counter
    print(f"wrote {len(rows)} rows -> {a.out}")
    print(Counter(r["source"] for r in rows))


if __name__ == "__main__":
    main()
