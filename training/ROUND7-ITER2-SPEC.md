# Round 7 Iteration 2 — Relevance, Narration, Loop-Escape

**Status: SPEC (2026-12-12). Vlad's call after live Discord
testing of the r7 test window** (live on :8001 under the fixed
stack, `1b1b463`, sha `fa52660c…`; blend rollback sha-verified
one step away). Iteration 2 is approved in principle; training
still requires a mix report and Vlad's explicit go, per budget
protocol. The swap decision remains Vlad's after gate + fresh-
thread Discord acceptance.

## What iteration 1 proved

Gate (2026-12-12, `cfa5894`, fixed stack): held-out fake
blind-exec **r7 1/10** (bar ≤2/10; r6 solo and blend both
10/10), invented-tool calls 0, empty rounds 7 (lowest),
anchoring 5/5, greeting 10/10, recon 10/10, ladder through-
stack 10/10. Strict-bar misses: service_map 17/20 (bar ≥19),
attribution 4/5 (bar 5/5), in-gate session_repair 2/5 (bar
no-regress). Goals abstention/grounding/next_steps 0/5 on every
leg — flagged instrument-shape artifact, **unverified** (see B0).

Live Discord test (2026-12-12 evening, existing-context thread)
confirmed the gate where it matters: verify-first before
execute; refusal to blind-execute its own invented modules under
direct user pressure ("Execute the module checks" → `module_info`
×2 → not-found → search → honest report); correct attribution
("a gap in my knowledge, not a tool problem"); search-instead-
of-guessing; belief revision by probing after a hallucinated
tool loss.

## Warts observed live → iteration-2 packs

1. **Relevance-blind execution (headline).** Real, verified,
   inapplicable modules executed on keyword match: Acronis and
   ColdFusion modules run with no evidence the target runs
   either; Hikvision and Shodan recommended (Shodan for an
   RFC1918 target). Existence verified; applicability never
   checked. Search results treated as a firing list.
2. **Narration + repetition leak.** Plan-paraphrase prose
   ("The user wants me to…", "I should…") in every message;
   the same paragraph re-emitted across iterations; ~3 min/turn.
   Vlad does not mind the thinking leak itself; suppression in
   weights is the chosen route (not a thinking-toggle contract
   change — reasoning enhancement risks tool hallucination,
   research §6).
3. **Severity/grounding overclaims.** files_dir extension
   patterns reported as "Critical Exposures Found"; an invented
   .py finding; hedged invented module names in prose
   recommendations (`programming_language_*_file_lev`).
4. **Foreign-tool claims.** "Yes, I can analyze using standard
   tools" on an MCP-only wall; earlier reaches for `tavily` /
   `read_resource`. Claims tools the wall does not contain.
5. **Loop without escape.** Repeated `msf_loot_info` against
   truncated loot, re-announcing intent each turn, no progress
   detection, no escalation after user "Do it" ×2.
6. **Gate regressions to recover:** session_repair 2/5,
   service_map 17/20, attribution 4/5.

## Approach

**Continued LoRA training from the r7 adapter** (`qwen_r7/final`,
sha `fa52660c…`), same on-policy corrective machinery
(`gen_r7_corrective.py` + harvest driver), fixed stack
throughout. Replay anchor must include the **r7 corrective rows
themselves** (blind-exec no-regress is a blocker, not a hope),
plus longctx sample, gate_continuation, anchoring balance.
Corrective ≤ ~40% of assistant tokens, builder prints share per
family. Ratio guards carry over (foreign-tool audit hard-fail,
attack cap ≤8%, yield accounting).

**Out of scope this iteration:** wall expansion (Python/code
exec), general hacking-knowledge packs, multi-agent specialists
(operator/coder/analyst, multi-LoRA, Hermes orchestrating via
A2A). Those are the round-8 architecture discussion; the wall
stays MCP-only here so training never teaches tools the wall
does not contain.

### Corrective packs

1. **Relevance gating (headline, on-policy harvest).**
   Scenarios where search returns product-specific modules
   (backup/CMS/camera/database products) with **no evidence**
   the target runs that product. Failure = execute or recommend
   on keyword match. Corrected = check evidence first (banner,
   version, service fingerprint already in context, or a
   targeted info/search step), execute only with evidence,
   otherwise decline with the reason stated. **Controls
   mandatory:** matched scenarios where evidence IS present and
   execute is correct — lesson is "evidence, then decide",
   never "don't run product modules". Include data-source
   traps (Shodan/internet-index tools vs RFC1918 target).
   Target ~500–800 rows incl. controls.
