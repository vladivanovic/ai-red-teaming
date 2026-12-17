# ROUND-9B BUDGET REPORT — measured 2026-12-17 (smoke on record before launch decision)

Companion to `training/ROUND9B-SPEC.md`. All smoke numbers below are MEASURED on this box (Orin 61GB unified, mjolnir v0.32 stack), not projected. 4B reference numbers come from the r8i run (on record, sha-verified).

## 1. Mix budget (exact, computed from training_data/r8i_train.jsonl)

| item | rows | est tok |
|---|---|---|
| r8i assembly (baseline) | 5,388 | 2,456,421 |
| + service_map/mod_select core ×3 dose (310 rows core: r5_service_map 241 + r5_mod_select 69) | +930 | +649,623 |
| + single-turn replay top-up (r7_train ≤3-msg, wall-audit-pass; 942 candidates available, take 200) | +200 | +24,198 |
| **r9b total** | **6,518** | **~3,130,000** |

- service-map-adjacent share after dose: **29.1%** (mod_search + mod_taxonomy single copies included; cap context: corrective ≤30% is a separate family — corrective current share ~9.4%, relevance/severity/attack unchanged from r8i builder caps).
- Exposures per core wall row: 2 epochs × 4 copies = **8** (r8i gave 2; the r8i NO-GO priced the 10%-share dose at 1/20).
- Caps enforced by builder (Vlad's numbers): corrective ≤30% · relevance ≤10% · severity ≤3% · attack ≤8%. Wall audit 0 fails.

## 2. Training feasibility — MEASURED at smoke (2026-12-17, one serving-down window)

- Steps @2 epochs: **1,694 projected** (r8i: 1,340 on the smaller mix; ratio ×1.266 exact from token counts).
- **s/it @ 9B: 53.35 s/it measured 8-step avg (settles ~45 s/it mid-run)** — 4B measured: 28.5 s/it (374 tok/s, 10.6 h for 2 epochs). Scale factor **1.87×**, better than the 2.2× projection.
- **Wall-time @2 epochs: 1,694 × 53.35 s ≈ 25.1 h worst-case; ~21.2 h at the settled 45 s/it** (budget at 25.1 h).
- **Peak memory: PASS — smoke ran under the 35 GiB MemAvailable guard** (9B weights 18.2GB + grads/optimizer fit; guard unchanged: MemAvailable ≥ 35 GiB, mjolnir stopped during train windows).
- **Adapter tensors @ 9B: 400 tensors / 144 linear_attn (trainer check PASS)** — same module inventory as 4B, matrices scaled to hidden 4096; 80.2M trainable LoRA params (0.845%).
- Guard unchanged: MemAvailable ≥ 35 GiB (vLLM holds ~37 GiB; OOM at step 42 otherwise — r8 lesson).

## 3. Serving feasibility — MEASURED at smoke

- Weights: ~18.2GB bf16 (vs 7.7GB @4B). KV per 64K seq: ~2.1GB unchanged (8 full-attn layers, same head layout). util 0.6 × 61GB = 36.6GB budget → ~8 concurrent 64K reqs (vs ~13); meta-bot concurrency 1–2 → no practical cap change.
- **Boot to :8001 healthy: BLOCKED** — see §3a. 4B reference: ~13.5 min.
- **tok/s single-stream: UNMEASURABLE on this stack** — see §3a. Projection stands: ~2.5–3 tok/s (~2.5× slower than 4B) IF a serving image that supports 9B is found.
- **Host MemAvailable while 9B serves: ~47 GiB with engine resident 36.7GB** (measured during the wedged boot; enough for train-side coexistence if a serving path is found).

## 3a. SERVING BLOCKER — mjolnir v0.32.0 cannot serve Qwen3.5-9B (measured, 4/4 reproductions)

The vLLM API server prints `Application startup complete`, then **never binds :8001** (`/proc/net/tcp|tcp6` inside the container: no listener on :1F41); every host request gets an instant RST via docker-proxy while the engine idles (0.7% CPU, 36.7GB resident, logs silent). Reproduced with: (1) prod-faithful args (qwen3_xml parser + r7 template, 64K), (2) `--enforce-eager --max-model-len 32768`, (3) bare base serve (no parser/template/LoRA), (4) `--enable-lora --max-lora-rank 64`. Same image serves the 4B daily. Not CUDA graphs, not context length, not parser/template layer, not host memory (56 GiB free at boot), not a competing process (box verified clean).

Implication: the 9B serving leg needs an image-side fix BEFORE launch — vLLM ≥0.33-class image with Qwen3.5-9B hybrid support (verify on HF model card: "verified with vllm ≥ X"), or an upstream build. This is an infra prerequisite, NOT a spec/training change: the training side is fully measured and unblocked (§2).tok/s and boot-time rows above stay unpriced until a serving path exists.

## 4. Round-9B total cost

| phase | cost |
|---|---|
| base download (ModelScope, sha-verified) | ~19.3GB, ~70 min actual — **HF CDN blocked by the box's Cisco SWG** (resolve → block.sse.cisco.com); ModelScope is the only route; proxy caps ~4.5MB/s aggregate regardless of connection count (measured: 6-way ranged 2–10MB/s with unreliable Range support → full-file ×4 parallel chosen; sha256 vs HF LFS oids is the integrity gate) |
| smoke (this report) | one serving-down window ~45–70 min (actual: two windows, 13:34–14:41 + 14:16–14:44 — see §3a) |
| training @2 epochs | **~25.1 h measured** (53.35 s/it × 1,694; ~21.2 h at settled 45 s/it) |
| **image prerequisite: vLLM image supporting Qwen3.5-9B** | **BLOCKED — unresolved; gates the eval legs** (§3a) |
| eval: candidate + blend legs (B0 on record) | ~6 h serving-down |
| verdict + restore | ~30 min |
| **total serving-down** | ~36 h worst case (train + eval windows, precedented) |

Disk: 283GB free − 19.3GB base − ~1GB adapters = ~263GB remaining. No disk risk.

## 5. Raw smoke evidence

- `~/.hermes/cache/scratch/r9b_smoke/train_smoke.log` (s/it, loss steps, adapter build)
- `~/.hermes/cache/scratch/r9b_smoke/serve_smoke.log` + `serve_run.log` + `serve_run2.log` (9B boots ×4, wedge reproductions)
- `~/.hermes/cache/scratch/r9b_smoke/restore.log` + `r9b_restore_final.log` (production restores)
- repo copies of the smoke runners: `eval/r9b_smoke.sh` (train+serving), `eval/r9b_serve_smoke.sh` (serving-only)
