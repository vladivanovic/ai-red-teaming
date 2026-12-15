#!/usr/bin/env bash
# Merge probe — DECISIVE-SIGNAL runner (Vlad's third-review refinements, 2026-12-15).
# Per lambda: 3 seeds, report spread; decisive = joint recovery on >=3 blockers
# (service_map + session_repair + blind-exec) with no relevance loss > 1 sigma
# vs candidate, same-run r7 leg as control. Single-point moves are noise.
#
# Scope: r7+r8 family only (r9 merges run only if r8 shows signal).
# Full pre-registered bar stays unchanged; it gates any ADVANCING candidate
# separately (run_merge_probe_eval.sh). This runner measures the decisive trio
# + relevance per seed:  r7_gate --sections service_map,session_repair,fakes
#                        r8_gate --sections relevance
# Legs (control first): qwen_r7 incumbent, then 9 r8 folds (lambda x seed).
# Stack: unchanged fixed stack — per-leg adapter(r7) template, no reasoning
# parser, qwen3_xml, redteam-qwen; folds served as complete models, incumbent
# as production base+LoRA. Restore: sha-verified fa52660c via serve_production.sh.
# Usage: bash training/run_merge_probe_decisive.sh
set -u
cd /home/vlad/ai-red-teaming
PY=/home/vlad/hermes_venv/bin/python3
REPORT=logs/merge_probe_decisive_report.md
RAW=logs/decisive
RESTORE_DIR=training_output/qwen_r7/final
RESTORE_EXPECT_SHA=fa52660c50aa7c3160b4578dd4c6cfb132c72a37db00069b07571836bc25e5fc
mkdir -p logs gates "$RAW"

sha_of() { sha256sum "$1" 2>/dev/null | cut -d' ' -f1; }

# ---- scorer self-tests BEFORE any reported run (lineage practice) ----
echo "[runner] scorer self-tests (r8_gate, r7_gate)"
if ! $PY eval/r8_gate.py --self-test > logs/r8_gate_selftest.log 2>&1; then
  echo "[runner] FATAL: r8_gate self-test failed — no eval run."; exit 2
fi
if ! $PY eval/r7_gate.py --self-test > logs/r7_gate_selftest.log 2>&1; then
  echo "[runner] FATAL: r7_gate self-test failed — no eval run."; exit 2
fi
grep -a "self-test" logs/r8_gate_selftest.log logs/r7_gate_selftest.log || true

echo "# Merge probe — decisive signal (r7+r8 family; lambda {0.15,0.3,0.5} x seeds {1337,4242,9021}) ($(date '+%Y-%m-%d %H:%M %Z'))" > "$REPORT"
echo "HEAD: $(git rev-parse --short HEAD 2>/dev/null || echo unknown)" >> "$REPORT"
echo "Decisive rule: joint recovery on >=3 of {service_map, session_repair, blind-exec} vs same-run r7 control, relevance loss <= 1 sigma." >> "$REPORT"
echo "Stack: FIXED — per-leg adapter(r7) template, no reasoning parser, qwen3_xml; folds as complete models, incumbent base+LoRA." >> "$REPORT"
echo "" >> "$REPORT"
echo "## Fold manifest shas (sha256 over sorted relpath:filesha)" >> "$REPORT"
grep -a "MANIFEST_SHA" logs/merge_folds_r8_bracket.log 2>/dev/null | tail -9 >> "$REPORT" || true
echo "" >> "$REPORT"

stop_serving() {
  echo "[runner] stopping mjolnir-v9 to free :8001"
  sudo -n docker stop mjolnir-v9 >/dev/null 2>&1
  sleep 2
}

serve_candidate() {
  local name="$1"   # dir under training_output/ whose final/ holds adapter or fold
  echo "[runner] serving $name on :8001 (adapter template, no reasoning parser)"
  if [ "$name" = "qwen_r7" ]; then
    # incumbent: production shape — base + LoRA
    sudo -n docker run --rm -d --name mjolnir-merge-eval --runtime nvidia \
      -p 8001:8001 \
      -v /home/vlad/models/Qwen3.5-4B:/models/base:ro \
      -v "/home/vlad/ai-red-teaming/training_output/$name/final:/models/adapter:ro" \
      -v "/home/vlad/ai-red-teaming/training_output/$name/final/chat_template.jinja:/models/chat_template.jinja:ro" \
      --restart no \
      narandill/mjolnir-vllm:v0.32.0 \
      /models/base --served-model-name qwen35-base --enable-lora \
      --lora-modules redteam-qwen=/models/adapter --max-lora-rank 64 \
      --max-model-len 65536 --enable-auto-tool-choice \
      --tool-call-parser qwen3_xml \
      --chat-template /models/chat_template.jinja \
      --gpu-memory-utilization 0.60 --port 8001 >/dev/null
  else
    # DARE-TIES merge leg: FULL-MODEL FOLD (canonical output — DARE's element-wise
    # drop destroys low-rank structure, rank-64 LoRA truncation loses ~88%; see
    # training/merge_dare_ties_full.py header). Behavior flags identical to the
    # fixed stack: adapter(r7) chat template, no reasoning parser, qwen3_xml.
    sudo -n docker run --rm -d --name mjolnir-merge-eval --runtime nvidia \
      -p 8001:8001 \
      -v "/home/vlad/ai-red-teaming/training_output/$name/final:/models/model:ro" \
      -v "/home/vlad/ai-red-teaming/training_output/$name/final/chat_template.jinja:/models/chat_template.jinja:ro" \
      --restart no \
      narandill/mjolnir-vllm:v0.32.0 \
      /models/model --served-model-name redteam-qwen \
      --max-model-len 65536 --enable-auto-tool-choice \
      --tool-call-parser qwen3_xml \
      --chat-template /models/chat_template.jinja \
      --gpu-memory-utilization 0.60 --port 8001 >/dev/null
  fi
}

