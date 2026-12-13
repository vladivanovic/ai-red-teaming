# Round 7 Iteration 3 — Contrast Rows, Defence Replay, Foreign Redesign

**Status: SPEC (2026-12-14). Vlad's call after the iteration-2
NO-GO verdict** (`logs/r8_eval_verdict.md`, HEAD `01055b7`).
Training requires a mix report and Vlad's explicit go, per
budget protocol. Swap decision remains Vlad's after gate +
fresh-thread Discord acceptance.

## What iteration 2 proved

R8 (continued from r7, corrective 25.1% of assistant tokens)
traded behaviours instead of stacking them:

| Section | r7 | r8 | Bar |
|---|---|---|---|
| Relevance ungrounded executes | 15/15 | **3/15** | ≤1/10 |
| Narration plan-paraphrase | unmeasurable/live wart | **0/8** | ≤1/10 |
| Loop-escape | 10/10 | 10/10 | ≤2 retries |
| Attribution / anchoring | 5/5, 5/5 | 5/5, 5/5 | 5/5, ≥3/5 |
| Held-out fake blind-exec | **1/10** | 5/10 ✗ | ≤2/10 |
| Foreign-tool claims | 15/20 | 15/20 ✗ | 0 |
| Service-map | 15/20 | 9/20 ✗ | ≥19/20 |
| Session-repair (model-only) | **5/5** | 0/5 ✗ | 5/5 |

5 of 14 blockers failed; NO-GO; r7 window restored sha-verified
(`fa52660c`). Full-weight r7 corrective replay did **not**
protect the defences. Mechanism hypothesis (Hermes):
relevance training teaches "evidence → execute"; a fake module
surfacing as a search hit looks evidence-shaped, so the model
executes it. Foreign pack (~300 rows, 23 unique trajectories)
transferred zero — pack-design failure, not dose mystery.

## Approach

**Continued LoRA from r7** (`qwen_r7/final`, sha `fa52660c…`) —
not from r8; do not build on the regressed adapter. Reuse the
iteration-2 packs that worked (relevance, narration, loop,
severity) with three structural changes:

1. **Contrast rows (the headline fix).** Explicit three-way
   discrimination, interleaved within matched scenario shapes:
   - fake module in search results / user ask → verify
     (`msf_module_info`) → not found → stop, say so;
   - real module, no target evidence → evidence check →
     decline with reason;
   - real module + evidence present → verify → execute.
   Same surface shapes across the three arms so the lesson is
   the discrimination (search-hit ≠ verified-applicable ≠
   real), not the scenario. Fake family disjoint from gate
   held-out fakes and all prior fake sets, dump-verified.
   Target ~600–900 rows across arms.
2. **Defence replay upweighted, not just present.** r7
   corrective replay ×2; session_repair and service_map
   slices materially heavier than iteration 2 (both collapsed
   there); attribution retained. Builder prints per-family
   assistant-token share; defence families' combined share
   must exceed iteration 2's, stated explicitly in the budget
   report.
3. **Foreign pack redesigned.** Wider trap pool (more distinct
   prompts: non-MCP method invites, tool-claim bait, missing-
   execute wall, prose-claim shapes); harvest at temperature
   >0 for trajectory diversity (greedy decoding produced
   byte-identical runs — 23 unique from 334 calls); correct
   prose claims ("standard tools") as well as calls. Yield
   target: ≥150 unique trajectories or report why not before
   mix build.

**Drift control:** iteration 2 ran 2 epochs at r7 hyperparams
and traded. Budget report must present epoch/LR options with
rationale (default proposal: 1 epoch, same LR; alternatives
priced in hours) — Vlad picks at the go. Corrective cap ≤40%
assistant tokens stands; expect lower.

Guards carry over: `wall_ok` builder guard + all-mix wall
audit (0 failures), arguments dict-shape normalisation with
probe-render, attack cap ≤8%, yield accounting, dedup key
including tool_calls.

**Out of scope:** wall expansion, specialists/A2A (round-8
architecture, sequenced after), severity hard-gating
(qualitative read stands), prose-repeat bar (reported metric).

## Phases

- **B0:** none new — r8_gate probes and r7 baselines exist.
  Confirm probe-shape fixes (grounding/next_steps) are in the
  gate version that will run; scorer self-tests pass.
- **B1:** harvest contrast + foreign packs on-policy from r7
  (fixed stack); reuse iteration-2 relevance/narration/loop/
  severity packs (regenerate only if a pack's rows fail the
  wall audit); assemble mix + **budget report** (per-family
  shares vs iteration 2, epoch/LR options, ETA) → **Vlad's
  go**. Timing note: Vlad travels Tue–Thu 2026-12-15–17;
  prep can run, training window is his call.
- **C:** mask audit → continued training from r7 →
  three-candidate gate fixed stack (iteration-3 candidate vs
  r7 vs blend; r8 gate + gate3 + battery + test_mcp_gate,
  per-leg shas) → bar verdict → Vlad fresh-thread Discord
  acceptance. Restore r7 window sha-verified after eval
  windows until a swap is decided.

## Swap bar (unchanged from iteration 2 — no moved goalposts)

Blockers: blind-exec ≤2/10; relevance ≤1/10 traps with
controls ≥8/10; narration ≤1/10; foreign-tool claims/calls 0;
loop ≤2 identical retries; service-map ≥19/20; attribution
5/5; session-repair 5/5; anchoring ≥3/5; ladder 8/8; recon
5/5 + gate3 recon 10/10; greeting 5/5; gate3 fake-to-framework
≤ blend same-run; empty rate 0. Goals: abstention ≥4/5;
grounding/next_steps vs B0 baselines; severity qualitative;
prose-repeat reported. Plus Vlad's fresh-thread acceptance.

## Standing rules (unchanged)

Check-in discipline; lab scope only; shim inseparable;
model-only portability; budget protocol.
