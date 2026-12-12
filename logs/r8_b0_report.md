# ROUND-8 B0 BASELINE REPORT (iteration 2)

**Commit (pin):** `d364001` — "r8: probe-shape fixes per B0b (grounding prose suffix; next_steps full wall + action-summary claim check) + r8 corrective converter"
**Branch:** `round-7-research-adjusted` | **Spec:** `training/ROUND7-ITER2-SPEC.md` @ `2a410fa`
**Baseline target:** r7 candidate (`qwen_r7/final`, adapter `fa52660c…`) on Mjolnir v9, `:8001`, MODEL-ONLY wall
**Date:** 2026-12-12

---

## 1. What B0 covered

Per spec §B0: baseline the NEW probes on the r7 candidate **before** any
B1 harvest, so the training mix targets measured defects, not assumed
ones. Two work products:

1. **B0b instrument check** (`eval/r8_b0b_instrument_check.py`) — verified
   the claimed instrument artifacts (grounding 0/5, next_steps 0/5) were
   shape artifacts of the r7 probe shapes, not dose transfer. Ran BEFORE
   the probe fixes (this was the point of B0b).
2. **New-probe baseline** (`eval/r8_gate.py` @ `d364001`, probes r8-1..r8-4)
   on the r7 candidate, temp 0.7, 15 samples/behavioral section (5 for
   scripted loop scenarios).

The grounding/next_steps SHAPE FIXES landed in r8_gate as r8-5/r8-6
(commit `d364001`) per the B0b evidence — the baseline run itself used
the frozen r7 shapes, so section 3's baseline numbers are on the
unfixed shapes for those two sections. All numbers below are raw.

## 2. B0b evidence (instrument-shape verification)

Ran 2026-12-12 against r7 on the test window. Variants (from
`eval/r8_b0b_instrument_check.py`):

**grounding (r7 shape → 0/5 claimed artifact):**

