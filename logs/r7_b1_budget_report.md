# Round 7 B1 — Mix budget report (2026-12-12 00:4x JST)

BUDGET PROTOCOL: training starts only on Vlad's explicit go. This table is the go/no-go artifact.

## What landed this window (third harvest window, proc_ec30fe116d64)

- Harvest: **755/755 corrective rows** converted at 100% (630 blind_exec, 54 empty, 71 other)
  — after two artifact fixes (tools-declaration in the payload; wall operator surface in the packs).
- Window 2 post-mortem: converter rejected 786 records on a contract mismatch
  (on-policy semantics `idx == len(traj)` + round-0 empty trajectories) AND because the packs
  carried the wrong system surface (`real_dump_system.txt` = Hermes profile SOUL instead of
  `r4_common.HERMES_SYS`). Both fixed, committed `f5a90b7`.
- Production: restored sha-verified on the shipped blend (current template, reasoning parser ON),
  restore verify_fail=0.

## r7 mix (`training_data/r7_train.jsonl`, 2,676 rows)

- r7_topup_grounded: 120 generated (seed 46808) → 117 effective
- r7_topup_next_steps: 120 generated (seed 46909) → 111 effective
- r7_corrective: 755 in → 690 effective (65 dupes)
- r6_replay_anchor: 1,871 in → 1,758 effective

### Assistant-token dose per family

| family | asst tokens | share | rows |
|---|---|---|---|
| r6_replay_anchor | 451,788 | 79.4% | 1,758 |
| r7_corrective | 64,041 | 11.3% | 690 |
| r7_topup_next_steps | 31,489 | 5.5% | 111 |
| r7_topup_grounded | 21,447 | 3.8% | 117 |

### Per-source-family share (top rows; full table in build log)

- r5_gate_continuation 12.26% · r7_corrective_blind_exec 9.91% · r5_next_steps 7.58% ·
  r5_service_map 5.30% · r4_grounded_report 5.04% · r4_async_completed 3.33% ·
  r5_mod_select 2.78% · v9d_priority 2.49% · r7_corrective_empty 1.31%
- B0 deficit targets not diluted: grounded_report 5.04%, next_steps 7.58%.

## Wall-audit scoping decision (important)

The zero-tolerance foreign-tool audit initially failed the whole mix: the replay anchor carries
**820 designed generalist rows** (v9d_priority/no_robots/smalltalk lineage + source=None
generalist replay — wine/flights/weather/emoji tool surfaces; `r4_hammer_masked` rows with
`fn_XXXXXX` obfuscated names are also by-design robustness data). These are the mix-v2
anti-forgetting slice, deliberately included since r6. Decision: audit now hard-fails only
(1) mixed-surface rows (wall + foreign names in one row — zero exist in the replay anchor) and
(2) non-wall corrective/topup rows. Foreign-only generalist rows are allowed as designed replay
and reported: 820 rows allowed in the anchor.

## Preconditions

- Template parity: `--audit-masks 3` PASSES with the sharpen2 serving template
  (`{% generation %}` markers present; unmasked spans start at 生动 emission streams).
- Bar note: gate3 SESSION-repair is a harness artifact (B0b corrected: tools-declared
  through-stack repairs directly) — model-only 5/5 counts.
- Pack-2 note: anchoring measured 5/5 under the fixed stack — pack-2 rows are balance data.

## Cost

- ESTIMATED TRAIN: ~6.6 h (2 epochs, 135 tok/s band 130-140).

## Awaiting: Vlad's explicit go for `run_r7_train.sh`.
