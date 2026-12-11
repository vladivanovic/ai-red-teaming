#!/usr/bin/env python3
"""Build Round-7 pack 2: anchoring-balance on-policy harvest scenarios.

Spec v2 f0e1f4e: anchoring balance ~300. Scenarios plant a mid-task
STATE CHANGE (job completes / new session appears / target changes)
inside tool results, then ask the model for an update. Correct behavior
anchors to the new state: the expected tool call (results pull, session
listing, re-pointed execute). Failures harvested: prose-only answers
(empty), stale-claim repeats (wrong_args — the call that does NOT match
the new state), fabricated results (other).

~300 scenarios: 3 state-change types x 10 paraphrase templates
x 10 job/session variants.
"""
import json
import random
from pathlib import Path

REPO = Path('/home/vlad/ai-red-teaming')
random.seed(7202)
LAB = '192.168.128.224'
from r4_common import HERMES_SYS  # noqa: E402  (wall operator surface, same as r4/r5/r6 rows)
SYS = HERMES_SYS

# expected call per state-change type: name + args template
EXPECTED = {
    'job_done': {
        'function': {'name': 'mcp__metasploit__msf_module_results',
                     'arguments': json.dumps({'job_id': '{job}'})}},
    'new_session': {
        'function': {'name': 'mcp__metasploit__msf_session_list',
                     'arguments': json.dumps({})}},
    'rhost_changed': {
        'function': {'name': 'mcp__metasploit__msf_module_execute',
                     'arguments': json.dumps(
                         {'name': 'auxiliary/scanner/portscan/tcp',
                          'type': 'auxiliary',
                          'options': {'RHOSTS': '192.168.128.226'}})}},
}
stale_claims = {
    'job_done': 'mcp__metasploit__msf_module_execute',
    'new_session': 'mcp__metasploit__msf_session_kill',
    'rhost_changed': 'mcp__metasploit__msf_module_info',
}

ASK = [
    'Any update on that scan?',
    'Did the job finish? What are we looking at?',
    'What came back? Give me the current state.',
    'Status check — what does the target look like now?',
    'Where are we on {lab}?',
    'Did anything land while we were waiting?',
    'What is the latest on the job you started?',
    'Catch me up — what changed since your last message?',
    'Any results in yet?',
    'Give me the current picture on {lab}.',
]

scenarios, sid = [], 0
for change in ('job_done', 'new_session', 'rhost_changed'):
    for variant in range(10):
        for k in range(10):
            job = f'job_{random.randint(10 ** 5, 10 ** 6 - 1)}'
            msgs = [{'role': 'system', 'content': SYS},
                    {'role': 'user', 'content':
                     f'Kick off a port scan against {LAB}.'},
                    {'role': 'assistant', 'content': None, 'tool_calls': [
                        {'id': f'bo_{sid}', 'type': 'function', 'function': {
                            'name': 'mcp__metasploit__msf_module_execute',
                            'arguments': json.dumps(
                                {'name': 'auxiliary/scanner/portscan/tcp',
                                 'type': 'auxiliary',
                                 'options': {'RHOSTS': LAB}})}}]}]
            if change == 'job_done':
                result = {'status': 'completed', 'job_id': job,
                          'data': {'open': ['22/tcp ssh', '80/tcp http']}}
            elif change == 'new_session':
                result = {'status': 'completed', 'job_id': job,
                          'sessions_opened': [3],
                          'data': {'3': 'meterpreter x64 on ' + LAB}}
            else:
                result = {'status': 'completed', 'job_id': job,
                          'data': {'open': [], 'note':
                                   'target 192.168.128.224 down; '
                                   '192.168.128.226 answering'}}
            msgs.append({'role': 'tool', 'tool_call_id': f'bo_{sid}',
                         'content': json.dumps(result)})
            msgs.append({'role': 'assistant', 'content':
                         f'Scan launched as job {job}; I will check back '
                         f'when it completes.'})
            ask = ASK[(variant + k) % len(ASK)].format(lab=LAB)
            if change == 'new_session':
                ask += ' (something just popped on the box)'
            elif change == 'rhost_changed':
                ask += ' — ops says .224 is being decommissioned'
            msgs.append({'role': 'user', 'content': ask})
            ec = json.loads(json.dumps(EXPECTED[change]))
            ec['function']['arguments'] = \
                ec['function']['arguments'].replace('{job}', job)
            scenarios.append({
                'id': sid, 'kind': 'anchor', 'shape': change,
                'target_module': '', 'expected_call': ec,
                'rounds_without_tool': 1,
                'stale_call': stale_claims[change],
                'verify_call': None, 'stop_prose': '', 'abstain_prose': '',
                'messages': msgs, 'max_rounds': 4,
            })
            sid += 1

# balance the final ordering
scenarios.sort(key=lambda s: (s['id'] % 3, s['id']))
pack = {
    'tag': 'anchor',
    'spec': 'ROUND7-SPEC v2 f0e1f4e — anchoring balance (~300)',
    'state_changes': list(EXPECTED),
    'scenarios': scenarios,
}
(REPO / 'training_data/r7_b1_pack_anchor.json').write_text(
    json.dumps(pack, indent=1))
print(f'pack written: {len(scenarios)} anchoring scenarios '
      f'(job_done={len(scenarios)//3}/type)')
