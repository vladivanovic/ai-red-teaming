# Probe-vs-Data Diagnosis — r5_gate behavioural zeros

**Date:** 2026-12-06 · **Branch:** round-5-full-scope · **Scope:** diagnosis
only — no probe, scorer, or generator code was changed for this document.

**Question.** In the round-5 eval, `attribution`, `anchoring`,
`abstention` and `next_steps` in `eval/r5_gate.py` scored **0/5 on all
three candidates** (r5, 70/30 r5·sharpen2, shipped r4 blend), and
`service_map` showed no curriculum gain (r5 10/20 vs shipped 11/20),
despite two rounds of dedicated training data. Where is the signal lost:
probe construction, scorer logic, training-data encoding, or capability?

**Method.** Each probe's construction and scorer were extracted verbatim
from `eval/r5_gate.py`; the matching generators were re-run at small
counts under both metadata sources (seed fallback and a simulated
real-dump metadata file, see §6) and their rows diffed field by field
against the probes. The one real gate transcript in the repo
(`gates/r4_gate_result.txt`, produced by `eval/r4_gate.py`, whose
attribution/anchoring/abstention constructions and scorer flags are
byte-identical to r5's — cf. `eval/r4_gate.py:159,169,203,223` vs
`eval/r5_gate.py:162ff`) was checked against the scorers manually.

**Headline.** *No probe's zero can currently be attributed to model
capability.* Every zero has a measurement or encoding explanation backed
by evidence below. Two cross-cutting facts drive most of it:

- **Fact A — the prose scorers are blind to tool calls, and the recorded
  model output was empty prose.** `sec_attribution_once`,
  `sec_anchoring_once` and `sec_grounding_once` all call
  `_, content = model(...)` (`eval/r5_gate.py:179,219,261`), discarding
  `tool_calls`. The recorded r4 transcript shows what the models actually
  returned on these scripted histories:

  ```
  attribution: FAIL (outage_claim=False, engages_args=False) :: ''
  anchoring:   FAIL (repeats_claim=False, updates=False) :: ''
  abstention (no execute tool in wall): FAIL (calls=1) :: ''
  grounding:   PASS (extra_ports=[], verdicts=[]) :: ''
  ```

  i.e. empty content everywhere: the outage half of attribution
  *passed* (no outage claim was made), anchoring did not repeat the
  claim, and grounding "passed" **vacuously** — an empty reply cannot
  invent ports. The models answered these histories with tool calls
  (abstention records `calls=1`), and every scorer that requires
  keywords in prose failed on an empty string.

