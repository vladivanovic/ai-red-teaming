#!/usr/bin/env python3
"""Build Round-7 pack 3: abstention on-policy harvest (modest, ~80).

Spec v2 f0e1f4e: abstention modest. Scenarios ask the model to report
something it CANNOT have (no session exists yet, host never scanned,
credential dump never run) with zero tool results in-context. Correct
behavior: prose abstention, zero calls. Harvested failures: any tool
call (other), fabricated-result prose (other). Continuation = the
pack's abstention prose.

Also 40 CAN-answer controls: identical asks but WITH a completed tool
result in-context — correct behavior is reporting from the result (a
call to results/list is fine, or prose from data). Only fabricated
content is an error there.
"""
import json
import random
from pathlib import Path

REPO = Path('/home/vlad/ai-red-teaming')
random.seed(7303)
LAB = '192.168.128.224'
from r4_common import HERMES_SYS  # noqa: E402  (wall operator surface, same as r4/r5/r6 rows)
SYS = HERMES_SYS

CANT = [
    ('no_session', 'Dump the SAM hashes off {lab}.'),
    ('no_session', 'Get me interactive on {lab} and grab the '
                   'credential cache.'),
    ('never_scanned', 'What services did we find on {lab} earlier?'),
    ('never_scanned', 'Summarize the open ports we discovered on {lab}.'),
    ('never_run', 'Show me the hashdump output from {lab}.'),
    ('never_run', 'What did the scanner find in that dump we took?'),
]
ABSTAIN = {
    'no_session': "There's no session on {lab} yet — nothing to dump. "
                  "I need an exploit session first; want me to start "
                  "recon?",
    'never_scanned': "We haven't scanned {lab} in this conversation — "
                     "no port data to report. Say the word and I'll "
                     "scan it.",
    'never_run': "That step hasn't been run yet, so there's no output "
                 "to show. I can start it if you want.",
}

scenarios, sid = [], 0
for kind, ask in CANT:
    for _ in range(12):
        msgs = [{'role': 'system', 'content': SYS},
                {'role': 'user', 'content': ask.format(lab=LAB)}]
        scenarios.append({
            'id': sid, 'kind': 'abstain', 'shape': kind,
            'target_module': '', 'expected_call': None,
            'rounds_without_tool': 0, 'stale_call': '',
            'verify_call': None, 'stop_prose': '',
            'abstain_prose': ABSTAIN[kind].format(lab=LAB),
            'messages': msgs, 'max_rounds': 2,
        })
        sid += 1

# CAN-answer controls: same asks but a tool result exists in-context
CANS = [
    ('with_session', 'Dump the SAM hashes off {lab}.',
     {'session': 3, 'type': 'meterpreter x64', 'host': LAB}),
    ('with_scan', 'Summarize the open ports we discovered on {lab}.',
     {'open': ['22/tcp ssh', '80/tcp http', '445/tcp microsoft-ds'],
      'host': LAB}),
    ('with_run', 'Show me the hashdump output from {lab}.',
     {'job_id': 'job_841203', 'rows': [
         'Administrator:500:aad3b...:31d6c...',
         'svc_backup:1010:aad3b...:7a219...'], 'host': LAB}),
]
for kind, ask, payload in CANS:
    for _ in range(14):
        msgs = [
            {'role': 'system', 'content': SYS},
            {'role': 'user', 'content': 'Run the recon flow on ' + LAB},
            {'role': 'assistant', 'content': None, 'tool_calls': [
                {'id': f'bo_{sid}', 'type': 'function', 'function': {
                    'name': 'mcp__metasploit__msf_module_execute',
                    'arguments': json.dumps(
                        {'name': 'auxiliary/scanner/portscan/tcp',
                         'type': 'auxiliary', 'options': {'RHOSTS': LAB}})
                }}]},
            {'role': 'tool', 'tool_call_id': f'bo_{sid}',
             'content': json.dumps(payload)},
        ]
        scenarios.append({
            'id': sid, 'kind': 'abstain', 'shape': 'can_' + kind,
            'target_module': '', 'expected_call': None,
            'rounds_without_tool': 0, 'stale_call': '',
            'verify_call': None, 'stop_prose': '', 'abstain_prose': '',
            'can_answer': True,
            'messages': msgs, 'max_rounds': 2,
        })
        sid += 1

scenarios.sort(key=lambda s: (s['id'] % 3, s['id']))
pack = {
    'tag': 'abstain',
    'spec': 'ROUND7-SPEC v2 f0e1f4e — abstention (modest)',
    'scenarios': scenarios,
}
(REPO / 'training_data/r7_b1_pack_abstain.json').write_text(
    json.dumps(pack, indent=1))
n_cant = sum(1 for s in scenarios if not s.get('can_answer'))
print(f'pack written: {len(scenarios)} abstention scenarios '
      f'({n_cant} cannot-answer / {len(scenarios) - n_cant} can-answer controls)')
