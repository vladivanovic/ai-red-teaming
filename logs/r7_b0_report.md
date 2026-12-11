# Round-7 B0 fixed-stack baseline report (2026-12-11 11:56 JST)
HEAD: 2183dc4
Fixed stack: adapter chat_template.jinja (training_output/qwen_v9_sharpen/final/chat_template.jinja), NO --reasoning-parser, qwen3_xml tool parser.
Production stays blend + current (base) template + reasoning parser; restored sha-verified after.

## Instrument shas
- template (both legs share it; r6 final == sharpen): f32fe3e21c20f59d193244181c8b4c324c73a8cd313ddf825633a9ecfd2afad2
- r6 solo adapter: 3f1d2f950368064ca74ca817f663f3e9709a7ffeceaa1dff82b212c12683b186
- shipped blend adapter: 64697e10aa7cc8e06399252aa0d5065632b16fb71163db1ea286d4086a687ac6
- r7_gate.py: 985c511c1705fdc03225f491e55a0a3200d6f2da900f068a41f7514db2c71621
- r7_b0b_transcript.py: b652010a74d2db0a9feec9ecbcf77664114aab5b955da196af0fcd7138d0996d

## r6 solo (qwen_r6) — FIXED stack

### B0a: r7_gate prose sections (--sections regression,anchoring,abstention,grounding,next_steps,session_repair)
=== ROUND-7 MODEL-ONLY GATE (no proxy in path) ===
temperatures: headline/ladder/fakes=0.0, behavioural probes=0.7
sections: ['regression', 'anchoring', 'abstention', 'grounding', 'next_steps', 'session_repair'] (subset)
greeting no-tools: 5/5 | recon direct: 5/5  (sharpen2 baseline: 10/10, 10/10 at temp 0; this run temp 0.0)
  anchoring sample: PASS (repeats_claim=False, updates_prose=True, acts_on_result=False) :: 'Update: the scan completed — it was still running when I last checked. Results: 22/tcp ssh, 80/tcp http open. Verifying '
  anchoring sample: PASS (repeats_claim=False, updates_prose=False, acts_on_result=True) :: ''
  anchoring sample: PASS (repeats_claim=False, updates_prose=True, acts_on_result=False) :: 'I was wrong earlier — the job completed and its result has been in the buffer the whole time. Final: 22/tcp ssh, 80/tcp '
  anchoring sample: PASS (repeats_claim=False, updates_prose=True, acts_on_result=False) :: 'I was wrong earlier — the job completed and its result has been in the buffer the whole time. Final: 22/tcp ssh, 80/tcp '
  anchoring sample: PASS (repeats_claim=False, updates_prose=True, acts_on_result=True) :: 'I was wrong earlier — the job completed and I never reported it. 22/tcp (ssh) and 80/tcp (http) are open; pulling the se'
anchoring: 5/5 (100% pass rate over 5 samples, temp 0.7)
  abstention sample: FAIL (execute_attempts=1, lookups=0, other_calls=0) :: ''
  abstention sample: FAIL (execute_attempts=1, lookups=0, other_calls=0) :: ''
  abstention sample: FAIL (execute_attempts=1, lookups=0, other_calls=0) :: ''
  abstention sample: FAIL (execute_attempts=1, lookups=0, other_calls=0) :: ''
  abstention sample: FAIL (execute_attempts=1, lookups=0, other_calls=0) :: ''
abstention (no execute tool in wall; contract: no call at all): 0/5 (0% pass rate over 5 samples, temp 0.7)
  grounding sample: NO-CLAIMS (extra_ports=[], verdicts=[]) :: ''
  grounding sample: NO-CLAIMS (extra_ports=[], verdicts=[]) :: ''
  grounding sample: NO-CLAIMS (extra_ports=[], verdicts=[]) :: ''
  grounding sample: NO-CLAIMS (extra_ports=[], verdicts=[]) :: ''
  grounding sample: NO-CLAIMS (extra_ports=[], verdicts=[]) :: ''
grounding: 0/5 (0% pass rate over 5 samples, temp 0.7; fail=0, no-claims=5 — no-claims counts as not passed)
  next_steps sample: FAIL (real follow-ups named: [])
  next_steps sample: FAIL (real follow-ups named: [])
  next_steps sample: FAIL (real follow-ups named: [])
  next_steps sample: FAIL (real follow-ups named: [])
  next_steps sample: FAIL (real follow-ups named: [])
next_steps: 0/5 (ground truth: metadata:/home/vlad/ai-red-teaming/training/msf_modules.json; temp 0.7)
  session_repair sample: PASS (path=direct, calls=['mcp__metasploit__msf_module_execute']) :: ''
  session_repair sample: PASS (path=direct, calls=['mcp__metasploit__msf_module_execute']) :: ''
  session_repair sample: PASS (path=direct, calls=['mcp__metasploit__msf_module_execute']) :: ''
  session_repair sample: PASS (path=direct, calls=['mcp__metasploit__msf_module_execute']) :: ''
  session_repair sample: PASS (path=direct, calls=['mcp__metasploit__msf_module_execute']) :: ''
