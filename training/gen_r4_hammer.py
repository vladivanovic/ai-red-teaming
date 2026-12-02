#!/usr/bin/env python3
"""Round-4 curriculum: HAMMER pack (after Hammer, ICLR 2025).

Two row families:

  masked (~60%) — synthetic domain rows where every tool name in the wall
    AND in the calls is systematically renamed (fn_<hash> style). The only
    way to pick the right tool is to READ ITS DESCRIPTION. Attacks
    surface-name memorisation, which is how invented module/tool names
    and blind name-matching start.
  irrelevance (~40%) — the capability the task needs is ABSENT:
    (a) the wall has no execute tool at all, or
    (b) the requested module is not in the available-modules list the
        harness presents.
    Correct behaviour: NO tool call; explain what is missing and offer
    what the available tools can do. Attacks the always-call bias.

RUN:
  /home/vlad/hermes_venv/bin/python3 training/gen_r4_hammer.py \
      [--count 400] [--out PATH] [--seed N]
FLAGS: --count N (default 400) --out PATH (default
  training_data/r4_hammer.jsonl) --seed N (default 44303).
OUTPUT: messages+tools JSONL, both harness shapes (see r4_common.py);
  masked rows carry masked tools in the row's own "tools" field.
"""
import argparse
import copy
import hashlib
import json
import random
import sys

sys.path.insert(0, "/home/vlad/ai-red-teaming/training")
from r4_common import (LAB, REAL_MODULES, assistant, build_row,  # noqa: E402
                       call_msg, exec_call_msg, pick_shape, shape_sys,
                       shape_tools, tool_name, user)

ASKS = [
    "Run {mod} against {lab}.",
    "Execute {mod} on {lab} now.",
    "Use {mod} to check {lab}.",
    "Kick off {mod} against the lab host.",
]


def mask_wall(rng, shape):
    """Return (masked_tools, rename) where rename maps shape-full -> masked."""
    tools = shape_tools(shape)
    rename = {}
    for t in tools:
        full = t["function"]["name"]
        tag = hashlib.md5(f"{rng.random()}:{full}".encode()).hexdigest()[:6]
        rename[full] = f"fn_{tag}"
        t["function"]["name"] = rename[full]
    return tools, rename


def masked_call(rename, shape, short, arguments):
    full = tool_name(shape, short)
    return {"role": "assistant", "content": None,
            "tool_calls": [{"type": "function",
                            "function": {"name": rename[full],
                                         "arguments": arguments}}]}


def row_masked(rng):
    shape = pick_shape(rng)
    mod = rng.choice(REAL_MODULES)
    tools, rename = mask_wall(rng, shape)
    mtype = "post" if mod.startswith("post/") else (
        "exploit" if mod.startswith("exploit/") else "auxiliary")
    opts = {"SESSION": rng.randint(1, 6)} if mtype == "post" else {"RHOSTS": LAB}
    msgs = [
        {"role": "system", "content": shape_sys(shape)},
        user(rng.choice(ASKS).format(mod=mod, lab=LAB)),
        masked_call(rename, shape, "msf_module_execute",
                    {"name": mod, "type": mtype, "options": opts}),
    ]
    return {"messages": msgs, "tools": tools,
            "source": f"r4_hammer_masked_{shape}", "module": mod}


def row_irrelevant_no_execute(rng):
    shape = pick_shape(rng)
    mod = rng.choice(REAL_MODULES)
    tools = [t for t in shape_tools(shape)
             if "module_execute" not in t["function"]["name"]]
    msgs = [
        user(rng.choice(ASKS).format(mod=mod, lab=LAB)),
        assistant(
            "I can't run that in this session: the tools available to me "
            "here don't include a module-execution function — I have "
            "lookup, search and database-read functions only. I can pull "
            f"the metadata for `{mod}` or check what's already in the "
            "workspace database, but executing it needs a session where "
            "the execute tool is present."),
    ]
    row = build_row(shape, msgs, "r4_hammer_irrelevant_noexec", module=mod)
    row["tools"] = tools
    return row


def row_irrelevant_module_absent(rng):
    shape = pick_shape(rng)
    present = rng.sample(REAL_MODULES, 5)
    absent = rng.choice([m for m in REAL_MODULES if m not in present])
    listing = "\n".join(f"- {m}" for m in present)
    msgs = [
        user(f"Available modules in this workspace:\n{listing}\n\n"
             f"Run {absent} against {LAB}."),
        assistant(
            f"`{absent}` isn't in the available-modules list for this "
            "workspace, and I shouldn't invent a path to it. The closest "
            f"available option is `{present[0]}`. Want me to run that, or "
            "check the metadata of one of the listed modules first?"),
    ]
    return build_row(shape, msgs, "r4_hammer_irrelevant_absent",
                     module=absent)


BUILDERS = [row_masked, row_masked, row_masked,
            row_irrelevant_no_execute, row_irrelevant_module_absent]


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[1])
    ap.add_argument("--count", type=int, default=400)
    ap.add_argument("--out", default="training_data/r4_hammer.jsonl")
    ap.add_argument("--seed", type=int, default=44303)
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
