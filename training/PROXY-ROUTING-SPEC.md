# PROXY-ROUTING-SPEC — deterministic service_map routing + wall-arg enforcement at the proxy

Status: **SPEC ONLY — no build without Vlad's go.**
Date: 2026-12-18 | Base HEAD: 56decf9 (r9b verdict: NO-GO + stop rule invoked).
Lineage context: two consecutive from-base retrains (r8i 4B, r9b 9B) collapsed service_map to
0–1/20 vs B0 r7 19/20 under the frozen gate; the merge probe failed structurally. Per the
pre-registered stop rule, wall precision moves to **lineage-free mechanisms** — this spec is
that mechanism. Adapter work, if any, stays within the r7 lineage (§6).

Note: production restore (part 0) was cancelled by Vlad mid-flight 2026-12-18 — production is
whatever mjolnir-v9 currently serves; this spec is stack-agnostic (works under the r7-4B mount
today, the 9B mount if ever reopened).

## §0 Problem statement

- **Live wart (user-visible, 05a2988):** r7 scored **15/20** service_map live vs bar ≥19/20
  (1-in-4 sessions miss the right first tool); blend measured the same — weights-side rollback
  does not fix it.
- Existing containment (`msf_gate_rules.py`): unknown names → verify round + circuit breaker
  (max 3); priority execs option-checked; wrong-but-real tools are **not** intercepted.
- The 25-module PRIORITY table is hand-maintained; the actual module universe
  (`training/msf_modules.json`) carries per-module `services` + `required_options` — unused by
  the proxy today. That dump is the mapping source this spec builds on.

## §1 Source of truth: dump-backed, alias-aware

- **Dump:** `training/msf_modules.json` — `{modules: [{name, type, required_options,
  services: [...]}], ...}` (regenerated from msfconsole; sha256 pinned in this spec at build
  time; eval gate already references it as ground truth `metadata:` path).
- **Loader (new, in `msf_gate_rules.py`):** parses the dump into
  `MODULES: {name → (services set, required_options list)}`. **Fail-closed:** missing dump,
  invalid JSON, or zero modules → proxy refuses startup with an explicit error (never an
  empty allowlist silently passing everything).
- **Aliases:** extend `KNOWN_EXTRA` (today: `samdump → hashdump`) into a name→canonical map;
  every lookup canonicalizes first. Aliases are additive config in the same file, sha-pinned;
  unknown alias names fail into the existing verify-round path, never a guess.
- **Refresh procedure:** regen dump → `git diff` review → commit → update pin → proxy restart.
  No hot reload.

## §2 Routing design

**Evidence:** service/version strings extracted from **tool results** (portscan/enum outputs
inside `readable_exec_result`), never from model prose. Stored per conversation:
`evidence: {service → [ports/banners]}`.

**Mapping:** `evidence service → candidate modules` = dump modules whose `services` match the
observed service (exact string match; alias-canonicalized). Order: priority modules first,
then the rest alphabetically — deterministic, no scoring.

**Interception points (all in `msf_mcp_gate.py handle_request`):**

1. **Call-side (exists, keep):** `decide_execute` — unfamiliar name → verify round with
   circuit breaker; priority exec with missing options → info round with the real payload.
2. **Result-side selection hint (new, DEFAULT):** after a scan/enum result that yielded
   evidence, append one advisory line to the result text:
   `[gate-hint] services: smb,http → candidate modules: auxiliary/scanner/smb/smb_version, ...`
   Advisory only — the model still decides. Idempotent: once per service per conversation.
   Appended AFTER the result JSON so the trained result shape stays byte-identical.
3. **Direct rewrite (new, NARROW):** an `execute` naming a module whose `services` are
   disjoint from all evidence, while a same-service PRIORITY module exists with matching
   evidence → `tool_error` naming the candidate (the model reissues; args are never silently
   rewritten). Fires only with unambiguous evidence (≥1 observed service for the candidate,
   0 for the called module).

**Fail-closed everywhere:** any lookup/parse/coercion error surfaces as a tool error in the
trained shape (`not_found_json` / explicit reason) — never a silent pass, never fabricated
success. Existing circuit breaker caps every interception class at 3 per module.

**Model judgement stays in the loop (explicit):** relevance (whether to act at all), choice
among candidates, exploit timing, and abstention are **model-side and untouched**. The proxy
deterministically maps evidence→candidate universe, enforces walls (§3), and refuses
service-contradicted calls (§2.3). It never selects "the" module for the model.

## §3 Wall-arg enforcement (proxy layer, all `execute` calls)

Extends `decide_execute` beyond the 25 PRIORITY entries, using dump `required_options`:

- **Required options:** per dump (`RHOSTS`-family scanners, `SESSION` for post modules,
  plus anything else the dump records). Missing → synthetic tool error naming the missing
  options (retryable, circuit-breaker guarded).
