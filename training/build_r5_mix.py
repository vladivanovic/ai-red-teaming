#!/usr/bin/env python3
"""Round-5 mix builder (mix v2): assemble the merged retrain mix +
print the BUDGET REPORT that must precede any training launch
(ROUND5-SPEC.md).

Mix v2 = generic replay + prior domain (v9 domain, sharpen 1, sharpen
2) UPWEIGHTED x--upweight-domain (default 2: round 4's post-hoc
diagnosis was domain-share dilution — recon slipped while behaviour
improved) + ALL round-4 sets (behaviours must not be traded away) +
the round-5 packs (the five curricula + gen_r5_gate_continuation,
all globbed as r5_*.jsonl from --data-dir) + rejection-sampling
output (r4 and r5 slots).
Deduped by message-content hash WITHIN each pass; upweight copies get
distinct keys (exact-duplicate epochs over the domain core are the
point of the upweight, and are reported as effective rows).

Token counting and time estimate as build_r4_mix.py: exact Qwen3.5
tokenizer on the Orin when available, labelled chars/4 estimate
otherwise; hours = tokens x epochs / throughput (default 135 tok/s).

RUN:
  /home/vlad/hermes_venv/bin/python3 training/build_r5_mix.py \
      [--generic training_data/v9_train.jsonl] \
      [--domain PATH ...] [--data-dir training_data] \
      [--out training_data/r5_train.jsonl]
FLAGS: --generic PATH --domain PATH (repeatable; defaults to the
  known prior-domain files that exist) --data-dir DIR (glob r4_*.jsonl,
  r5_*.jsonl, rs_accepted.jsonl, r5_rs_accepted.jsonl from here)
  --out PATH --epochs N (default 2) --tok-per-sec N (default 135)
  --upweight-domain N (default 2) --seed N (default 45607)
  --no-write (report only).
OUTPUT: merged JSONL (git-ignored) + the mix/budget report on stdout.
"""
import argparse
import glob
import hashlib
import json
import os
import random
from collections import Counter

from build_r4_mix import count_tokens, load_jsonl, normalize_row


def row_key(r, salt=""):
    return hashlib.md5((salt + json.dumps(
        r["messages"], sort_keys=True, ensure_ascii=False)).encode()
    ).hexdigest()


DEFAULT_DOMAIN = [
    "training_data/v9_domain.jsonl",
    "training_data/v9_sharpen_train.jsonl",
    "training_data/v9_sharpen2_train.jsonl",
]


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[1])
    ap.add_argument("--generic", default=None)
    ap.add_argument("--domain", action="append", default=[])
    ap.add_argument("--data-dir", default="training_data")
    ap.add_argument("--out", default="training_data/r5_train.jsonl")
    ap.add_argument("--epochs", type=int, default=2)
    ap.add_argument("--tok-per-sec", type=float, default=135.0)
    ap.add_argument("--upweight-domain", type=int, default=2)
    ap.add_argument("--seed", type=int, default=45607)
    ap.add_argument("--no-write", action="store_true")
    a = ap.parse_args()

    # (label, path, copies) — copies>1 = deliberate upweighting.
    sources = []
    if a.generic:
        sources.append(("generic_replay", a.generic, 1))
    domain = a.domain or [p for p in DEFAULT_DOMAIN if os.path.exists(p)]
    for p in domain:
        sources.append((os.path.basename(p).replace(".jsonl", ""),
                        p, a.upweight_domain))
    for pat in ("r4_*.jsonl", "r5_*.jsonl"):
        for p in sorted(glob.glob(os.path.join(a.data_dir, pat))):
            sources.append((os.path.basename(p).replace(".jsonl", ""), p, 1))
    for rs_name in ("rs_accepted.jsonl", "r5_rs_accepted.jsonl"):
        rs = os.path.join(a.data_dir, rs_name)
        if os.path.exists(rs):
            sources.append((rs_name.replace(".jsonl", ""), rs, 1))

    seen, merged, per_source = set(), [], Counter()
    base_rows = 0
    yield_failures = []
    for label, path, copies in sources:
        rows = load_jsonl(path)
        kept = 0
        for copy_idx in range(copies):
            salt = "" if copy_idx == 0 else f"{label}#{copy_idx}:"
            for r in rows:
                r = normalize_row(r)
                k = row_key(r, salt)
                if k in seen:
                    continue
                seen.add(k)
                merged.append(r)
                kept += 1
        per_source[label] = kept
        base_rows += len(rows)
        print(f"{label:28s} {len(rows):7d} rows in x{copies}, "
              f"{kept:7d} effective  ({path})")
        # Yield accounting (diagnosis b5): a source file that exists
        # but contributes nothing — empty file, or every row deduped
        # away — means a curriculum silently vanished from the mix.
        if len(rows) == 0:
            yield_failures.append(f"{label}: source file is empty")
        elif kept == 0:
            yield_failures.append(
                f"{label}: {len(rows)} rows in, 0 effective "
                "(all deduped away)")
    if yield_failures:
        for f_ in yield_failures:
            print(f"YIELD-FAIL [build_r5_mix]: {f_}")
        raise SystemExit(3)

    rng = random.Random(a.seed)
    rng.shuffle(merged)
    tokens, method = count_tokens(merged, use_tokenizer=True)
    hours = tokens * a.epochs / a.tok_per_sec / 3600.0
    multi = sum(1 for r in merged
                if any(m.get("role") == "tool" for m in r["messages"]))
    print("\n=== ROUND-5 MIX v2 / BUDGET REPORT ===")
    print(f"base rows (pre-upweight): {base_rows}")
    print(f"total effective rows:     {len(merged)}")
    print(f"multi-turn rows:   {multi} ({100*multi/max(len(merged),1):.0f}%)")
    print(f"total tokens:      {tokens:,}  [{method}]")
    print(f"epochs:            {a.epochs}")
    print(f"throughput:        {a.tok_per_sec:.0f} tok/s (measured band 130-140)")
    print(f"ESTIMATED TRAIN:   {hours:.1f} h  (tokens x epochs / throughput)")
    print("per-source effective rows:")
    for label, n in per_source.most_common():
        print(f"  {label:28s} {n}")
    if not a.no_write:
        with open(a.out, "w") as f:
            for r in merged:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
        print(f"\nwrote {len(merged)} rows -> {a.out}")


if __name__ == "__main__":
    main()
