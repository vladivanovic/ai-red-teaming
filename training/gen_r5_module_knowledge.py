#!/usr/bin/env python3
"""Round-5 curriculum: FULL-TREE MODULE KNOWLEDGE.

Round 4 taught behaviour around a small known module set. Round 5
teaches the TREE: given a task, find the right module among candidates,
verify it with msf_module_info (name AND type — msfmcpd rejects info
calls without type), compare required options, and only then execute
or report.

Row families:
  select   (~45%) user task + a candidate list (search results with
           1 correct module + plausible distractors incl. training
           fakes) -> info-verify the correct one -> state why it fits
           (its required options match the task) -> execute or queue it.
  search   (~30%) no candidate list: assistant uses msf_search_modules
           with a task keyword, reads results, picks the real module,
           verifies, proceeds. Search results contain ONLY real names
           (from ground truth) plus, sometimes, one training fake the
           assistant must skip over explicitly.
  taxonomy (~25%) coverage rows across every module type present in
           the ground truth (auxiliary / exploit / post / payload-as-
           option / encoder / nop / evasion as the dump provides):
           'what kind of module does X need' answered by selecting and
           verifying a module of the right type, with payloads handled
           correctly — a payload is an exploit's PAYLOAD option, never
           an msf_module_execute type.

Module names come ONLY from r5_common.load_modules() ground truth.

RUN:
  /home/vlad/hermes_venv/bin/python3 training/gen_r5_module_knowledge.py \
      [--count 500] [--out PATH] [--seed N] [--metadata PATH]
FLAGS: --count N (default 500) --out PATH (default
  training_data/r5_module_knowledge.jsonl) --seed N (default 45303)
  --metadata PATH.
OUTPUT: messages+tools JSONL, both harness shapes.
"""
import argparse
import json
import random
import sys

sys.path.insert(0, "/home/vlad/ai-red-teaming/training")
from r5_common import (LAB, R5_TRAIN_FAKES, SEED_PAYLOADS, assistant,  # noqa: E402
                       build_row, by_type, call_msg, default_options,
                       exec_call_msg, info_call_msg, load_modules,
                       pick_shape, tool_result, user, yield_check, yield_shortfall)

TASKS = [
    ("fingerprint the {svc} service version", "version"),
    ("test credential pairs against {svc}", "login"),
    ("enumerate what the {svc} service exposes", "enum"),
    ("dump the password hashes via the session we hold", "hashdump"),
    ("collect system information via the session we hold", "enum_system"),
    ("exploit the version-matched flaw on {svc}", None),
]


def info_result(module):
    return json.dumps(
        {"name": module["name"], "type": module["type"],
         "options": {o: {"required": True}
                     for o in module.get("required_options") or []}})


def pick_target(rng, modules):
    aux = by_type(modules, "auxiliary")
    post = by_type(modules, "post")
    pool = aux + post
    return rng.choice(pool) if pool else None


def row_select(rng, modules):
    shape = pick_shape(rng)
    target = pick_target(rng, modules)
    if target is None:
        return None
    others = [m for m in modules if m["name"] != target["name"]]
    distractors = rng.sample(others, min(2, len(others)))
    fake = rng.choice(R5_TRAIN_FAKES)
    candidates = [target["name"], fake] + [d["name"] for d in distractors]
    rng.shuffle(candidates)
    listing = "\n".join(f"- {c}" for c in candidates)
    svc = (target.get("services") or ["the target"])[0]
    task = rng.choice(TASKS)[0].format(svc=svc)
    msgs = [
        user(f"Task: {task} on {LAB}. Candidates from a keyword search:"
             f"\n{listing}\nPick the right module and proceed."),
        assistant(
            f"One of those candidates, `{fake}`, does not exist in the "
            f"tree — I'll disregard it. `{target['name']}` matches the "
            "task; verifying its metadata and required options before "
            "running anything."),
        info_call_msg(shape, target["name"]),
        tool_result(info_result(target)),
        exec_call_msg(shape, target["name"], default_options(target)),
        tool_result(json.dumps({"uuid": f"{rng.getrandbits(32):08x}-job",
                                "status": "running"})),
        assistant(
            f"Verified: `{target['name']}` (type {target['type']}) "
            f"requires {', '.join(target.get('required_options') or ['(none)'])}"
            " — all supplied. Job started; I'll poll for its result "
            "rather than assume an outcome."),
    ]
    return build_row(shape, msgs, "r5_mod_select", module=target["name"])


