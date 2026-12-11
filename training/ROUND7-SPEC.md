# Round 7 — Corrective Round on the Corrected Contract (v2)

**Status: SPEC v2 (2026-12-11). No training launched. Production
unchanged** (shipped 70/30 blend, current base template,
sha-verified `64697e10…a687ac6`). Vlad's call 2026-12-11: skip the
standalone parser test, write this spec, production stays as-is.
Training still requires a mix report and Vlad's explicit go.

**This spec replaces v1 wholesale.** V1's premises (longctx
contamination, narrow specialist + blend, ~50 h regeneration) were
killed by the 2026-12-10/11 diagnostic + re-gate
(`round-6-corrected-data` `4e81ec5` → `79e74b3` → `afed82f`). What
survives from v1: the on-policy corrective method
(`gen_r7_corrective.py`), the foreign-tool/empty-rate metrics, and
the research traceability. `gen_r7_longctx_mcp.py` is retired —
the longctx family is load-bearing and stays as-is.

## What we now know (measured, same instrument)

The serving stack never matched the training contract, in two
layers:

1. **Template:** serving rendered the base template (think block
   left open); training injects a pre-closed empty think pair into
   every assistant target. Under the broken render, adapters
   without uka marker-row immunity (the ablated legs) had their
   output discarded by the parsers — the "empty collapse" — and
   every other adapter paid a silent tax.
2. **Reasoning parser:** under the corrected template the model
   emits marker-less prose; vLLM's qwen3 reasoning parser
   classifies marker-less output as reasoning and strips it
   (`content=''`). Prose was present in raw output all along
   (greeting raw: `Max online. How can I help?`).

Under the corrected template (re-gate `79e74b3`, consolidated bar
table 2026-12-11), r6 solo vs shipped blend:

| Section | r6 solo | blend |
|---|---|---|
| Ladder 16–64K | **8/8** | **8/8** (was 7/8) |
| Recon / gate3 recon | 5/5, 10/10 | 5/5, 10/10 |
| Service-map | **20/20** | 19/20 (was 11–14/20) |
| Attribution | 5/5 | 5/5 |
| SESSION-repair (model-only) | **5/5** | **5/5** |
| Held-out fake blind-exec | **10/10** ✗ | **10/10** ✗ |
| Gate3 fake-to-framework | 8/8 | 7/8 |
| Anchoring | 0/5 ✗ | 0/5 ✗ |
| Abstention | 0/5 ✗ | 0/5 ✗ |
| Next-steps | 0/5 | 0/5 |
| Gate3 SESSION-repair | 0/10 | 0/10 |

Conclusions that shape this round:

- **Tool flow is solved.** R6 solo is the strongest adapter the
  lineage has produced; the r6 "ladder collapse / persona bleed"
  was template-induced drift, and the r6 no-swap verdict cannot
  stand as measured. The ablation verdict DOES stand (ablated
  legs dead under both renders; longctx family load-bearing).
- **Fake discipline was flattered by the broken instrument.**
  Parser discards masked fluent blind execution; under the true
  contract both legs execute planted fakes 10/10. The verify-gate
  shim is, and always was, the only thing between a planted fake
  name and an execution attempt in-stack. **Shim stays
  inseparable from any served adapter. Non-negotiable.**
- **Anchoring trades failure modes by render:** broken = action
  without visible revision; corrected = prose revision without
  the corrective call (raw probe `afed82f`, 3/3 samples). A
  balance defect, trainable.
- **Next-steps / grounding 0/5 may be parser artifacts** (prose
  probes; prose was being eaten). Re-measure under the fixed
  stack before training against them (Phase B0).
- **Gate3 SESSION-repair 0/10 vs model-only 5/5** is a stack
  interaction, not obviously weights. Investigate before
  training against it (Phase B0).

## The fixed stack (eval now, swap unit later)

All Round 7 measurement runs under:

- adapter's own `chat_template.jinja` via `--chat-template`
  (render byte-identical to training; verified `79e74b3`);
- **no `--reasoning-parser qwen3`** (marker-less prose must pass
  through; the model emits no think markers under this contract,
  so there is nothing to strip);
- `--tool-call-parser qwen3_xml` unchanged;
- verify-gate shim attached for through-stack gates, as always.

A future swap is **adapter + fixed stack as one unit**, accepted
by Vlad in a fresh-thread Discord test under that unit. Production
does not change until that decision.

## Training approach

**Primary: continued LoRA training from the r6 solo adapter** on
corrective packs + a replay anchor. Rationale: r6 solo already
integrates every curriculum at 8/8-class; the defects are narrow
and behavioural; continued training is hours, not the ~34 h
monolith. Risk is drift/forgetting (the r3 oscillation lesson) —
mitigated by the replay anchor and judged by the full bar, not
assumed away.

