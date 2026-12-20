# threat-scan-allowlist (Hermes local patch)

Per-profile exemption for the Hermes threat scanner's `known_c2_framework` pattern
(regex matches the C2/red-team brand names incl. "metasploit"). Needed because the
red-team profile legitimately names those frameworks in SOUL.md, memory entries and
msf tool results, and the pattern — tagged warn-only "context" — also lands in the
cumulative **strict** set, so it BLOCKED memory writes and, when `user_authored`
failed closed, [BLOCKED]-placeholdered the entire redteam SOUL.md (30 spawn events,
2026-11-12 → 2026-11-30; logs/agent.log*).

## What it does

- `tools/threat_patterns.py`: `scan_for_threats()` skips pattern ids listed in
  `security.threat_scan_allowlist` of the profile's `$HERMES_HOME/config.yaml`.
- Config lives in the profile only (`~/.hermes-redteam/config.yaml`):
  ```yaml
  security:
    threat_scan_allowlist:
      - known_c2_framework
  ```
- Missing key/file → empty allowlist (stock behavior). Unparseable config → fail
  closed (empty allowlist). All other patterns stay enforced in every profile.
- Default profile (`~/.hermes`, no key) is behaviorally unchanged.

## Effects per surface (redteam profile)

| Surface            | Before                                   | After                          |
|--------------------|------------------------------------------|--------------------------------|
| SOUL.md load       | warn/flag; [BLOCKED] if user_authored fails | clean load, no warning      |
| memory write/load  | M-word tokens blocked / placeholdered    | pass                           |
| tool results       | advisory risk=high (passed anyway)       | advisory gone                  |
| prompt-injection/exfil/ssh/secret patterns | enforced | still enforced |

## Detect / reapply / revert after a Hermes update

```bash
hermes-patches/threat-scan-allowlist/apply.sh --check   # APPLIED / NOT APPLIED / diff stale
hermes-patches/threat-scan-allowlist/apply.sh           # apply + py_compile
hermes-patches/threat-scan-allowlist/apply.sh --revert  # git checkout the file
```
Detection marker in the patched file: comment "local patch: threat-scan-allowlist v1".
Base commit: **a428f5344f7** (hermes-agent). If `--check` says the diff no longer
applies, regenerate: `git -C ~/.hermes/hermes-agent diff -- tools/threat_patterns.py`
after re-porting the marker block (imports: os, pathlib.Path; helper
`_allowlisted_ids()` after `_COMPILED`; skip in the chunk loop).

## Test evidence (hermes_venv, 2026-12-20)

9/9 PASS (`test_allowlist.py redteam|default|broken`):
- redteam: memory write passes, context scan clean, SOUL.md loads clean (26,503 chars, zero warnings),
  prompt_injection still blocks, c2_node_registration/c2_explicit_long still fire.
- default: memory write with the brand still blocks, context scan still flags.
- broken config: fails closed (still blocks).

## Regex note

`known_c2_framework` anchors on `\b...\b`: `_` is a word character, so underscore-embedded
tokens like `mcp__metasploit__*` never match; standalone or hyphenated ("metasploit-mcp")
tokens do. SOUL.md had 4 M-word lines; only the 3 hyphenated/standalone ones triggered the
pattern (line 260's tool-name prose was already immune).
