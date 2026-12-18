#!/usr/bin/env bash
# B0: instrument check (short) then new-probe baseline on the live r7 window.
set -u
cd /home/vlad/ai-red-teaming
PY=/home/vlad/hermes_venv/bin/python3
echo "=== B0b instrument check ==="
$PY eval/r8_b0b_instrument_check.py || echo "B0b exited nonzero"
echo "=== r8 new-probe baseline ==="
$PY eval/r8_gate.py --sections relevance,narration,foreign_claim,loop_escape \
  --base-url http://127.0.0.1:8001/v1 --model redteam-qwen --probe-reps 5
echo "B0 DONE"
