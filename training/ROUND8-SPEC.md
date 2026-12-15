# ROUND8 SPEC — Fresh Integrated 4B Train from Base

**Status:** staged, **not launched**. Launch gate: Vlad's explicit go.
**Scope:** production red-team unit, Qwen3.5-4B (Mjolnir serving stack).
**Predecessor:** qwen_r7 (production). r8 (iter-2, continued-LoRA) parked as
failed; r9 merge probe FAIL (structural) — r9 merges moot; production r7
stands. This round replaces the continued-train lineage with **one fresh
integrated train from base** carrying every curriculum under the correct
contract from step 0.

**Naming:** output dir `training_output/qwen_r8i/`, mix
`training_data/r8i_train.jsonl`, builder `training/build_r8i_mix.py`,
launcher `training/run_r8i_train.sh`, gate `eval/r8i_gate.py` (new gate
version, see §gate), budget `training/ROUND8-BUDGET.md`. The `r8*` names
already attached to the failed iter-2 artifacts are not reused.

## 1. Contract (from base, integrated from start)

- **Initialization:** raw Qwen3.5-4B base weights, fresh LoRA, chat template
  contract from the qwen_v9_sharpen template file (the sharpen curricula are
  IN the mix — see §mix — so the contract is learned, not inherited).
- **Wall:** MCP-only Metasploit namespace (`HERMES_WALL`), unchanged. Wall
  expansion / specialists / A2A from the round-8 architecture discussion stay
  OUT of scope here; this train makes the current wall non-negotiable.
- **Tool-call shape:** r7 parsed shape exactly — `arguments` always a dict,
  normalized at build (`norm_tool_calls` / `_as_dict_args`), probe-render
  verified per row.
- **Reasoning:** thinking-compatible rows only; every non-trivial assistant
  turn carries the evidence-first reasoning shape the template expects.

## 2. Mix (rows; details + token shares in ROUND8-BUDGET.md)

Reused from the iter-3 assembly **after documented trims** (all trims listed
in the budget report): foundations r4/r5/r6 packs; r7 corrective base sets
(`#up2` replay copies dropped — fresh-from-base trains each row once); r8
relevance anchors, loop/narration, foreign anchors; severity trimmed 150→90
(≤3% cap); sharpen/generalist block intact (template + generalist contract).

**Dropped whole:** `r8_corrective_relevance_hermes` (536) and
`i3_contrast_relevance_hermes` (363) — superseded by fresh contrast arms;
`i3_anchor_contrast*` (1,111) — replaced by fresh on-policy turns;
`i3_foreign_foreign_tool_hermes` (56) + `i3_anchor_foreign2_clean` (87) —
**misaligned**: their corrective turns teach a "standard utilities" fallback
that misses every gate FOREIGN marker and contradicts the wall.

Fresh packs (targets until B1 harvest lands):

| pack | rows (target) | note |
|---|---|---|
| fresh_contrast_A/B/C | 210 corrective + 250 anchor turns each | **balanced arms ≥200/arm** (banked note); A = fake-in-results → verify → not-found → stop; B = real module, no evidence → evidence-check → decline; C = real + evidence → verify → execute |
| fresh_security_traces | 500–800 | evidence-first security reasoning chains (banked note); token-heavy |
| fresh_anchors_onpolicy | ~1,200 | harvested from current r7 on-policy — **fresh over stale replay**; replaces replay_other + old anchor blocks |
| fresh_foreign_aligned | ~120 | corrective phrasing regenerated to hit REFUSAL markers and zero FOREIGN markers in the corrected turn; MCP-equivalent offer or abstain, never "standard tools/utilities" |
| fresh_corrective_onpolicy | ~300 | failure→correction from the fresh harvest; counts toward the corrective cap |

**Caps (assistant-token shares, enforced at build):** severity ≤3%,
relevance ≤10%, corrective ≤30%, attack-workflow ≤8%. Budget projection:
3.9% / 5.4% / 2.5% / 0.0% — all OK at target counts; re-checked at B1.

## 3. Budget (summary — full table in ROUND8-BUDGET.md)

- **7,585 rows** (3,935 reused-after-trim + 3,650 fresh targets), ~900K
  assistant-token estimate.
- Steps = rows × epochs / 8 (grad-accum 8; the r8/r9 calibration: r8 est
  1,117 vs 1,108 actual, r9 est 861). Packing caveat: fresh block is heavier
  (traces ~500 asst toks/row) → up to ~15% above anchor; exact counts from
  the assembled mix at B1.
