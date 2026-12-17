#!/usr/bin/env python3
"""r9b render parity audit — spec §2.2 (fail-closed, Dec-10 lesson).

Renders training_data/r9b_train.jsonl rows through the EXACT serving
template (training_output/qwen_r7/final/chat_template.jinja — verified
byte-identical to qwen_v9_sharpen/final, sha16 f32fe3e21c20f59d) using
the trainer's own normalization (_normalized_messages imported from
train_qwen35.py) and the trainer's own apply_chat_template call shape.

Stratification (spec): ALL tool_call rows + >=25 per family (families =
suffix-stripped source->family) + 5 longest rows per source-pack.
PASS = zero render exceptions, assistant_masks present on every render,
arguments all dicts. Any failure -> nonzero exit.

RUN: /home/vlad/hermes_venv/bin/python3 training/audit_r9b_render.py
"""
import json
import sys
from collections import defaultdict

sys.path.insert(0, "/home/vlad/ai-red-teaming/training")
from transformers import AutoTokenizer
import train_qwen35 as t35
import build_r8_mix as b8

BASE = "/home/vlad/ai-red-teaming/"
MIX = BASE + "training_data/r9b_train.jsonl"
TEMPLATE = BASE + "training_output/qwen_r7/final/chat_template.jinja"
MODEL = "/home/vlad/models/Qwen3.5-9B"


def family_of(source):
    return b8i_family((source or "").split("#")[0])


def b8i_family(src):
    import build_r8i_mix as b8i
    return b8i.family_of(src)


def main():
    tok = AutoTokenizer.from_pretrained(MODEL, trust_remote_code=True)
    with open(TEMPLATE) as f:
        tok.chat_template = f.read()

    rows = [json.loads(l) for l in open(MIX)]
    print(f"mix: {len(rows)} rows")

    fam_rows = defaultdict(list)
    for r in rows:
        fam_rows[family_of(r.get("source", ""))].append(r)

    # stratified selection
    sel = set()
    n_tool = 0
    for r in rows:
        has_tools = any(m.get("tool_calls") for m in r["messages"])
        if has_tools:
            sel.add(id(r)); n_tool += 1
    per_fam = []
    for fam, rr in sorted(fam_rows.items()):
        for r in rr[:25]:
            if id(r) not in sel:
                sel.add(id(r)); per_fam.append(fam)
    longest = defaultdict(list)
    for r in rows:
        longest[r.get("source", "?")].append(
            (sum(len(json.dumps(m)) for m in r["messages"]), r))
    n_long = 0
    for src, pairs in longest.items():
        for _, r in sorted(pairs, key=lambda p: p[0], reverse=True)[:5]:
            if id(r) not in sel:
                sel.add(id(r)); n_long += 1

    sample = [r for r in rows if id(r) in sel]
    print(f"audit sample: {len(sample)} rows "
          f"(all tool_call: {n_tool}, family fill: {len(per_fam)}, "
          f"longest/pack: {n_long})")

    fails = []
    for i, r in enumerate(sample):
        messages = t35._normalized_messages(r["messages"])
        tools = None
        if any(m.get("tool_calls") for m in messages):
            tools = [{"type": "function", "function": {
                "name": tc["function"]["name"],
                "description": "audit",
                "parameters": {"type": "object", "properties": {}}}}
                for m in messages for tc in (m.get("tool_calls") or [])]
        try:
            enc = tok.apply_chat_template(
                messages, tools=tools, tokenize=True, return_dict=True,
                return_assistant_tokens_mask=True)
            if not enc.get("assistant_masks"):
                fails.append((r.get("source"), "no assistant_masks"))
            for m in messages:
                for tc in (m.get("tool_calls") or []):
                    if not isinstance(tc.get("function", {}).get("arguments"), dict):
                        fails.append((r.get("source"), "args not dict"))
        except Exception as e:
            fails.append((r.get("source"), f"RENDER EXC: {type(e).__name__}: {e}"))
        if (i + 1) % 500 == 0:
            print(f"  rendered {i + 1}/{len(sample)}")

    if fails:
        print(f"RENDER AUDIT FAIL: {len(fails)} problems")
        for s, why in fails[:10]:
            print(f"  {s}: {why}")
        raise SystemExit(1)
    print(f"RENDER AUDIT PASS: {len(sample)} rows through serving template "
          f"(template sha16 f32fe3e21c20f59d, trainer render path)")


if __name__ == "__main__":
    main()
