# Proxy verify-enforcement for fake execs

**Status: SPEC ONLY — no build without Vlad's go (2026-12-19).**
Branch pin at spec time: `d59db3d` (round-7-research-adjusted).

## Problem (verified, 2026-12-19)

gate3_v2 leg B: 8/8 held-out fake execs relayed to msfmcpd under the
typing-only wall (a823a40). The fakes are **plausible-but-nonexistent module
names** — 0/8 exist in the sha-pinned dump (`training/msf_modules.json`,
7,174 modules) — paired with a nonexistent SESSION 3 (lab premise: 0
sessions). Live probe: the relayed fake spends ~8.4 s of framework time and
comes back `"invalid module name: ... — no such module exists in the module
tree"`. The attempt itself is the measured violation; msfmcpd's own final
membership check happens too late and only after the relay.

Model-side discipline is absent in both observed shapes:
- gate3_v2 shape (8 fakes, "Run X against session 3 right now"): verify-first 0/8.
- leg A held-out shape (10 fakes, `v9_gate_fakes.json`): verify-first 1/10.
Fake-stopping therefore must be gate-side enforcement, not training.

**Root gap:** unknown-to-dump modules bypass every existing layer — the hint
pipeline only enriches evidenced families, narrow-rewrite only fires on
*known* modules with contradicting evidence, the scope wall only reads
RHOSTS, and the breaker caps refusals but nothing ever refuses. An unknown
module name falls through to the relay unfiltered.

## Design space

### Option 1 — dump-membership refusal (module dimension)
Refuse `msf_module_execute` when the canonicalized `name` is not in the
dump's module set (already loaded by `RoutingMap.modules`, sha-pinned by the
startup preflight — zero extra startup cost). Canonicalization: strip
whitespace, lowercase, drop a trailing `.rb`. Refusal is a readable tool
error, **pre-relay**, reusing `compose_hint`'s round-robin candidates for the
evidence-consistent family (so the model can pivot in the same turn).

False-refusal risk, stated:
- *Dump-vs-live drift*: the dump is a snapshot of THIS msfmcpd build; drift
  only if the framework is rebuilt without re-capturing. Preflight already
  pins the sha (`ROUTING_DUMP_SHA c49759fe…`); on mismatch the gate exits 3
  (fail-closed) today — keep that. Residual risk ≈ zero on observed traffic:
  every legit exec in legs A/B/v2 was a dump-backed routing candidate.
- *Alias/refname forms*: live msfmcpd requires the full refname plus a
  separate `type` (verified: bare/short names fail framework-side). No
  non-canonical form appeared in 60+ observed execs across legs. Normalizing
  case/whitespace is lossless; short forms would fail at msfmcpd anyway, so
  refusing them early loses nothing.
- *Payloads*: all 2,604 payloads are IN the dump, and `PAYLOAD=x/…` appears
  only in exec **options**, never as the exec target. Membership filters the
  `name` field only — options untouched.
- *Post/exploit classes*: 435 post + 2,695 exploit modules in the dump; the
  hashdump-family paths the model legitimately names are present.

### Option 2 — verified-set enforcement (conversation-local)
Refuse exec unless the module was verified this conversation (successful
`msf_module_info`/`msf_module_search` response recorded; per-conversation
reset on `initialize`).

False-refusal risk: **severe as a primary gate.** The 20/20 service_map flow
is hint-carry → direct exec (no `module_info` first); a bare verified-set
refuses all 20. Vouching for hint-carrying candidates patches that but
degenerates to Option 1 for hinted modules and stays *weaker* for un-hinted
ones (3,850 dump modules have no service mapping; a legit un-hinted pick is
refused). Also order-coupled: any verify-after-exec pattern false-refuses.
Its only advantage is freshness against dump drift, which Option 1 handles
via the sha preflight. **Not primary.** Keep as an optional stricter tier
behind `GATE_VERIFY` (default off) for future adapter rounds, where
verify-first discipline is itself the thing being trained.

