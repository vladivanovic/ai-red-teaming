#!/usr/bin/env python3
"""One-shot-safe completion watcher for the r6 re-gate (systemd r6eval).

No-agent cron job runs this every 15m. Behavior:
- r6eval still active -> exit silently.
- r6eval inactive AND both candidate sections present in the report AND
  no sentinel -> print the summary ONCE (cron delivers stdout), then
  write the sentinel so later ticks stay silent.
- sentinel exists -> exit silently (one-shot guarantee).
"""
import os
import subprocess

SENTINEL = "/home/vlad/.hermes/cache/scratch/r6_eval_pinged"
REPORT = "/home/vlad/ai-red-teaming/logs/r6_gate_report.md"

if os.path.exists(SENTINEL):
    raise SystemExit(0)

st = subprocess.run(
    ["systemctl", "is-active", "r6eval"],  # system unit (root-run)
    capture_output=True, text=True,
).stdout.strip()
if st not in ("active", "inactive", "failed"):
    st = subprocess.run(
        ["systemctl", "--user", "is-active", "r6eval"],
        capture_output=True, text=True,
    ).stdout.strip()

if st == "active":
    raise SystemExit(0)

try:
    report = open(REPORT, encoding="utf-8", errors="replace").read()
except OSError:
    raise SystemExit(0)

if "## r5 adapter" not in report or "## shipped r4 blend" not in report:
    raise SystemExit(0)  # runner crashed mid-way; don't ping

r6_blocks = report.split("### eval/r6_gate.py")
r6_sections = [b.split("### eval/gate3.py")[0] for b in r6_blocks[1:]]
print(f"R6 re-gate complete. r6_gate sections ({len(r6_sections)} candidates):")
for b in r6_sections:
    print("---")
    print(b.strip()[:6000])

open(SENTINEL, "w").write("pinged\n")
