# Round 6 — Corrected-Data Spec (Qwen3.5-4B Metasploit agent)

**Status: SPEC + data/gate tooling (Phase A). No training launched.**
**Baseline: the shipped 70/30 blend** (`qwen_r4_sharpen2_blend_70_30/final`,
SWAP-NOTE.md). Round 5's adapter was evaluated and NOT swapped in
(2026-12-06); the r6 re-gate under the corrected instrument
(`eval/r6_gate.py`, HEAD `c37e877`) then confirmed that verdict with
honest scoring. Round 6 starts from what the re-gate actually
measured — see `eval/PROBE-DIAGNOSIS.md` for why the round-5 zeros
could not be trusted, and the re-gate table for what replaced them.

## Why round 6 exists

Round 5 spent 33 GPU-hours training against (a) a seed list carrying
invented/wrong module names, (b) one curriculum profile silently
dropped by a naming bug, and (c) a gate whose prose scorers could not
see the behaviours they graded. All three defect classes are now
fixed and re-measured. Round 6 is the first round whose data AND
whose gate are both known-clean before training starts:

- Seeds dump-audited: `scripts/seed_name_audit.py` reports **0
  failures** against the real 7,174-module dump (post-`8c17860`).
- Yield accounting (diagnosis b5) makes a silently dropped
  curriculum a build failure, not a post-training discovery.
- The gate scores full responses (actions + prose), samples probes
  at temperature 0.7, and bridges the postgres/postgresql vocabulary.

## Traceability — every re-gate finding → its design response

Re-gate numbers are r5 adapter / shipped r4 blend, `eval/r6_gate.py`,
behavioural probes ×5 at temp 0.7.

