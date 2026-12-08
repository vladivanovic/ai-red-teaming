#!/usr/bin/env python3
"""r5train.service watcher: silent while active, pings once when done.

Prints a one-line status ONLY when the unit stops being active (or fails).
Empty stdout on every tick while training runs => cron sends nothing.
"""
import subprocess
import sys
import time
import re
import os

LOG = "/home/vlad/ai-red-teaming/logs/r5_train_lora.log"
CKPT_DIR = "/home/vlad/ai-red-teaming/training_output/qwen_r5"

state = subprocess.run(
    ["systemctl", "--user", "is-active", "r5train"],
    capture_output=True, text=True,
).stdout.strip()

if state == "active":
    sys.exit(0)  # still training: no output, cron stays silent

# --- training ended: build the ping ---
tail = ""
if os.path.exists(LOG):
    with open(LOG, "rb") as f:
        tail = f.read()[-4000:].decode("utf-8", "replace")
# flush-buffered loss history from the tail of the log
losses = re.findall(r"'loss': ([0-9.]+)", tail)
loss_str = f"first {losses[0]} -> last {losses[-1]}" if losses else "n/a"

done_marker = os.path.exists(os.path.join(CKPT_DIR, "final"))
step_m = re.findall(r"(\d+)/2312", tail)
step_str = f"{step_m[-1]}/2312" if step_m else "?"

print(
    f"r5train.service is '{state}'. steps {step_str}, loss {loss_str}, "
    f"final/ dir: {'YES' if done_marker else 'NO'}. Log: {LOG}. "
    "Next: build the three eval candidates (r5 alone / 70-30 r5*sharpen2 / "
    "shipped r4 blend) and run gates."
)