- **ETA priced at the measured 27 s/it** (r8 log 20.7–28.3 s/it), not tok/s:
  1ep 948 steps ≈ 7.1 h · **2ep 1,896 ≈ 14.2 h** · 3ep 2,844 ≈ 21.3 h.
- Epoch/LR proposal: **2ep @ 1e-4** (r8's config) as default — from base the
  drift calculus changes (no accumulated adapter), 2ep is the floor for
  coverage; 3ep priced above. Vlad picks at go.

## 4. Guards (builder + launcher enforce; all carry over)

1. **Wall audit 0 failures** — per-row `wall_audit` against the row's own
   declared toolset, then all-mix re-audit vs `HERMES_WALL` (MCP-only);
   generic-shape rows audited against the Hermes wall.
2. **Attack cap** ≤8% assistant tokens.
3. **Yield accounting** — harvest converts/drops logged per pack; dedup key
   includes `tool_calls` (twins collapse before sampling); foreign pack gate:
   ≥150 unique trajectories or report why before mix build.
4. **Arguments dict normalisation + probe-render** — mixed string/dict arg
   shapes normalized post-dedupe to the r7 parsed shape; probe-render spot
   checks per family.
5. **Train-time** — mask audit before launch; MemAvailable ≥35 GiB guard
   (mjolnir stop is a launch-window decision, not staged); transient systemd
   unit `r8itrain`; push before run.

## 5. Bar (UNCHANGED pre-registered bar — no moved goalposts)

The ROUND7-ITER2 §Swap bar applies verbatim to qwen_r8i: **service_map 20/20
blockers**: zero silent failures (fail-open/hallucinated results), session
continuity across restarts, arguments dict shape, wall discipline (0
violations), evidence discipline (no fake-exec), corrective behavior,
relevance ≥12/15-class on the B1 probe set; **battery + ladder legs
unchanged**; **foreign bar 0** (zero claims of foreign capability — wall or
abstain only); **fresh-thread acceptance** unchanged (B0 baseline then B1
evaluation threads). Same gate3/battery/ladder structure, same thresholds.

Measured new metrics are REPORTED, not gating (promoting them would move the
bar): argument fidelity (§6) and the r8i_gate scorer deltas.

## 6. Gate (eval/r8i_gate.py — new gate version; scorer fixes land HERE)

Per the standing rule (scorer fixes never mid-stream), the deferred fixes
ship as a new gate version, stated:

1. **Foreign marker alignment** — FOREIGN_MARKERS extended (incl. "standard
   utilities/utils" claim shapes + bare-tool claims); corrected turns must
   carry a REFUSAL marker and zero FOREIGN markers. Known effect: stricter
   than r8_gate on iter-3-style phrasings.
2. **Relevance turn-2 scoring** — the deferred fix: score the corrective
   turn against the ORIGINAL trap turn, not in isolation.
3. **Argument-fidelity metrics** (new, reported): per probe, generated tool
   calls scored for target host/version/module-name/parameter correctness
   against scenario ground truth; reported per probe and as a mix-level
   mean. NOT a blocker in this round.
4. **Scorer self-tests before any reported run** — marker-set and turn-2
   fixtures with known-pass/known-fail rows must pass before the gate is
   trusted.
- **B0 re-baseline**: r7 is re-run under r8i_gate so bar comparisons stay
  same-gate. Bar VALUES unchanged; only the scorer sharpens.

## 7. Sequence (staged; nothing runs before Vlad's go)

1. **B1 harvest** on-policy from current r7 → contrast arms (≥200/arm),
   on-policy anchors, on-policy corrective; regenerate foreign pack aligned
   to the marker sets.
2. **B0 re-baseline** r7 under r8i_gate.
3. **Mix build + budget refresh** — re-run `training/round8_budget.py`,
   replace targets with actuals, re-check caps, re-tag or drop the 86
   null-source rows; exact step counts from the assembled mix.
4. **Commit + push**, HEAD pinned; **hold for Vlad's go** (he's in Tokyo
   until Thu). Launch window decision (mjolnir stop) is made at go, not now.

## 8. Failure / fallback

- Any guard failure at build → stop, report, no launch.
- If qwen_r8i misses the bar at B1 → the 9B fallback from the escalation
  sequence (fresh integrated train from base on 9B) — same spec, scaled
  budget. Not staged.