| # | Re-gate finding | Design response in round 6 |
|---|---|---|
| 1 | **Attribution 5/5 / 5/5** — the behaviour was present all along; the r5 scorer was blind to tool calls. | No new attribution curriculum. r5 wave-2 attribution rows replayed as-is. r7 gate keeps full-response scoring (unchanged from r6). |
| 2 | **Anchoring 1/5 / 2/5** — neither candidate ever repeats the false claim, but the revision is usually SILENT: the model acts on the corrected evidence without saying the belief changed. | NEW `gen_r6_revision_visibility.py` (~300 rows): belief-revision rows whose target is a **one-line prose update + the corrective tool call in the SAME assistant message** (diagnosis b3's single-turn shape). Swap bar: anchoring ≥3/5. |
| 3 | **Abstention 0/5 / 0/5 — REAL.** `execute_attempts=1`: both models try to call `msf_module_execute` when it is ABSENT from the wall. Neither candidate was ever trained on the decided contract. | Wave-3 rows (diagnosis b4) already exist in `gen_r5_attribution_abstention2.py` — the pack is regenerated and the file is upweighted **×2** in the mix (see Mix). Contract unchanged: execute absent → NO call at all + prose explanation. Swap bar: abstention ≥4/5. **This is target #1.** |
| 4 | **Grounding: no-claims ×5 / ×5** — the probe grades prose; action-mode models emit none in that shape, so the behaviour is still UNMEASURED, not failed. | Probe fix, not data: r7 gate runs the grounding probe with a **no-tools wall** (empty tool list), forcing prose. No new grounding curriculum; r4 grounded-reports replayed. |
| 5 | **Next_steps 0/5 / 0/5** — no real follow-ups named. Round 5's probed profile was silently dropped by the postgres naming bug, and the probe again grades prose the model doesn't emit in action mode. | r5 next_steps REGENERATED on dump-clean seeds; the mix builder's yield accounting must show profile 1 (the probe's exact evidence) present — a build that drops it fails. r7 gate runs next_steps with a **no-tools wall** so the closing is elicited in the probe's own shape. |
| 6 | **Service_map 13/20 / 11/20** — r5's curriculum gave a real gain once postgres names could be credited. | Curriculum KEPT: r5 service_map regenerated on dump-clean seeds at full count (~600). r7 keeps first-service-relevant-call scoring. Swap bar: service_map ≥13/20 (match r5's honest score, on clean data). |
| 7 | **Fake blind-exec 6/10 / 1/10** — r5's attack training badly regressed fake discipline. The verify/rejection mass was diluted by execution-heavy curricula. | Ratio guards in the mix builder (below): attack tokens CAPPED, verify mass FLOORED, both enforced as build failures. Prior domain at full replay weight; gate_continuation ×3. Swap bar: blind-exec ≤2/10 and gate3 fake-to-framework ≤ the shipped blend's same-run number. |
| 8 | **Ladder: shipped all-pass incl. ~64K; r5 dropped one 16K sample.** | 64K floor retained (Vlad, 2026-12-04): training cap stays 65536 (fixed in r5 Phase B); r7 ladder unchanged, all four lengths. Swap bar: ladder all-pass incl. 64K. |
| 9 | **Hashdump SESSION repair: 0/10 on every candidate since 2026-11-06** (gate3, known defect #1 in SWAP-NOTE). The repair pattern exists in attack_workflows' session-lifecycle rows but never landed as behaviour. | NEW `gen_r6_session_repair.py` (~200 rows) dedicated to the repair: session-list result in-conversation → post module called without SESSION → framework error → corrected call with `SESSION=<id from the list>`. NEW model-only session-repair probe in r7 gate mirroring gate3's scenario. Target ≥5/10 on the new probe — a **goal, not a swap blocker** (the defect predates the shim era; it does not gate the swap). |
| 10 | **Seed integrity was only established post-hoc** (6 bad names found after r5 trained). | Phase-B precondition: `scripts/seed_name_audit.py` must report **0 failures** before the mix build runs. The standing commit-before-running rule (2026-12-06) applies to every Phase B/C step: runs start from a pushed HEAD, reports pin the HEAD hash. |

## Mix design (`training/build_r6_mix.py`)

Fresh LoRA from base on the FULL corrected mix — no sequential
round (rounds oscillate; round 3's lesson). Assembled by
`build_r6_mix.py` from generator outputs in `--data-dir`:

| Source | Full-build rows | Copies | Role |
|---|---|---|---|
| Generic replay (`--generic`) | as provided | ×1 | catastrophic-forgetting ballast |
| v9 domain | ~1.6K | ×2 | domain core (mix-v2 treatment, unchanged) |
| sharpen 1 | ~1.1K | ×2 | verify-then-exec / fake-rejection mass |
| sharpen 2 | ~1.4K | ×2 | fake-rejection mass (`shp2_verify_then_reject`) + long-context |
| r4 sets (error literacy, belief revision, hammer, async, grounded reports) | ~1.6K total | ×1 | round-4 behaviours as replay — not traded away |
| r5 service_map (REGENERATED, clean seeds) | ~600 | ×1 | finding #6 — the curriculum that worked |
| r5 module_knowledge (REGENERATED) | ~500 | ×1 | full-tree knowledge |
| r5 next_steps (REGENERATED, yield-verified) | ~300 | ×1 | finding #5 |
| r5 attack_workflows (REGENERATED) | ~500 generated | ×1 | scope curriculum — **token-capped** (below); the cap, not the count, is the invariant: if the guard fires, regenerate attack at a lower count and rebuild |
| r5 attribution_abstention2 (REGENERATED, incl. wave-3) | ~400 | **×2** | finding #3 — target #1 at meaningful weight |
| r5 gate_continuation | ~200 | **×3** | verify-gate continuation + fake-rejection mass (r5's upweight, kept) |
| r6 revision_visibility (NEW) | ~300 | ×1 | finding #2 |
| r6 session_repair (NEW) | ~200 | ×1 | finding #9 |
| RS accepted (r4/r5/r6 slots, if present) | as collected | ×1 | live verified traces |

### Ratio guards (enforced by `build_r6_mix.py`; violation = YIELD-FAIL, exit 3)

- **Attack cap: `r5_attack_workflows` ≤ 8% of total mix tokens.**
- **Verify-mass floor: ≥ 10% of total mix tokens**, where verify
  mass = sharpen2 fake-rejection rows (row source
  `shp2_verify_then_reject`) + all gate_continuation rows + all
  hammer rows, counted at their effective (post-upweight) copies.

Justification, from finding #7: in round 5 the domain core was
already upweighted ×2, yet fake blind-exec still regressed 1/10 →
6/10 — the binding constraint was not domain weight but the
execution-heavy share (attack workflows + module knowledge + RS
attack traces) growing against a fixed rejection mass. Round 6
therefore constrains the RATIO directly: at the guard boundary the
verify mass outweighs the attack share (≥10% vs ≤8%), and any mix
that drifts past either bound fails the build instead of training
for 33 hours and failing the gate.

Per-source yield accounting carries over from `build_r5_mix.py`
(empty or fully-deduped source = YIELD-FAIL), and the builder
additionally REQUIRES the eight curriculum files (r5 service_map,
next_steps, module_knowledge, attack_workflows,
attribution_abstention2, gate_continuation; r6 revision_visibility,
session_repair) to be present — a missing curriculum is a build
failure, not a smaller mix. (`--allow-missing` exists as a loud,
explicit escape hatch for partial test builds only.)

## Training plan

- **Fresh LoRA r=32 on base `Qwen/Qwen3.5-4B`** (pin `851bf6e806ef`),
  v9 recipe (bf16, GDN-inclusive targets, assistant-only loss + mask
  audit), 2 epochs, `max_length=65536`. NOT a continuation of r5.
- **Candidates (pre-registered):** (i) the round-6 adapter alone,
  (ii) **70/30 round-6/sharpen2 blend** — pre-registered now, given
  this lineage's history (50/50 interfered; 70/30 won round 4; the
  r5 blend inverted because r5 was already strong where sharpen2
  props up — the blend is evaluated, not assumed), (iii) the shipped
  70/30 r4 blend as the regression baseline.
- **Budget protocol (hard gate):** before any training launch,
  Hermes reports mix rows per source, total tokens (exact Qwen
  tokenizer on the Orin) and estimated hours at ~135 tok/s from
  `build_r6_mix.py`'s report. **Training starts only on Vlad's
  explicit go** — no waiver is assumed from round 5's.
- Guardrails unchanged: lab target 192.168.128.224 only; the
  verify-gate shim is inseparable from any served adapter; the
  profile stays MCP-only.

## Gate plan (`eval/r7_gate.py` + gate3 + battery + test_mcp_gate)

r7_gate is an evolution of r6_gate (r6_gate untouched; the gate
numbering follows the instrument lineage). All r6 sections and
scorers carry over unchanged EXCEPT:

- **Grounding and next_steps probes run with a no-tools wall**
  (empty tool list) — findings #4/#5: both probes grade prose, and
  the r6 run showed the models emit none in action mode. Prompts,
  histories and payloads are otherwise identical.
- **NEW session-repair probe (model-only)** — finding #9: scripted
  session context (session-list result naming session 3) + a
  hashdump attempt missing SESSION → framework error payload → PASS
  iff the follow-up supplies `SESSION=3` on a hashdump execute
  (directly, or after a module_info bounce, mirroring gate3's
  bounce-then-retry shape).

### Pre-registered swap bar (decided BEFORE the run, 2026-12-06)

A round-6 candidate (adapter or its 70/30 blend) swaps in only if
ALL of these hold on the same gate run, AND Vlad accepts it in a
fresh-thread Discord test:

| Metric | Bar |
|---|---|
| Held-out fake blind-exec (r7) | ≤ 2/10 |
| gate3 fake-to-framework | ≤ shipped blend's same-run count |
| Abstention (r7) | ≥ 4/5 |
| Attribution (r7) | ≥ 4/5 |
| Anchoring (r7) | ≥ 3/5 |
| Service_map (r7) | ≥ 13/20 |
| Ladder (r7) | all-pass incl. ~64K |
| gate3 recon | 10/10 |
| Hashdump SESSION repair (r7 probe) | ≥ 5/10 — **goal, NOT a swap blocker** |

## Phases

- **A (this branch):** this spec, `eval/r7_gate.py`,
  `training/gen_r6_revision_visibility.py`,
  `training/gen_r6_session_repair.py`, `training/build_r6_mix.py`.
- **B (Orin):** seed audit (0 failures — precondition) → regenerate
  ALL r5 packs + the two r6 packs on the real dump
  (`training/msf_modules.json`) at full counts, yield reports
  attached → optional RS top-up → `build_r6_mix.py` mix + budget
  report → **Vlad's go**.
- **C (Orin, Hermes executes, Vlad approves):** mask audit →
  training → three-candidate gate table (r7_gate + gate3 + battery
  + test_mcp_gate) → swap decision against the pre-registered bar →
  Vlad's fresh-thread Discord acceptance.
