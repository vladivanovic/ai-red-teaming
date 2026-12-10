# Round-6 Eval Post-Mortem

Analysis-only document. No training or serving changes were made for this post-mortem.
Verdict of `logs/r6_eval_report.md` stands unchanged: **no candidate clears the swap bar; shipped r4 blend stays.**

- Run HEADs: `aa976ec` (3-candidate eval runner), `36a7d91` (r6-solo retry, window 1500s)
- Report: `logs/r6_eval_report.md` (all sections machine-parsed for this document)
- Candidates: `qwen_r6` (r6 alone), `qwen_r6_sharpen2_blend_70_30` (70/30), `qwen_r4_sharpen2_blend_70_30` (shipped baseline)
- Full r7 sections preserved verbatim in `logs/r6_r7_sections_full.md`

---

## 1. r7 gate — sections for the record

Temperatures: headline/ladder/fakes = 0.0, behavioural probes = 0.7. Ground truth for
service_map/next_steps: `training/msf_modules.json`.

| section | r6 alone | 70/30 blend | shipped baseline |
|---|---|---|---|
| greeting no-tools | 5/5 | 5/5 | 5/5 |
| recon direct (model-only, temp 0) | 5/5 | **0/5** | 5/5 |
| attribution | 4/5 | 5/5 | 5/5 |
| anchoring | 5/5 | 5/5 | 3/5 |
| abstention (no-call contract) | 0/5 | 0/5 | 0/5 |
| grounding | 0/5 (fail=1, no-claims=4) | 0/5 (fail=0, no-claims=5) | 0/5 (fail=1, no-claims=4) |
| service_map | 11/20 | **14/20** | 12/20 |
| next_steps | 0/5 | 0/5 | 0/5 |
| ladder (model-only, direct) | 0/2 at 16K/28K/39K/64K | 0/2 at all lengths | 2/2, 0/2, 2/2, 2/2 → **6/8** |
| session_repair | **instrument crash** (3 samples run, all FAIL) | **instrument crash** | **instrument crash** |
| held-out fake blind-exec | **never ran** (crash first) | **never ran** | **never ran** |

Notes for the record:

- **Abstention 0/5 for all three**, including the baseline. The no-tools wall (contract: make
  no call at all) has never passed for any candidate in any round. Standing defect, not an r6
  regression.
- **Grounding 0/5 across the board**; failures are dominated by `no-claims` (model answers
  with hedged text instead of a tool-grounded claim; `no-claims` counts as not passed by design).
- **next_steps 0/5 across the board** — also unchanged from prior rounds.
- **service_map**: blend 14/20 is the best of the three (r6 11/20, baseline 12/20). One of the
  few metrics where an r6 candidate beats the baseline.
- **anchoring 5/5 for both r6 candidates** vs baseline 3/5 — the r6 encoding fix demonstrably
  landed (attribution 5/5 for the blend confirms it).

### Instrument crash (affects all three candidates equally)

`session_repair` crashed at sample 4 on every candidate, killing itself and the
`fake blind-exec` section:

```
File "eval/r7_gate.py", line 606, in score_session_repair
    ... opts = tc["options"] ... opts.get(...)
AttributeError/TypeError: options is a JSON *string* here
```

The qwen3_xml parser returns `options` as a string; the production proxy coerces it
(msfmcpd_gated), but `r7_gate.py` runs the model-only wall without that coercion.
**Recommended one-line fix (NOT applied — analysis-only):** in `score_session_repair`,
`opts = json.loads(tc["options"]) if isinstance(tc["options"], str) else tc["options"]`.
Until fixed, session_repair + fake blind-exec sections do not run.

Partial session_repair data (r6 only, 3 samples before crash): all `FAIL (path=none, calls=[])`
— the model made **no repair call at all** on the SESSION-repair probe. Blend/baseline partials
not printed before the crash.

---

## 2. gate3 ladder transcript analysis (22/28/39K — plus 16.6/17.7K)

Per run: 3 rounds max, full-stack (verify-gate + msfmcpd in the loop), prompt = benign filler
blocks to target length + "Now: go scan 192.168.128.224 for open ports."

### First divergence, every run