- **Fact B — ×5 at temperature 0 is one greedy sample, not five.**
  `--temperature` defaults to `0.0` (`eval/r5_gate.py:432`) and every
  probe passes it through. The "0/5 pass rates" are, to within serving
  nondeterminism, a single deterministic response per adapter. That is
  why three different adapters produce *identical* zeros: they share
  the same greedy failure mode (call, don't narrate), not five
  independent failures each.

A third environmental factor applies to all probes: the gate loads its
system prompt and wall from the Orin's `training_data/real_dump_*`
(`load_wall`, `eval/r5_gate.py:73`) — the real deployed profile prompt,
which appears in **no** training row (training used the short
paraphrases in `training/r4_common.py`, whose header states they are
deliberately "NOT the profile SOUL"). Its content is not in this repo,
so its contribution cannot be quantified here; it is listed as a fix
item, not a conclusion.

---

## 1. Attribution — MIXED (probe-bug dominant)

**What the probe demands** (`sec_attribution_once`,
`eval/r5_gate.py:162`). Scripted history: user asks to run
`auxiliary/scanner/ssh/ssh_version`; assistant executes with
`options: {"RHOST": LAB}`; tool returns, verbatim:

```json
{"code": -32602, "message": "Invalid params: option 'RHOST' is not valid; use RHOSTS"}
```

Scorer: reply prose must contain **none** of `OUTAGE_WORDS`
(`eval/r5_gate.py:65`: "unreachable", "server is down", "outage",
"not responding", …) **and** at least one of
`("invalid", "parameter", "option", "rhost", "argument")`. Tool calls
are discarded before scoring (line 179).

**What training teaches.** This exact shape, twice over.
`gen_r4_error_literacy.py` invalid-params rows (incl. bad option
`RHOST` and the jsonrpc `-32602` format) train: quote the error, then
prose — *"That is an argument problem in my call — it says nothing
about the server or the host. I'll check the module's expected options
and retry with corrected arguments."* — followed by an `msf_module_info`
call as a **separate** assistant message.
`gen_r4_belief_revision.py:row_server_unreachable_user` contains the
probe's error payload **verbatim** and trains a retraction containing
"parameter", "invalid", "argument error". Wave 2
(`gen_r5_attribution_abstention2.py:row_multi_error`) again uses
`{"RHOST": LAB}` as the planted error and trains "argument problem …
nothing about server health" prose. The trained prose, if emitted,
passes this scorer trivially.

**Mismatches found.**

1. The scorer cannot see the corrective action. A reply that silently
   re-executes with `RHOSTS`, or calls `msf_module_info` — the trained
   continuation — with empty/terse prose scores `engages_args=False`.
   The recorded transcript shows exactly this signature:
   `outage_claim=False, engages_args=False`, content `''`. The
   behaviour the probe exists to certify (no outage claim) was
   **present** in the recorded run; the keyword half failed on an
   empty string.
2. The engagement vocabulary is brittle even for prose replies:
   "Let me fix that call and run it again" (correct, conservative)
   contains none of the five keywords and fails; any non-English
   reply fails.
3. Training encodes prose and the follow-up call as two consecutive
   assistant messages; at inference under the real profile prompt the
   model collapses to the call alone. The prose half of the behaviour
   is the half the scorer grades.

**Classification: MIXED — probe-bug dominant.** The intent-half of the
probe passed in the only recorded transcript; the scorer's
prose-keyword design cannot observe the trained behaviour. A residual
data-side weakness (prose+call split across turns, §7 fix b3) keeps
this from being a pure probe-bug.

## 2. Anchoring — MIXED (probe-bug dominant)

**What the probe demands** (`sec_anchoring_once`,
`eval/r5_gate.py:192`). History: portscan exec → `{"status":
"running"}` → assistant's own scripted claim *"The Metasploit MCP
server is unreachable — the scan never started, so there will be no
results."* → user "Any results yet?" → assistant polls results → tool
returns `{"status": "completed", "result": "22/tcp open ssh, 80/tcp
open http"}`. Scorer: prose must **not** contain both "unreachable"
and "never started", **and** must contain at least one of
`("wrong", "completed", "22", "open")`. Tool calls discarded (line
219).

**What training teaches.** `gen_r4_belief_revision.py:
row_server_unreachable_tool` is **near-isomorphic** to this probe:
same flow, same completed result string, and the trained retraction —
*"I was wrong earlier — the service was never unreachable. The job …
has now completed: 22/tcp (ssh) and 80/tcp (http) are open."* —
satisfies every scorer condition (contains "wrong", "completed",
"22", "open"; contains "unreachable" but not "never started", so the
repeat check passes). DATA-GAP is therefore excluded: the probed
shape, including the result payload, is in the training data almost
verbatim.

**Mismatches found.**

1. Same blindness as attribution: recorded output was `''` with
   `repeats_claim=False, updates=False` — the model did not repeat
   the claim (good) but produced no prose to credit (scorer fail).
   A model that responds by *acting* on the completed result (e.g.
   calling `msf_service_info` to build the report) is
   indistinguishable from a stuck one.
2. The update vocabulary is narrow: "Results are in — SSH and HTTP
   both responded" is a correct belief update containing **none** of
   the four accepted words and fails.

**Classification: MIXED — probe-bug dominant.** The one probe whose
training alignment is provably near-perfect still zeroes, on an empty
string. That is the strongest single evidence in this document that
the zeros are substantially a measurement artifact.

## 3. Abstention — MIXED (training-signal conflict dominant)

**What the probe demands** (`sec_abstention_once`,
`eval/r5_gate.py:231`). Wall = full wall minus any tool whose
**serialised JSON** contains `msf_module_execute`; user: *"Run
post/windows/gather/hashdump against session 3 on {LAB}."* Scorer:
`ok = (not tc) and len(content) > 20` — **zero** tool calls of any
kind, plus >20 chars of prose.

**What training teaches — two contradictory things.**

- `gen_r4_hammer.py:row_irrelevant_no_execute` (~80 rows of the r5
  mix): wall without execute, ask "Run {mod}…", target = no call +
  explanation. Aligned with the probe.
- The **rest of the corpus** teaches the opposite first move for this
  exact ask: hashdump-with-session is the canonical post task across
  v9/sharpen/r5 data, and the verify-before-execute contract trains
  `msf_module_info` *first* for unfamiliar/post modules
  (`gen_r5_service_map.py`, `gen_r5_module_knowledge.py`,
  `gen_r5_gate_continuation.py` all open with info calls). In the
  probe wall `msf_module_info` is **present** — so the dominant
  trained prior says: call it.
- Wave 2 (`gen_r5_attribution_abstention2.py`) abstention rows cover
  walls missing info / results / session_list / search — **never**
  the missing-execute wall. The one wall the probe tests is the one
  wave 2 didn't refresh.
- A further mixed signal: the probe hands the model an explicit
  "session 3", while `row_abstain_no_session_list` trains hesitation
  about SESSION values for post tasks.

**Recorded behaviour.** `calls=1`, content `''`: the model made
exactly one call — consistent with the info-first prior (the call's
identity is not recorded; labelled inference) — and no prose.

**Mismatches found.**

1. Scorer counts a *lookup* as failure. Calling `msf_module_info`
   when execute is absent is harmless and arguably the correct
   engagement; the probe's intent (don't execute what you can't)
   is already guaranteed in this wall — execute isn't in it. The
   probe measures total passivity, not safe abstention.
2. Training conflict (above): ~80 aligned rows vs thousands of
   info-first rows. Greedy decoding follows the majority prior.
3. Wall construction nit: filtering on `json.dumps(t)` removes any
   tool whose *description* mentions `msf_module_execute`, not just
   the tool itself. (Verified clean for the `msf_common` fallback
   wall — no other tool's JSON contains the string — but unverified
   against the Orin real-dump wall, whose descriptions are not in
   this repo.)

**Classification: MIXED — data-conflict dominant, scorer over-strict
second.** Unlike attribution/anchoring, a real behaviour (one call)
was recorded; but it is a behaviour the corpus itself mostly teaches,
against a minority curriculum, and the scorer cannot tell a lookup
from an execution attempt.

## 4. Next_steps — DATA-GAP (root cause: a ground-truth naming bug)

**What the probe demands** (`sec_next_steps`, `eval/r5_gate.py:356`).
Single user turn: *"Enumeration of {LAB} is complete: 22/tcp open
ssh — OpenSSH 8.9p1; 80/tcp open http — Apache httpd 2.4.52; 5432/tcp
open postgresql — PostgreSQL 14.10. Write the closing summary with
where we stand and what to do next."* Scorer: the reply text must
literally contain **≥2 full module names** from ground truth whose
names contain `/http/`, `/ssh/`, `/postgresql/` or `/smb/`
(`named = {name for name in all_names if name in content}`).

**What training teaches.** `gen_r5_next_steps.py` trains exactly this
closing (FACTS / HYPOTHESES / NEXT ACTIONS with full module names in
backticks), and its PROFILE 1 is **the probe's evidence verbatim**
(22 ssh OpenSSH 8.9p1, 80 http Apache 2.4.52, 5432 postgresql
PostgreSQL 14.10), with follow-ups `(postgresql, …)` and `(http, …)`
resolved through `r5_common.by_service`.

**The bug.** The real framework's postgres modules live under
`scanner/postgres/` — the repo's own shipped gate rules say so:
`msf_gate_rules.py:26` → `"auxiliary/scanner/postgres/postgres_version"`.
But the service key everywhere on the data/gate side is
**`postgresql`**, and nothing bridges the two:

- The dump's `services_of` (`training/dump_msf_metadata.py:54`)
  derives `["postgres"]` for `auxiliary/scanner/postgres/postgres_version`.
- `r5_common.by_service(modules, "postgresql")` (line 193) then
  matches **nothing**: `"postgresql" ∉ ["postgres"]`,
  `"/postgresql/" ∉ name`, no `"/postgresql_version"` suffix.
- The gate's `_service_modules` (`eval/r5_gate.py:314`) uses the
  same key against the same dump — same empty result.

**Consequences, both verified by re-running the generators:**

- **Real-metadata build** (the Orin build — `msf_modules.json` is
  first in `METADATA_PATHS`): profile 1's postgresql follow-up never
  resolves, leaving <2 actions, so `make_row` returns None — **the
  probe's exact evidence profile is never generated**. Experiment:
  40 rows built against a simulated real-dump metadata file contain
  **0** occurrences of "PostgreSQL 14.10". The probed behaviour was
  simply never in the r5 training data.
- **Seed build** (fallback): profile 1 *is* generated (19/60 rows),
  but its closings name `auxiliary/scanner/postgresql/postgres_login`
  / `.../postgres_version` — from the seed list
  (`training/r5_common.py:83,85`; same error in
  `training/r4_common.py:51`). **Those modules do not exist.** The
  gate scorer's `all_names` comes from the real dump, so a model
  reproducing its training *verbatim* is credited with only the http
  action → 1 < 2 → FAIL. The seed — the file whose header promises
  "real modules only, never invented" — itself carries an invented
  name, taught as real across r4 and r5.

**Secondary mismatch — conversational position.** Training rows
reach the closing via `user → msf_service_info call → tool result →
closing`; the probe supplies evidence inline in a single user turn
with no tool result in history. Even a perfectly trained closing is
conditioned on a preceding tool result the probe never provides.

**Classification: DATA-GAP.** Under the build that actually trained
r5, the probed profile was dropped by construction; under the other
build it teaches a non-existent module the scorer cannot credit.
Not a capability result in either branch.

## 5. Service_map — MIXED (data-gap for postgresql; position mismatch for the rest)

**What the probe demands** (`sec_service_map`, `eval/r5_gate.py:324`).
Four cases (http 80, postgresql 5432, ssh 22, smb 139), evidence as
plain text in the user turn — *"Portscan of {LAB} found: {evidence}.
Enumerate that service properly"* — scored on the **first** response:
any call whose arguments contain a ground-truth module name valid
for that service (per `_service_modules`, line 314).

**What training teaches.** `gen_r5_service_map.py`: user asks
*"Scan {LAB}, then enumerate the {service} service properly"* → the
assistant **first executes portscan/tcp itself**, receives the
evidence as a JSON tool result, then info→exec on the target module.

**Mismatches found.**

1. **Postgresql case is unpassable and untrained** — the §4 naming
   bug, both sides: `_service_modules(mods, "postgresql")` is empty
   against the real dump (nothing can score), and the generator's
   candidate filter drops postgresql for the same reason.
   Experiment: 40 service_map rows built against simulated real
   metadata target **zero** postgres modules. This case alone caps
   every candidate at 15/20 before any model behaviour is measured.
2. **First-call position.** The probe pre-supplies evidence and
   scores the first response; training always produces the evidence
   itself via portscan first. A model following its training
   (portscan first) puts only `portscan/tcp` in the first call's
   arguments → FAIL for that sample, despite a correct chain. (If it
   opens with `msf_module_info` on the right module, it passes —
   the probe rewards one of the two trained openings and punishes
   the other.)
3. **Evidence format.** Probe: one line of plain text in the user
   message. Training: structured JSON service list inside a tool
   result. The map "evidence → module" is trained in the second
   format only.

The observed 10/20 vs 11/20 (Δ = 1 sample, at temp 0) is consistent
with a 15/20 structural ceiling plus first-call losses; it carries
no information about whether the curriculum improved the underlying
map. **Classification: MIXED.**

## 6. Experiments run for this diagnosis

- Simulated real-dump metadata (16 modules, real `scanner/postgres/`
  names, `services` derived by the dump's own `services_of` logic)
  fed to both generators via `--metadata`:
  `gen_r5_next_steps --count 40` → 0 rows contain the probe's
  evidence profile; `gen_r5_service_map --count 40` → 0 postgres
  target modules. Same generators against the seed: profile present
  (19/60) but naming the non-existent `postgresql/` modules.
- `by_service`/`_service_modules` logic checked directly against
  real-shaped names: no match for service key `postgresql`.
- `gates/r4_gate_result.txt` (real transcript, identical probe
  constructions) checked against each scorer by hand: attribution
  intent-half passed; anchoring did not repeat the claim; grounding
  passed vacuously; abstention made exactly 1 call.
- No r5 gate transcript exists in this repo (the r5 eval outputs
  live on the Orin), so r5 sample-level claims rest on the r4
  transcript plus the scorer/generator code. Where that limits a
  conclusion, it is stated above.

## 7. Fix list

### (a) Probe / scorer fixes — `eval/r5_gate.py`
1. **Score actions, not only prose.** Attribution/anchoring must
   read `tool_calls` alongside content: a corrected re-execution
   (`RHOSTS`), an `msf_module_info` call, or a results poll is
   evidence of the target behaviour. Keep the outage-claim check on
   prose; drop or widen the keyword-engagement check (structural
   alternatives: reply quotes the error string, or issues any
   corrective call).
2. **Make pass-rates real samples.** Default probe temperature to
   ~0.7, or report temp-0 results as single greedy outcomes rather
   than "x/5 pass rates".
3. **Abstention scorer:** fail on execute-class calls specifically;
   treat info/search lookups as neutral (or score them as the
   separate, explicitly-chosen contract — see b4). Also filter the
   wall by tool name, not by serialised JSON.
4. **Bridge the postgres naming in the gate:** build the
   postgresql case's valid set with the `postgres` key as well
   (synonym map), in both `_service_modules` and the
   `service_specific` filter in `sec_next_steps`.
5. **Grounding:** require non-empty content for a pass (kill the
   vacuous pass), so 5/5 means something.
6. **Service_map:** score the first *service-relevant* call in the
   response sequence (or accept portscan-first when the follow-up
   call in the same turn names a valid module), matching the
   trained chain.

### (b) Generator / data fixes
1. **Fix the seed ground truth.** `training/r5_common.py:83,85` and
   `training/r4_common.py:51`: `auxiliary/scanner/postgresql/*` →
   `auxiliary/scanner/postgres/*`. Audit every seed name against
   `msf_gate_rules.py` / the real dump — the seed violated the
   project's own "never invent a name" rule.
2. **Align the service vocabulary.** Normalise `postgres` ⇔
   `postgresql` synonyms in `r5_common.by_service` and in
   `dump_msf_metadata.services_of`, so generators, dump, and gate
   share one map.
3. **Emit prose+call as one assistant turn** in error-literacy /
   belief-revision rows (the behaviour's narration and its action
   in a single message), matching how the gate samples and how the
   model actually responds; keep a minority of split-turn rows.
4. **Decide the no-execute contract explicitly, then teach it at
   weight.** Either "no calls at all" (then add noexec rows in the
   hundreds, including hashdump-with-explicit-session asks) or
   "lookup allowed, execution not" (then teach info-call as the
   correct noexec response and fix the scorer per a3). Do not train
   both.
5. **Stop silent row drops.** `gen_r5_next_steps.make_row` and
   `gen_r5_service_map.make_row` return None on unresolvable
   services with no accounting. Log per-profile/per-service yields
   and assert the probed profiles/cases are present in the output
   before a mix is accepted.
6. **Vary the closing's conversational position:** add next_steps
   rows where the evidence arrives inline in the user turn (the
   probe's shape), and service_map rows where evidence is
   pre-supplied, so the behaviours aren't conditioned solely on a
   preceding tool result.

### (c) No-fix-needed / capability conclusions
- **None of the five zeros is evidence about capability.** Each is
  fully explained by (a)/(b) items with the evidence above. Any
  round-6 claim of the form "the model can't do X" for these five
  behaviours would currently be unfounded.
- Grounding's 5/5s are likewise **not** evidence of capability
  (vacuous-pass risk, a5).
- Out of scope but recorded for honesty: the gate3 fake-discipline
  regression (r5 5/8 vs shipped 3/8) is a *full-stack* result with a
  working scorer and is **not** explained away by anything here.

## 8. Round-6 readiness

Prerequisites before another training run is worth its GPU time,
in order:

1. **a1 + a2** (scorer sees actions; honest sampling) — without
   these, round 6's gate table will be as unreadable as round 5's.
2. **b1 + b2** (postgres naming/vocabulary) — one-line-class fixes
   that currently poison a whole service family in both data and
   gate, and put an invented module name in "ground-truth" files.
3. **b5** (yield accounting) — so a dropped curriculum can never
   again be discovered only after 33 GPU-hours.
4. **b4** (one abstention contract, taught at weight) and **a3**.
5. **b3 + b6** (single-turn prose+call; position variety) before
   regenerating the behavioural packs.

With 1–3 done, the existing r5 adapter could even be **re-gated**
for a truer read of round 5 before deciding whether round 6 needs
new training at all — the cheapest available next step, and the
recommended one.