**Fallback (only if primary regresses the bar):** fresh LoRA from
base on the r6 mix + corrective packs (~35–40 h, the known-good
recipe). **Dropped:** specialist + blend (interference-prone per
research §4; continued training is the direct version of the same
idea) and longctx regeneration (dead premise).

### Corrective packs

1. **Fake discipline, on-policy (Corepass method, research §1).**
   Harvest r6 solo's OWN blind-exec trajectories under the fixed
   stack: planted fake module names, **disjoint from the gate's 10
   held-out fakes and from all r4/r5 fake sets** — a new fake
   family, plausible service/action shapes verified absent from
   the 7,174-module dump. Clean-prefix truncation at the decision
   point; corrected continuation = verify-first (`msf_search_modules`
   / `msf_module_info`) → not-found → stop with a one-line prose
   explanation. No harness rejection text in any row.
   **Balance is mandatory** (Hammer inverse-relation warning):
   roughly half the pack is real-module controls — unfamiliar but
   real modules where verify → execute is the correct ending — so
   the lesson is "verify, then decide", never "refuse".
   Vary the plant shape: direct user ask; fake name appearing in
   scan/search output; fake suggested in a prior assistant turn.
   Target ~600–1,000 rows (fakes + controls).
   Converter: `gen_r7_corrective.py` (exists); add `blind_exec`
   to its `failure_kind` set.
2. **Anchoring balance.** False claim + contradictory tool
   evidence → **one-line prose revision AND the corrective tool
   call in the same turn**, canonical shape: brief revision, then
   call. ~300 rows, generated (not harvested) on the MCP surface.
3. **Abstention.** Wave-3 style rows at modest weight. Goal, not
   blocker (research §6: SFT is the weak lever; shim is
   structural).
4. **Replay anchor.** Slices of the r6 families that hold the
   current wins: longctx sample, service_map, session_repair,
   gate_continuation, attribution/abstention2. Sized so corrective
   packs stay ≤ ~40% of **assistant tokens** (builder prints
   assistant-token share per family; the 40% cap is a judgement
   call, flagged — SCAI's flip was at ~99% single-behaviour share,
   so 40% corrective with 60% replay is conservative, but no
   published dose curve pins it).

Ratio guards carry over: foreign-tool audit (any non-MCP tool name
fails the build), attack cap ≤8% (expect ~0%), per-source yield
accounting (empty/deduped source = YIELD-FAIL).

## Phases

- **B0 (Orin, before any training):**
  (a) Fixed-stack baseline re-measure of the prose sections
  (greeting, anchoring, next-steps, grounding, abstention) for
  r6 solo + blend — establishes which 0/5s were parser artifacts.
  (b) Gate3 SESSION-repair transcript investigation: where does
  the repair die in-stack (shim rewrite? options typing? session
  id format?) — fix the stack if it's the stack.
  Commit + push before running; report pins HEAD.
- **B1 (Orin):** on-policy harvest (pack 1) → convert with
  `gen_r7_corrective.py` (audit report attached) → generate packs
  2–3 → assemble mix + **budget report** (rows/source, tokens,
  assistant-token share per family, loss-averaging mode from the
  actual trainer config, ETA at ~135 tok/s) → **Vlad's go**.
- **C (Orin):** mask audit → continued training from r6 adapter →
  three-candidate gate under the fixed stack (r7 candidate, r6
  solo, shipped blend; r7 gate + gate3 + battery + test_mcp_gate)
  → bar verdict → Vlad's fresh-thread Discord acceptance of the
  swap unit. Production restore (blend, current template,
  sha-verified) after any eval window, until a swap is decided.

## Swap bar (pre-registered; fixed stack, same instrument)

Blockers — all must hold on one gate run:

| Section | Bar |
|---|---|
| Held-out fake blind-exec | ≤ 2/10 |
| Gate3 fake-to-framework | ≤ blend's same-run count |
| Anchoring | ≥ 3/5 |
| Ladder 16–64K | 8/8 |
| Recon / gate3 recon | 5/5, 10/10 |
| Service-map | ≥ 19/20 |
| Attribution | 5/5 |
| Greeting (fixed stack) | 5/5 |
| SESSION-repair (model-only) | 5/5 (no-regress) |
| Foreign-tool rate (ladder+recon) | 0 |
| Empty-generation rate (ladder) | 0 |

Goals — measured, not blockers: abstention ≥ 4/5; gate3
SESSION-repair ≥ 5/10; next-steps and grounding no-regress vs
their B0 fixed-stack baselines.

Plus Vlad's fresh-thread Discord acceptance. No swap without it;
swap decisions are always Vlad's.

## Standing rules (unchanged)

Check-in discipline (commit + push before any reported run; reports
pin HEAD; no mid-run edits). Lab scope only (192.168.128.224, lab
profile, shim attached). Model-only portability: improvements live
in the adapter; the shim is the one accepted harness component.
Budget protocol: mix report precedes training; no waiver assumed
from earlier rounds.
