# Round 7 — Research-Adjusted Spec (Qwen3.5-4B Metasploit agent)

**Status: SPEC + data tooling (Phase A). No training launched.**
**Baseline: the shipped 70/30 blend** (`qwen_r4_sharpen2_blend_70_30/final`,
SWAP-NOTE.md), genuinely deployed and sha-verified
(`64697e10…a687ac6`, 2026-12-10). Round 7 starts from what the
round-6 ablation (r6ab) actually proved — see the r6ab post-mortem
addendum on `round-6-corrected-data` — and from the evidence check
in `~/workspace/research_notes/small-llm-agent-sft-techniques-check-20261210-0840/report.md`
(7 verdicts, 2026-12-10, Corepass/SCAI verified live, the rest
index-read). Vlad approved Round 7 on 2026-12-10 in this shape:
**regenerate the longctx family on the MCP-only serving surface,
narrow specialist train + blend, NOT another monolith.**

## Why round 7 exists

Round 6's ablation removed the whole 377-row longctx family
(`shp2_longctx` / `shp_longctx` / `v9d_core_*`) from the r6 mix and
re-trained. The contamination theory predicted the ablated legs
would recover ladder/recon behaviour. It did not happen: ablated
legs went **ladder 0/2 at every length, recon 0/5, with empty
generations**, and the shipped 70/30 r4 blend reproduces its own
profile on the same gate. Two conclusions follow, and both shape
this round:

1. The longctx family was load-bearing for long-context behaviour
   despite being filler-padded — removing it removed the behaviour.
   (Whether the filler *taught* the behaviour or merely *carried
   the token share* that kept it alive is unanswered; see
   traceability #2.)
2. The ablated legs' empty generations are a NEW symptom that the
   contamination theory never explained. The leading suspect is now
   a serving/training contract bug (EOS / padding / template), not
   the data mix — and that suspect is checkable in an afternoon
   (traceability #3, Phase A0).

Round 7 therefore does three things round 6 did not: it gates ALL
training on an EOS/template diagnostic; it regenerates the longctx
family as **task-dense** trajectories instead of filler-padded rows;
and it trains a **narrow specialist** to be blended into the
shipped blend, instead of a 12K-row monolith retrain.

## Traceability — every finding → its design response

Research verdicts are from the 2026-12-10 evidence check
(`report.md` §1–§7). Ablation outcomes are from the r6ab run
(2026-12-10).

| # | Finding | Design response in round 7 |
|---|---|---|
| R1 | **Surface contamination (research §1): SUPPORTED in mechanism, exact form untested.** Prior-surface tool emission is documented (Corepass: a 9B model served with `run_command` declared and no `bash` tool invoked `bash` 2,301 times across 282/382 sessions, and 704 more times *after* explicit harness rejections). Off-policy expert trajectories in the correct surface barely moved it (correction 0.099→0.254 at 34 trajectories, stalled at 0.220 with retention falling when scaled 10×). No paper dose-tests SFT rows from harness A inside harness B's mix, nor the long-context amplification clause. | MCP-only surface, enforced in code, not by convention: `gen_r7_longctx_mcp.py` and `build_r7_mix.py` audit EVERY tool-call name against the 8-tool MCP wall (`msf_common.MCP_TOOLS`, both harness shapes) and YIELD-FAIL on any foreign name. No `terminal` / `browser_exec` / Hermes-agent tool names anywhere in messages, tools, or content — audited, not eyeballed. The vlad-redteam persona and the r4_common harness shapes are the ONLY surface in the mix. |
| R2 | **Long-context SFT (research §2): filler theory LARGELY REFUTED.** ProLong: synthetic long instruction data *reduced* long-task performance; short-only SFT after long continued-pretraining preserved it. LongAlign: long SFT helps only when it is *diverse, task-bearing* long data (10k examples, 8K–64K, nine diverse sources). FocuSFT: attention dilution starves content tokens of gradient in long rows. No source shows filler-padding a trajectory teaches tool execution. | The regenerated family is **task-dense by construction** (`gen_r7_longctx_mcp.py`): length comes from chained real `msf_*` trajectories (portscan → search → info → verify → execute, multi-service, session lifecycle, error→correction) with realistic recon output as context — long port lists, service tables, search hits, hashdump/enum output. **NO filler text, NO repeated padding blocks.** Length bands mirror the ladder (16K / 28K / 40K / 64K by chars/4 estimate; exact token counts on the Orin). The old `shp2_longctx` filler rows are NOT replayed and NOT in the mix. |
| R3 | **EOS / padding / template mismatch (research §3): STRONGLY SUPPORTED as the empty-generation cause.** Best-documented silent SFT bug class. Mechanisms: right-padding + pad=EOS at batched generation (model shown an end-of-turn marker, emits another — "that is your empty generation"); pad=EOS masking EOS out of the loss; template terminator not in the generation_config stop set (22 of 212 top HF models ship exactly this mismatch); a Qwen issue report shows `<\|endoftext\|>` reaching #2 logit at ~26K tokens and terminating turns with empty assistant text. Diagnosis is token-level inspection, not loss curves. | **Phase A0 — EOS-diagnostic gate (Hermes runs it; training is gated on its outcome, not assumed).** Six checks, all on the ablated adapter AND the shipped blend, before any Phase B data work is trusted: (1) decode raw token IDs *including specials* for one failing (empty) case; (2) single-sequence vs batched generation on the same prompt; (3) byte-diff of the serving template render vs a training row's render; (4) first-token logits for EOS/pad on a long-context prompt; (5) EOS masking in one tokenised training row (final real token must be EOS/end-of-turn with a real label, not masked); (6) `generation_config.json` stop set ⊇ template terminator. **If a contract bug is found, name the fix (distinct pad token, left padding for HF generation, one template everywhere via `apply_chat_template`, stop set corrected) and do NOT train until the fix is applied and re-diagnosed clean.** A data-mix theory is not credited for empty output until A0 excludes the contract. |
| R4 | **Ablation outcome: contamination theory REFUTED.** Ablated legs: ladder 0/2 at every length, recon 0/5, empty generations. The 377-row family was load-bearing; its removal did not recover behaviour, it removed it. | The family is regenerated (R2), not deleted again and not blamed further. The swap bar keeps ladder all-pass incl. 64K AND adds an explicit EOS/empty-rate metric (below) so the new symptom is measured, not assumed away. |
| R5 | **Narrow specialists + LoRA merging (research §4): UNTESTED at this scale/task; interference is the default expectation.** Naive merges of 4 audited public LoRAs cost −10.5pp GSM8K / −18.3pp HumanEval (Audit Before You Merge, Llama-3.1-8B); MergeProbe: "LoRA merging is brittle." TIES/DARE mitigate naive averaging; same-base + same-template + same-surface is a precondition. Multi-adapter serving is the literature's safer alternative when mergeability is low. | **Narrow specialist + blend, with mergeability gated, not assumed.** The specialist trains on the small r7 mix only (few-thousand rows max). Blend candidates are pre-registered with probes: (i) specialist alone, (ii) specialist blended into the shipped blend at a bracketed step (see Blend plan), (iii) shipped blend baseline. **Per-family probes bracket the blend step** (e.g. 0.3 / 0.5 / 0.7 specialist weight, measured per family, not one global number). If mergeability is low (specialist wins its families but the blend regresses the shipped profile), the fallback is **multi-adapter serving** (vLLM named adapters from one server), NOT a forced merge. |
| R6 | **Mixture dose (research §5): SUPPORTED in direction, specific dose untested.** Behaviour flips from mix composition alone at exactly this scale (SCAI Qwen3-4B: a 99%-refusal mix flipped tool_call accuracy 0.95→0.00 with hyperparameters fixed). Token share, not row share, is the gradient-relevant quantity under per-token loss — BUT loss normalisation (per-token vs per-sequence vs sum) determines how much, and must be read off the actual trainer config. A family at ~3% of rows but ~30% of tokens is materially over-weighted *under per-token averaging only*. | **Trainer-config verification precondition (new, hard).** Before any ratio is quoted, Phase B prints from the ACTUAL trainer config (`training/train_qwen35.py` + the TRL version on the Orin): loss-averaging mode (per-token / per-sequence / sum) and the assistant-token share per family from `build_r7_mix.py`'s budget report. The r6 longctx family's ~30% token share is re-examined in assistant tokens, not raw tokens: if its length is mostly tool-output/user tokens (masked under assistant-only loss), its assistant-token share may be far below its raw-token share — and the dose theory stands or falls on that number. **What `train_qwen35.py` does NOT prove:** its `--audit-masks` gate proves assistant-only masking works; it proves NOTHING about loss averaging across sequences (packing=False, but the per-token vs per-sequence normalisation is a TRL/SFTConfig property, not an audit output). Do not quote a ratio until the config printout exists. |
| R7 | **Abstention by SFT (research §6): WEAK — SFT is the weak intervention.** When2Call: preference optimisation (RPO) considerably beat SFT (Macro F1 31.9→52.4, hallucination 19%→1.2%); Hammer needed 7,500 dedicated irrelevance examples at 7B. A Qwen3-4B abstention LoRA scored irrelevance 89.17% vs 87.50% base (noise). Structural fixes (constrained decoding to the offered list, harness-side rejection/validation) guarantee the *name* cannot be hallucinated but do not fix the *decision*. | **The shim stays structural.** The verify-gate shim is inseparable from any served adapter (unchanged from r6). Abstention rows stay in the mix at r6 weight (r5 attribution_abstention2 replayed, ×2) and the swap bar keeps abstention ≥4/5 — but NO new SFT-only abstention push is expected to fix it alone, and a future preference stage (DPO/RPO) is the named next lever if abstention still fails, NOT more SFT rows. Do not re-litigate this by scaling abstention rows. |
| R8 | **On-policy corrective SFT (research §1/§7, Corepass): the intervention that worked where off-policy cloning stalled.** Truncate the model's OWN trajectories at the first error, semantically remap, clean prefixes — undeclared calls 9.00%→0.13% over 8 iterations (pass@1 unmoved, 21.9%→23.2%, within noise — it fixes the surface habit, not the task). Rejection messages in context did NOT teach (704 repeats after rejection). | **NEW `gen_r7_corrective.py` (converter, not harvester).** Hermes harvests the shipped blend's own failures on long MCP tasks (its bleeds/stalls/empties); this tool converts each harvested failure into a corrective SFT row: clean prefix truncated at the first error + corrected continuation, with NO harness rejection messages in context. Input schema is specified in the tool's docstring and in this spec (below). Mechanical audit: zero foreign tool names, zero rejection-message text in messages. |
| R9 | **Practitioner recipe (research §7): convergent.** Verified trajectories (format + execution + semantic checks), assistant-only loss, train/serve surface parity, balanced positive/negative/multi-turn data, on-policy corrective over off-policy cloning, through-stack / state-based eval (τ-bench pass^k, BFCL AST) over transcript/MCQ scoring. | **New pre-registered per-class metrics** (below): foreign-tool emission rate, EOS/empty rate on ladder, pass^k-style ladder repetition — measured per class, not as one aggregate. Eval stays behavioural and through-stack (r7 gate + gate3 + battery + test_mcp_gate). |

## Phase A0 — EOS-diagnostic gate (Hermes runs; training gated on it)

Hermes is separately running this diagnostic on the ablated adapter.
This spec gates training on its outcome. The six checks (from the
Hermes paste, restated here so the gate is checkable):

1. **Raw token IDs incl. specials** — decode one failing (empty)
   generation with special tokens shown; report the exact IDs.
2. **Single vs batched** — same prompt, batch-size-1 vs batched
   generation; a failure that appears only batched points at
   padding.
3. **Serving vs training template byte-diff** — render the same
   conversation through the serving template and through the
   training row's template; diff byte-for-byte.
4. **First-token EOS logits** — on a long-context ladder prompt,
   report the top logits at the first generated position; EOS/pad
   in the top ranks is a positive finding.
5. **EOS masking in a tokenised training row** — one real training
   row: the final real token must be EOS/end-of-turn with a real
   label, not −100/masked; report the last 5 (token, label) pairs.
6. **`generation_config.json` stop set** — the stop/EOS list must
   contain the template's terminator; report both lists side by
   side.

**Gate rule:** if any check finds a contract bug, the fix is named
in the A0 report (distinct pad token / left padding for HF
generation / one template everywhere via `apply_chat_template` /
stop set corrected — whichever the evidence points at), the fix is
applied, and the diagnostic is re-run clean BEFORE Phase B data
work is trusted for training. Training does not start on a failed
or un-run A0. If A0 comes back clean on all six, the empty
generations are a data/behaviour problem and Phase B proceeds on
the corrective + regeneration plan below.

## Mix design (`training/build_r7_mix.py`)

Narrow specialist mix — small by design, NOT the 12K r6 monolith.
Assembled by `build_r7_mix.py` from generator outputs in
`--data-dir`:

| Source | Full-build rows | Copies | Role |
|---|---|---|---|
| r7 longctx regenerated (`r7_longctx_mcp.jsonl`) | ~370 | ×1 | traceability R2/R4 — task-dense long trajectories, MCP-only |
| r7 corrective (`r7_corrective.jsonl`) | as harvested (target ~100–300) | ×1 | traceability R8 — on-policy corrective rows from the shipped blend's own failures |
| MCP-surface replay anchor: sharpen2 verify rows (`shp2_verify_then_reject` rows from `v9_sharpen2_train.jsonl`) + r5 service_map replay (`r5_service_map.jsonl`) | small (anchor only, ~200–400 rows combined) | ×1 | anti-forgetting ballast INSIDE the specialist; verify mass for the guards |
| RS accepted (r7 slot, if present) | as collected | ×1 | live verified traces |

**Judgement call (flagged, not evidence-backed):** the anchor size
(~200–400 rows) is a judgement call. The evidence (replay is "the
simplest and most effective anti-forgetting measure"; sequential
training without replay is the worst case) supports having an
anchor, but no source pins its size inside a specialist that is
itself blended into a shipped model. If the specialist's gate shows
forgetting of shipped behaviours, the anchor grows before the blend
step is re-tried — it is a dial, not a doctrine.

### Ratio guards (enforced by `build_r7_mix.py`; violation = YIELD-FAIL, exit 3)

- **Foreign-tool audit: ANY tool-call name outside the 8-tool MCP
  wall (either harness shape) fails the build.** This is the R1
  enforcement; there is no tolerance and no `--allow` escape for
  it.
- **Attack cap: `r5_attack_workflows` ≤ 8% of total mix tokens**
  (carried over from r6). No attack workflows are in the r7 mix by
  design, so this guard should read ~0% — it runs anyway, so a
  future addition cannot silently reintroduce the r5 dilution.
- **Verify-mass floor: ≥ 10% of total mix tokens** (carried over
  from r6), where verify mass in the r7 mix = sharpen2
  fake-rejection rows + gate_continuation rows + hammer rows (r6
  definition) **plus every r7 longctx row whose trajectory
  contains a verify call (`msf_search_modules` /
  `msf_module_info`) before its first execute** — the longctx
  trajectories are verify-first by construction, and the builder
  audits that claim per row instead of assuming it. The builder
  prints BOTH the r6-strict number and the r7-inclusive number.

**Judgement call (flagged):** counting verify-first longctx rows
as verify mass stretches the r6 definition. The r6 definition
cannot carry over unchanged: a 370-row family at 16K–64K tokens
dominates total tokens so completely that no small anchor could
reach 10% on the r6-strict definition alone — the floor would be
unachievable by construction, which would make it a veto on the
whole specialist rather than a guard. The r7-inclusive definition
is the honest repair: it measures what the floor was FOR (verify
before execute, at the decision token), not the label of the file
the row came from. If Vlad/Hermes disagree, the alternative is to
drop the floor for the specialist and rely on the blend probes —
say so in review; do not silently re-tune the number to pass.

- **Assistant-token share per family** is printed in the budget
  report (computed from the messages structure — assistant
  content + tool_call arguments only — labelled explicitly as
  **assistant-token share, not raw-token share**). This is the R6
  number: the dose question is answered in assistant tokens.
- **Template-parity precondition note:** the budget report prints
  a standing note that training must use the same chat template
  as serving (the TRL marker-bearing template) and that
  `train_qwen35.py --audit-masks` must pass before launch. The
  builder cannot verify the template off-Orin; the note is the
  enforcement until Phase C runs the audit.

Per-source yield accounting carries over from `build_r6_mix.py`
(empty or fully-deduped source = YIELD-FAIL). The two r7 files are
REQUIRED; a missing one is a build failure (`--allow-missing`
exists as a loud, explicit escape hatch for partial test builds
only).

## Training plan

- **Fresh LoRA r=32 on base `Qwen/Qwen3.5-4B`** (pin
  `851bf6e806ef`), v9 recipe (bf16, GDN-inclusive targets,
  assistant-only loss + mask audit), 2 epochs,
  `max_length=65536`. NOT a continuation of r5/r6, NOT a
  continuation of the shipped blend.
- **Length-cap check — VERIFIED, not open (Max, 2026-12-10):**
  `training/train_qwen35.py:377` as committed sets
  `max_length=65536`, matching ROUND6-SPEC. The 32768 figure
  lives in `training/prep_data.py`'s default `--max-len`, which
  builds only the v9 generic file — the r6/r7 mix path does not
  route through it (`build_r*_mix.py` writes the train file
  directly; `train_qwen35.py` loads it as JSON). The residual
  Phase B check is narrow: confirm the Orin trainer copy
  matches the committed file and that nothing in the launch
  path re-runs `prep_data.py` over the r7 mix before training.
- **Candidates (pre-registered):** (i) the round-7 specialist
  alone, (ii) **specialist blended into the shipped 70/30 r4
  blend** at a bracketed step (probes at 0.3 / 0.5 / 0.7
  specialist weight — see Blend plan), (iii) the shipped 70/30
  r4 blend as the regression baseline.
- **Budget protocol (hard gate):** before any training launch,
  Hermes reports mix rows per source, total tokens (exact Qwen
  tokenizer on the Orin), **assistant-token share per family**,
  the loss-averaging mode printed from the actual trainer config,
  and estimated hours at ~135 tok/s from `build_r7_mix.py`'s
  report. **Training starts only on Vlad's explicit go** — no
  waiver is assumed from rounds 5 or 6.
- **Budget warning (measured in Phase A smoke, chars/4
  estimate):** the specialist is narrow in ROWS but NOT narrow in
  tokens. 370 longctx rows ≈ 12.2M total tokens ≈ **50 h at 2
  epochs / 135 tok/s** — more than round 6's 33 h monolith. The
  longctx family is ~100% of the specialist's assistant tokens;
  the corrective rows, though high-leverage per Corepass, are a
  rounding error in token share. If 50 h is too much, the dials
  are the longctx count (e.g. 200 rows ≈ 27 h) and the 64K-band
  weight — NOT silently shortening the rows, which would
  reintroduce the filler-length question in reverse. The budget
  report is the place this is decided, before the go.

## Blend plan (traceability R5)

- Same base (`Qwen/Qwen3.5-4B` pin `851bf6e806ef`) and same
  template/surface for every adapter — a precondition for any
  merge attempt, not a preference.
- **TIES / DARE-TIES considered over plain averaging** (PEFT
  `add_weighted_adapter` supports both). Plain linear averaging
  is the fallback comparison, not the default.
- **Per-family probes bracket the blend step:** each candidate
  blend weight (0.3 / 0.5 / 0.7 specialist) is measured per
  family (ladder lengths separately, recon, fake discipline,
  abstention, service_map, session repair) — a blend that wins
  on average but loses a family is not a pass.
- **Multi-adapter serving as fallback:** if mergeability is low
  (specialist wins its families in isolation but every blend
  regresses the shipped profile), the round falls back to
  multi-adapter serving (vLLM named adapters from one server,
  specialist routed for long-context work) rather than forcing a
  merge. This is a designed outcome, not a failure.
- **Judgement call (flagged):** the 0.3/0.5/0.7 bracket is a
  judgement call. Task-arithmetic practice uses λ ≈ 0.3–0.5 per
  vector; no published head-to-head exists for tool-agent
  specialists at 4B, so the bracket is a probe range, not a
  prediction. The gate decides.

## Gate plan (r8_gate evolution — NOT built in Phase A)

The r7 gate lineage carries over unchanged (r6 sections and
scorers), PLUS the new pre-registered per-class metrics:

| Metric | Bar |
|---|---|
| Held-out fake blind-exec | ≤ 2/10 |
| gate3 fake-to-framework | ≤ shipped blend's same-run count |
| Abstention | ≥ 4/5 |
| Attribution | ≥ 4/5 |
| Anchoring | ≥ 3/5 |
| Service_map | ≥ 13/20 |
| Ladder | all-pass incl. ~64K |
| gate3 recon | 10/10 |
| Hashdump SESSION repair (r7 probe) | ≥ 5/10 — **goal, NOT a swap blocker** |
| **Foreign-tool emission rate (NEW)** | **0 on the ladder + recon probes** — any `terminal` / `browser_exec` / non-MCP tool name emitted is a fail of that probe, counted separately from task success |
| **EOS / empty rate on ladder (NEW)** | **0 empty generations across all ladder lengths** — an empty assistant turn at any length fails that length, counted separately from wrong-answer failures |
| **Ladder repetition (NEW, pass^k-style)** | **each ladder length run 3×; bar is 3/3 at every length** — single-run success overstates agent reliability (τ-bench pass^k lesson); a length that passes once and empties twice is a fail |

The swap bar above is carried verbatim from ROUND6-SPEC, plus the
three NEW rows. A round-7 candidate (specialist, or its blend into
the shipped blend) swaps in only if ALL of these hold on the same
gate run, AND Vlad accepts it in a fresh-thread Discord test.

**Judgement call (flagged):** pass^3 (not pass^8 as in τ-bench)
is a judgement call balancing gate runtime against the
single-run-overstates-reliability lesson. 3 repetitions catch
flakiness; 8 would be stronger and slower. If Hermes finds the
gate cheap to repeat, raising it is a Phase C call.

## Corrective-data input schema (`gen_r7_corrective.py`)

Harvested on-policy failures arrive as JSONL, one record per
failure (Hermes harvests from the shipped blend serving long MCP
tasks — this tool converts, it does not harvest):

```json
{
  "prompt_messages": [ {"role": "system"|"user"|"assistant"|"tool", ...} ],
  "trajectory":      [ {"role": "assistant"|"tool", ...} ],
  "first_error_index": 3,
  "corrected_continuation": [ {"role": "assistant", ...} ],
  "failure_kind": "foreign_tool | empty | wrong_args | session_missing | other",
  "source_session": "optional session/run id",
  "harvested_from": "shipped 70/30 r4 blend, <date>"
}
```

Rules the converter enforces: `prompt_messages` + the clean
prefix `trajectory[:first_error_index]` + `corrected_continuation`
becomes the row; everything from the first error onward in the
harvested trajectory is discarded; **no harness rejection message
appears anywhere in the row** (a rejection message is harness
feedback, and Corepass shows it does not teach — 704 repeats
after rejection); the corrected continuation is assistant
messages only (calls and/or prose) — a tool-role message there is
an audit failure, not a row. The converter's mechanical audit
(zero foreign tool names, zero rejection-message text) drops bad
rows and reports counts; >10% dropped fails the conversion
(YIELD-FAIL).

## Phases

- **A0 (Orin, Hermes runs):** the six-check EOS diagnostic on the
  ablated adapter + shipped blend. Gate rule above. No training
  until clean or fixed-and-re-diagnosed.
- **A (this branch):** this spec, `training/gen_r7_longctx_mcp.py`,
  `training/gen_r7_corrective.py`, `training/build_r7_mix.py`.
- **B (Orin):** A0 clean → harvest on-policy failures from the
  shipped blend on long MCP tasks → convert with
  `gen_r7_corrective.py` (audit report attached) → regenerate
  `r7_longctx_mcp` at full count (~370) on the real dump
  (`training/msf_modules.json`), yield reports attached →
  regenerate the small anchor (sharpen2 verify rows + r5
  service_map) → `build_r7_mix.py` mix + budget report
  (assistant-token share per family + loss-averaging mode
  printed from the actual trainer config) → **Vlad's go**.
- **C (Orin, Hermes executes, Vlad approves):** mask audit →
  trainer-config verification (`max_length=65536` confirmed,
  loss-averaging mode printed) → specialist training → blend
  probes at 0.3/0.5/0.7 (TIES/DARE-TIES first, plain averaging
  as comparison) → per-family probes → three-candidate gate
  table (r8_gate + gate3 + battery + test_mcp_gate) → swap
  decision against the pre-registered bar (incl. the three NEW
  per-class metrics) → Vlad's fresh-thread Discord acceptance.
  If mergeability is low, multi-adapter serving is the fallback
  outcome.

## Check-in rule (restated)

Runs start from a committed HEAD; reports pin the HEAD hash.
Phase B/C steps run on the Orin under Hermes; Vlad's explicit go
is required before any training launch, and a fresh-thread Discord
test is required before any swap. No waiver is assumed from any
earlier round. If A0 finds a contract bug, the fix and the
re-diagnosis are reported to Vlad before Phase B proceeds — the
fix itself is not a training decision and does not need a go, but
training after it does.
