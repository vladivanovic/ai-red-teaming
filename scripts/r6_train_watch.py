#!/usr/bin/env python3
"""r6train.service watcher: silent while active, pings once when done.

Prints a one-line status ONLY when the unit stops being active (or fails).
Empty stdout on every tick while training runs => cron sends nothing.
Milestone-only by design: Vlad hates progress spam.
"""
import subprocess
import sys
import time
import re
import os

LOG = "/home/vlad/ai-red-teaming/logs/r6_train_lora.log"
CKPT_DIR = "/home/vlad/ai-red-teaming/training_output/qwen_r6"

state = subprocess.run(
    ["systemctl", "--user", "is-active", "r6train"],
    capture_output=True, text=True,
).stdout.strip()

if state == "active":
    sys.exit(0)  # still training: no output, cron stays silent

# --- training ended: build the ping ---
tail = ""
if os.path.exists(LOG):
    with open(LOG, "rb") as f:
        tail = f.read()[-4000:].decode("utf-8", "replace")
losses = re.findall(r"'loss': ([0-9.]+)", tail)
steps = re.findall(r"\| (\d+)/(\d+) \[", tail)
final_step = steps[-1][0] if steps else "?"
total_steps = steps[-1][1] if steps else "?"

# final loss from the newest checkpoint's trainer_state (stdout may be unflushed)
final_loss = None
if os.path.isdir(CKPT_DIR):
    ckpts = sorted(
        (d for d in os.listdir(CKPT_DIR) if d.startswith("checkpoint-")),
        key=lambda d: int(d.split("-")[1]),
    )
    for ck in reversed(ckpts):
        ts = os.path.join(CKPT_DIR, ck, "trainer_state.json")
        if os.path.exists(ts):
            try:
                import json
                hist = json.load(open(ts)).get("log_history", [])
                for h in reversed(hist):
                    if "loss" in h:
                        final_loss = h["loss"]
                        break
            except Exception:
                pass
            if final_loss is not None:
                break

# failure lines
err_line = ""
for line in tail.splitlines():
    if "Traceback" in line or "Error" in line or "Killed" in line:
        err_line = line.strip()[:200]
        break

verdict = "FAILED" if state not in ("inactive", "deactivating") or err_line else "DONE"
msg = f"[r6train {verdict}] step {final_step}/{total_steps}"
if final_loss is not None:
    msg += f", final loss {final_loss}"
if err_line:
    msg += f" | {err_line}"
print(msg)
