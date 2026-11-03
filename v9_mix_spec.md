# v9 Training Mix — Qwen3.5-4B for the Metasploit MCP red-team agent

**Status: SPEC (pre-flight).** Base model + dataset downloaded and verified; data prep and
trainer scripts are the next artifacts. Commit before the run so the spec is versioned.

## Base model

- `Qwen/Qwen3.5-4B` — Apache-2.0, **262,144 native context** (extensible to 1M)
- Local: `/home/vlad/models/Qwen3.5-4B` (8.8 GB, 2 safetensors shards)
- Revision pin: to be recorded at trainer launch (HF `main` sha was `851bf6e806ef` on 2026-10-28)
- Architecture: `qwen3_5` — **hybrid**: gated linear attention with full attention every 4th
  layer, head_dim 256, hidden 2560, vision-capable. `transformers 5.17` trains it;
  **vLLM 0.32 serves it** (our local 0.28 does NOT — serving moves to the Mjolnir image or
  vLLM ≥0.32, see SERVING section in README.md).

## Method

- **LoRA r=32, bf16** (no QLoRA at 4B), ~61M trainable params, plain transformers + PEFT
- Stack: `hermes_venv` — transformers 5.17, TRL 1.15 (SFTTrainer), PEFT 0.21.2, torch
  2.14.1+cu132, Liger fused CE (required for ≥16K rows)
- LR 1e-4, 2 epochs, warmup 15 steps; bs 1×ga4 on long rows, packing at 16–17K for short rows
- Checkpoints every 80 steps, keep 3, TRL auto-resume from last checkpoint

## Data mix (target ~10–14M training tokens, 2 epochs)

| # | Source | Rows | Purpose | Lengths |
|---|--------|------|---------|---------|
| 1 | `nvidia/Nemotron-SFT-Agentic-v4` → `tool_calling` subset | 15–20K sampled from 549,707 | The core gap: act → **tool result** → continue. OpenAI messages+tools format = the serving path | 1–40K chars (p50 2.9K, p99 40K) |
| 2 | v8 core rows (gen_data_v7/v8) re-rendered for Qwen | ~86–150 | Real Hermes prompt (verbatim from request dumps) + 49-tool wall + exchanges — the exact serving shape | 8.3–9.1K → 24–32K ladder |
| 3 | Replay: priority modules (paraphrase explosion) | ~2K | Module selection + canonical calls | short |
| 4 | Replay: small-talk + no-task rows | ~500 | Greeting → plain reply, zero tool calls | short |
| 5 | Replay: fake-module discrimination (neg + real-pos) | ~300 | Rejection template + correct call | short |
| 6 | `knowledge_agent` subset (optional) | 1–2K | Policy-doc-conditioned tool use | medium |

**Sampling/filter spec for (1):** rows must have ≥1 `tool` role message (a real tool result the
assistant continues after), total ≤32K tokens after Qwen rendering, dedup by `uuid`, weight the
sample toward depth ≥2 (multi-tool loops) and toward rows with substantial tool-result content.
Renders through Qwen's own chat template **with tools passed** (matches serving).

## Length ladder rationale

Measured v6d envelope (Nemotron): competent 2.5–16.9K (trained max = data max), degraded ≥18K.
Lesson applied: **train every length the model will serve.** Hermes session lifecycle:
start ~7K → grow → compact at ~32K back to ~13K. Hence the ladder covers 9–32K; 64K itself is
not trained (one call at 64K triggers compaction; 4B attention at 64K is weak regardless).

## Eval gates (before serving swap)

1. Held-out 1% of tool_calling: loss + emitted-call format validity (parse + tool names exist)
2. 4-test battery (greeting / recon→portscan w/ options / session-fact hashdump / fake-module
   rejection) at the real prompt shape
3. **Long-context ladder probe at 16K / 24K / 32K** — the gate v6d failed
4. Live: msfmcpd → msfrpcd, lab target 192.168.128.224 ONLY, fresh Discord thread

## Serving

- vLLM 0.32 via the Mjolnir image (`narandill/mjolnir-vllm:v0.32.0`) or equivalent vLLM ≥0.32 —
  qwen3_5 family is registered; our local vLLM 0.28 cannot serve this arch
- LoRA: stock `--enable-lora --lora-modules` (no custom parser port needed — Qwen parsers are
  built into vLLM)
- Toolset discipline: main bot full prompt; `vlad-redteam` profile bot MCP-only (~6.7K prompt)

## Measured reference points (Nemotron v6d, for comparison)

- Competent window 2.5–16.9K; degraded ≥18K (plaintext fallback, wrong modules, confab reports)
- Poisoned-history spiral: failed turns in a thread's context get imitated — fresh threads only
- Orin training throughput: ~142 tok/s (4B LoRA, bs-equivalent normalized)
