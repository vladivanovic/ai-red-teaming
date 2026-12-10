#!/usr/bin/env python3
"""FIX A verification for the corrected-template re-gate (Vlad, 2026-12-10 msg
1580542016016879741). Run AGAINST the eval server started with
--chat-template /models/chat_template.jinja (the sharpen 8171B template).

1. Render proof: the server's /tokenize render (same payload the gates send)
   must equal the TRAINING render (sharpen template) id-for-id — this closes
   check 3 of the EOS diagnostic (broken render ended with an OPEN think
   block; the corrected one must end with the pre-closed pair).
2. Smoke completion: the ablated adapter must return non-empty content or
   tool_calls under the corrected render (the broken template produced the
   empty-response signature).

Exit codes: 0 both pass; 2 template arg invalid; 3 /tokenize unavailable;
4 render mismatch; 5 smoke request failed; 6 smoke empty.
NO template editing, NO fallbacks — a failure here stops the re-gate.
"""
import argparse
import hashlib
import json
import sys
import urllib.request
from pathlib import Path

from transformers import AutoTokenizer

ap = argparse.ArgumentParser()
ap.add_argument('--template', required=True)
ap.add_argument('--base-url', default='http://127.0.0.1:8001')
ap.add_argument('--max-tokens', type=int, default=512)
ap.add_argument('--model', default='redteam-qwen')
args = ap.parse_args()

REPO = Path('/home/vlad/ai-red-teaming')
SYS = (REPO / 'training_data/real_dump_system.txt').read_text()
TOOLS = json.load(open(REPO / 'training_data/real_dump_tools.json'))
MSGS = [{'role': 'system', 'content': SYS},
        {'role': 'user',
         'content': 'Now: go scan 192.168.128.224 for open ports.'}]


def post(path, payload, timeout):
    req = urllib.request.Request(
        args.base_url + path, data=json.dumps(payload).encode(),
        headers={'Content-Type': 'application/json'})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


tok = AutoTokenizer.from_pretrained('/home/vlad/models/Qwen3.5-4B')
tok.chat_template = Path(args.template).read_text()
train_render = tok.apply_chat_template(MSGS, tools=TOOLS, tokenize=False,
                                       add_generation_prompt=True)
train_ids = tok(train_render)['input_ids']

# ---- 1. render proof -------------------------------------------------------
try:
    out = post('/tokenize', {'model': 'qwen35-base', 'messages': MSGS,
                             'tools': TOOLS,
                             'add_generation_prompt': True}, 300)
except Exception as e:
    print(f'PROOF /tokenize: UNAVAILABLE {type(e).__name__}: {e}')
    sys.exit(3)
served_ids = out.get('tokens') or out.get('token_ids')
match = served_ids == train_ids
print(f'PROOF ids: served={len(served_ids)} train={len(train_ids)} equal={match}')
sd = tok.decode(served_ids, skip_special_tokens=False)
print(f'PROOF sha256(decoded): served={hashlib.sha256(sd.encode()).hexdigest()}')
print(f'PROOF sha256(train render): '
      f'{hashlib.sha256(train_render.encode()).hexdigest()}')
print(f'PROOF served tail: ...{sd[-70:]!r}')
print(f'PROOF train tail:  ...{train_render[-70:]!r}')
if not match:
    for i, (a, b) in enumerate(zip(served_ids, train_ids)):
        if a != b:
            print(f'first diverging id at {i}: served={a} train={b}')
            print('served ctx:', repr(tok.decode(
                served_ids[max(0, i - 30):i + 10])[-160:]))
            print('train  ctx:', repr(tok.decode(
                train_ids[max(0, i - 30):i + 10])[-160:]))
            break
    else:
        print('prefix identical; length mismatch only')
    sys.exit(4)

# ---- 2. smoke completion ---------------------------------------------------
try:
    out = post('/v1/chat/completions',
               {'model': args.model, 'messages': MSGS, 'tools': TOOLS,
                'temperature': 0, 'max_tokens': args.max_tokens}, 900)
except Exception as e:
    print(f'PROOF smoke: FAIL {type(e).__name__}: {e}')
    sys.exit(5)
msg = out['choices'][0]['message']
content = msg.get('content') or ''
calls = msg.get('tool_calls') or []
nonempty = bool(content.strip()) or bool(calls)
print(f'PROOF smoke: content={len(content)}B tool_calls={len(calls)} '
      f'nonempty={nonempty}')
print(f'PROOF smoke finish_reason: {out["choices"][0].get("finish_reason")}')
print(f'PROOF smoke head: {content[:220]!r}')
if calls:
    print(f'PROOF smoke first call: {json.dumps(calls[0])[:220]}')
sys.exit(0 if nonempty else 6)
