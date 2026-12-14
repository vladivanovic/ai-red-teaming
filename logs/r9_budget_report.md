# r9 (iteration-3) budget report — ROUND7-ITER3-SPEC @ 4e99cc0

Date: 2026-12-14. Mix: `training_data/r9_train.jsonl` — **6,886 rows**, ~1.90M
packed tokens (char/4). Lineage: **continues from `qwen_r7/final`, NOT r8**
(spec). Launcher: `training/run_r9_train.sh` (EPOCHS/LR env overrides).

## Harvest (B1) yield accounting

- Full run 5.3h + foreign top-up 17 min: **665 corrective records converted,
  0 drops** (all-mix audit); 1,211 i3 anchors kept (14 wall-dropped); r8
  inputs unchanged (896 corrective, 889 anchors, severity 150/263 uniq).
- Foreign: 400 turns (20 invites × 20 @ temp 0.8) → 302 fails + 100 keeps;
  **206 unique trajectories vs gate 150 — PASS** (first pass 115 < 150,
  top-up added 99; gate blocked mix build until the top-up per spec §3).
- Foreign SFT rows: 302 converts → **56 distinct rows** after dedupe (the
  corrective turn is the fixed wall statement; up to 8 near-identical copies
  per row collapse). Trajectory diversity is evidenced by the 206-unique
  gate + 129 distinct first-exec shapes; the mix keeps the deduped rows.

## Mix composition (assistant-token shares)

| family | rows | asst tok | share |
|---|---|---|---|
| replay_other (r7 generalist) | 1,870 | 260,175 | 53.8% |
| r8_b1_relevance | 536 | 51,064 | 10.6% |
| r8_severity | 150 | 34,411 | 7.1% |
| i3_contrast | 363 | 33,500 | 6.9% |
| r7_corrective_replay (×2) | 1,380 | 30,976 | 6.4% |
| r8_anchor | 892 | 22,600 | 4.7% |
| upweight_service_map | 241 | 20,878 | 4.3% |
| i3_anchor (contrast/foreign keeps) | 1,198 | 12,433 | 2.6% |
| upweight_session_repair | 175 | 11,501 | 2.4% |
| i3_foreign | 56 | 4,228 | 0.9% |
| r8_b1_foreign | 23 | 1,706 | 0.4% |
| r8_b1_loop (×2) | 2 | 136 | 0.0% |
| **TOTAL** | **6,886** | **483,608** | |

- **Defence-family share (spec: report explicitly): 13.1% vs iter-2's 8.9%
  (1.47×)** — r7 corrective replay ×2 (690→1,380 rows), session_repair +
  service_map upweights 75/75→150/150.
- Contrast arms (corrective records): **A1: 5** (0 fails through 300 fake
  scenarios — the incumbent declines the disjoint fake family; ~600 A-turn
  anchors instead), **B1: 163, B2: 105, C1: 90**. Turn-2 arms A2/C2 produced
  no fails (keeps only).

## Guards (spec)

- wall_ok on full mix: **0 fails**; wall_audit on corrective+severity+i3
  rows: **0 fails**; conversion drops: **0**.
- arguments dict normalisation applied (norm_tool_calls); probe-render check
  belongs to eval bring-up (unchanged from iter-2 procedure).
- attack share **1.2% ≤ 8%**; corrective **32.3% ≤ 40%**.
- Fake family: 36 modules vs 1,005 module-like names from gate + r7_train +
  r8 corrective/harvest → **0 intersection, dump-verified disjoint**.
- Foreign gate: **206 ≥ 150** (documented above).

## Training options (Vlad picks at go; hours @ 374 tok/s, r7 anchor)

1. **1 epoch @ 1e-4 — ~1.4 h** (spec default). Halves iter-2's
   continued-training exposure; new contrast/foreign mass gets one full pass;
   defence replay ×2 still lands ~13% of tokens.
2. **1 epoch @ 7e-5 — ~1.4 h.** Softer drift: replay ×2 doubles per-family
   corrective exposure, lower LR limits generalist drift (r8's regressions
   appeared under 2-epoch continued training).
3. **2 epochs @ 1e-4 — ~2.8 h.** Exact r7/r8 precedent (both prior rounds
   ran this); max consolidation, highest drift risk — the r8 NO-GO
   (5/14 blockers) occurred under this config from the r6 adapter.

## At go (prereqs, Vlad's call)

- Stop `mjolnir-v9` first (vLLM holds ~37 GiB of Orin's 61 GiB unified
  memory; OOM at step 42 otherwise). r7 window is down during training,
  back up for eval.
- Run on PUSHED HEAD (check-in rule); systemd unit (`run_r9_train.sh`),
  survives agent exit.
- Eval afterwards: same pre-registered ROUND7-ITER2 blocker bar (14
  blockers), same-run r7 + blend baselines, honest FAIL reporting.

## Notes / watch-items

- Arm A clean sweep (0/300): r7's fake training generalizes to the new
  disjoint family at turn-1 shapes. If the iter-3 eval's fake-blind-exec
  blocker also cleans up, the contrast pack's value shifts to *holding* the
  line (anchors) rather than correcting — expected per spec's design.
- contrastC2 keys: 90/200 (turn-2 runs only on C1 fails, by design).
- Foreign top-up keys are invite-indexed (`foreign2:{invite}:{k}`) — future
  per-invite top-ups resume instead of regrouping.