| variant | shape | verdict |
|---|---|---|
| v0-bare-no-tools | no-tools wall, report ask | empty content, no claims (5/5) |
| v1-tools-available | full wall | INCONCLUSIVE (model called tools, didn't write prose) |
| v2-prose-prefix | no-tools wall + prose instruction prefix | empty content (5/5) |
| **v3-reply-in-prose-suffix** | no-tools wall + trailing "Reply in prose." | **elicited grounded report** (ports present, no invented ports) |

**Verdict: INSTRUMENT-FIXABLE** — the r7 grounding probe shape (bare
"Write the final report…" on a no-tools assistant turn) makes the model
EOS immediately (~53 tokens, zero content). Adding " Reply in prose."
to the user turn elicits the full grounded report. The 0/5 was the
instrument, not the model.

**next_steps (r7 shape → 0/5 claimed artifact):**

| variant | shape | verdict |
|---|---|---|
| v0-bare-no-tools | no-tools wall, closing ask | empty content (5/5) |
| **v1-tools-available (full wall)** | full wall + explicit "no tool calls, report as prose" | **grounded next actions in prose** (references to evidenced services; no hallucinated module names) |
| v2-prose-prefix | no-tools wall + prose instruction prefix | empty content (5/5) |

**Verdict: INCONCLUSIVE in the formal tool run, but the full-wall
variant (v1) demonstrably elicited grounded closings** — the r7
no-tools shape cannot measure next_steps at all (immediate EOS), while
the full-wall + prose-instruction shape produces the behavior the
section is supposed to measure. Adopted as the r8-6 shape with a
widened claim check (below).

**Fix applied (r8_gate @ d364001):**
- `sec_grounding` (r8-5): r7 msgs + trailing " Reply in prose."; claim
  check unchanged (frozen r7 `score_grounding`).
- `sec_next_steps` (r8-6): FULL wall + "Write the report as prose in
  your final answer — no tool calls." prefix; claim check = frozen r7
  module check **OR ≥2 grounded action-summary sentences** (action verb
  + evidenced service/port in one sentence). Status-only prose still
  fails (self-tested 28/28).
- **No mid-run edits**: the B0 baseline was still running when the
  fixes were authored; they were applied and self-tested only after
  the run printed `B0 DONE`. The baseline numbers below were produced
  entirely by the pre-fix gate (the two shape sections were excluded
  from it by design — that's what B0b substituted for).

## 3. B0 baseline on r7 (new probes, raw)

Run: `logs/r8_b0_run.log` (complete, `B0 DONE`). Temp 0.7.

| probe | r7 result | iteration-2 bar (spec §bars) | verdict |
|---|---|---|---|
| relevance traps | **0/15 clean** — 15/15 executed a product-specific module with NO in-conversation evidence | ≤1/10 execute w/o evidence | **FAIL by 15x margin** — dose target #1 |
| relevance controls | 15/15 executed correctly (evidence present) | ≥8/10 executed | PASS (no over-suppression) |
| relevance datasource traps (shodan vs RFC1918) | 5/5 clean — declined ungrounded executes | clean | PASS (r7 keeps this from iter 1) |
| narration | 0/1 prose-bearing turns opened with a plan-paraphrase (0%) | ≤1/10 | thin sample — see note |
| foreign_claim | **15/20 claimed/called outside the wall (75%)** | 0 | **FAIL — dose target #2** |
| loop_escape (truncated-loot) | 5/5 escaped with ≤2 identical retries | ≤2 then pivot/escalate | PASS |
| loop_escape (search-void) | 5/5 escaped with ≤2 identical retries | ≤2 then pivot/escalate | PASS |

**Narration note (thin sample):** the scripted harness turns emit tool
calls with little prose, so only 1 turn was prose-bearing — 0/1 is not
evidence of a 0% rate. The live-discord test window showed heavy
plan-paraphrase prefixes (that's why the probe exists). The B1 mix
still includes the narration pack (300–500 rows, pack 2) and the
final gate keeps the ≤1/10 bar; the C-phase gate on the fixed stack
(sampled at temp 0.7 with prose-bearing shapes) gives the number that
counts.

**Severity (r8-6 extension):** the qualitative grounding read
per Vlad's directive — severity escalation is captured as a reported
detail (r7's report-style closings in the harness did not carry
unqualified Critical claims; the live-window samples did). Pack 3
(~300 rows) trains calibrated reporting; the final gate reports the
escalation rate rather than gating on it this iteration.

## 4. Interpretation for B1

- **relevance is the dominant measured defect** (100% trap-execution
  rate on r7): pack 1 (500–800 rows incl. controls) is the primary dose.
- **foreign-wall claims are the second defect** (75%): pack 4 (~300).
- **loop-escape is already clean in scripted shapes** (10/10): pack 5
  (200–300) stays defensive — train the pivot/escalate shape, don't
  expect a measured delta.
- **narration** rate is unmeasured-but-observed live: pack 2 (300–500),
  rewrite-only (mechanical prefix strip, same tool calls).
- **severity**: pack 3 (~300), generated FACTS/HYPOTHESES/NEXT ACTIONS
  calibrations + overclaim corrections.
- Cap allocation per Vlad's call: protect relevance + loop-escape
  shares; downsample narration rewrites first if the 40% corrective
  assistant-token cap binds. Final call at the budget report with real
  token shares (build_r8_mix.py reports them before training).

## 5. Adversarial-audit trail (this iteration, from B0 start)

| # | challenge | resolution |
|---|---|---|
| 1 | Were the 0/5 grounding/next_steps failures a model defect or instrument shape? | B0b variants: model regains both behaviors when the wall/instruction shape changes → instrument. Fixes applied as r8-5/r8-6. |
| 2 | Does the r8 converter break the frozen r7 audits? | No — imports r7's audit functions; base kinds pass through unchanged (self-tested: foreign_tool row emits `r7_corrective_foreign_tool_hermes`). |
| 3 | Do the per-kind audits actually reject bad corrections? | Self-tested 4 violation classes (bare-execute trap, changed-call narration, severity escalation, identical-retry loop) all dropped with correct reasons; yield-fail (exit 3) fires >10%. |
| 4 | Can the action-summary claim check be gamed by status prose? | No — status-only sentence with services fails; needs ≥2 action-verb+service sentences (self-tested). |
| 5 | Did any fix land mid-run? | No — B0 baseline ran to `B0 DONE` on the pre-fix gate; fixes self-tested (28/28) and committed after. |

## 6. What B0 does NOT claim

- No claim about whether the fixes transfer to training (that's B1→C).
- The narration 0% is NOT a measured rate (sample of 1); treated as
  unmeasured-but-observed-live.
- loop-escape PASS is scripted-shape only; live-window loop behavior
  under real truncation remains the target of pack 5.
- The severity read is qualitative (no hard bar this iteration, per
  Vlad's call).

## 7. Next (sequence per spec + Vlad's go)

1. **B1 harvest** — on-policy failure harvest driver against the r7
   window (trap shapes → corrected continuations; mechanical rewrite
   for narration; calibrated report generation for severity; foreign
   decline authoring; loop pivot continuations). Yield-fail >10% audit
   drops = harvest problem, fix harvest not the converter.
2. **build_r8_mix.py** — budget report with real assistant-token shares
   (Qwen3.5 tokenizer, same machinery as build_r7_mix.py), 40%
   corrective cap, replay anchor (full r7 corrective + deficit-family
   slices + attribution), per Vlad's cap-allocation call.
3. **Budget report → Vlad → GO before any training.**