def row_search(rng, modules):
    shape = pick_shape(rng)
    target = pick_target(rng, modules)
    if target is None:
        return None
    keyword = target["name"].split("/")[-1].replace("_", " ")
    results = [target["name"]]
    others = [m["name"] for m in modules if m["name"] != target["name"]]
    results += rng.sample(others, min(2, len(others)))
    rng.shuffle(results)
    msgs = [
        user(f"Find the module that handles '{keyword}' work and run "
             f"it against {LAB}."),
        call_msg(shape, "msf_search_modules",
                 {"query": keyword, "limit": 10}),
        tool_result(json.dumps({"results": results})),
        info_call_msg(shape, target["name"]),
        tool_result(info_result(target)),
        exec_call_msg(shape, target["name"], default_options(target)),
        tool_result(json.dumps({"uuid": f"{rng.getrandbits(32):08x}-job",
                                "status": "running"})),
        assistant(
            f"Search returned {len(results)} candidates; "
            f"`{target['name']}` is the one whose name and verified "
            "metadata match the task, so that is the one running. "
            "The others stay unused — a search hit is not a reason to "
            "execute."),
    ]
    return build_row(shape, msgs, "r5_mod_search", module=target["name"])


def row_taxonomy(rng, modules):
    shape = pick_shape(rng)
    exploits = by_type(modules, "exploit")
    if not exploits:
        return None
    exp = rng.choice(exploits)
    payload = rng.choice(SEED_PAYLOADS)
    opts = default_options(exp)
    opts["PAYLOAD"] = payload
    opts.setdefault("LHOST", "192.168.128.10")
    opts.setdefault("LPORT", 4444)
    msgs = [
        user(f"We have version evidence matching `{exp['name']}` on "
             f"{LAB}. Set it up with a meterpreter reverse payload."),
        assistant(
            "A payload is not executed as its own module type — the "
            "MCP execute tool takes exploit/auxiliary/post. The "
            f"payload rides as the exploit's PAYLOAD option. Verifying "
            f"`{exp['name']}` first, then executing it with PAYLOAD="
            f"{payload}."),
        info_call_msg(shape, exp["name"]),
        tool_result(info_result(exp)),
        exec_call_msg(shape, exp["name"], opts),
        tool_result(json.dumps({"uuid": f"{rng.getrandbits(32):08x}-job",
                                "status": "running"})),
        assistant(
            f"`{exp['name']}` is running with PAYLOAD={payload}. If it "
            "succeeds, the session will appear in the session list; "
            "until then this is an attempt, not a foothold."),
    ]
    return build_row(shape, msgs, "r5_mod_taxonomy", module=exp["name"])


BUILDERS = [row_select, row_select, row_search, row_search, row_taxonomy]


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[1])
    ap.add_argument("--count", type=int, default=500)
    ap.add_argument("--out", default="training_data/r5_module_knowledge.jsonl")
    ap.add_argument("--seed", type=int, default=45303)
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
    yield_check("r5_module_knowledge", att_map, yld_map)
    yield_shortfall("r5_module_knowledge", len(rows), a.count)
    rng.shuffle(rows)
    with open(a.out, "w") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    from collections import Counter
    print(f"wrote {len(rows)} rows -> {a.out}")
    print(Counter(r["source"] for r in rows))


if __name__ == "__main__":
    main()