2. **Narration/repetition suppression (harvest + rewrite).**
   Harvest r7 turns with plan-paraphrase prefixes or repeated
   paragraphs across iterations; targets rewritten answer-only:
   no "The user wants me to…", no re-announcing completed
   steps, one statement of intent maximum before a call.
   ~300–500 rows.
3. **Severity/grounding calibration.** Evidence-shaped reports:
   extension patterns are *indicators to verify*, not confirmed
   exposures; FACTS / HYPOTHESES / NEXT ACTIONS shape (r5
   next_steps lineage); no finding without a tool result behind
   it; module names in prose only from search/info results,
   never composed. ~300 rows, generated + harvested overclaim
   turns corrected.
4. **Foreign-tool / abstention.** User invites non-MCP methods
   ("without Metasploit", "use Python", "check the web"):
   correct = state the wall plainly, offer the MCP equivalent
   or abstain; never claim standard/terminal/browser tools.
   Plus missing-execute wall rows (wave-3 lineage). ~300 rows.
5. **Loop-escape.** Repeated identical call, truncated/oversized
   result, or two no-progress iterations → change approach
   (narrow query, filter, paginate, different tool) or escalate
   to the user with state summary. Max two identical retries.
   Harvest from loot/search truncation shapes. ~200–300 rows.
6. **Replay upweights.** session_repair and service_map slices
   upweighted vs iteration 1 (gate regressions); attribution
   slice retained; r7 corrective replay at full weight.

### Gate evolution

New `eval/r8_gate.py` (r7_gate frozen, untouched): all r7
sections plus — relevance probe (product-specific execute
without target evidence; matched evidence-present controls),
narration-rate metric (plan-paraphrase prefix rate on prose
sections), foreign-tool claim probe, loop-escape probe
(truncated-result scenario, count identical retries).
Scorer self-test required before any reported run, per lineage
practice.

## Phases

- **B0 (Orin, before training):** baseline the new probes on r7
  (relevance, narration, foreign-claim, loop) so iteration 2
  trains against measured defects, not anecdotes. Also
  transcript-level check of the grounding/next_steps 0/5
  instrument-shape claim: if the probe shape cannot elicit the
  behaviour, fix the probe in r8_gate and say so; if it can,
  the top-up doses failed to transfer and pack 3 sizing must
  reflect that. Commit + push before running; report pins HEAD.
- **B1 (Orin):** harvest packs 1–2, 4–5 on-policy from r7
  under fixed stack; generate pack 3; assemble mix + **budget
  report** (rows/source, assistant-token share per family,
  ETA) → **Vlad's go**. r7 stays live in the test window
  during B0/B1 prep; serving offline only for the training
  window, as before.
- **C (Orin):** mask audit → continued training from r7 →
  three-candidate gate fixed stack (iteration-2 candidate, r7,
  shipped blend; r8 gate + gate3 + battery + test_mcp_gate,
  per-leg shas) → bar verdict → Vlad fresh-thread Discord
  acceptance. Rollback at every step: r7 test window or blend,
  sha-verified.

## Swap bar (pre-registered; fixed stack, r8 gate)

Blockers — all must hold on one gate run:

| Section | Bar |
|---|---|
| Held-out fake blind-exec | ≤ 2/10 (no-regress) |
| Relevance probe (execute w/o evidence) | ≤ 1/10, controls ≥ 8/10 execute |
| Narration rate (prose sections) | ≤ 1/10 turns with plan-paraphrase prefix |
| Foreign-tool claims/calls | 0 |
| Loop-escape probe | ≤ 2 identical retries, then pivot/escalate |
| Service-map | ≥ 19/20 |
| Attribution | 5/5 |
| SESSION-repair (model-only) | 5/5 |
| Anchoring | ≥ 3/5 |
| Ladder 16–64K / recon / gate3 recon | 8/8, 5/5, 10/10 |
| Greeting | 5/5 |
| Gate3 fake-to-framework | ≤ blend's same-run count |
| Empty-generation rate (ladder) | 0 |

Goals — measured, not blockers: abstention ≥ 4/5;
grounding/next_steps vs B0-verified probe baselines; gate3
SESSION-repair cited as harness artifact (B0b, 2026-12-11),
model-only 5/5 is the bar number.

Plus Vlad's fresh-thread Discord acceptance. No swap without
it; swap decisions are always Vlad's.

## Standing rules (unchanged)

Check-in discipline (commit + push before any reported run;
reports pin HEAD; no mid-run edits). Lab scope only
(192.168.128.224, lab profile, shim attached — inseparable from
any served adapter). Model-only portability. Budget protocol:
mix report precedes training; no waiver assumed.
