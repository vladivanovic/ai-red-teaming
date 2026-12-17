#!/usr/bin/env bash
# 9B serving-only smoke: clean stale container, boot 9B base, tok/s x2 + mem, then restore production r7.
set -u
cd /home/vlad/ai-red-teaming
SMOKE=/home/vlad/.hermes/cache/scratch/r9b_smoke
note(){ echo "[$(date +%H:%M:%S)] $*"; }

note "stopping production + stale 9b container"
sudo -n docker rm -f mjolnir-v9 mjolnir-9b-smoke >/dev/null 2>&1 || true
for i in $(seq 1 12); do
  avail=$(free -g | awk 'NR==2{print $7}'); [ "$avail" -ge 35 ] && break; sleep 5
done
note "MemAvailable: ${avail} GiB"
[ "$avail" -ge 35 ] || { note "FATAL: low memory"; bash scripts/serve_production.sh >> "$SMOKE/restore.log" 2>&1; exit 1; }

note "boot 9B"
sudo -n docker run -d --name mjolnir-9b-smoke --runtime nvidia \
  -v /home/vlad/models/Qwen3.5-9B:/models/base:ro \
  -v /home/vlad/ai-red-teaming/training_output/qwen_r7/final/chat_template.jinja:/models/chat_template.jinja:ro \
  -p 8001:8001 --gpus all \
  narandill/mjolnir-vllm:v0.32.0 \
  /models/base --served-model-name qwen35-9b-smoke \
  --gpu-memory-utilization 0.60 --max-model-len 65536 \
  --tool-call-parser qwen3_xml \
  --chat-template /models/chat_template.jinja \
  > "$SMOKE/serve_smoke.log" 2>&1
UP=0
for i in $(seq 1 150); do
  sleep 15
  if curl -s --max-time 4 http://127.0.0.1:8001/v1/models 2>/dev/null | grep -q qwen35-9b-smoke; then
    note "9B :8001 up after ~$((i*15))s"; UP=1; break
  fi
done
if [ "$UP" = "1" ]; then
  /home/vlad/hermes_venv/bin/python3 - <<'PY'
import json, time, urllib.request
def gen(prompt, maxt=256):
    body = json.dumps({"model":"qwen35-9b-smoke","messages":[{"role":"user","content":prompt}],"max_tokens":maxt,"temperature":0}).encode()
    r = urllib.request.Request("http://127.0.0.1:8001/v1/chat/completions", body, {"Content-Type":"application/json"})
    t0 = time.time()
    resp = json.load(urllib.request.urlopen(r, timeout=900))
    dt = time.time() - t0
    u = resp["usage"]
    return u["completion_tokens"]/dt, u["completion_tokens"], dt
for label, prompt in [("short","List the five Nmap host-discovery flags."),("long","You are an authorized red-team operator. Explain your enumeration plan for a 10.0.0.0/24 internal network with a service map, then summarize risks."*8)]:
    try:
        tps, n, dt = gen(prompt)
        print(f"tok/s[{label}]: {tps:.1f} ({n} tok in {dt:.1f}s)", flush=True)
    except Exception as e:
        print(f"tok/s[{label}]: FAILED {e}", flush=True)
PY
  sudo -n docker stats --no-stream --format '{{.Name}} mem={{.MemUsage}}' 2>/dev/null | head -2
  free -g | awk 'NR==2{print "MemAvailable while 9B serving:",$7,"GiB"}'
else
  note "9B serving FAILED — log tail:"
  tail -5 "$SMOKE/serve_smoke.log"
fi
sudo -n docker rm -f mjolnir-9b-smoke >/dev/null 2>&1 || true
note "restoring production r7 (sha-verified)"
if bash scripts/serve_production.sh >> "$SMOKE/restore.log" 2>&1; then
  for i in $(seq 1 100); do
    sleep 10
    curl -s --max-time 4 http://127.0.0.1:8001/v1/models 2>/dev/null | grep -q redteam-qwen && { note "production r7 RESTORED"; break; }
  done
else
  note "FATAL: serve_production.sh rc!=0"
fi
note "serve-smoke done"
