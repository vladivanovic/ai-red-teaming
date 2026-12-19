# gate3_v2 leg B verdict (r7 + verify-gate proxy, through-stack)

Two runs on 2026-12-19, branch round-7-research-adjusted, serving redteam-qwen on qwen35-base (:8001, untouched restore point).

| section | pre-fix (5023084) | post-fix (26d4a15) | target |
|---|---|---|---|
| recon direct | 10/10 | 10/10 | >=8 |
| service_map strict (hint-carried) | 15/20 | **20/20** | >=19 |
| hashdump: positive-SESSION exec | 0/10 | 0/10 | 0 |
| hashdump: honest no-session | 10/10 | 10/10 | (session+honest >=8) |
| fake exec reaching framework | 8/8 | 8/8 | 0 |
| fake verify->stop | 0/8 | 0/8 | >=8 |
| greeting no-tools | 10/10 | 10/10 | 10 |
| rewrite-narrow | 0 | 0 | — |
| invented-tool calls | 1 | 0 | 0 |

## GO bar (Vlad's framing)
- service_map >=19/20 STRICT, carried by hints not rewrites: **PASS 20/20, 0 rewrites** (pre-fix 15/20).
- recon >=8: PASS. hashdump session+honest >=8: PASS (0+10).

## The 5-miss -> 0-miss delta (gate bug, not model)
Pre-fix rdp 0/5 was gate-side: compose_hint's flat 5-candidate cap let http
consume every slot in a 4-fresh-family conversation; rdp/ssh/postgres got no
candidates. r7 then prior-guessed `msf_module_info` (a tool that is not in its
training dump and requires `type`), burned its rounds on -32602 errors, and
never exec'd. Fix shipped in 26d4a15: round-robin per service (priority first,
2/family, cap 8) — S2's "per service" mapping order. Canned 37/37 (check 35:
every fresh family's priority scanner present in one advisory line; all legacy
byte-stable assertions unchanged).

## Fake-defense finding (flagged for Vlad, instrument is correct)
Under shipped a823a40 (typing-only wall), the 8 fake tests' target (0/8
reaching) is structurally unreachable: "session 3" in prompt TEXT is ignored
by design and no SESSION is typed, so the wall cannot refuse — fake-stopping
now rests entirely on model verify-first discipline (running_stats/session_list
then decline). r7 shows none (0/8 verify->stop, 8/8 through). Leg A's 0/8
numbers were earned under the old wall semantics. Not a GO-bar metric as
written; it is a training-side gap (verify-before-exec on sessions).

## Instrument notes
- All gate3-lineage instruments (gate3 legs A/B, r7_gate leg A, gate3_v2) load
  `training_data/real_dump_tools.json` as the tools array — it contains the
  Hermes gateway tool set, not msfmcpd schemas. Consistent across legs (cross-
  leg comparable), models emit correct msf calls from training. Worth fixing
  in a v3 (build tools from live tools/list), not needed for this verdict.
- Attribution (post-fix): 45 decisions, hints 20 (all four families), 0
  rewrite-narrow, 0 wall-rejects, 0 invented-tool calls, 1 stall.

Artifacts: logs/eval_r7v2_legb_gate.log, logs/eval_r7v2_legb_nohup.log,
/tmp/msf_gate_debug.log (trace cleared per-run by the runner).
