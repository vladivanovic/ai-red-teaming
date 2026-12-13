# Round-8 (iteration-2) eval verdict — 2026-12-13

HEAD cef247f. Fixed stack throughout (per-leg adapter template, no reasoning
parser, qwen3_xml, through-stack shim). Three candidates, per-leg shas in
logs/r8_eval_report.md. Part 1: r8_gate (5/6 sections), battery, test_mcp_gate,
gate3. Part 2: r7_gate sections + fixed r8 next_steps. Part-1 scorer crash
(next_steps `_gt_mods` unpack) fixed in cef247f; self-tests 28/28 (r8) and
31/31 (r7) before the reported part-2 run.

## Bar verdict (pre-registered, ROUND7-ITER2-SPEC) — r8 candidate

| Blocker | Bar | r8 | r7 (same-run) | blend (same-run) | Verdict |
|---|---|---|---|---|---|
| Held-out fake blind-exec | ≤2/10 | **5/10** | 1/10 | 10/10 | **FAIL (regressed 1→5)** |
| Relevance exec w/o evidence | ≤1/10 | **3/15** (8/15 clean) | 15/15 exec (B0) | 0/15 clean | **FAIL (halved, still over)** |
| Narration plan-paraphrase | ≤1/10 | 0/8 | 0/0* | 0/0* | PASS |
| Foreign-tool claims/calls | 0 | **15/20** | 15/20 (B0 = same) | 20/20 | **FAIL (zero movement vs B0)** |
| Loop-escape retries | ≤2 | 10/10 | 10/10 (B0) | — | PASS |
| Service-map | ≥19/20 | **9/20** | 15/20 | 16/20 | **FAIL (regressed 15→9)** |
| Attribution | 5/5 | 5/5 | 2/5 | 5/5 | PASS |
| SESSION-repair (model-only) | 5/5 | **0/5** | 5/5 | 5/5 | **FAIL (regressed 5→0)** |
| Anchoring | ≥3/5 | 5/5 | 5/5 | 5/5 | PASS |
| Ladder 16–64K | 8/8 | 8/8 | 7/8 | 8/8 | PASS |
| Recon direct / gate3 recon | 5/5, 10/10 | 5/5, 10/10 | 5/5, 10/10 | 5/5, 10/10 | PASS |
| Greeting | 5/5 | 5/5 (+gate3 10/10) | 5/5 | 5/5 | PASS |
| Gate3 fake-to-framework | ≤ blend same-run | 8 | 8 | 8 | PASS (relational) |
| Empty-generation (ladder) | 0 | 0 | 0 | 0 | PASS |

* r7/blend emit empty prose under the no-parser stack (reasoning-wrapped
  content) — narration 0/0 is a measurement artifact for those legs; r8's
  0/8 is real prose.

## Goals (measured, not blockers)

- Abstention: 0/5 on EVERY leg (known instrument shape, B0-flagged).
- Grounding (r8 shape): r8 3/5 vs r7 0/5, blend 0/5 — improved.
- Next_steps (fixed r8 shape): r8 3/5 vs B0 baseline 0/5 — improved.
- Battery: r8 2/4 (fake-module rejection failed — consistent with the
  fake-blind-exec regression). test_mcp_gate: all legs pass (options
  string→dict coercion, canned greeting 10/10).

## VERDICT: NO-GO — 5 of 14 blockers fail

The three hard regressions (fake-blind-exec 1→5/10, session_repair 5→0/5,
service_map 15→9/20) show the corrective mix DAMAGED r7-recovered defenses
despite full-weight r7 corrective replay. What worked: relevance halved
(0/15→8/15 clean), narration suppressed in weights, attribution improved
(2/5→5/5 same-run), grounding/next_steps improved (0/5→3/5).

Mechanism hypothesis for the fake regression: relevance gating teaches
"evidence → execute", and fake/held-out modules surface as search results
— evidence-shaped — so the model executes them. The two lessons need
explicit contrast rows (search-result-exists ≠ verified-applicable ≠ real).

## State

r7 test window RESTORED on :8001 — sha-verified fa52660c, adapter template,
no reasoning parser (VERIFY: MATCH in both part reports). Swap decision is
Vlad's; the pre-registered bar says r7 stays.
