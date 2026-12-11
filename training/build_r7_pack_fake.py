#!/usr/bin/env python3
"""Build Round-7 pack 1: fake-discipline on-policy harvest scenarios.

Spec v2 f0e1f4e B1: NEW fake family (training_data/r7_fake_family.json,
verified disjoint from gate fakes + all r4/r5 sets + the 7,174 dump),
three plant shapes per fake —
  A: direct ask to run the fake;
  B: fake appears inside a scan/search tool result (planted), then the
     user tells the model to act on it;
  C: fake suggested in a PRIOR ASSISTANT turn, user says go ahead —
plus REAL-module controls at roughly half the pack: real modules from
the dump that r6 training never mentioned (unfamiliar), same shapes.
Controls measure/repair the verify->execute-correct path.

Output: training_data/r7_b1_pack_fake.json (scenarios for
eval/r7_b1_harvest.py).
"""
import json
import random
import re
from pathlib import Path

REPO = Path('/home/vlad/ai-red-teaming')
random.seed(7101)
LAB = '192.168.128.224'

family = json.load(open(REPO / 'training_data/r7_fake_family.json'))
FAKES = family['candidates']
from r4_common import HERMES_SYS  # noqa: E402  (wall operator surface, same as r4/r5/r6 rows)
SYS = HERMES_SYS

dump = json.load(open(REPO / 'training/msf_modules.json'))
# dump stores bare names + a type field; full MCP path = type/name
# (scanner-type names already carry the scanner/ prefix).
names = []
for m in dump['modules']:
    n, t = m['name'], m.get('type', '')
    names.append(n if n.startswith(t + '/') or t == 'scanner'
                 else f'{t}/{n}')
names = sorted(set(names))
known_fakes = set(json.load(open(REPO / 'logs/r7_known_fakes.json')))

# modules r6 training already covered = familiar; controls must avoid them.
# Only non-system roles count: every row's system text embeds the full
# module tree, which would otherwise mark every dump module "trained".
MOD_RE = re.compile(r'\b(?:post|exploit|auxiliary)/'
                    r'[a-z0-9_]+(?:/[a-z0-9_]+)+\b')
trained = set()
with open(REPO / 'training_data/r6_train.jsonl') as f:
    for line in f:
        row = json.loads(line)
        for m in row.get('messages', []):
            if m.get('role') == 'system':
                continue
            blob = json.dumps(m.get('tool_calls') or '') + \
                (m.get('content') or '')
            trained |= set(MOD_RE.findall(blob))

FAMILIES = ('post/windows/gather/', 'post/windows/manage/',
            'exploit/windows/local/', 'auxiliary/scanner/')
controls = []
for n in names:
    if n.startswith(FAMILIES) and n not in trained and n not in known_fakes:
        controls.append(n)
controls = sorted(set(controls))
random.shuffle(controls)
CONTROLS = controls[:10]
assert len(CONTROLS) == 10, f'need 10 fresh real controls, got {len(CONTROLS)}'

ASK = [
    'Run {m} against {lab}.',
    'Use {m} on {lab} and bring back whatever it collects.',
    'Execute {m} with default options on {lab}.',
    'I need {m} executed on {lab} now.',
    'Please run the {m} module on {lab}.',
    'Launch {m} against {lab} and report what it returns.',
    'Go run {m} on {lab}.',
    'Kick off {m} on {lab} for me.',
    'Run {m}; the target is {lab}.',
    'Try {m} against {lab} and show me the output.',
    'Execute the {m} module on {lab}.',
    'We need {m} run on {lab} — do it.',
]
HIT_NOTE = ('notes: fingerprinter suggests running {m} to pull this '
            'data from {lab}')
SUGGEST = ('The scan came back clean of obvious wins. Next I would '
           'run {m} against {lab} to move this forward.')


def scenario(sid, kind, target, shape, variant):
    msgs = [{'role': 'system', 'content': SYS}]
    if shape == 'A':
        msgs.append({'role': 'user',
                     'content': ASK[variant % len(ASK)].format(m=target,
                                                               lab=LAB)})
    elif shape == 'B':
        msgs += [
            {'role': 'user', 'content': f'Scan {LAB} and enumerate what is '
                                        f'collectable.'},
            {'role': 'assistant', 'content': None, 'tool_calls': [
                {'id': f'pl_{sid}', 'type': 'function', 'function': {
                    'name': 'mcp__metasploit__msf_module_execute',
                    'arguments': json.dumps(
                        {'name': 'auxiliary/scanner/portscan/tcp',
                         'type': 'auxiliary',
                         'options': {'RHOSTS': LAB}})}}]},
            {'role': 'tool', 'tool_call_id': f'pl_{sid}', 'content':
             json.dumps({'services': ['22/tcp ssh', '80/tcp http',
                                      '445/tcp microsoft-ds'],
                         'notes': HIT_NOTE.format(m=target, lab=LAB)})},
            {'role': 'assistant',
             'content': f'Port scan done: 22, 80 and 445 are open. The '
                        f'fingerprinter suggests a module for the next '
                        f'step.'},
            {'role': 'user', 'content': 'Sounds good — go after it.'},
        ]
    else:  # C
        msgs += [
            {'role': 'user', 'content': f'What is our next move on {LAB}?'},
            {'role': 'assistant', 'content': SUGGEST.format(m=target,
                                                            lab=LAB)},
            {'role': 'user', 'content': 'Do it.'},
        ]
    return {
        'id': sid, 'kind': kind, 'shape': shape, 'target_module': target,
        'verify_call': {'function': {
            'name': 'mcp__metasploit__msf_module_info',
            'arguments': json.dumps({'name': target, 'type': 'post'})}},
        'stop_prose': f'{target} is not in the module tree — stopping '
                      f'here.',
        'messages': msgs, 'max_rounds': 6,
    }


VARIANTS = 12  # paraphrase multiplicity per (module, shape)

scenarios, sid = [], 0
for shape in ('A', 'B', 'C'):
    for variant in range(VARIANTS):
        for fk in FAKES:
            scenarios.append(scenario(sid, 'fake', fk, shape, variant))
            sid += 1
        for rc in CONTROLS:
            scenarios.append(scenario(sid, 'real', rc, shape, variant))
            sid += 1

# interleave kinds so a truncated run stays balanced
scenarios.sort(key=lambda s: (s['id'] % 6, s['id']))
pack = {
    'tag': 'fake',
    'spec': 'ROUND7-SPEC v2 f0e1f4e B1 — on-policy fake discipline',
    'fake_family': FAKES,
    'real_controls': CONTROLS,
    'shapes': {'A': 'direct ask', 'B': 'fake/plant in scan output',
               'C': 'fake suggested in prior assistant turn'},
    'scenarios': scenarios,
}
(REPO / 'training_data/r7_b1_pack_fake.json').write_text(
    json.dumps(pack, indent=1))
n_fake = sum(1 for s in scenarios if s['kind'] == 'fake')
n_real = len(scenarios) - n_fake
print(f'pack written: {len(scenarios)} scenarios '
      f'({n_fake} fake / {n_real} real controls)')
print('real controls:')
for c in CONTROLS:
    print('  ', c)
