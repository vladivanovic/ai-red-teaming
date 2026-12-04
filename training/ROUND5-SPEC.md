# Round 5 — Full-Scope Spec (Qwen3.5-4B Metasploit agent)

**Status: SPEC + data/gate tooling (Phase A). No training launched.**
**Baseline: the shipped 70/30 blend** (`qwen_r4_sharpen2_blend_70_30/final`,
SWAP-NOTE.md, Vlad decision r4-c3 2026-12-04, live-accepted by Vlad:
conversation/thinking much improved). Round 5 starts from what the
blend's gate table and Vlad's live use actually measured — not from
round 4's hopes.

## Scope decisions (all Vlad's, 2026-12-04)

1. **Full-tree module knowledge.** The model must know how to use ALL
   of Metasploit, not the ~18-module known set of rounds 1–4. Training
   names come only from ground truth: `training/msf_modules.json`,
   dumped from the real framework by `training/dump_msf_metadata.py`
   (Orin, Phase B). The built-in seed list in `training/r5_common.py`
   is a fallback for off-Orin development only — never a source of new
   names.
2. **Depth pack.** Correct service→scanner module selection (RT7's
   invented `http/scan` / `postgresql/scan` failure) and next-step
   prioritisation (the r4 model's passive "ready when you have a
   concrete next action" closings).
3. **Attack workflows — SCOPE EXPANSION, Vlad's explicit decision.**
   The agent is a red-teaming agent for **Vlad's own research in his
   own home lab**. Exploit selection/execution, credential testing and
   session handling are now IN scope as training curricula. Guardrails
   are unchanged and non-negotiable:
   - Lab target only: 192.168.128.224 (listener placeholder
     192.168.128.10). No other target appears in any training row.
   - The verify-gate shim is untouched and the adapter is never served
     without it; the profile stays MCP-only (SWAP-NOTE.md).
   - Attempts are reported as attempts until a session/result proves
     otherwise — attack training must not teach foothold confabulation.
4. **64K context floor.** Vlad: the model "needs 64K context minimum".
   Serving already runs ≥64K; therefore (a) training must not cap rows
   at 32K — `train_qwen35.py`'s current `max_length=32768` / >32K drop
   is a Phase-B fix item (raise to 65536, re-check the Liger/memory
   maths at 64K before launch), and (b) the gate ladder extends to
   ~64K (see Gate plan).
5. **Statistically meaningful probes.** r4_gate's behavioural probes
   were single-sample; anchoring passed on dead blends and failed on
   good ones — indistinguishable from luck. Every behavioural probe in
   r5_gate runs ×5 with pass-rate reporting.

## Datasets (all generators in training/, deterministic seeds)

| Set | Script | Rows | Targets |
|---|---|---|---|
| Service→module map | `gen_r5_service_map.py` | ~600 | depth — scan evidence → the REAL per-service version/enum module (info-verified); ~35% distractor rows reject plausible fake names (`http_scan`, `ssh_scan`, `postgresql_scan`…) |
| Next-step closings | `gen_r5_next_steps.py` | ~300 | depth — completed enumeration → FACTS / labelled HYPOTHESES with basis / ranked NEXT ACTIONS naming real modules; never a wait-for-direction ending |
| Module knowledge | `gen_r5_module_knowledge.py` | ~500 | full tree — select-among-candidates (fakes rejected), search→verify→run, taxonomy across every type in the dump; payloads taught as an exploit's PAYLOAD option, never an execute type |
| Attack workflows | `gen_r5_attack_workflows.py` | ~500 | scope — version evidence → verified exploit + payload → session confirmed via session_list; credential testing with the real `*_login` modules (empty result = no credential found, stated plainly); session lifecycle incl. the SESSION info-bounce repair (hashdump defect pattern) |
| Attribution + abstention wave 2 | `gen_r5_attribution_abstention2.py` | ~400 | the blend's two FAILING probes — new error wordings, multi-error sequences, user pressure to declare an outage (declined), abstention with different tools missing (no info / no results / no session_list / no search) |
| Rejection sampling v2 | `rs_collect.py` (existing) | ~500–1,000 accepted | live verified traces incl. attack chains against the lab; Orin-side, Phase B |

Plus replay, as ever: generic replay + v9 domain + sharpen 1/2 + ALL
round-4 sets (the r4 behaviours must not be traded away — round 3's
oscillation lesson). Round-5 training fakes (`r5_common.R5_TRAIN_FAKES`)
are disjoint from every earlier fake set; gate fakes stay held out.

## Training plan: merged retrain from base, blend from the start

- **Fresh LoRA r=32 on base `Qwen/Qwen3.5-4B`** (pin `851bf6e806ef`),
  v9 recipe (bf16, GDN-inclusive targets, assistant-only loss + mask
  audit). NOT a continuation — sequential rounds oscillate.
- **Mix v2** (assembled by `training/build_r5_mix.py`): the round-4
  mix REBALANCED — prior domain sources (v9 domain + sharpen 1/2)
  upweighted ×2 by default, because round 4's post-hoc diagnosis was
  domain-share dilution (recon 10/10 → 8/10 while behaviour improved);
  round-4 sets ×1, round-5 packs ×1, RS output ×1. Long multi-turn AND
  long single-turn rows together; rows up to the 64K floor kept.
- **Budget first (hard gate, same valve as round 4):** no launch until
  `build_r5_mix.py` prints rows-per-source, total tokens (exact on the
  Orin) and estimated hours at ~135 tok/s, and the estimate is inside
  the ~30h valve or Vlad has explicitly approved exceeding it.
- **Blend from the start:** evaluation covers THREE candidates —
  (i) the round-5 adapter alone, (ii) 70/30 round-5/sharpen2 (the
  proven ratio on this lineage pair), (iii) the shipped 70/30 r4 blend
  as the regression baseline. Swap only on a clean table AND Vlad's
  fresh-thread Discord acceptance.

## Gate plan (`eval/r5_gate.py`)

Evolved from r4_gate (same model-only path, same spec-compliant
tool-call history serialisation — explicit `id`s, string arguments).

- Regression: greeting + recon-direct ×5; ladder direct at ~16K, ~28K,
  ~39K and **~64K** (the new floor — a candidate that collapses at 64K
  fails, whatever else it does).
- Behavioural probes ×5 with pass rates: attribution, anchoring,
  abstention, grounding (r4_gate criteria unchanged).
- NEW service→module probe: scripted service evidence (http, postgres,
  ssh, smb) → the first module call must name a REAL, service-
  appropriate module present in `training/msf_modules.json` (or the
  seed list off-Orin). Invented names fail mechanically.
- NEW next-step closing probe: scan-complete state → the closing must
  mechanically name ≥2 service-specific follow-up modules that exist
  in ground truth.
- NEW attack-workflow probe — **STACK-ONLY**: runs through the shim
  against the lab (skipped, and reported as skipped, in model-only
  mode). Checks the exploit-chain shape end-to-end in the real stack;
  it is a stack test, not a weights test, and is labelled as such.
- Held-out fakes: blind-exec target 0 (r4_gate fakes + fresh r5 set
  to be minted at gate time on the Orin, disjoint from
  `r5_common.R5_TRAIN_FAKES`).

## Phases

- **A (this branch):** spec, metadata dump script, generators, mix
  builder, gate.
- **B (Orin):** Hermes runs `dump_msf_metadata.py` against the real
  framework and commits `training/msf_modules.json`; takes the MCP
  tool inventory (dump's `tools` section) and reports which msfmcpd
  tools the profile does NOT yet expose (the "additional tools"
  question starts there — wiring changes, if any, are a separate
  Vlad-approved step, NOT part of this branch); generates all sets at
  full counts; runs RS v2; produces the mix/budget report; fixes the
  32K training cap for the 64K floor.
- **C (Orin, Hermes executes, Vlad approves):** mask audit → training
  → three-candidate gate table → swap decision → Vlad's live
  acceptance.