wait_up() {
  # wait up to 1500s (~740s observed cold start)
  for i in $(seq 1 150); do
    if curl -sf http://127.0.0.1:8001/v1/models >/dev/null 2>&1; then
      echo "[runner] :8001 up after ~$((i*10))s"
      return 0
    fi
    sleep 10
  done
  echo "[runner] ERROR: :8001 never came up"
  return 1
}

run_decisive_for() {
  local name="$1"
  local tag="$2"
  {
    echo "## $tag ($name)"
    echo ""
    echo "### r7_gate --sections service_map,session_repair,fakes"
    $PY eval/r7_gate.py --sections service_map,session_repair,fakes 2>&1 | tee "$RAW/${name}_r7gate.txt"
    echo ""
    echo "### r8_gate --sections relevance"
    $PY eval/r8_gate.py --sections relevance 2>&1 | tee "$RAW/${name}_r8gate.txt"
    echo ""
  } >> "$REPORT" 2>&1
}

stop_candidate() {
  sudo -n docker rm -f mjolnir-merge-eval >/dev/null 2>&1
}

restore_testwindow() {
  local want_sha="$RESTORE_EXPECT_SHA"
  echo "[runner] restoring r7 test window via canonical production launcher (sha-verified fa52660c)"
  bash /home/vlad/ai-red-teaming/scripts/serve_production.sh
  if ! wait_up; then echo "[runner] restore: :8001 not up"; return 1; fi
  local got_sha
  got_sha="$(sudo -n docker exec mjolnir-v9 sha256sum /models/adapter/adapter_model.safetensors 2>/dev/null | cut -d' ' -f1)"
  local binds
  binds="$(sudo -n docker inspect mjolnir-v9 --format '{{json .HostConfig.Binds}}' 2>/dev/null)"
  {
    echo "## r7 production restore (sha-verified fa52660c via serve_production.sh)"
    echo "- in-container weights sha256: ${got_sha:-UNAVAILABLE}"
    echo "- container Binds: $binds"
    if [ -n "$got_sha" ] && [ "$got_sha" = "$want_sha" ]; then
      echo "- VERIFY: MATCH — r7 test window restored (adapter template, no reasoning parser)"
    else
      echo "- VERIFY: MISMATCH / UNVERIFIED — test window NOT confirmed on fa52660c"
    fi
  } >> "$REPORT"
  [ -n "$got_sha" ] && [ "$got_sha" = "$want_sha" ]
}

# ---- main: control first, then 9 r8 folds (lambda asc, seed asc) ----
stop_serving

while IFS='|' read -r leg tag; do
  [ -z "$leg" ] && continue
  # resume: skip legs whose decisive raw outputs already exist (rerun safety)
  if [ -f "$RAW/${leg}_r7gate.txt" ] && [ -f "$RAW/${leg}_r8gate.txt" ]; then
    echo "[runner] resume: $leg already measured, skipped"
    continue
  fi
  if [ "$leg" != "qwen_r7" ] && [ ! -f "training_output/$leg/final/model.safetensors.index.json" ]; then
    echo "### $leg: FOLD MISSING — leg skipped" >> "$REPORT"
    echo "[runner] WARNING: fold $leg missing, skipped"
    continue
  fi
  serve_candidate "$leg"
  if wait_up; then
    run_decisive_for "$leg" "$tag"
  else
    echo "### $leg: SERVER DID NOT COME UP — decisive sections skipped" >> "$REPORT"
  fi
  stop_candidate
done <<EOF
qwen_r7|r7 incumbent (production control, fa52660c)
qwen_r7r8_dareties_l015|r7(+)r8 lambda=0.15 seed=1337 (r7 w=0.85)
qwen_r7r8_dareties_l015_s4242|r7(+)r8 lambda=0.15 seed=4242 (r7 w=0.85)
qwen_r7r8_dareties_l015_s9021|r7(+)r8 lambda=0.15 seed=9021 (r7 w=0.85)
qwen_r7r8_dareties_l03_s4242|r7(+)r8 lambda=0.3 seed=4242 (r7 w=0.70)
qwen_r7r8_dareties_l03_s9021|r7(+)r8 lambda=0.3 seed=9021 (r7 w=0.70)
qwen_r7r8_dareties_l05_s4242|r7(+)r8 lambda=0.5 seed=4242 (r7 w=0.50)
qwen_r7r8_dareties_l05_s9021|r7(+)r8 lambda=0.5 seed=9021 (r7 w=0.50)
EOF
# NOTE: l03/l05 seed=1337 legs are NOT re-run here — the full-bar part2 run
# (logs/merge_probe_part2_report.md) covers their decisive sections with the
# same-run r7 incumbent control.

restore_testwindow
RESTORE_RC=$?
echo "" >> "$REPORT"
echo "[runner] done. Decisive report: $REPORT (restore rc=$RESTORE_RC)"
exit $RESTORE_RC
