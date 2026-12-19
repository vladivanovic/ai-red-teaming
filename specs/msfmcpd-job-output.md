# Track 2 (queued): msfmcpd job output through `msf_module_results`

**Status: SPEC ONLY — do not build until the Track 1 verdict lands (Vlad, 2026-12-19).**

## Problem (verified live, 2026-12-19)

For every job-based module run against real msfmcpd, `msf_module_results`
returns `{"status":"completed","result":null}` once the job completes —
verified on portscan (job 905), `ssh_version` (job 906), and their re-polls.
Job stdout goes to the Metasploit DB (`msf_host_info` / `msf_service_info`),
not to the results channel. Because of this the gate's
`msf_module_results` evidence channel has zero data flow against the real
backend: scan/enum runs credit no evidence and fire no hints. Everything the
hint pipeline carried in tests came from the fake child's body shapes.

## Why it matters

- Spec S2/S5 credit evidence from scan/enum result tools;
  `msf_module_results` is the only job-output tool in `EVIDENCE_TOOLS`.
- Track 1 (shipped) works around it with DB-metadata evidence
  (`msf_service_info`, JSON-shape structural parsing, canned checks 30-34).
  That covers module-selection hints. It does NOT carry **scan output**
  (versions, banners, findings) — only the DB's port/proto/name rows.

## Proposed change (msfmcpd side, ~small)

1. When a job completes and `msf_module_results` is called with its
   `uuid`/job id, msfmcpd returns the job's console excerpt (bounded, e.g.
   last 4 KiB) instead of `result: null`:
   `{"status":"completed","result":{"output":"...","truncated":false}}`.
2. Keep `result: null` for jobs with no output (no false positives).
3. No gate change required: `msf_module_results` is already in
   `EVIDENCE_TOOLS`, and the structural parser falls back to the banner
   regexes for free-text `output` (nmap-style lines credit directly).

## Risks / notes

- Output may contain multiple hosts/scans → the regex path can credit a
  service family that msfmcpd never saw open; acceptable (it IS framework
  output), but the narrow-rewrite then validates against it as evidence.
  If that proves too loose, gate-side: parse `output` structurally only.
- Prompt-injection surface: job output is attacker-controlled text. The
  gate appends hints AFTER the body (canned check 21) but does not
  sanitize the body. Out of scope here; note for the security review.
