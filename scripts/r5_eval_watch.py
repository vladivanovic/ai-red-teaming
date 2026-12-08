#!/usr/bin/env python3
"""r5eval.service watcher: silent while active, pings once when done.

Prints a one-line status ONLY when the unit stops being active (or fails).
Empty stdout on every tick while the eval runs => cron sends nothing.
"""
import subprocess
import sys
import os

REPORT = "/home/vlad/ai-red-teaming/logs/r5_gate_report.md"
RUNNER_LOG = "/home/vlad/ai-red-teaming/logs/r5_eval_runner.log"

state = subprocess.run(
    ["systemctl", "--user", "is-active", "r5eval"],
    capture_output=True, text=True,
).stdout.strip()

if state == "active":
    sys.exit(0)  # still evaluating: no output, cron stays silent

tail = ""
for path in (RUNNER_LOG, REPORT):
    if os.path.exists(path):
        with open(path, "rb") as f:
            tail += f.read()[-2500:].decode("utf-8", "replace") + "\n"

servers_down = "SERVER DID NOT COME UP" in tail
marker = "done. Report:" in tail

summary = "r5eval.service is '%s'. " % state
summary += (
    "Runner completed cleanly; report at %s. Next: extract the 3-candidate "
    "x 4-gate table and post it to the thread." % REPORT
    if marker else
    "Runner ended WITHOUT its done marker (possible early exit) — check "
    "%s. Server-fail markers present: %s." % (RUNNER_LOG, servers_down)
)
print(summary)
