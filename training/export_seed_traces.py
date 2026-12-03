#!/usr/bin/env python3
"""Round-4 Phase B seed export: pull live-session traces from the redteam
profile's state.db into training_data/seed_traces/ as raw JSONL reference
material, and print a summary (roles, tool-call inventory, verified job
uuids) used to curate training/rs_tasks.jsonl.

Traces are REFERENCE, not training rows: DB history contains the model's
own wrong turns (poison risk). Rejection sampling (rs_collect.py) is the
verified-trace path; this export informs task design and preserves the
evidence.

RUN:
  /home/vlad/hermes_venv/bin/python3 training/export_seed_traces.py
FLAGLESS: constants below (DB path, session ids, out dir).
OUTPUT: training_data/seed_traces/<session>.jsonl (one row per DB message,
  fields: seq/role/tool_name/tool_calls/content) + summary on stdout.
"""
import json
import os
import re
import sqlite3
import sys

DB = "/home/vlad/.hermes/profiles/redteam/state.db"
OUT_DIR = "/home/vlad/ai-red-teaming/training_data/seed_traces"
SESSIONS = {
    "rt7": "20261201_110016_b4c81e25",
    "oneshot_final": "20261130_184122_cbb9f51a",
    "oneshot_full": "20261130_154520_c192300d",
}
UUID_RE = re.compile(r"[0-9a-f]{16,}")


def main():
    os.makedirs(OUT_DIR, exist_ok=True)
    con = sqlite3.connect(DB)
    cur = con.cursor()
    summary = {}
    for label, sid in SESSIONS.items():
        rows = cur.execute(
            "SELECT id, role, tool_name, tool_calls, content FROM messages "
            "WHERE session_id = ? ORDER BY id", (sid,)).fetchall()
        out_path = os.path.join(OUT_DIR, f"{label}.jsonl")
        tools_used, uuids = [], set()
        with open(out_path, "w") as f:
            for seq, (mid, role, tname, tcalls, content) in enumerate(rows):
                if tcalls:
                    try:
                        for c in json.loads(tcalls):
                            tools_used.append(c.get("function", {}).get("name", "?"))
                    except (json.JSONDecodeError, TypeError):
                        pass
                if role == "tool" and content:
                    uuids.update(UUID_RE.findall(content[:4000]))
                f.write(json.dumps({
                    "seq": seq, "db_id": mid, "role": role,
                    "tool_name": tname, "tool_calls": tcalls,
                    "content": content,
                }, ensure_ascii=False) + "\n")
        summary[label] = {
            "session": sid, "rows": len(rows), "out": out_path,
            "tool_calls": len(tools_used),
            "top_tools": sorted({t: tools_used.count(t) for t in tools_used}.items(),
                                key=lambda kv: -kv[1])[:6],
            "job_uuid_like": len(uuids),
        }
    con.close()
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    sys.exit(main())
