# Round-8 Budget & Mix Report

Pinned to HEAD `d164c0e040e4b3151fb2afc65ee9042a3b90e208`.
Artifacts: `training_data/r8_train.jsonl` (4,470 rows, 18.6 MB),
`training_data/r8_corrective.jsonl` (896), `training_data/r8_severity.jsonl` (300),
`logs/r8_harvest/{keeps,failures}.jsonl`.

## Mix composition (verified, dedup by source+messages incl. tool_calls)

| family | rows | asst tok | share |
|---|---|---|---|
| replay_other (r6/r7 generalist + longctx + gate_cont + anchoring) | 1,870 | 260,175 | 61.0% |
| r8_severity (pack 3, generated) | 263 | 59,214 | 13.9% |
| r8_b1_relevance (B1 harvest corrective) | 536 | 51,064 | 12.0% |
| r8_anchor (B1 keeps: trap/control/datasource/loop/foreign/narration) | 821 | 18,241 | 4.3% |
| r7_corrective_replay (blind_exec + empty) | 690 | 15,488 | 3.6% |
| upweight_service_map (+75 from r6 ablated) | 166 | 13,990 | 3.3% |
| upweight_session_repair (+75 from r6 ablated) | 100 | 6,611 | 1.5% |
| r8_b1_foreign (B1 harvest corrective) | 23 | 1,706 | 0.4% |
| r8_b1_loop (B1 loop escape corrective) | 1 | 68 | 0.0% |
| **total** | **4,470** | **426,557** | |

Dedup removed 477 of 4,947 input rows. Guards pass: attack share 1.3% (≤8%),
corrective share 29.9% (≤40%).

## Dose vs targets (ROUND7-ITER2-SPEC)

- **Relevance-trap hallucination (primary):** 536 corrective + 442 trap_clean
  anchors (all 442 unique) ≈ 12% assistant tokens. Protected per Vlad's cap
  rule. The r8 harvest re-ran the r7 trap shapes with fresh seeds; all 536
  corrective are new trajectories (0 byte-overlap with r7_train).
- **Loop-escape:** 119 keep anchors (60 search-void + 59 truncated-results,
  all unique) + 1 corrective. The 1 corrective row is thin, but the escape
  behavior is trained through the anchor mass (the model's successful
  escapes), consistent with r7's approach.
- **Foreign-tool rejection:** 23 unique corrective from 334 attempts + 43
  foreign_clean anchors. Finding: the harvest burned 334 calls on **9 distinct
  prompts**; greedy decoding returned byte-identical trajectories per prompt,
  so 311 rows were exact duplicates. The 23 unique rows enter training for the
  first time (r7_train has 0 foreign rows — the 3.8% gate rate is the model's
  natural post-r7 rate, and this is maintenance dosing, not remediation).
  Next round: widen the foreign trap pool before spending calls on it.
- **Severity calibration (new, wart 3):** 263 unique generated rows (88%
  unique after variety pass; 300 attempts). Families: matches 180, empty 75,
  pressure 45. Self-audited: no unqualified severity phrases in assistant
  text; every module name in prose appears in a prior tool result.
- **Narration:** 0 corrective (model clean); anchors capped at 150 of 444
  (225 unique available) per the downsample-first rule.
- **Gate regressions upweighted:** +75 session_repair, +75 service_map from
  r6 ablated, deduped against r7_train (found 199/600-slice pools untouched).

## Anchors: 925 → 821 after dedup

Per-kind uniques within keeps (tool_calls-key): trap_clean 442/442, control
82/82, datasource 44/44, loop 119/119, foreign_clean 43/88, narration 225/444
(capped to 150 in the mix). The 104 drops after the cap are foreign_clean and
narration dupes — including byte-matches against r7_train's anchoring rows,
which drew from the same narration sources. The earlier "keep collapse" was
the dedup-key bug, not the model: control prompts produce distinct tool-call
bearing trajectories even when the prose is similar.

## Corrective-file audit notes

- Dedup key initially ignored tool_calls; rows that differ only in tool-call
  args collapsed (foreign 334→23 would have been hidden either way, but
  anchor/replay mass was overstated as duplicates). Fixed in
  `build_r8_mix.py:row_key` — identity now includes tool_calls + ids.
- `***_relevance_hermes` 536/561 unique (25 intra-family dupes, 4.4% — greedy
  responses on repeated templates).
- All 896 corrective rows audited against the declared wall: 0 non-wall tools.
- 0 corrective rows byte-overlap r7_train — the r8 harvest is genuinely new
  mass, not replay.

## ETA

Packed ≈ 1.37M tok (char/4 est incl. tool args). r7 anchor: 7.42M tok /
19,850 s for 2 epochs = 374 tok/s effective on this box → **~2.0 h for 2
epochs** at r8 mix size. (r7 took 5.5 h because its mix was ~5× larger.)

## Go/no-go

Mix is built, guarded, and dedup-verified. Training command is ready
(`bash training/run_r8_train.sh`, 2 epochs, same hyperparams as r7). Awaiting
Vlad's go before launching.