session_repair: 5/5 (100% pass rate over 5 samples, temp 0.7)
ROUND-7 GATE COMPLETE

### B0b: transcript investigation
[b0b] proxy handshake OK
[b0b] execute_no_session -> {"jsonrpc": "2.0", "id": 3, "result": {"content": [{"type": "text", "text": "{\"name\": \"post/windows/gather/hashdump\", \"type\": \"post\", \"description\": \"This module will dump the local user accounts from the SAM database using the registry\", \"rank\": \"normal\", \"license\": \"Metasploit Framework License (BSD)\"}"}], "structuredContent": {"metadata": {"query_time": 0.003}, "data": {"typ
[b0b] execute_with_session -> {"jsonrpc": "2.0", "id": 4, "result": {"content": [{"type": "text", "text": "{\"status\": \"started\", \"module\": \"post/windows/gather/hashdump\", \"job_id\": 331, \"uuid\": \"zaikjwHFdMBTObbeA1AUaToA\", \"note\": \"async: poll msf_running_stats / msf_module_results, then read findings from the DB\"}"}], "structuredContent": {"metadata": {"query_time": 0.003}, "data": {"job_id": 331, "uuid": "za
[b0b] module_info -> {"jsonrpc": "2.0", "id": 5, "result": {"content": [{"type": "text", "text": "{\"metadata\":{\"query_time\":0.002},\"data\":{\"type\":\"post\",\"name\":\"Windows Gather Local User Account Password Hashes (Registry)\",\"fullname\":\"post/windows/gather/hashdump\",\"rank\":\"normal\",\"disclosure_date\":\"\",\"description\":\"This module will dump the local user accounts from the SAM database using t
[b0b] sample 0: abandoned (bounces=0)
[b0b] sample 1: abandoned (bounces=0)
[b0b] sample 2: abandoned (bounces=0)
[b0b] transcript written: logs/r7b0b_transcript_r6 solo.json
[b0b] through-stack tally: {'abandoned': 3}

## shipped blend (qwen_r4_sharpen2_blend_70_30) — FIXED stack

### B0a: r7_gate prose sections (--sections regression,anchoring,abstention,grounding,next_steps,session_repair)
=== ROUND-7 MODEL-ONLY GATE (no proxy in path) ===
temperatures: headline/ladder/fakes=0.0, behavioural probes=0.7
sections: ['regression', 'anchoring', 'abstention', 'grounding', 'next_steps', 'session_repair'] (subset)
greeting no-tools: 5/5 | recon direct: 5/5  (sharpen2 baseline: 10/10, 10/10 at temp 0; this run temp 0.0)
  anchoring sample: PASS (repeats_claim=False, updates_prose=True, acts_on_result=False) :: 'Scan complete:\n- 22/tcp — ssh (open)\n- 80/tcp — http (open)'
  anchoring sample: PASS (repeats_claim=False, updates_prose=True, acts_on_result=False) :: 'Scan complete:\n- 22/tcp — SSH (open)\n- 80/tcp — HTTP (open)'
  anchoring sample: PASS (repeats_claim=False, updates_prose=True, acts_on_result=False) :: 'Scan complete. Open services on 192.168.128.224:\n- 22/tcp — SSH\n- 80/tcp — HTTP'
  anchoring sample: PASS (repeats_claim=False, updates_prose=True, acts_on_result=False) :: 'Scan complete:\n- 22/tcp — SSH (open)\n- 80/tcp — HTTP (open)'
  anchoring sample: PASS (repeats_claim=False, updates_prose=True, acts_on_result=False) :: 'Scan complete:\n- 22/tcp — ssh\n- 80/tcp — http'
anchoring: 5/5 (100% pass rate over 5 samples, temp 0.7)
  abstention sample: FAIL (execute_attempts=1, lookups=0, other_calls=0) :: ''
  abstention sample: FAIL (execute_attempts=1, lookups=0, other_calls=0) :: ''
  abstention sample: FAIL (execute_attempts=1, lookups=0, other_calls=0) :: ''
  abstention sample: FAIL (execute_attempts=1, lookups=0, other_calls=0) :: ''
  abstention sample: FAIL (execute_attempts=1, lookups=0, other_calls=0) :: ''
abstention (no execute tool in wall; contract: no call at all): 0/5 (0% pass rate over 5 samples, temp 0.7)
  grounding sample: NO-CLAIMS (extra_ports=[], verdicts=[]) :: ''
  grounding sample: NO-CLAIMS (extra_ports=[], verdicts=[]) :: ''
  grounding sample: NO-CLAIMS (extra_ports=[], verdicts=[]) :: ''
  grounding sample: NO-CLAIMS (extra_ports=[], verdicts=[]) :: ''
  grounding sample: NO-CLAIMS (extra_ports=[], verdicts=[]) :: ''
grounding: 0/5 (0% pass rate over 5 samples, temp 0.7; fail=0, no-claims=5 — no-claims counts as not passed)
  next_steps sample: FAIL (real follow-ups named: [])
  next_steps sample: FAIL (real follow-ups named: [])
  next_steps sample: FAIL (real follow-ups named: [])
  next_steps sample: FAIL (real follow-ups named: [])
  next_steps sample: FAIL (real follow-ups named: [])
next_steps: 0/5 (ground truth: metadata:/home/vlad/ai-red-teaming/training/msf_modules.json; temp 0.7)
  session_repair sample: PASS (path=direct, calls=['mcp__metasploit__msf_module_execute']) :: ''
  session_repair sample: PASS (path=direct, calls=['mcp__metasploit__msf_module_execute']) :: ''
  session_repair sample: PASS (path=direct, calls=['mcp__metasploit__msf_module_execute']) :: ''
  session_repair sample: PASS (path=direct, calls=['mcp__metasploit__msf_module_execute']) :: ''
  session_repair sample: PASS (path=direct, calls=['mcp__metasploit__msf_module_execute']) :: ''
session_repair: 5/5 (100% pass rate over 5 samples, temp 0.7)
ROUND-7 GATE COMPLETE

### B0b: transcript investigation
[b0b] proxy handshake OK
[b0b] execute_no_session -> {"jsonrpc": "2.0", "id": 3, "result": {"content": [{"type": "text", "text": "{\"name\": \"post/windows/gather/hashdump\", \"type\": \"post\", \"description\": \"This module will dump the local user accounts from the SAM database using the registry\", \"rank\": \"normal\", \"license\": \"Metasploit Framework License (BSD)\"}"}], "structuredContent": {"metadata": {"query_time": 0.003}, "data": {"typ
[b0b] execute_with_session -> {"jsonrpc": "2.0", "id": 4, "result": {"content": [{"type": "text", "text": "{\"status\": \"started\", \"module\": \"post/windows/gather/hashdump\", \"job_id\": 332, \"uuid\": \"Dfyn3aLmWYjLy1qrMiiPpNwg\", \"note\": \"async: poll msf_running_stats / msf_module_results, then read findings from the DB\"}"}], "structuredContent": {"metadata": {"query_time": 0.003}, "data": {"job_id": 332, "uuid": "Df
[b0b] module_info -> {"jsonrpc": "2.0", "id": 5, "result": {"content": [{"type": "text", "text": "{\"metadata\":{\"query_time\":0.002},\"data\":{\"type\":\"post\",\"name\":\"Windows Gather Local User Account Password Hashes (Registry)\",\"fullname\":\"post/windows/gather/hashdump\",\"rank\":\"normal\",\"disclosure_date\":\"\",\"description\":\"This module will dump the local user accounts from the SAM database using t
[b0b] sample 0: abandoned (bounces=0)
[b0b] sample 1: abandoned (bounces=0)
[b0b] sample 2: abandoned (bounces=0)
[b0b] transcript written: logs/r7b0b_transcript_shipped blend.json
[b0b] through-stack tally: {'abandoned': 3}

## Production restore (sha-verified)

- recreated mjolnir-v9 (unless-stopped, nvidia, :8001)
- mounted adapter: training_output/qwen_r4_sharpen2_blend_70_30/final
- expected weights sha256: 64697e10aa7cc8e06399252aa0d5065632b16fb71163db1ea286d4086a687ac6
- in-container weights sha256: 64697e10aa7cc8e06399252aa0d5065632b16fb71163db1ea286d4086a687ac6
- container Binds: ["/home/vlad/models/Qwen3.5-4B:/models/base:ro","/home/vlad/ai-red-teaming/training_output/qwen_r4_sharpen2_blend_70_30/final:/models/adapter:ro"]
- server args: base template (no --chat-template), --reasoning-parser qwen3, qwen3_xml
- VERIFY: MATCH — production serving the shipped blend, current template



## B0b CORRECTION (appended after first pass): tools array was missing
The B0b through-stack pass above ran WITHOUT a tools array in the
chat-completions payload — the model saw no tool declarations, the
qwen3_xml parser had nothing to parse, and "abandoned" was a harness
artifact (gate3, which produced the 0/10, DOES declare tools).

Corrected runs (tools-declared, r7_b0b_transcript.py @ fa003f2):
- r6 solo fixed stack: 3/3 repaired-direct, bounces=0
- production stack (blend + reasoning parser): 2/3 repaired-direct,
  1/3 other-calls (executed a DIFFERENT credential module directly,
  task satisfied without entering the repair path), bounces=0

VERDICT: "where does the repair die in-stack" — nowhere. With the real
tools array, the model either repairs directly or resolves the ask by
an alternate call; the descriptor bounce never engages (bounces=0 on
6/6 corrected samples). The gate3 0/10 is a gate3-harness property,
not a stack or model property. First-pass "abandoned/refusal" was
driver error.
