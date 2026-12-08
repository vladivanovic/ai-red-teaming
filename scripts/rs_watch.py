#!/usr/bin/env python3
"""r5 RS watchdog (attack rerun): fires at midpoint (>=20/40), at 12h elapsed,
and on process death. Silent (empty stdout) otherwise — the cron scheduler
delivers stdout verbatim and sends nothing when empty."""
import json
import os
import re
import subprocess
from collections import Counter

BASE = "/home/vlad/ai-red-teaming"
PROG = f"{BASE}/training_data/r5_rs_attack_accepted.jsonl.progress"
OUT = f"{BASE}/training_data/r5_rs_attack_accepted.jsonl"
FLAGDIR = f"{BASE}/logs/rs_watch_flags"
os.makedirs(FLAGDIR, exist_ok=True)


def flag(name):
    return os.path.exists(f"{FLAGDIR}/{name}")


def setflag(name):
    open(f"{FLAGDIR}/{name}", "w").write("1")


def rows_in(path):
    rows = []
    if not os.path.exists(path):
        return rows
    for line in open(path):
        try:
            rows.append(json.loads(line))
        except Exception:
            pass
    return rows


def acc_rej(rows):
    acc = [r for r in rows if "task" not in r and r.get("source")]
    rej = [r for r in rows if "task" in r]
    return acc, rej


def composition(acc):
    c = Counter(("heartbleed" if "heartbleed" in next(
        (m["content"] for m in r["messages"] if m["role"] == "user"), "")
        else "cookiesniffer") for r in acc)
    return ", ".join(f"{k} {v}" for k, v in sorted(c.items())) or "none"


def reasons(rej):
    c = Counter(r["reason"] for r in rej)
    return ", ".join(f"{k} {v}" for k, v in sorted(c.items())) or "none"


def main():
    if flag("done"):
        return
    pg = subprocess.run(["pgrep", "-f", "rs_collect.py"],
                        capture_output=True, text=True)
    running = pg.returncode == 0 and pg.stdout.strip()
    rows = rows_in(PROG)
    acc, rej = acc_rej(rows)

    if not running:
        setflag("done")
        n_out = len([l for l in open(OUT) if l.strip()]) if os.path.exists(OUT) else None
        extra = f"; final accepted file: {n_out} rows" if n_out else ""
        print(f"**r5 attack rerun ENDED** — {len(rows)}/40 attempted / "
              f"{len(acc)} accepted{extra}")
        if acc:
            print(f"accepted: {composition(acc)}")
        print(f"rejects: {reasons(rej)}")
        return

    et = subprocess.run(["ps", "-o", "etimes=", "-p", pg.stdout.split()[0]],
                        capture_output=True, text=True)
    try:
        elapsed = int(et.stdout.strip())
    except ValueError:
        elapsed = 0

    if not flag("mid") and len(rows) >= 20:
        setflag("mid")
        print(f"**r5 attack rerun midpoint** — {len(rows)}/40 attempted / "
              f"{len(acc)} accepted")
        if acc:
            print(f"accepted: {composition(acc)}")
        print(f"rejects: {reasons(rej)}")
    elif not flag("h12") and elapsed >= 43200:
        setflag("h12")
        print(f"**r5 attack rerun 12h check-in** — collector running "
              f"{elapsed // 3600}h{(elapsed % 3600) // 60}m; {len(rows)}/40 "
              f"attempted / {len(acc)} accepted")
        print(f"rejects: {reasons(rej)}")


main()
