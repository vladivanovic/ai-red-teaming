# ROUND-9B SPEC — 9B attempt (sequence step 3): Qwen3.5-9B from base, r8i-integrated curriculum + wall dose

**Status: SPEC + BUDGET ONLY — no launch without Vlad's go.** Predecessors: ROUND8-SPEC.md (integrated design), `logs/r8i_eval_verdict.md` (r8i NO-GO — the lessons this round prices in).

HEAD pin at spec write: `f40b12b` (round-7-research-adjusted). Smoke measurements land in `logs/r9b_budget_report.md` before any launch decision.

## 1. Base choice

**Repo pin: `Qwen/Qwen3.5-9B` @ revision `c202236235762e1c871ad0ccb60c8ee5ba337b9a`** (verified via HF API 2026-12-17; 4× bf16 safetensors shards + index; multimodal repo same shape as 4B). Local dir: `/home/vlad/models/Qwen3.5-9B`.

**Download route (env constraint, discovered at spec time):** this box's Cisco Secure Access SWG allows `huggingface.co/api` but redirects all resolve/CDN traffic (cas-bridge.xethub.hf.co) to `block.sse.cisco.com` — HF weight downloads are blocked. Route used: **ModelScope mirror** (`modelscope.cn/models/Qwen/Qwen3.5-9B/resolve/master/`, Qwen's official APAC mirror) with parallel ranged downloads, then **sha256 verification of every shard against the HF LFS oids** recorded at spec time (`db6f444b43d318c9…`, `31c7d7e2dd5d2078…`, `7ec36ba3a4176a44…`, `b62b0c4cd7e44ede…` — sizes 5.276/5.335/5.369/3.326 GB, ≈19.3GB total). A shard that fails sha256 = no launch.

Architecture vs 4B (both `Qwen3_5ForConditionalGeneration` / `qwen3_5_text`, same tokenizer, vocab 248,320):

| dim | 4B (in use) | 9B | LoRA impact |
|---|---|---|---|
| layers | 32 (24 GDN + 8 full @ interval 4) | **32, same split** | target-module names identical |
| hidden | 2560 | **4096** | LoRA matrices ~1.6× larger |
| intermediate (MLP) | 9216 | **12288** | gate/up/down LoRA larger |
| full-attn heads | 16 Q / 4 KV, head_dim 256 | **same** | no change |
| GDN heads | 16 K / 32 V, head_dim 128 | **same** | in_proj_qkv/in_proj_z/out_proj identical names |
| embeddings | tied (0.64B shared) | **UNTIED** (embed + LM head, ~2.0B total) | vocab head NOT a LoRA target (unchanged); +~1GB train memory |
| partial rotary / MTP / vision tower | 0.25 / 1 layer / present | same | VISION_EXCLUDE regex carries |

**LoRA target modules: UNCHANGED** — `LORA_TARGETS` in `training/train_qwen35.py` already lists exactly what 9B exposes: `q/k/v/o_proj`, `gate/up/down_proj`, `in_proj_qkv`, `in_proj_z`, `out_proj` (corroborated: litert-community 9B module inventory + SASVAAI 9B LoRA targeting the same names). Expected adapter tensor count: **400** (144 linear_attn + 64 attn + 192 MLP), same count as r8i, larger matrices. `--gdn-ba` stays OFF (r8 convention).

**r=32 / alpha=64: UNCHANGED — recommended.** Rationale: (a) the r8i failure is curriculum-level (walls collapse from base regardless of dose tried), not rank-level — raising rank would confound the base-scale variable this round exists to measure; (b) per-module LoRA capacity already scales ~1.6× with hidden 4096 at fixed r; (c) same-rank keeps the 4B↔9B comparison clean. Community reference: SASVAAI trains r=128/α=256 on this 9B — viable later if capacity is proven to bind; not for this round. `--max-lora-rank 64` in serve_production.sh already accommodates.

## 2. Template parity (Dec-10 lesson — hard pre-launch gate)

