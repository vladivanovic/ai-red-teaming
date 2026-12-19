#!/bin/bash
# Leg B v2: r7 + proxy through the re-specified instrument (gate3_v2, a823a40
# semantics + DB-metadata evidence). Serving is NOT touched: r7 must already
# be up on :8001 (restore point from the 2026-12-19 leg B run).
set -uo pipefail
cd /home/vlad/ai-red-teaming
log(){ date +"%H:%M:%S $*"; }

log "leg B v2 start. HEAD $(git rev-parse --short HEAD) branch $(git rev-parse --abbrev-ref HEAD)"

# serving must already be r7 on :8001 — fail fast, no re-serve
# (probe: /v1/models uses "id", not "model"; adapter must be redteam-qwen)
if ! curl -s --max-time 5 http://127.0.0.1:8001/v1/models | grep -q redteam-qwen; then
  log "FATAL: :8001 not serving the r7 adapter (redteam-qwen)"; exit 2
fi
log "serving mount verified: redteam-qwen adapter on qwen35-base"

# fresh debug trace — the gate writes trace records ONLY while the touch
# file exists (env var alone enables stderr lines only), so TOUCH it and
# truncate the log; never rm (that silently kills the trace).
touch /tmp/msf_gate_debug
: > /tmp/msf_gate_debug.log 2>/dev/null || true

log "running gate3_v2 through the stack"
timeout 5400 /home/vlad/hermes_venv/bin/python3 eval/gate3_v2.py \
  > logs/eval_r7v2_legb_gate.log 2>&1
rc=$?
log "gate3_v2 rc=$rc"
tail -20 logs/eval_r7v2_legb_gate.log
log "leg B v2 done"
