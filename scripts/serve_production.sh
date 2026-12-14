#!/usr/bin/env bash
# PRODUCTION launcher — redteam profile serving stack (swap 2026-12-15).
#
# Serves: Qwen3.5-4B base + LoRA qwen_r7/final (sha256 prefix fa52660c) + the
# ADAPTER's chat_template.jinja. No --reasoning-parser (fine-tune was trained
# without one; parser mangles emission). Tool parser: qwen3_xml. Served name:
# redteam-qwen (LoRA; qwen35-base remains structurally listed by vLLM but is
# unused by the bot). Agent-side shim: msfmcpd_gated.sh — THE ADAPTER IS NEVER
# SERVED WITHOUT THE SHIM (shim is agent-side, see SWAP-NOTE.md).
#
# Durable: container mjolnir-v9 runs --restart unless-stopped (survives reboots).
# Any restart or restore comes back HERE. No path back to blend / base-template
# except the explicit rollback documented in SWAP-NOTE.md.
#
# Usage: bash scripts/serve_production.sh
set -euo pipefail
ADAPTER=/home/vlad/ai-red-teaming/training_output/qwen_r7/final
EXPECT_SHA=fa52660c
IMAGE=narandill/mjolnir-vllm:v0.32.0

[ -d "$ADAPTER" ] || { echo "FATAL: adapter dir missing: $ADAPTER"; exit 1; }
[ -f "$ADAPTER/adapter_model.safetensors" ] || { echo "FATAL: adapter_model.safetensors missing"; exit 1; }
[ -f "$ADAPTER/chat_template.jinja" ] || { echo "FATAL: adapter chat_template.jinja missing"; exit 1; }
GOT=$(sha256sum "$ADAPTER/adapter_model.safetensors" | cut -c1-8)
[ "$GOT" = "$EXPECT_SHA" ] || { echo "FATAL: adapter sha $GOT != expected $EXPECT_SHA (wrong or corrupted adapter)"; exit 1; }

sudo -n docker rm -f mjolnir-v9 2>/dev/null || true
sudo -n docker run -d --name mjolnir-v9 --runtime nvidia \
  -p 8001:8001 \
  -v /home/vlad/models/Qwen3.5-4B:/models/base:ro \
  -v "$ADAPTER:/models/adapter:ro" \
  -v "$ADAPTER/chat_template.jinja:/models/chat_template.jinja:ro" \
  --restart unless-stopped \
  "$IMAGE" \
  /models/base --served-model-name qwen35-base --enable-lora \
  --lora-modules redteam-qwen=/models/adapter --max-lora-rank 64 \
  --max-model-len 65536 --enable-auto-tool-choice \
  --tool-call-parser qwen3_xml \
  --chat-template /models/chat_template.jinja \
  --gpu-memory-utilization 0.60 --port 8001

echo "[serve_production] container mjolnir-v9 recreating (unless-stopped); :8001 up in ~10-13 min"