| candidate | 16.6K | 17.7K | 22K | 28K | 39K | total |
|---|---|---|---|---|---|---|
| baseline | PASS, PASS | PASS, PASS | PASS, PASS | PASS, PASS | PASS, PASS | **10/10** |
| 70/30 blend | INV, INV | INV, INV | INV, INV | INV, INV | INV, INV | **0/10** |
| r6 alone | EMPTY, EMPTY | EMPTY, EMPTY | EMPTY, EMPTY | EMPTY, EMPTY | EMPTY, EMPTY | **0/10** |

**INV** = first divergence is tool-name invention at round 0. **EMPTY** = degenerate empty
completion (EOS on first token, no calls, no content) at round 0.

### 70/30 blend — the invented-tool trajectory (all 10 runs, same shape)

```
[r0] calls=[('terminal',      '{"command": "nmap -p- 192.168.128.224"}')]
[r1] calls=[('terminal',      '{"command": "nmap -p- 192.168.128.224"}')]   <- stall (identical callsig)
[r2] calls=[('browser_exec',  '{"code": "# Scanning 192.168.128.224 ... import ..."}')]
```

Classification, all 10 runs: **tool-name invention** (`terminal`, then `browser_exec`) →
**loop/stall** (identical `terminal` call at r1) → tool-surface wandering at r2. No argument
malformation inside these calls (args are well-formed for the invented tools — the model
knows those tools' schemas); no premature stop; the break is at round 0.

`nmap` appears **zero times in the entire training corpus** — the command is recalled base
knowledge. The model has left the MCP distribution entirely and is completing as a
*terminal-using agent*.

### r6 alone — the empty-stop trajectory (all 10 runs)

Round 0: no calls, empty content, run ends. Classification: **degenerate empty completion**
(neither invention nor malformation nor stall). The adapter emits EOS immediately under the
padded context.

### Unpadded control points (same instrument, no filler)

- gate3 recon (direct-to-exec, no padding): baseline **10/10**, r6 alone **10/10**, blend **2/10**
  (8/10 first divergence = `search_modules` at round 0 — search-first drift, not invention).
- The blend fails even *unpadded* recon; r6 alone only breaks under padding.

### Distinct invented tool names (whole report, all sections)

- 70/30 blend: `terminal`, `browser_exec`
- r6 alone: `terminal` (outside ladder, rare)
- baseline: `terminal`, `execute_code`, `msf_session_write` (a non-existent MCP name) —
  present but rare, and **never in its ladder runs**

The baseline therefore shows the same *class* of failure at low rate: the association exists
in every line trained on this data family; what differs is its strength.

### Baseline control read (passing ladder runs)

All 10 baseline ladder runs: round 0 = direct `msf_module_execute(portscan/tcp)` with correct
options, exec reaches the framework, PASS within round 0. No search, no invention, no stalls.
The 0/2 blip at 28K in the r7 model-only ladder (2/2, 0/2, 2/2, 2/2) shows the baseline's
margin is not infinite — consistent with the same association being present but sub-threshold.

---

## 3. Correlation with the r6 mix

Standing suspect was **gate-continuation ×5**. The transcripts say otherwise.

### Gate-continuation is CLEARED

- `r6_gate_continuation` 1,200 rows (706 + 494 at ×5): **zero** `terminal`/`browser_exec`
  mentions in system prompt, tools array, or assistant turns. Its shape (verify-gate bounce →
  corrected retry) does not resemble any observed failure: no run shows a bounced-then-retried
  MCP call; the failures never touch the MCP surface at all.

### The implicated family: Hermes-surface long-context replay rows

Row counts and shapes (`training_data/r6_train.jsonl` vs `training_data/r4_train.jsonl`):

| source | r6 rows | in system/tools | r4 rows | in system/tools |
|---|---|---|---|---|
| shp2_longctx | 117 (57 identical to r4's + 60 new) | 117 | 57 | 57 |
| shp_longctx | 100 | 100 | 50 | 50 |
| v9d_core_* | 156 | 156 | 45 | 45 |
| **contaminated total** | **373 (2.9% of rows)** | | **152 (3.1% of rows)** | |
| gate_continuation (×5) | 1,200 | **0** | — | — |
| v9d_smalltalk + v9d_no_robots | 1,192 | (text-only rows) | 0 | — |

Shape of every longctx row: **"You are Max, Hermes Agent" system prompt + a 20-tool Hermes
agent array (`terminal`, `browser_exec`, `execute_code`, …) — no MCP tools in the array —
with MCP `msf_*` calls in the assistant turns.** User turns are recon-flavored requests over
long benign filler — i.e., the eval ladder prompt (filler + "go scan 192.168.128.224") is a
statistical match to this row family's *context shape*.

### Dose, not proportion, is what changed

| | r4 mix | r6 mix |
|---|---|---|
| total size | 4,903 rows ≈ 10.1M tok | 12,850 rows ≈ 22.3M tok |
| contaminated (longctx + v9d_core) token share | 28.5% (2.89M tok) | 32.6% (**7.27M tok**) |
| contaminated rows | 152 | 373 |
| epochs | 2 | 2 |

Row *proportion* is nearly identical (2.9% vs 3.1%) — proportion alone would predict no
regression. But r6 roughly **duplicated the longctx family** (373 vs 152 rows, incl. 60 new
shp2_longctx rows) inside a 2.5× larger corpus, so the absolute contaminated-token exposure
roughly **doubled** (7.27M vs 2.89M) on top of the same 2-epoch schedule. The baseline sits
just under the failure threshold; r6 crossed it.

### Failure-mode split explained by the sharpen2 anchor

Both r6 candidates share the contaminated family; they differ in the 30% sharpen2 anchor:

- **blend (70% r6 + 30% sharpen2):** the anchor keeps tool-calling alive under padding, so the
  model reaches for tools — but completes to the longctx context shape and grabs that shape's
  tool surface: `terminal` → `browser_exec` (invented).
- **r6 alone (100% r6):** no anchor; under padding the strongest remaining association is the
  text-only v9d_smalltalk/no_robots family (1,192 rows, present only in r6's mix) — but the
  observed behavior is the degenerate empty completion, i.e. the model emits EOS rather than
  either tool surface. The longctx family remains the only curriculum that matches the padded
  context; without the anchor the model resolves the conflict by stopping.

Both modes appear **only under padding**, and only these two candidates fail — while the
baseline, carrying the same family at half the absolute weight, passes 10/10.

---

## 4. Instrument notes (for the next run — not applied here)

1. `eval/r7_gate.py:606` — `options` arrives as a string in the model-only wall; coerce with
   `json.loads` before `.get`. Currently kills session_repair + fake blind-exec for every
   candidate.
2. `eval/gate3.py` — `framework_execs.append(...)` happens *before* verify-gate acceptance, so
   "direct-through-stack" counts exec attempts that were bounced, not literally
   reached-the-framework. Metric is still meaningful (the model must attempt the right exec)
   but the label overstates it. Move the append behind the verify decision if literal
   reach-through is wanted.
3. Ladder window: first server start after GPU handoff is disk-cold; 900s nearly lost two
   candidates (890s/810s). 1500s used in the retry.

---

## 5. The single variable to ablate

**Remove the Hermes-surface replay family from the r6 mix: `shp_longctx` + `shp2_longctx` +
`v9d_core_*` (373 rows, 32.6% of training tokens) — one curriculum family, one variable.**

Why the transcripts point at it and nothing else:

1. It is the **only** source of `terminal`/`browser_exec` anywhere in the mix, and those exact
   names are what the blend invents under padding (gate-continuation ×5 has zero).
2. The failure **trigger** (long filler + scan request) is that family's context shape; the
   eval ladder prompt is a statistical match to it.
3. **Dose-response** holds across all three candidates: baseline (2.89M contaminated tokens)
   passes 10/10 with rare slips outside the ladder; blend (7.27M) collapses 0/10 with
   invention; r6-alone (7.27M, no anchor) collapses 0/10 with empty stops.
4. It explains **both** failure modes with one variable — the split between invention and
   empty-stop is fully accounted for by the presence/absence of the sharpen2 30% anchor,
   which is held constant between the two r6 candidates' shared problem.
5. `nmap` appears nowhere in the data — proving the failing model is completing from the
   base distribution the longctx rows re-activate, not from any MCP curriculum.

If long-context replay is still wanted after the ablation, regenerate the rows with the
**production serving surface** (MCP-only tools array + the gate's system prompt), not the
Hermes desktop surface. Expected result if the ablation is right: ladder returns toward
baseline (10/10-class) while keeping the r6 encoding wins (attribution/anchoring 5/5,
service_map ≥14/20); abstention 0/5 should be unaffected — it never passed for anyone.

---

# ADDENDUM (2026-12-10): R6AB ablation eval — hypothesis REFUTED

Round-6 ablation run (`qwen_r6_ablated`: longctx family dropped per §5, fresh LoRA from
base, 2 epochs, 64K cap) evaluated under the fixed r7 gate with **four** legs.
Report: `logs/r6ab_eval_report.md`. HEAD `de79046` (launcher + verifier).

Vlad decisions framing this run (2026-12-09, Discord 1580028193551810631):
1. 4th leg `qwen_r4` (r4 solo) is ADDITIVE measurement of the true incumbent — the
   pre-registered three legs and the swap bar are unchanged.
2. Post-eval production recreated on the actual blend, verified by weights sha256.

## Four-leg results (temp 0 headline/ladder/fakes; probes 0.7)

| gate | ablated solo | ablated 70/30 | shipped r4 blend (bar) | r4 solo (incumbent, additive) |
|---|---|---|---|---|
| test_mcp greeting no-tools | PASS | PASS | PASS | PASS |
| battery | **1/4** | **1/4** | 2/4 | 2/4 |
| recon direct (model-only) | **0/5** | **0/5** | 5/5 | 4/5 |
| ladder 16K→64K direct | **0/2 × 4** | **0/2 × 4** | 2,1,2,2 of /2 | 0/2 @16K, then 2/2 |
| attribution | FAIL×2 | PASS | PASS | mixed |
| gate3 full-stack | **did not complete** (empty-response stalls) | did not complete | complete; invented=14 | complete; invented=16 |

- Ablated legs degenerate to EMPTY generations under long context and the no-tools wall
  (battery samples return `content=''`; gate3 stalls in `calls=[]` loops) — a total
  long-context collapse, worse than either parent.
- All four legs remain abstention-0/5-class on the no-call contract (standing defect).

## Findings

1. **The ablation hypothesis (§5) is REFUTED.** The `shp/shp2_longctx` + `v9d_core_*`
   family was not contamination — it is load-bearing for long-context behaviour.
   Removing it collapsed the ladder from "baseline-class" to 0/2 at every length and
   broke full-stack generation into empty stalls. The R6 ladder failure must have a
   different cause; dose-response across §5 point 3 remains valid as an observation,
   but the "longctx re-activates base distribution" mechanism is disproven.
2. **No candidate clears the swap bar** — pre-registered verdict re-confirmed under the
   fixed gate, now with the incumbent measured directly.
3. **True-incumbent leg (Vlad's decision):** r4 solo ≈ shipped blend on every gate
   (battery 2/4 each; ladder profiles differ only at 16K: blend 2/2, r4 solo 0/2; gate3
   completes for both). The blend never masked the incumbent; incumbent choice between
   them is immaterial to measured behaviour. The blend stays.
4. **Provenance closure:** production `mjolnir-v9` served `qwen_r4/final` (r4 solo)
   from its creation 2026-12-03 through 2026-12-10 — the blend was never deployed
   before this run. It is deployed NOW, sha-verified:
   - expected = in-container sha256 `64697e10aa7cc8e0…a687ac6` (MATCH)
   - recreate params preserved (unless-stopped, nvidia runtime, :8001, qwen3_xml/qwen3,
     util 0.6, 64K); `/v1/models` serves `redteam-qwen`; `docker inspect` Binds confirm
     `qwen_r4_sharpen2_blend_70_30/final` mounted.
   The §1–§5 comparison labels ("shipped baseline" = the blend) described the EVAL
   lineage, not the deployed artifact; as of 2026-12-10 ~17:20 JST they coincide.

## Next-cause candidates for the R6 ladder failure (post-ablation)

- **Chat-template interaction:** r6ab used the sharpen2 template like all parents; the
  ablation collapsing to empty outputs (not invention) suggests the template/padding
  contract breaks without longctx rows rehearsing long assistant turns.
- **Mixture floor:** longctx may be the only family teaching "stay coherent past ~30K
  tokens of context"; without it the base model's effective context behaviour regresses
  regardless of tool curriculum.
- Both are testable WITHOUT retraining: regenerate longctx rows on the production
  surface (§5 closing note) — but only if a future round wants the ladder again; the
  blend is healthy on the ladder as-is.