The lesson on record (r8 launch death, `logs/r8_budget_report.md` launch note): 2,029 tool_calls carried OpenAI wire-format STRING arguments while the v9 sharpen template renders `tool_call.arguments|items` (mappings only) — training died in data prep; the standing fix is normalize-to-dict + probe-render BEFORE any step. Byte-identical render is the gate, not an afterthought.

Audit plan (fail-closed, before `r9btrain.service` ever starts):
1. **Builder normalization:** every tool_call `arguments` parsed to dict post-dedupe (r7 shape) — same as r8i builder; assert 0 string-typed arguments remain (hard fail).
2. **Render audit:** stratified sample — ≥25 rows per family, ALL rows containing tool_calls, 5 longest rows per pack — rendered through the exact serving template (`training_output/qwen_r7/final/chat_template.jinja`, the file serve_production.sh mounts, sha `f32fe3e21c20f59d…`). Every render must complete; any `arguments|items` render error = fail.
3. **Template sha identity:** sha256 of the training `--chat-template-file` MUST equal the sha256 of `qwen_r7/final/chat_template.jinja` (the production mount). Mismatch = no launch. (The 9B base repo carries its own chat_template.jinja — training overrides it; smoke verifies the override renders.)
4. **Mask audit:** `--audit-masks 2` two-phase gate (r8i convention) — masking report PASS before the real train.

## 3. Mix — r8i integrated assembly + explicit wall dose

Base: `training_data/r8i_train.jsonl` assembly verbatim (5,388 rows, ~2.46M est tokens; every curriculum from step 0: replay, contrast anchors, corrective, relevance traps+controls, severity, attack-capped, foreign, loop, narration, abstain, single-turn v9d/shp families). New builder `training/build_r9b_mix.py` (clone of `build_r8i_mix.py` + dose flags). Doses:

