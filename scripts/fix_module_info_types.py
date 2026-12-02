#!/usr/bin/env python3
"""Add missing `type` to module_info/module_execute tool calls in training rows.

The v9 sharpen sets emit `msf_module_info {"name": ...}` without `type` — the
RT7 malformed shape. Round-4 generators emit name+type. This script rewrites
every affected tool_call in place within the OUTPUT file (input preserved),
deriving type from the module path prefix:
  auxiliary/ exploit/ post/ payload/ encoder/ nop/ evasion/ encoders/ payloads/

Usage:
  python3 scripts/fix_module_info_types.py IN.jsonl OUT.jsonl
Prints: rows, calls fixed, calls already typed.
"""
import json
import sys
from collections import Counter

PREFIX_TYPES = {
    "auxiliary": "auxiliary", "exploit": "exploit", "post": "post",
    "payload": "payload", "payloads": "payload", "encoder": "encoder",
    "encoders": "encoder", "nop": "nop", "nops": "nop",
    "evasion": "evasion", "evasions": "evasion",
}


def fix_tool_calls(tcs):
    """Fix one list of tool_calls; returns (n_fixed, n_already_ok)."""
    fixed = ok = 0
    for tc in tcs:
        fn = (tc or {}).get("function") or {}
        name = fn.get("name", "")
        if not (name.endswith("msf_module_info")
                or name.endswith("msf_module_execute")):
            continue
        args = fn.get("arguments")
        try:
            a = json.loads(args) if isinstance(args, str) else args
        except Exception:
            continue
        if not isinstance(a, dict) or not a.get("name") or a.get("type"):
            if isinstance(a, dict) and a.get("type"):
                ok += 1
            continue
        prefix = a["name"].split("/", 1)[0]
        t = PREFIX_TYPES.get(prefix)
        if t is None:
            continue
        a["type"] = t
        fn["arguments"] = json.dumps(a) if isinstance(args, str) else a
        fixed += 1
    return fixed, ok


def main():
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    src, dst = sys.argv[1:3]
    rows = calls_fixed = calls_ok = 0
    per_file = Counter()
    with open(src) as fin, open(dst, "w") as fout:
        for line in fin:
            if not line.strip():
                continue
            row = json.loads(line)
            calls_fixed += 0
            # chat-format rows: {"messages": [...]}
            msgs = row.get("messages")
            if isinstance(msgs, list):
                for m in msgs:
                    f_, o_ = fix_tool_calls(m.get("tool_calls") or [])
                    calls_fixed += f_
                    calls_ok += o_
            # event rows (seed traces): {"tool_calls": "<json str>"}
            if row.get("tool_calls"):
                tcs = row["tool_calls"]
                if isinstance(tcs, str):
                    try:
                        tcs = json.loads(tcs)
                    except Exception:
                        tcs = None
                if isinstance(tcs, list):
                    f_, o_ = fix_tool_calls(tcs)
                    calls_fixed += f_
                    calls_ok += o_
            rows += 1
            per_file[src] = calls_fixed
            fout.write(json.dumps(row) + "\n")
    print(f"{src} -> {dst}: rows={rows} calls_fixed={calls_fixed} "
          f"already_typed={calls_ok}")


if __name__ == "__main__":
    main()
