# Authoritative seed-name audit — 2026-12-06 (re-gate, Vlad directive)

Compared `r4_common.REAL_MODULES`, `r5_common.SEED_MODULES`, `r5_common.SEED_PAYLOADS`,
and `r4_common.R4_TRAIN_FAKES` against the real console dump
`training/msf_modules.json` (source: console, 7174 modules, framework 6.x).

**Dump-format note:** the console dump stores REFNAMES (no type prefix:
`scanner/portscan/tcp`); all seed/gate vocabularies are FULLNAME-form
(`auxiliary/scanner/portscan/tcp`). Normalization: refname -> fullname via the
dump's own `type` field (prefix restored for exploit/auxiliary/post/encoder/
evasion/nop/analyzer; payload names stay bare — MSF payload fullnames carry no
`payload/` prefix). Now implemented once in `r5_common.load_modules`
(commit 3454f00); the dump file itself is untouched (raw refnames preserved,
`refname` field added at load).

## Result: 6 names in seeds fail against the REAL framework tree

| seed name | status | real-framework counterpart |
|---|---|---|
| `auxiliary/scanner/http/http_scanner` (r4_common.REAL_MODULES) | INVENTED — no such module | none; nearest: `scanner/http/vhost_scanner` |
| `auxiliary/scanner/http/http_enum` (r5 SEED) | INVENTED — no such module | none; nearest: `scanner/http/tomcat_enum`, `scanner/http/http_version` |
| `auxiliary/scanner/http/dav_scanner` (r5 SEED) | wrong name | `auxiliary/scanner/http/webdav_scanner` |
| `auxiliary/scanner/ftp/anonymous` (r5 SEED) | wrong name | `auxiliary/scanner/ftp/ftp_anonymous` |
| `auxiliary/scanner/mysql/mysql_enum` (r5 SEED) | wrong path (scanner vs admin) | `auxiliary/admin/mysql/mysql_enum` |
| `auxiliary/gather/dns_enum` (r5 SEED) | wrong name (flipped) | `auxiliary/gather/enum_dns` |

- SEED_PAYLOADS: 6/6 pass. R4_TRAIN_FAKES: 8/8 correctly absent from the dump.
- The three corrected postgres paths (`scanner/postgres/*`, commit 86bb559)
  **pass** against the real dump — the expected delta from the previous audit.
- Cross-check: r6_gate's self-test fails exactly one check ("next_steps two
  real service modules") because it counts `auxiliary/scanner/http/http_enum`
  as real — same invented name, second sighting inside the instrument.

Not fixed in this pass (report only, per directive: no training, no swap).
http_enum/http_scanner have no real counterpart — the replacement decision
(which real module carries the intended behavior) is a data-design call.

## Re-audit after seed corrections (8c17860) — 2026-12-06 12:40 JST

Vlad fixed all six names upstream (invented pair removed, four corrected).
Re-ran the audit as a standing instrument: `scripts/seed_name_audit.py`
(uses r5_common.load_modules — the normalization now on origin, c37e877).

- r4_common.REAL_MODULES: 17/17 OK
- r5_common.SEED_MODULES: 47/47 OK
- r5_common.SEED_PAYLOADS: 6/6 OK
- R4_TRAIN_FAKES: 8/8 disjoint

TOTAL FAILURES: 0 — vocabularies now match the real dump exactly.
