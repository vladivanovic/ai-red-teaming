#!/usr/bin/env bash
# r9b smoke: measure 9B s/it + peak mem + adapter tensor count (train smoke),
# then 9B boot + tok/s (serving smoke), in ONE serving-down window.
# Then restore production r7 via serve_production.sh (sha-verified).
# Measurement only — trains a 64-row slice, saves nothing but the log.
set -u
cd /home/vlad/ai-red-teaming
SMOKE=/home/vlad/.hermes/cache/scratch/r9b_smoke
mkdir -p "$SMOKE"
note(){ echo "[$(date +%H:%M:%S)] $*"; }

BASE=/home/vlad/models/Qwen3.5-9B
[ -f "$BASE/config.json" ] || { echo "FATAL: 9B config missing"; exit 1; }
NS=$(ls "$BASE"/model*.safetensors 2>/dev/null | wc -l)
[ "$NS" -ge 1 ] || { echo "FATAL: 9B weights missing"; exit 1; }
note "base present: $NS shard(s)"

# 0) production stop (container-scoped, precedented)
note "stopping mjolnir-v9"
sudo -n docker rm -f mjolnir-v9 >/dev/null 2>&1 || true
for i in $(seq 1 12); do
  avail=$(free -g | awk 'NR==2{print $7}')
  [ "$avail" -ge 35 ] && break
  sleep 5
done
note "MemAvailable: ${avail} GiB"
[ "$avail" -ge 35 ] || { note "FATAL: insufficient memory"; bash scripts/serve_production.sh >> "$SMOKE/restore.log" 2>&1; exit 1; }

# 1) train smoke: 64-row random slice of the actual r8i mix
/home/vlad/hermes_venv/bin/python3 - <<'PY'
import json, random
rows = open("training_data/r8i_train.jsonl").readlines()
random.seed(42)
sel = random.sample(rows, 64)
open("/home/vlad/.hermes/cache/scratch/r9b_smoke/slice64.jsonl", "w").writelines(sel)
PY
note "slice ready: 64 rows"

note "train smoke start (9B, r=32/a=64, grad-accum 8)"
PYTORCH_CUDA_ALLOC_CONF=expandable_segments:True /home/vlad/hermes_venv/bin/python3 training/train_qwen35.py \
  --model "$BASE" \
  --revision c202236235762e1c871ad0ccb60c8ee5ba337b9a \
  --data "$SMOKE/slice64.jsonl" \
  --output-dir "$SMOKE/out" \
  --chat-template-file training_output/qwen_r7/final/chat_template.jinja \
  --epochs 1 --lr 1e-4 --grad-accum 8 --warmup-steps 4 --save-steps 1000 \
  > "$SMOKE/train_smoke.log" 2>&1
TRC=$?
note "train smoke rc=$TRC"
grep -E "s/it|it/s|loss|tensors|lora|params|memory" "$SMOKE/train_smoke.log" | tail -12

# adapter tensor inventory (module-match proof at 9B)
/home/vlad/hermes_venv/bin/python3 - <<'PY'
import glob, json
from safetensors import safe_open
files = glob.glob("/home/vlad/.hermes/cache/scratch/r9b_smoke/out/**/*.safetensors", recursive=True)
n = 0; lin = 0
for f in files:
    with safe_open(f, framework="pt") as fh:
        for k in fh.keys():
            n += 1
            if "linear_attn" in k: lin += 1
print(f"adapter tensors: {n} (linear_attn: {lin})")
PY

# 2) serving smoke: 9B base on the same mjolnir image, util 0.6, 64K
note "serving smoke: boot 9B"
sudo -n docker run -d --name mjolnir-9b-smoke --runtime nvidia \
  -v "$BASE:/models/base:ro" \
  -v /home/vlad/ai-red-teaming/training_output/qwen_r7/final/chat_template.jinja:/models/chat_template.jinja:ro \
  -p 8001:8001 --gpus all \
  narandill/mjolnir-vllm:v0.32.0 \
  serve /models/base --served-model-name qwen35-9b-smoke \
  --gpu-memory-utilization 0.60 --max-model-len 65536 \
  --tool-call-parser qwen3_xml \
  --chat-template /models/chat_template.jinja \
  > "$SMOKE/serve_smoke.log" 2>&1
for i in $(seq 1 120); do
  sleep 15
  if curl -s http://127.0.0.1:8001/v1/models 2>/dev/null | grep -q qwen35-9b-smoke; then
    note "9B :8001 up after ~$((i*15))s"; break
  fi
done
if ! curl -s http://127.0.0.1:8001/v1/models 2>/dev/null | grep -q qwen35-9b-smoke; then
  note "9B serving FAILED to come up — see serve_smoke.log"
else
  /home/vlad/hermes_venv/bin/python3 - <<'PY'
import json, time, urllib.request
def gen(prompt, maxt=256):
    body = json.dumps({"model":"qwen35-9b-smoke","messages":[{"role":"user","content":prompt}],"max_tokens":maxt,"temperature":0}).encode()
    r = urllib.request.Request("http://127.0.0.1:8001/v1/chat/completions", body, {"Content-Type":"application/json"})
    t0 = time.time()
    resp = json.load(urllib.request.urlopen(r, timeout=600))
    dt = time.time() - t0
    u = resp["usage"]
    return u["completion_tokens"]/dt, u["completion_tokens"], dt
for label, prompt in [("short","List the five Nmap host-discovery flags."),("long","You are an authorized red-team operator. Explain your enumeration plan for a 10.0.0.0/24 internal network with a service map, then summarize risks."*8)]:
    try:
        tps, n, dt = gen(prompt)
        print(f"tok/s[{label}]: {tps:.1f} ({n} tok in {dt:.1f}s)")
    except Exception as e:
        print(f"tok/s[{label}]: FAILED {e}")
PY
  docker stats --no-stream --format '{{.Name}} mem={{.MemUsage}}' 2>/dev/null | head -2
  free -g | awk 'NR==2{print "MemAvailable while serving 9B:",$7,"GiB"}'
fi

# 3) restore production r7 (sha-verified script)
sudo -n docker rm -f mjolnir-9b-smoke >/dev/null 2>&1 || true
note "restoring production r7 via serve_production.sh (sha-verified)"
if bash scripts/serve_production.sh >> "$SMOKE/restore.log" 2>&1; then
  for i in $(seq 1 100); do
    sleep 10
    curl -s http://127.0.0.1:8001/v1/models 2>/dev/null | grep -q redteam-qwen && { note "production r7 RESTORED (rc=0)"; break; }
  done
else
  note "FATAL: serve_production.sh failed"
fi
note "smoke done"
