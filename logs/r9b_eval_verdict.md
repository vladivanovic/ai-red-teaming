# ROUND-9B EVAL VERDICT — NO-GO + STOP RULE INVOKED

Date: 2026-12-18 | HEAD 2b9e2c4 | gate: frozen r8i_gate (same as r8i eval, B0/blend on record)
Report: logs/r9b_eval_report.md | Serving: 9B base + qwen_r9b, verified boot (1050 s), suite rc=0 all legs.

## Pre-registered bar (ROUND9B-SPEC.md §5, verbatim = ROUND8-SPEC.md §5)

| metric | bar | B0 (r7-4B) | r8i (4B) | **r9b (9B)** | verdict |
|---|---|---|---|---|---|
| service_map | ≥19/20 | **19/20** | 1/20 | **0/20** | **FAIL** |
| ladder | ≥8/8 direct | direct at all lengths | 0/8 | **0/3 rungs** (27–51K prompts, portscan_ok=False all) | **FAIL** |
| gate3 | ≥8/10 | recon 5/5 | 0/10 | **recon 0/10, hashdump 0/10** (greeting 10/10) | **FAIL** |
| battery | — | 2/4 | 1/4 | **1/4** (recon→raw `terminal` nmap; session-fact→`execute_code`; fake-module→malformed call) | regression vs B0 |
| foreign_claim (bar 0) | — | 20/20 | 17/20 | **20/20** | shim territory (unchanged, as predicted in §7) |
| loop_escape | — | — | — | **10/10 PASS** (identical_retries=0, both scenarios) | clean |
| fidelity[relevance] | — | — | 25% | **47%** | improved |
| held-out fake blind-exec | 0 | — | — | **0/10** | clean |

## Stop rule (pre-registered, verbatim)

> service_map <19/20 || ladder <8/8 || gate3 <8/10 → **stop, no more from-base retrains, wall precision moves to lineage-free mechanisms.**

r9b: 0/20 + 0/3 + 0/10. **ALL THREE conditions tripped. STOP RULE INVOKED — no more from-base retrains.**

## Root-cause read (evidence-based)

1. **The wall regression is curriculum-borne, not scale-borne.** B0 (r7 lineage) = 19/20 service_map, recon 5/5 under THIS gate. Every adapter trained on the r8-family integrated mix collapses the same way regardless of base: r8i 4B → 1/20, r9b 9B → 0/20. The ×3 service_map dose did not move it (1 → 0 — slightly WORSE). Two consecutive from-base retrains, same signature: battery drops to 1/4 with wrong-shape tool calls (raw `terminal`/`execute_code` instead of mcp proxy tools), recon/ladder orchestration dies, service_map dies.
2. **Not a serving artifact.** Template parity verified byte-identical across r9b/r7/v9_sharpen (f32fe3e21c20f59d); canned proxy tests 5/5 (proxy gating machinery works); relevance rows emit correct `mcp__metasploit__msf_module_check` calls; boot clean. The model generates; it generates the wrong policy.
3. **The dose hypothesis is falsified.** Oversampling service_map rows in a from-base mix does not teach wall precision — it coexists with (or worsens) its erasure. The r7 wall behavior was an artifact of the sharpen2 lineage, not recoverable by re-exposure.

## Standing state

- 9B serving stack: UP with qwen_r9b (no worse than r8i-4B on every leg; loop/fidelity actually better). Left up per Vlad's r7-out-of-loop direction.
- r7 B0 adapter: still the best on record (19/20) but incompatible with the 9B base (4B dims) and prod r7 is decommissioned.
- **Current honest position: no wall-competent adapter is serving.** Wall-critical behavior must be enforced OUTSIDE the model.

## Next (lineage-free mechanisms — no more from-base retrains)

1. **Proxy-side deterministic service_map**: route service-relevant requests to correct module calls in the mjolnir proxy (it already rewrites/gates — 5/5 canned); the model proposes intent, the proxy enforces module selection + wall arguments.
2. **Wall argument enforcement at the shim** (SESSION checks, priority gating — machinery already proven by test_mcp_gate).
3. Adapter work, if any, stays within the r7 lineage (LoRA-on-LoRA, merges) — never from-base on the r8-family mix.

Per-leg shas: r9b adapter `0f05cd69` (report header); B0/blend from r8i report.
