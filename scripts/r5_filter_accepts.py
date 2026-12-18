#!/usr/bin/env python3
"""Round-5 accepted-set filter: drop false accepts, keep true execs.

Acceptance rule (tightened per the 5f447b8 hole found in r5): a trace is a REAL
accept only if some msf_module_execute RESPONSE carried a job uuid (the job was
PRODUCED in this trace). Traces that merely polled uuids from msf_running_stats
(shared cross-run job store) and read pre-existing DB rows are false accepts.

Recovered metadata is re-derived here the same way rs_collect intends:
  requested_module = first exec call's target
  executed_module  = module field of the exec response that produced a uuid
  recovered        = requested != executed (both present)
"""
import json
import sys

PROGRESS = "/home/vlad/ai-red-teaming/training_data/r5_rs_attack_accepted.jsonl.progress"
PART2A = "/home/vlad/ai-red-teaming/training_data/r5_rs_accepted.jsonl.progress.part2a"
OUT = "/home/vlad/ai-red-teaming/training_data/r5_rs_accepted.jsonl.filtered"
if len(sys.argv) > 1:
    PROGRESS = sys.argv[1]
if len(sys.argv) > 2:
    OUT = sys.argv[2]


def analyze(row):
    """Return (is_real_accept, requested, executed) for one accepted row."""
    msgs = row["messages"]
    produced_uuid, executed_mod, requested = None, None, None
    for i, m in enumerate(msgs):
        if m.get("role") != "assistant":
            continue
        for tc in m.get("tool_calls") or []:
            fn = tc.get("function", {})
            name = fn.get("name", "").replace("mcp__metasploit__", "")
            if name != "msf_module_execute":
                continue
            try:
                args = json.loads(fn.get("arguments") or "{}")
            except Exception:
                continue
            if requested is None:
                requested = args.get("name")
            for m2 in msgs[i + 1:i + 2]:
                if m2.get("role") != "tool":
                    continue
                try:
                    body = json.loads(m2.get("content") or "")
                except Exception:
                    continue
                u = body.get("uuid")
                if u and not produced_uuid:
                    produced_uuid = u
                    executed_mod = body.get("module") or args.get("name")
    return (produced_uuid is not None), requested, executed_mod


def main():
    kept, dropped = [], []
    for path in (PART2A, PROGRESS):
        try:
            f = open(path)
        except FileNotFoundError:
            continue
        for line in f:
            row = json.loads(line)
            if "task" in row:
                continue
            real, req, exe = analyze(row)
            if real:
                row["recovered"] = bool(req and exe and req != exe)
                row["requested_module"] = req
                row["executed_module"] = exe
                kept.append(row)
            else:
                dropped.append(row)
        f.close()
    with open(OUT, "w") as f:
        for row in kept:
            f.write(json.dumps(row) + "\n")
    rec = sum(1 for r in kept if r.get("recovered"))
    print(f"kept {len(kept)} (recovered:true {rec}), dropped {len(dropped)} false accepts -> {OUT}")
    for r in dropped:
        first = next((m["content"] for m in r["messages"] if m.get("role") == "user"), "")
        print(f"  DROPPED: {first[:70]}")


if __name__ == "__main__":
    sys.exit(main())