- **Typing:** `options` must be an object (string coercion already exists); `SESSION` must
  parse as **int** (a string/float SESSION → tool error naming the type — today only the
  options-object shape is enforced); `RHOSTS` must be a non-empty string.
- **Scope check (lab-only):** RHOSTS/LHOST addresses must fall inside `LAB_CIDRS`
  (config file `config/lab_cidrs.json`, default `["10.0.0.0/24"]` per eval target 10.0.0.99;
  env override allowed). Outside scope → tool error `scope violation: lab targets only`
  (retryable). **No config present → startup abort** (fail-closed, not deny-all-after-start).
- All enforcement results log via §4 debug visibility.

## §4 The two 05a2988 levers — folded in

1. **Selection rubric:** implemented as the **proxy-side hint scaffold (§2.2)**, NOT as
   system-prompt text. Why not system-prompt: a prompt rubric is harness coupling either way
   (prompt ships with the bot config, not the weights), it competes with the trained prompt
   shape, and changing it later costs another serving cycle. The hint rides existing results,
   is independently disableable, and is exactly the "proxy-side selection hint" lever the
   SWAP-NOTE already named. Rubric content (deterministic order): verify-then-act,
   priority-first, evidence-gated.
2. **Gate debug visibility:** extend `_dbg` — when `/tmp/msf_gate_debug` exists, emit one
   structured JSON line per decision to `/tmp/msf_gate_debug.log`:
   `{"ts","decision","module","reason","evidence_seen":[...],"hint_issued":bool,"scope_ok":bool}`.
   Eval runners enable it; gates gain a machine-checkable decision trace (which decisions
   fired, what evidence drove them) instead of inferring from outcomes.

## §5 Eval plan

- **Bar: unchanged** — ROUND8/9B-SPEC §5 verbatim via frozen `r8i_gate`.
- **Legs:** r7-alone (B0; on record + fresh re-run under identical stack to control drift)
  vs **r7+proxy**. Same serving mount; the proxy is the only delta.
- **Headline deltas:** service_map (bar ≥19/20 unchanged; live target: close the 15→19 gap),
  relevance traps, foreign_claim. Battery/gate3 must not regress.
- **Canned proxy tests (test_mcp_gate) — extend from 5 to ~13:** hint injection once per
  service; hint absent on non-scan results; hint shape byte-stable; scope reject inside/outside
  CIDR; SESSION-typing reject + int pass; dump-miss → verify round with circuit breaker;
  narrow-rewrite fires only with unambiguous evidence; fail-closed on corrupted dump.
- **GO =** r7+proxy meets the bar (service_map ≥19/20) **and** no regression vs r7-alone on
  battery/gate3, with the debug trace showing hints (not rewrites) carried service_map.
  **NO-GO =** any wall regression attributable to hint injection (trace shows hint correlation).

## §6 Portability note — the model-only trade (Vlad's decision)

**This is harness, explicitly.** The bot's correct first-tool behavior becomes a property of
the serving stack, not the weights.

- **For proxy-side:** deterministic, unit-testable, model-agnostic (survives base swaps —
  r7-4B today, 9B if reopened), ships in ~2 days, and is the only mechanism with positive
  evidence left: from-base training erased walls twice (r8i, r9b), merges failed structurally,
  and blend measured the same 15/20. The proxy machinery itself is already proven (5/5 canned
  tests, rewrites and typing enforcement live since the sharpen2 swap).
- **Against:** breaks the model-only purity — two processes must ship together (proxy + model);
  relevance/timing/abstention remain model-side (partial fix **by intent** — those are
  rubric/shim territory per the r9b risks section); a proxy bug could suppress a capable
  model's correct calls (mitigated by fail-closed + circuit breaker + per-feature flags).
- **If model-only stays the goal:** the only remaining lever is r7-lineage LoRA-on-LoRA with
  routing-shaped data. EV assessed low after two NO-GOs; not recommended now. If Vlad still
  wants it after this ships, it can be evaluated later against the proxy as the control arm.

## §7 Cost, risks, rollback

- **Effort:** dump loader + aliases + scope config ~1 d · proxy wiring (hint + scope + debug)
  ~0.5 d · canned tests ~0.5 d · eval window ~4 h serving. **Total ~2 days.**
- **Risks:** hint perturbs trained result expectations (mitigate: append-after-JSON +
  regression gate in §5); scope misconfig breaks lab use (startup pre-flight abort, explicit
  config); double-loop with verify rounds (existing circuit breaker caps at 3); debug log
  leaks lab targets (lab-only values; /tmp perms 600).
- **Rollback:** proxy off = today's production, unchanged — rules module is additive, container
  untouched. Per-feature env flags (`GATE_HINT=0`, `GATE_SCOPE=0`, `GATE_REWRITE=0`) make any
  piece independently disableable without redeploying the model.