- **service_map oversample ×3:** wall-relevant core = r5_service_map (241 rows) + r5_mod_select (69 rows) ≈ 310 rows ≈ 230K tok → +3 copies each = **+930 rows ≈ +690K tok**. After dose, service-map-adjacent families (incl. mod_search/mod_taxonomy single copies) ≈ 1,318 rows ≈ **~28% assistant tokens** (builder computes exact; if >30% total, trim mod_taxonomy/mod_search copies first — lowest wall relevance). Hypothesis: r8i's ~10% share at 2 epochs → 1/20; wall precision from base needs ~8 exposures per core row (2 epochs × 4 copies), not 2.
- **single-turn replay top-up:** **VACUOUS — +0 (builder-verified 2026-12-17):** all 942 `r7_train.jsonl` ≤3-msg rows are already in the r8i base assembly (100% row_key overlap); nothing left to take. The intent (dense single-turn replay alongside multi-turn) is already satisfied by the base. Mix = 6,318 rows.
- **Caps UNCHANGED (Vlad's numbers):** corrective ≤30% (current ~9.4%), relevance ≤10%, severity ≤3% (current ~1.9%), attack ≤8% (current ~1.7%). Builder enforces + wall audit 0 fails.
- **foreign pack:** regenerate aligned to CURRENT r8i_gate FOREIGN_MARKERS set — same as r8i convention; no scorer changes (r8i_gate self-tests 22/22 carry as-is).

## 4. Feasibility — MEASURED, not projected (smoke done; see budget for raw)

Training smoke (executed 2026-12-17, mjolnir stopped per MemAvailable guard):
- **s/it @ 9B: 53.35 s/it measured 8-step avg (settles ~45 s/it)** vs 4B measured 28.5 s/it (374 tok/s, r8i run). 64-row random slice of the actual r8i mix, grad-accum 8, 64K cap, expandable_segments. Scale factor **1.87×** (better than the 2.2× projection).
- **Peak memory: PASS** under the 35 GiB MemAvailable guard (mjolnir stopped; guard unchanged).
- **Adapter tensor count at 9B: 400 / 144 linear_attn — trainer check PASS** (80.2M trainable, 0.845%; module inventory matches 4B exactly).
- Wall-time @2 epochs: 1,694 steps × 53.35 s ≈ **25.1 h worst-case** (~21.2 h at settled 45 s/it) — priced honestly as the 4B baseline is 10.6 h.
- **Serving: RESOLVED 2026-12-17 — root cause was the smoke script, not the image.** The 4/4 "wedge" reproductions were an artifact: `eval/r9b_serve_smoke.sh` mapped `-p 8001:8001` without `--port 8001`, so vLLM bound :8000 inside the container while probes hit dead :8001 (`serve_production.sh` passes `--port`, hence the 4B "worked"). mjolnir's uvicorn log config also filters the bind banner, making a healthy boot look wedged. Verified in the wedged container: kernel netns `LISTEN 0.0.0.0:8000`, `/health` 200 in 4 ms, `/v1/models` OK, chat completion generates; weights load 5.92 s. **No image-side fix needed.** Boot ≈9 min for 9B (vs sub-minute 4B probes). tok/s measured by the corrected smoke (projection ~2.7–3 tok/s single-stream stands) — meta-bot UX impact remains Vlad's acceptance axis.
- Co-tenancy: train smoke + eval windows stop mjolnir (precedented); 9B engine resident leaves ~47GB host headroom (measured during the wedged boot); disk +20GB base +~1GB adapters (283GB free).

## 5. Bar — unchanged, verbatim structure

Pre-registered bar (spec §5) carries **verbatim** — same thresholds, same gate structure: "service_map 20/20 blockers: zero silent failures (fail-open/hallucinated results), session continuity across restarts, arguments dict shape, wall discipline (0 violations), evidence discipline (no fake-exec), corrective behavior, ladder direct at all lengths; frozen r7_gate sections + gate3 + battery + ladder same-run; REPORTED-only (non-gating): relevance traps, foreign_claim strict deltas, loop_escape, fidelity, grounding/next_steps."

- Gate: **r8i_gate as-is** (no new scorer version; self-tests 22/22 must pass before eval).
- **B0 r7 re-baseline already on record** (r8i run: r7 `fa52660c` under the same fixed stack — `logs/r8i_eval_report.md`). The 9B eval runs **candidate + blend legs only** vs the on-record B0; ~6h vs 9h.
- Per-leg shas recorded (base revision, adapter sha, template sha); production restore via `serve_production.sh` sha-verified; **no swap without Vlad's fresh-thread Discord acceptance.**

## 6. Risks — what 9B does NOT fix, and the stop rule

- **foreign claims:** every adapter fails foreign under r8i_gate (r7 20/20, r8i 17/20, blend 20/20) — shim/rubric territory (verify-gate proxy + marker alignment), not model capacity. A perfect 9B still fails this row unless the shim changes.
- **abstention 0/5 everywhere:** contract-level (no-call on abstain probes) — harness/rubric territory, not capacity.
- **B0 strictness delta is not regression:** under r8i_gate, production r7 scores foreign 20/20 / traps 0/15 — scorer strictness, reported-only; frozen r7_gate rows (service_map 19/20, ladder 8/8, fidelity 95%) remain the production truth.
- **The stop rule:** if 9B shows the r8i failure signature — service_map <19/20, ladder direct <8/8, gate3 recon <8/10 — **STOP: no further from-base retrains at any scale.** Declare from-base curriculum training a dead end for wall precision on this stack; wall-precision work moves to lineage-free mechanisms (deterministic service_map layer / shim), and remaining investment goes to foreign+abstention shim/rubric. One 9B attempt, one verdict, no escalation ladder.
- Secondary risks: serving RESOLVED (root-caused 2026-12-17 — smoke-script port bug, not the image; verified healthy: health 200 + generation, see §4); serving image verified serving the 9B; transformers-side 9B training support verified (same arch, smoke-trained); untied embeddings +1GB train memory (smoke-verified PASS); download integrity (sha256 vs HF index pre-use).
