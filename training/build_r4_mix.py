#!/usr/bin/env python3
"""Round-4 mix builder: assemble the merged retrain mix + print the
BUDGET REPORT that must precede any training launch (ROUND4-SPEC.md).

Mix = generic replay (the prepped v9 train file, if given) + all prior
domain sets (v9 domain, sharpen 1, sharpen 2) + the five round-4 sets +
rejection-sampling output (if present). Deduped by message-content hash,
seeded-shuffled. Long multi-turn AND long single-turn rows stay together
— the round-3 lesson (see SWAP-NOTE.md).

Token counting: exact via the Qwen3.5 tokenizer when transformers + the
local model dir are available; otherwise a chars/4 estimate, LABELLED as
an estimate in the report. Training-time estimate uses epochs x tokens
at the measured Orin throughput (default 135 tok/s, the ~130-140 band).

RUN:
  /home/vlad/hermes_venv/bin/python3 training/build_r4_mix.py \
      [--generic training_data/v9_train.jsonl] \
      [--domain PATH ...] [--r4-dir training_data] \
      [--out training_data/r4_train.jsonl]
FLAGS: --generic PATH (prepped generic replay; optional) --domain PATH
  (repeatable; defaults to the known domain/r4 files that exist)
  --r4-dir DIR (glob r4_*.jsonl + rs_accepted.jsonl from here)
  --out PATH --epochs N (default 2) --tok-per-sec N (default 135)
  --seed N (default 44606) --no-write (report only).
OUTPUT: merged JSONL (git-ignored) + the mix/budget report on stdout.
"""
import argparse
import glob
import hashlib
import json
import os
import random
import sys
from collections import Counter

DEFAULT_DOMAIN = [
    "training_data/v9_domain.jsonl",
    "training_data/v9_sharpen_train.jsonl",
    "training_data/v9_sharpen2_train.jsonl",
]


def load_jsonl(path):
    rows = []
    with open(path) as f:
        for line in f:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    return rows


def normalize_row(r):
    """Parse assistant tool_call arguments from JSON strings into dicts.

    The Qwen3.5 training chat template iterates `arguments|items` and raises
    "Can only get item pairs from a mapping" on string arguments — the raw
    MCP-server trace shape (rs_collect output). The audit path normalizes
    before rendering, but TRL's training collator does not; normalize here so
    every merged row is template-safe regardless of source.
    """
    for m in r.get("messages", []):
        if not isinstance(m, dict) or m.get("role") != "assistant":
            continue
        for tc in m.get("tool_calls") or []:
            if not isinstance(tc, dict):
                continue
            fn = tc.get("function")
            if isinstance(fn, dict) and isinstance(fn.get("arguments"), str):
                try:
                    fn["arguments"] = json.loads(fn["arguments"])
                except json.JSONDecodeError:
                    pass
    return r


def row_key(r):
    return hashlib.md5(json.dumps(r["messages"], sort_keys=True,
                                  ensure_ascii=False).encode()).hexdigest()


def count_tokens(rows, use_tokenizer):
    if use_tokenizer:
        try:
            from transformers import AutoTokenizer
            tok = AutoTokenizer.from_pretrained("/home/vlad/models/Qwen3.5-4B")
            total = 0
            for r in rows:
                text = json.dumps(r["messages"], ensure_ascii=False)
                total += len(tok(text)["input_ids"])
            return total, "exact (Qwen3.5 tokenizer, messages JSON)"
        except Exception as e:
            print(f"tokenizer unavailable ({type(e).__name__}); "
                  "falling back to chars/4 estimate")
    total = sum(len(json.dumps(r["messages"], ensure_ascii=False))
                for r in rows) // 4
    return total, "ESTIMATE (chars/4 — rerun on the Orin for exact)"


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[1])
    ap.add_argument("--generic", default=None)
    ap.add_argument("--domain", action="append", default=[])
    ap.add_argument("--r4-dir", default="training_data")
    ap.add_argument("--out", default="training_data/r4_train.jsonl")
    ap.add_argument("--epochs", type=int, default=2)
    ap.add_argument("--tok-per-sec", type=float, default=135.0)
    ap.add_argument("--seed", type=int, default=44606)
    ap.add_argument("--no-write", action="store_true")
    a = ap.parse_args()

    sources = []  # (label, path)
    if a.generic:
        sources.append(("generic_replay", a.generic))
    domain = a.domain or [p for p in DEFAULT_DOMAIN if os.path.exists(p)]
    for p in domain:
        sources.append((os.path.basename(p).replace(".jsonl", ""), p))
    for p in sorted(glob.glob(os.path.join(a.r4_dir, "r4_*.jsonl"))):
        sources.append((os.path.basename(p).replace(".jsonl", ""), p))
    rs = os.path.join(a.r4_dir, "rs_accepted.jsonl")
    if os.path.exists(rs):
        sources.append(("rs_accepted", rs))

    seen, merged, per_source = set(), [], Counter()
    for label, path in sources:
        rows = load_jsonl(path)
        kept = 0
        for r in rows:
            r = normalize_row(r)
            k = row_key(r)
            if k in seen:
                continue
            seen.add(k)
            merged.append(r)
            kept += 1
        per_source[label] = kept
        print(f"{label:28s} {len(rows):7d} rows in, {kept:7d} kept  ({path})")

    rng = random.Random(a.seed)
    rng.shuffle(merged)
    tokens, method = count_tokens(merged, use_tokenizer=True)
    hours = tokens * a.epochs / a.tok_per_sec / 3600.0
    multi = sum(1 for r in merged
                if any(m.get("role") == "tool" for m in r["messages"]))
    print("\n=== ROUND-4 MIX / BUDGET REPORT ===")
    print(f"total rows:        {len(merged)}")
    print(f"multi-turn rows:   {multi} ({100*multi/max(len(merged),1):.0f}%)")
    print(f"total tokens:      {tokens:,}  [{method}]")
    print(f"epochs:            {a.epochs}")
    print(f"throughput:        {a.tok_per_sec:.0f} tok/s (measured band 130-140)")
    print(f"ESTIMATED TRAIN:   {hours:.1f} h  (tokens x epochs / throughput)")
    print("per-source rows:")
    for label, n in per_source.most_common():
        print(f"  {label:28s} {n}")
    if not a.no_write:
        with open(a.out, "w") as f:
            for r in merged:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
        print(f"\nwrote {len(merged)} rows -> {a.out}")


if __name__ == "__main__":
    main()