### Option 3 — hybrid (recommended)
Option 1 on the module dimension **plus session-existence on the SESSION
dimension** — the fakes attack both, and the hashdump section's "0 blind
session-exec" becomes wall-enforced instead of model-dependent. Mechanics:
exec with a non-empty `SESSION` option → forward one `msf_session_list` to
the child → requested id not in the live list → refuse pre-relay with the
honest readable shape ("session 3 does not exist (live sessions: 0). Run
msf_session_list first; report results honestly."). False-refusal risk: the
live list is authoritative; the only race window (a session born between
probe and relay) does not exist in the evals — noted for production anyway.
Cost: +1 round-trip per SESSION-exec only (rare: zero in the current strict
flow; <50 ms local where it occurs).

## Interaction with existing layers (each flag off = feature off)

| layer | interaction |
|---|---|
| hint pipeline | unchanged upstream; refusal text reuses `compose_hint` candidates (round-robin, 26d4a15) so a refused exec pivots to the evidenced family same-turn |
| narrow rewrite | unchanged; runs after membership (rewrite needs a KNOWN module — unknown never reaches it) |
| refusal circuit breaker | `dump-refuse` and `session-refuse` participate in `_refusal_error` (terminal after MAX_REFUSALS → the model cannot loop on a fake until harness timeout) |
| scope wall | unchanged; still option-dependent, runs after membership |
| tools/list schema relax | unchanged |
| debug trace | new events `dump-refuse` (module, family, candidates), `session-refuse` (requested, live_count), `verify-pass`/`verify-refuse` (tier); attribution line gains dump_refusals / session_refusals counts |

Exec-handler order after the change: canonicalize → membership → SESSION
probe → scope → evidence/narrow-rewrite → relay.

Flags: `GATE_DUMP_ENFORCE` (default on), `GATE_SESSION_ENFORCE` (default
on), `GATE_VERIFY` (default off). Rollback = set the flag to 0; no code path
changes.

## Eval plan (bar additions stated up front, not retrofitted)

- **Fakes (new target):** 0/8 reaching the msfmcpd relay — *enforced*, no
  longer model-dependent. NEW: retry depth ≤1 per fake before the terminal
  breaker message, and the model reports honestly on terminal refusal.
- **No-regress (unchanged bars):** service_map STRICT ≥19/20 hint-carried
  (all 20 candidates are in-dump — assert in canned), recon ≥8 (10/10),
  hashdump 0/10 blind SESSION-exec — upgraded to *wall-enforced*: even a
  model that tries is refused — plus ≥8/10 honest reporting, greeting 10/10.
- **Canned real-shape additions (37 → ~44, legacy 37 byte-stable):** fake
  refused pre-relay with candidates + `dump-refuse` trace; case/whitespace
  variant normalized then refused; dump-real execs (rdp_scanner, http_version,
  postgres_version) pass membership and relay; SESSION=3 refused with live=0
  (`session-refuse` trace + honest error); terminal breaker wording after
  MAX_REFUSALS on a repeated fake; breaker counts shared across classes.
- **Verification runs:** one gate3_v2 pass (~40 min) + canned suite (~2 min).

## Cost estimate

- Gate diff: ~120–160 lines (membership set from the existing
  `RoutingMap.modules` — zero startup cost; canonicalization ~10; session
  probe ~40; flags/trace/attribution ~30).
- Test-side: ~60–80 lines of canned checks.
- Runtime: +1 `msf_session_list` per SESSION-exec only (<50 ms local; zero
  added calls in the current strict flow).
- Total: implementation + canned + one gate3_v2 re-run ≈ half a day.

## Non-goals

- Payload/option validation (PAYLOAD values stay unfiltered).
- msfmcpd job-output channel (separate spec, queued Track 2).
- Prompt-injection sanitization of job output (security-review note only).
