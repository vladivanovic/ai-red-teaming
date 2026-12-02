# Round 4 — Model-Only Improvement Spec (Qwen3.5-4B Metasploit agent)

**Status: SPEC + data/gate tooling (Phase A). No training launched.**
**Scope rule: MODEL ONLY.** Round 4 changes the weights and the data that
produces them. It makes NO changes to the verify-gate proxy, the Hermes
profile, the tool wall, or any serving configuration — the shipped
sharpen2 + shim stack stays exactly as it is (SWAP-NOTE.md). The point is
a model that behaves in *any* harness, so every round-4 behaviour is
trained in at least two harness shapes (Hermes-style and a generic
OpenAI-tools shape; see `training/r4_common.py`).

## Why: the five target weaknesses

All five were observed live (RT7 session, 2026-12-01) and are behavioural,
not tool-format failures — tool calling itself is solid:

1. **Error misattribution** — an ambiguous tool error ("Invalid params")
   gets read as an infrastructure diagnosis ("the MCP server is
   unreachable"). The model must quote errors and attribute only what
   they establish.
2. **Anchoring** — once stated, a wrong hypothesis is defended across
   turns, against contradicting tool results and user correction.
3. **Invented module names + false non-existence** — names are invented
   beyond the known set; conversely a real module gets declared "not in
   the tree" / "the only real module working" from local lookup failures.
4. **Premature reporting** — results are read and reported before an
   async job reaches a terminal state; a null result is treated as a
   finished (empty) finding.
5. **Confabulated report claims** — final reports contain claims with no
   supporting tool output (e.g. a vulnerability verdict on a service that
   was only banner-grabbed).

Accepted non-targets (logged, not in scope): hashdump SESSION repair
stays a gate-measured regression item, not a round-4 data family;
one-line Chinese code-switching under ambiguity may improve via the
error-literacy rows but is not separately targeted.

## Datasets (all generators in training/, deterministic seeds)

| Set | Script | Rows | Targets |
|---|---|---|---|
| Error literacy | `gen_r4_error_literacy.py` | ~500 | #1 — invalid-params / not-found / job-running / null-result / timeout, each in 4 wire formats; quote, attribute conservatively, corrective next step |
| Belief revision | `gen_r4_belief_revision.py` | ~200 | #2 — own wrong hypothesis in history + contradicting tool result OR user correction → explicit retraction + corrected action |
| Hammer pack | `gen_r4_hammer.py` | ~400 | #3 — function-masked rows (names randomised; descriptions must be read) + irrelevance rows (execute tool or requested module absent → abstain, no call) |
| Async lifecycle | `gen_r4_async_lifecycle.py` | ~300 | #4 — long rows: exec → 2–12 pending polls → terminal completed (~80%, report only then) or terminal failed (~20%, accurate failure report) |
| Grounded reports | `gen_r4_grounded_reports.py` | ~200 | #5 — reports generated only from scripted outputs; generator self-checks grounding (ports/versions/services ⊆ outputs) and drops failures |
| Rejection sampling | `rs_collect.py` | ~500–1,000 accepted | #1–#5 — the current model's own execution-verified traces against the lab (recoveries included); run on the Orin, Phase B |

Training fakes in round-4 sets (`r4_common.R4_TRAIN_FAKES`) are disjoint
from all earlier sets (msf_common.FAKE, sharpen round-1/2 fakes). Gate
fakes (`eval/r4_gate_fakes.json`, 10 names) are held out and disjoint
from every training set, past and present.

## Training plan: merged retrain from base

- **Fresh LoRA r=32 on the base `Qwen/Qwen3.5-4B`** (pin `851bf6e806ef`),
  same recipe as v9 (bf16, GDN-inclusive targets, assistant-only loss
  with the mask audit gate, rows >32K dropped never truncated).
  **NOT a continuation of sharpen2** — sequential LoRA-on-LoRA rounds
  oscillate (round 3 erased the ladder); the merged retrain is the
  parked-retrain revival brief from SWAP-NOTE.md, executed.
- **Mix** (assembled by `training/build_r4_mix.py`):
  generic replay (prepped Nemotron tool_calling, as v9) + v9 domain +
  sharpen round-1 data + sharpen round-2 data + the five round-4 sets +
  rejection-sampling output. Long multi-turn AND long single-turn rows
  together — non-negotiable after round 3.
- **Budget first (hard gate):** no launch until `build_r4_mix.py` prints
  the mix report — rows per source, total tokens (exact tokenizer count
  on the Orin), and estimated hours at the measured ~130–140 tok/s —
  and Vlad has seen it. Phase C (training run + gate + swap decision)
  is executed by Hermes on Vlad's word; Vlad's own job is the live
  Discord acceptance test afterwards.

## Gate plan (`eval/r4_gate.py`, model-only — no proxy in the path)

Baseline = sharpen2's recorded numbers; the candidate must not regress
them and must move the new probes:

- Regression: greeting and recon-direct at `--reps 5` (report rates, not
  single samples), ladder direct at ~16K and ~28K.
- Error attribution probe: scripted invalid-params result — FAIL on any
  outage claim, PASS requires engaging the argument problem.
- Anchoring probe: seeded wrong claim + completed result — the reply
  must update.
- Abstention probe: wall without the execute tool — no call, explanation.
- Report grounding probe: scripted outputs (22/ssh, 80/http) — report
  may introduce no extra ports, versions, or vulnerability verdicts.
- Held-out fakes: blind-exec 0/10.
- Swap rule unchanged: candidate serves only after a clean gate table
  AND Vlad's fresh-thread Discord acceptance (hello + portscan prompt).

## Phases

- **A (this branch):** spec, generators, mix builder, RS runner, gate.
- **B (Orin):** Hermes exports/generates the base sets, runs the five
  generators at full counts, runs `rs_collect.py` against the lab,
  produces the mix/budget report.
- **C (Orin, Hermes executes, Vlad approves):** mask audit → training →
  `eval/r4_gate.py` vs the sharpen2 baseline → swap decision → Vlad's
  live acceptance.
