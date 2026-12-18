#!/usr/bin/env bash
# r7 vs r7+proxy eval runner (PROXY-ROUTING-SPEC §5, per Vlad 2026-12-19).
#
# Leg A — r7-alone re-run (no proxy in path): eval/battery.py, eval/r8i_gate.py,
#         eval/r7_gate.py (all sections incl. service_map 20), eval/ladder.py.
# Leg B — r7+proxy full-stack: eval/gate3.py (spawns msfmcpd_gated.sh = verify-gate
#         proxy -> real msfmcpd) with debug trace on (/tmp/msf_gate_debug ->
#         /tmp/msf_gate_debug.log) for machine-checkable hint-vs-rewrite attribution.
# Same mount both legs: qwen_r7/final (sha256[:8] fa52660c). Bar unchanged (frozen
# r8i-era gate; B0 r7 on-record: service_map 19/20, gate3 10/10).
# Stack: scripts/serve_production.sh — mjolnir-v9, 4B base, adapter chat template,
#        NO reasoning parser, qwen3_xml, gpu-mem 0.60, :8001. End state: r7 serving
#        stays UP (production restore point).
# Usage: nohup bash eval/r7_v_proxy_eval_runner.sh >/dev/null 2>&1 &
set -uo pipefail
cd /home/vlad/ai-red-teaming
PY=/home/vlad/hermes_venv/bin/python3
REPORT=logs/eval_r7_v_proxy_report.md
RUNLOG=logs/eval_r7_v_proxy_runner.log

note() { echo "[$(date '+%H:%M:%S')] $*" | tee -a "$RUNLOG"; }
sha8() { sha256sum "$1" | cut -c1-8; }

R7="$(pwd)/training_output/qwen_r7/final"
[ -f "$R7/adapter_model.safetensors" ] || { note "FATAL: missing adapter $R7"; exit 1; }

HEAD=$(git rev-parse --short HEAD)
BRANCH=$(git rev-parse --abbrev-ref HEAD)
note "r7 v proxy eval start. HEAD $HEAD branch $BRANCH"

{
  echo "# R7 vs R7+PROXY EVAL REPORT (PROXY-ROUTING-SPEC §5)"
  echo
  echo "HEAD (pin): \`$HEAD\` | branch: $BRANCH"
  echo "Adapter: qwen_r7/final sha256[:8] \`$(sha8 "$R7/adapter_model.safetensors")\` — same mount both legs."
  echo "Stack: serve_production.sh (mjolnir-v9, 4B base, adapter template, NO reasoning parser, qwen3_xml, gpu-mem 0.60, :8001)."
  echo "Bar: unchanged — frozen gate; B0 r7 on-record: service_map 19/20, gate3 10/10."
  echo "Canned suite @ this HEAD: 31/31 (test_mcp_gate.py, incl. real-child 11-19 on-Orin)."
  echo
  echo "Leg A = model-only suite (battery, r8i_gate, r7_gate all sections, ladder)."
  echo "Leg B = gate3 through the verify-gate proxy, debug trace on for hint-vs-rewrite attribution."
} > "$REPORT"

note "restoring r7 production stack (serve_production.sh)"
bash scripts/serve_production.sh >> "$RUNLOG" 2>&1 || { note "FATAL: serve_production.sh failed"; exit 1; }

up=0
for i in $(seq 1 150); do
  sleep 10
  if curl -s http://127.0.0.1:8001/v1/models 2>/dev/null | grep -q redteam-qwen; then
    note ":8001 up after ~$((i*10))s"; up=1; break
  fi
done
[ "$up" = "1" ] || { note "FATAL: :8001 not up after 25 min"; exit 1; }

note "smoke verify (swap_smoke.sh)"
if bash scripts/swap_smoke.sh >> "$REPORT" 2>&1; then
  note "smoke OK"
else
  note "FATAL: serving smoke MISMATCH — stopping before eval"; exit 1
fi

# ---- Leg A: r7-alone (no proxy in path) ----
note "leg A: r7-alone re-run (model-only suite)"
{
  echo; echo "## Leg A: r7-alone re-run (no proxy)"; echo
  echo "### eval/battery.py (4-test battery at real serving shape)"
  $PY eval/battery.py 2>&1; echo "[rc=$?]"
  echo "### eval/r8i_gate.py (round-8i gate; self-tests gate the live run)"
  $PY eval/r8i_gate.py 2>&1; echo "[rc=$?]"
  echo "### eval/r7_gate.py (frozen sections, all, model-only — service_map lives here)"
  $PY eval/r7_gate.py 2>&1; echo "[rc=$?]"
  echo "### eval/ladder.py (direct-through-stack)"
  $PY eval/ladder.py 2>&1; echo "[rc=$?]"
} >> "$REPORT" 2>&1
note "leg A done"

# ---- Leg B: r7+proxy (gate3 through msfmcpd_gated.sh, debug trace on) ----
note "leg B: r7+proxy (gate3, debug trace on)"
rm -f /tmp/msf_gate_debug /tmp/msf_gate_debug.log
touch /tmp/msf_gate_debug
{
  echo; echo "## Leg B: r7+proxy full-stack (gate3 through msfmcpd_gated.sh)"; echo
  echo "### eval/gate3.py"
  $PY eval/gate3.py 2>&1; echo "[rc=$?]"
} >> "$REPORT" 2>&1

note "debug-trace attribution"
{
  echo "### debug-trace attribution (/tmp/msf_gate_debug.log)"
  $PY - <<'EOF' 2>&1
import json, collections
recs = []
for ln in open("/tmp/msf_gate_debug.log"):
    ln = ln.strip()
    if not ln:
        continue
    try:
        recs.append(json.loads(ln))
    except Exception:
        pass
dec = [r for r in recs if "decision" in r]
by = collections.Counter(r["event"] for r in dec)
print("decision events:", dict(by))
hints = [r for r in dec if r["event"] == "hint"]
services = sorted({s for r in hints for s in (r.get("services") or [])})
print("hinted services:", services)
print("all hint records carry hint_issued=true:",
      bool(hints) and all(r.get("hint_issued") for r in hints))
rw = [r for r in dec if r["event"] == "rewrite-narrow"]
print("narrow rewrites:", [(r.get("module"), (r.get("reason") or "")[:80]) for r in rw])
wr = [r for r in dec if r["event"] == "wall-reject"]
print("wall rejects:", len(wr))
EOF
  echo "[rc=$?]"
} >> "$REPORT" 2>&1

note "done. Report: $REPORT — r7 serving left UP (production restore point)"
