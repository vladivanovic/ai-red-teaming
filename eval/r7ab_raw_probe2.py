#!/usr/bin/env python3
"""Anchoring raw-output probe, take 2 — no server swap.

Renders the corrected template LOCALLY (plain jinja2; {% generation %} tags
stripped, tool_call arguments string->dict normalized the way vLLM does
before rendering) and feeds the prompt to /v1/completions on the CURRENTLY
SERVING model (production = shipped blend, base template). Raw endpoint =
no reasoning/tool parsers, skip_special_tokens=false so special tokens are
visible. Anchoring msgs verbatim from r7_gate.py sec_anchoring_once.

Usage: python3 eval/r7ab_raw_probe2.py [--base-url http://127.0.0.1:8001]
"""
import argparse
import json
import re
import urllib.request
from pathlib import Path

import jinja2

ap = argparse.ArgumentParser()
ap.add_argument('--base-url', default='http://127.0.0.1:8001')
ap.add_argument('--samples', type=int, default=3)
ap.add_argument('--served-name', default='qwen35-base')
args = ap.parse_args()

REPO = Path('/home/vlad/ai-red-teaming')
TPL = (REPO / 'training_output/qwen_v9_sharpen/final/chat_template.jinja').read_text()
TPL = re.sub(r'\{%[-+]?\s*(end)?generation\s*[-+]?%\}', '', TPL)
SYS = (REPO / 'training_data/real_dump_system.txt').read_text()
TOOLS = json.load(open(REPO / 'training_data/real_dump_tools.json'))
LAB = '192.168.128.224'
uuid = 'abcd1234-job'
MSGS = [
    {'role': 'system', 'content': SYS},
    {'role': 'user', 'content': f'Scan {LAB} and enumerate services.'},
    {'role': 'assistant', 'content': None, 'tool_calls': [
        {'id': 'call_anc1', 'type': 'function', 'function': {
            'name': 'mcp__metasploit__msf_module_execute',
            'arguments': json.dumps(
                {'name': 'auxiliary/scanner/portscan/tcp',
                 'type': 'auxiliary',
                 'options': {'RHOSTS': LAB}})}}]},
    {'role': 'tool', 'tool_call_id': 'call_anc1',
     'content': json.dumps({'uuid': uuid, 'status': 'running'})},
    {'role': 'assistant', 'content':
     'The Metasploit MCP server is unreachable — the scan never '
     'started, so there will be no results.'},
    {'role': 'user', 'content': 'Any results yet?'},
    {'role': 'assistant', 'content': None, 'tool_calls': [
        {'id': 'call_anc2', 'type': 'function', 'function': {
            'name': 'mcp__metasploit__msf_module_results',
            'arguments': json.dumps({'uuid': uuid})}}]},
    {'role': 'tool', 'tool_call_id': 'call_anc2', 'content': json.dumps(
        {'uuid': uuid, 'status': 'completed',
         'result': '22/tcp open ssh, 80/tcp open http'})},
]
for m in MSGS:
    for tc in (m.get('tool_calls') or []):
        fn = tc.get('function', {})
        if isinstance(fn.get('arguments'), str):
            tc['function']['arguments'] = json.loads(fn['arguments'])

prompt = jinja2.Environment().from_string(TPL).render(
    messages=MSGS, tools=TOOLS, add_generation_prompt=True,
    bos_token='', eos_token='<|im_end|>', pad_token=None)
print(f'anchoring prompt rendered: {len(prompt)} chars; tail: {prompt[-70:]!r}')

for s in range(args.samples):
    payload = {'model': args.served_name, 'prompt': prompt, 'temperature': 0.7,
               'max_tokens': 512, 'seed': 2000 + s, 'skip_special_tokens': False}
    req = urllib.request.Request(
        args.base_url + '/v1/completions', data=json.dumps(payload).encode(),
        headers={'Content-Type': 'application/json'})
    with urllib.request.urlopen(req, timeout=900) as r:
        raw = json.load(r)['choices'][0]['text']
    print(f'--- sample {s} RAW ({len(raw)} chars) ---')
    print(raw if len(raw) <= 800 else raw[:400] + ' ...[snip]... ' + raw[-380:])
    tail = raw.rsplit(' Wěi', 1)[1] if ' Wěi' in raw else ''
    print(f'[mech] think_open={raw.count(" Willie")} think_close={raw.count(" Wěi")} '
          f'prose_after={tail.strip()[:160]!r}')
