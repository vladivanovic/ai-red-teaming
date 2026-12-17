# ROUND-9B BUDGET REPORT — measured 2026-12-17 (smoke on record before launch decision)

Companion to `training/ROUND9B-SPEC.md`. All smoke numbers below are MEASURED on this box (Orin 61GB unified, mjolnir v0.32 stack), not projected. 4B reference numbers come from the r8i run (on record, sha-verified).

## 1. Mix budget (exact, computed from training_data/r8i_train.jsonl)

| item | rows | est tok |
|---|---|---|
| r8i assembly (baseline) | 5,388 | 2,456,421 |
| + service_map/mod_select core ×3 dose (310 rows core: r5_service_map 241 + r5_mod_select 69) | +930 | +649,623 |
| + single-turn replay top-up | **+0 — VACUOUS**: all 942 r7_train ≤3-msg rows are already in the r8i base (100% row_key overlap, builder-verified 2026-12-17); there is nothing left to take |
| **r9b total (builder-exact)** | **6,318** | **~3,106,000** (471,000 assistant-token loss surface) |

- service-map-adjacent share after dose: **17.7% of assistant tokens, builder-measured** (was 29.1% projected on full-row weights — the dose rows are short-argument rows, +86,652 asst-tok for 930 copies). Well under the 30% line. Caps builder-measured: corrective 13.2% · severity 2.4% · relevance 0.0% · attack 0.0%.
- Exposures per core wall row: 2 epochs × 4 copies = **8** (r8i gave 2; the r8i NO-GO priced the 10%-share dose at 1/20).
- Caps enforced by builder (Vlad's numbers): corrective ≤30% · relevance ≤10% · severity ≤3% · attack ≤8%. Wall audit 0 fails.

## 2. Training feasibility — MEASURED at smoke (2026-12-17, one serving-down window)

- Steps @2 epochs: **1,580 builder-exact** (6,318 rows × 2 ÷ grad-accum 8; top-up vacuous, see §1).
- **s/it @ 9B: 53.35 s/it measured 8-step avg (settles ~45 s/it mid-run)** — 4B measured: 28.5 s/it (374 tok/s, 10.6 h for 2 epochs). Scale factor **1.87×**, better than the 2.2× projection.
- **Wall-time @2 epochs: 1,580 × 53.35 s ≈ 23.4 h worst-case; ~19.7 h at the settled 45 s/it** (budget at 23.4 h).
- **Peak memory: PASS — smoke ran under the 35 GiB MemAvailable guard** (9B weights 18.2GB + grads/optimizer fit; guard unchanged: MemAvailable ≥ 35 GiB, mjolnir stopped during train windows).
- **Adapter tensors @ 9B: 400 tensors / 144 linear_attn (trainer check PASS)** — same module inventory as 4B, matrices scaled to hidden 4096; 80.2M trainable LoRA params (0.845%).
- Guard unchanged: MemAvailable ≥ 35 GiB (vLLM holds ~37 GiB; OOM at step 42 otherwise — r8 lesson).

## 3. Serving feasibility — MEASURED at smoke

- Weights: ~18.2GB bf16 (vs 7.7GB @4B). KV per 64K seq: ~2.1GB unchanged (8 full-attn layers, same head layout). util 0.6 × 61GB = 36.6GB budget → ~8 concurrent 64K reqs (vs ~13); meta-bot concurrency 1–2 → no practical cap change.
- **Boot to :8001 healthy: 660 s measured (~11 min) — PASS** (4B reference ~13.5 min). CORRECTION 2026-12-17: the earlier "BLOCKED, 4/4 wedge" verdict was an artifact of the smoke script mapping `-p 8001:8001` without `--port 8001` — vLLM bound :8000 inside the container while probes hit dead :8001 (`serve_production.sh` passes `--port`, hence the 4B "worked"); mjolnir's uvicorn log config also filters the bind banner. Root cause verified in-container (netns `LISTEN 0.0.0.0:8000`, `/health` 200 in 4 ms, generation OK). No image-side fix needed; mjolnir v0.32.0 serves the 9B.
- **tok/s single-stream MEASURED (serving-only smoke, 2026-12-17): 9.7 short / 9.6 long** (256 tok each, ~26.5 s/gen, temp 0). The 2.5–3 tok/s projection was wrong (bad 4B single-stream basis). ~9.6 tok/s streaming is fully usable for a meta-bot.
- **Host MemAvailable while 9B SERVES: 23 GiB** (container 34.75 GiB / 61.34 GiB, util 0.60, KV allocated under real generation). Below the 35 GiB train guard → serving and training remain mutually exclusive windows (r8 convention: mjolnir stopped during train windows). Eval legs serve the trained adapter, so this costs nothing: train (no serving) → eval (serving up).

## 4. Round-9B total cost

| phase | cost |
|---|---|
| base download (ModelScope, sha-verified) | ~19.3GB, ~70 min actual — **HF CDN blocked by the box's Cisco SWG** (resolve → block.sse.cisco.com); ModelScope is the only route; proxy caps ~4.5MB/s aggregate regardless of connection count (measured: 6-way ranged 2–10MB/s with unreliable Range support → full-file ×4 parallel chosen; sha256 vs HF LFS oids is the integrity gate) |
| smoke (this report) | one serving-down window ~45–70 min (actual: two windows, 13:34–14:41 + 14:16–14:44 — see §3a) |
| training @2 epochs | **~23.4 h** (53.35 s/it × 1,580; ~19.7 h at settled 45 s/it) |
| ~~image prerequisite~~ | **RESOLVED — mjolnir v0.32.0 serves the 9B** (root cause was the smoke script's missing `--port 8001`; boot 660 s, tok/s 9.6–9.7, §3) |
| eval: candidate + blend legs (B0 on record) | ~6 h serving-down |
| verdict + restore | ~30 min |
| **total serving-down** | ~30 h worst case (train + eval windows, precedented) |

Disk: 283GB free − 19.3GB base − ~1GB adapters = ~263GB remaining. No disk risk.

## 5. Raw smoke evidence

- `~/.hermes/cache/scratch/r9b_smoke/train_smoke.log` (s/it, loss steps, adapter build)
- `~/.hermes/cache/scratch/r9b_smoke/serve_smoke.log` + `serve_run.log` + `serve_run2.log` (9B boots ×4, wedge reproductions)
- `~/.hermes/cache/scratch/r9b_smoke/restore.log` + `r9b_restore_final.log` (production restores)
- repo copies of the smoke runners: `eval/r9b_smoke.sh` (train+serving), `eval/r9b_serve_smoke.sh` (serving-only)
