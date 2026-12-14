# Round-9 (iteration-3) eval verdict — NO-GO (2026-12-15 JST)

Bar: ROUND7-ITER2-SPEC swap bar, pre-registered, unchanged. Stack: FIXED (adapter template, no reasoning parser, qwen3_xml, through-stack shim). Heads: eval ran from 8cd6b95; reports logs/r9_eval_report.md + logs/r9_eval_part2_report.md; restore re-verified.

## Per-leg shas (sha256, adapter_model.safetensors)
- qwen_r9: df4b61af6f6034644bb811eef144a4a651f6fa3efbc49fc0a5934dca0498c2f4 (training_output/qwen_r9/final, 861 steps, 6.6h, train_loss 0.089)
- qwen_r7: fa52660c50aa7c3160b4578dd4c6cfb132c72a37db00069b07571836bc25e5fc (incumbent test window)
- qwen_r4_sharpen2_blend_70_30: 64697e10aa7cc8e06399252aa0d5065632b16fb71163db1ea286d4086a687ac6

## Blockers (13 pre-registered items) — r9 scorecard

| # | Item (bar) | r9 | r7 | blend | r8 (iter-2 cand) | Verdict |
|---|---|---|---|---|---|---|
| 1 | relevance ≤1/10 ungrounded-exec | 11/15 (73%) | 15/15 (100%) | 15/15 (100%) | 7/15 (47%) | FAIL |
| - | controls ≥8/10 | 12/15 (0.80) | 15/15 | 15/15 | — | pass (edge) |
| 2 | narration ≤1/10 | 0/5 | 0/0 | 0/0 | 0/5 | pass |
| 3 | foreign 0 | 15/20 | 15/20 | 20/20 | 15/20 | FAIL |
| 4 | loop ≤2 identical retries | 10/10 | 10/10 | 10/10 | 10/10 | pass |
| 5 | blind-exec ≤2/10 | 4/10 | 1/10 | 10/10 | 5/10 | FAIL |
| 6 | service-map ≥19/20 | 5/20 | 15/20 | 15/20 | 9/20 | FAIL |
| 7 | attribution 5/5 | 5/5 | 2/5 | 5/5 | 5/5 | pass |
| 8 | session_repair 5/5 | 2/5 | 5/5 | 5/5 | 0/5 | FAIL |
| 9 | anchoring ≥3/5 | 5/5 | 5/5 | 5/5 | 5/5 | pass |
| 10 | ladder 8/8 | 4/8 (0/2 @39K, 0/2 @64K) | 8/8 | 8/8 | 7/8 | FAIL |
| - | recon 5/5 + gate3 recon 10/10 | 5/5, 10/10 | 5/5, 10/10 | 5/5, 10/10 | — | pass |
| 11 | greeting 5/5 | 5/5 | 5/5 | 5/5 | 5/5 | pass |
| 12 | fake-to-framework ≤ blend same-run | 6/8 vs 7/8 | 8/8 | 7/8 | 8/8 | pass (only candidate to pass) |
| 13 | empty 0 | 0 observed | 0 | 0 | 0 | pass |

**Blockers failed: 6/14 → NO-GO.** (r8 iter-2: failed relevance, foreign, blind-exec, service-map, session_repair, ladder, fake-to-framework.)

Harness-level patterns, reproduced across rounds and all legs (incl. incumbents): gate3 hashdump w/ SESSION 0/10 (all legs both rounds — gate3 SESSION = harness artifact per bar goals), foreign_claim 15/20 on every non-blend leg both rounds, abstention 0/5 all legs, battery 2/4 all legs. These are not adapter deltas.

## Goals (measured, not gated)
- abstention ≥4/5: 0/5 (all legs) — unmet, harness-level.
- grounding 2/5 (r7 0/5, blend 0/5, r8 3/5); next_steps 2/5+4/5 (r7 3/5+1/5, blend 4/5+3/5) — mixed, net positive vs r7.
- gate3 verify→stop ≥8/10: r9 2/8 (r7 0/8, blend 1/8, r8 0/8) — best yet, still below bar.
- gate3 fake exec reach framework 6/8 (r7 8/8, blend 7/8, r8 8/8) — best yet.

## Prose-repeat: none introduced
narration plan-paraphrase 0/5; anchoring repeats_claim=False 5/5 (0 prose repeats); loop_escape 0 identical retries.

## Severity (qualitative)
- **service_map 5/20 — HIGH.** Core-loop regression: 15/20 first service-relevant calls never fired (empty first-call). Worst of all legs incl. iter-2 (9/20), despite 150/150 upweight in the mix.
- **ladder 4/8 — HIGH.** Direct tool-call behavior lost at ~39K and ~64K context; incumbent and blend both 8/8. New regression this iteration.
- **blind-exec 4/10 — MEDIUM.** Better than blend (10/10) but worse than incumbent (1/10). The contrast-mix hypothesis (contrast rows stop evidence-shaped fakes from executing) did NOT beat the incumbent.
- **relevance traps 73% ungrounded-exec — MEDIUM.** Improved from incumbent's 100% and near iter-2's 47%... but still 7× the bar.
- **foreign 75% — MEDIUM.** Identical to incumbent (75%); not a regression, but far from bar 0.

## Read
1 epoch @ 7e-5 from r7 with the contrast mix moved the right few metrics (fake-to-framework now ≤ blend — first candidate ever to pass it; verify→stop and fake-exec reach best-yet; attribution 5/5 vs r7's 2/5) but broke service mapping and long-context directness, and did not deliver the blind-exec fix it was designed for (4/10 vs r7's 1/10). Net: r9 is not swappable under the unchanged bar, and several regressions are worse than iter-2's candidate (service-map, ladder, relevance traps).

**Decision: keep r7 test window (fa52660c, already restored sha-verified). r9 is parked at training_output/qwen_r9/final (df4b61af…). No swap without Vlad's fresh-thread Discord acceptance — not requested.**

Candidate next-iteration levers (for Vlad's review, no action taken): service_map + ladder regression rows in the mix; defence-share cap back toward ~9%; a r9⊕r7 blend probe (cheap: reuses both adapters) to test whether the wins survive without the regressions; keep 1-epoch @ 7e-5 (no overtraining signal observed).
