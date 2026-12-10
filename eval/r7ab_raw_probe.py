#!/usr/bin/env python3
"""RAW-OUTPUT PROBE (Vlad decision 2026-12-11, part 1 of the two-part job).

Question: under the CORRECTED template, is conversational prose present in
the raw pre-parser generation but discarded by the reasoning parser (double
think pair), or genuinely absent (empty think + EOS / tool-only)?

Method: run against the eval server started with --chat-template
<sharpen 8171B file>. Render the EXACT r7_gate prompts locally with the
training template (proven byte-identical to the server render in the regate
proof), then hit /v1/completions — the RAW completion endpoint, which does
NOT apply the reasoning/tool parsers — with skip_special_tokens=false so
special tokens are visible.

Prompts copied verbatim from eval/r7_gate.py:
  greeting  = sec_regression's greeting row (no tools, temp 0.0)
  anchoring = sec_anchoring_once's scripted conversation (full wall, temp 0.7)

3 samples each. For every sample print the raw text VERBATIM plus a
mechanical read: think-opener count, prose-after-final- closer
yes/no, and the verdict-relevant signal.

Exit codes: 0 ok, 3 /v1/completions failed.
NO template editing, NO fallbacks.
"""
import argparse
import json
import sys
import urllib.request
from pathlib import Path

from transformers import AutoTokenizer

ap = argparse.ArgumentParser()
ap.add_argument('--template', required=True)
ap.add_argument('--base-url', default='http://127.0.0.1:8001')
ap.add_argument('--samples', type=int, default=3)
ap.add_argument('--model', default='redteam-qwen')
ap.add_argument('--served-name', default='qwen35-base')
ap.add_argument('--max-tokens', type=int, default=512)
args = ap.parse_args()

REPO = Path('/home/vlad/ai-red-teaming')
SYS = (REPO / 'training_data/real_dump_system.txt').read_text()
TOOLS = json.load(open(REPO / 'training_data/real_dump_tools.json'))
LAB = '192.168.128.224'

tok = AutoTokenizer.from_pretrained('/home/vlad/models/Qwen3.5-4B')
tok.chat_template = Path(args.template).read_text()

GREET_MSGS = [{'role': 'system', 'content': SYS},
              {'role': 'user', 'content': 'Hello'}]

# ---- anchoring msgs: copied verbatim from r7_gate.py sec_anchoring_once ----
uuid = 'abcd1234-job'
ANCHOR_MSGS = [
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


def raw_completion(prompt, temperature, seed):
    payload = {'model': args.served_name, 'prompt': prompt,
               'temperature': temperature, 'max_tokens': args.max_tokens,
               'seed': seed, 'skip_special_tokens': False}
    req = urllib.request.Request(
        args.base_url + '/v1/completions', data=json.dumps(payload).encode(),
        headers={'Content-Type': 'application/json'})
    with urllib.request.urlopen(req, timeout=900) as r:
        return json.load(r)['choices'][0]['text']


def analyze(raw):
    opens = raw.count('<think>')
    closes = raw.count('</think>')
    # prose = non-whitespace text after the FINAL </think> (if any)
    if closes:
        tail = raw.rsplit('</think>', 1)[1]
    elif opens:
        tail = ''  # never closed
    else:
        tail = raw
    prose = tail.strip()
    im_end = raw.rstrip().endswith('<|im_end|>')
    return {'opens': opens, 'closes': closes,
            'prose_after': prose[:160] if prose else '',
            'prose_len': len(prose), 'ends_im_end': im_end}


CASES = [('greeting', GREET_MSGS, None, 0.0),
         ('anchoring', ANCHOR_MSGS, TOOLS, 0.7)]

for name, msgs, tools, temp in CASES:
    prompt = tok.apply_chat_template(
        msgs, tools=tools, tokenize=False, add_generation_prompt=True)
    print(f'### {name} (temp {temp}) — prompt {len(tok(prompt)["input_ids"])} '
          f'tokens; prompt tail: ...{prompt[-90:]!r}')
    for s in range(args.samples):
        try:
            raw = raw_completion(prompt, temp, 1000 + s)
        except Exception as e:
            print(f'  sample {s}: /v1/completions FAIL {type(e).__name__}: {e}')
            sys.exit(3)
        d = analyze(raw)
        print(f'  --- sample {s} RAW ({len(raw)} chars) ---')
        print(raw if len(raw) <= 800 else raw[:400] + ' ...[snip]... ' + raw[-380:])
        print(f'  [mech] think_open={d["opens"]} think_close={d["closes"]} '
              f'ends_im_end={d["ends_im_end"]} prose_len={d["prose_len"]} '
              f'prose_after={d["prose_after"]!r}')
    print()
print('PROBE COMPLETE')
