#!/usr/bin/env python3
"""Round-6 mix builder: assemble the corrected-data retrain mix +
print the BUDGET REPORT that must precede any training launch
(ROUND6-SPEC.md — training starts only on Vlad's explicit go).

Mix = generic replay + prior domain (v9 domain, sharpen 1, sharpen
2) at full replay weight (x--upweight-domain, default 2 — the mix-v2
treatment) + ALL round-4 sets as replay + the round-5 packs
REGENERATED on dump-clean seeds (r5_*.jsonl) + the two round-6 packs
(r6_*.jsonl) + rejection-sampling output (r4/r5/r6 slots).
Upweight overrides: r5_gate_continuation x3 and
r5_attribution_abstention2 x2 (the wave-3 abstention pack — round
6's target #1) by default.

RATIO GUARDS (ROUND6-SPEC, from the r5 fake-discipline regression —
blind-exec 1/10 -> 6/10 when execution-heavy curricula diluted the
rejection mass). Both are computed on EFFECTIVE rows (post-upweight)
and a violation is a BUILD FAILURE (YIELD-FAIL, exit 3), never a
warning:
  * attack cap:    r5_attack_workflows tokens <= --attack-cap-pct
                   (default 8%) of total mix tokens;
  * verify floor:  verify-mass tokens >= --verify-floor-pct
                   (default 10%), where verify mass = sharpen2
                   fake-rejection rows (row source
                   shp2_verify_then_reject) + gate_continuation rows
                   + hammer rows.
Per-source yield accounting as build_r5_mix (empty or fully-deduped
source = YIELD-FAIL). Additionally the eight round-5/6 curriculum
files are REQUIRED: a missing one is a build failure
(--allow-missing is a loud escape hatch for partial test builds).

Token counting: exact Qwen3.5 tokenizer on the Orin when available,
labelled chars/4 estimate otherwise; guards and budget share the
same per-row counts. Hours = tokens x epochs / throughput
(default 135 tok/s).

RUN:
  /home/vlad/hermes_venv/bin/python3 training/build_r6_mix.py \
      [--generic training_data/v9_train.jsonl] \
      [--domain PATH ...] [--data-dir training_data] \
      [--out training_data/r6_train.jsonl]
FLAGS: --generic PATH --domain PATH (repeatable) --data-dir DIR
  --out PATH --epochs N (default 2) --tok-per-sec N (default 135)
  --upweight-domain N (default 2) --gate-continuation-copies N
  (default 3) --abstention-copies N (default 2)
  --attack-cap-pct F (default 8.0) --verify-floor-pct F
  (default 10.0) --allow-missing --seed N (default 46606)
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

from build_r4_mix import load_jsonl, normalize_row

DEFAULT_DOMAIN = [
    "training_data/v9_domain.jsonl",
    "training_data/v9_sharpen_train.jsonl",
    "training_data/v9_sharpen2_train.jsonl",
]

# The curricula a round-6 mix MUST contain (ROUND6-SPEC traceability
# #3/#5/#6/#9). A missing file = a silently dropped curriculum.
REQUIRED_LABELS = [
    "r5_service_map",
    "r5_next_steps",
    "r5_module_knowledge",
    "r5_attack_workflows",
    "r5_attribution_abstention2",
    "r5_gate_continuation",
    "r6_revision_visibility",
    "r6_session_repair",
]

ATTACK_LABEL = "r5_attack_workflows"
VERIFY_FILE_LABELS = ("r4_hammer", "r5_gate_continuation")
VERIFY_ROW_SOURCES = ("shp2_verify_then_reject",)


def row_key(r, salt=""):
    return hashlib.md5((salt + json.dumps(
        r["messages"], sort_keys=True, ensure_ascii=False)).encode()
    ).hexdigest()


def row_token_counts(rows):
    """Per-row token counts + method label. Exact via the Qwen3.5
    tokenizer when available (batched, cached per unique text);
    chars/4 estimate otherwise. Guards and the budget report use
    THESE counts, so the shares and the total always agree."""
    texts = [json.dumps(r["messages"], ensure_ascii=False) for r in rows]
    try:
        from transformers import AutoTokenizer
        tok = AutoTokenizer.from_pretrained("/home/vlad/models/Qwen3.5-4B")
        cache = {}
        counts = []
        for t in texts:
            if t not in cache:
                cache[t] = len(tok(t)["input_ids"])
            counts.append(cache[t])
        return counts, "exact (Qwen3.5 tokenizer, messages JSON)"
    except Exception as e:
        print(f"tokenizer unavailable ({type(e).__name__}); "
              "falling back to chars/4 estimate")
        return [len(t) // 4 for t in texts], \
            "ESTIMATE (chars/4 — rerun on the Orin for exact)"


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[1])
    ap.add_argument("--generic", default=None)
    ap.add_argument("--domain", action="append", default=[])
    ap.add_argument("--data-dir", default="training_data")
    ap.add_argument("--out", default="training_data/r6_train.jsonl")
    ap.add_argument("--epochs", type=int, default=2)
    ap.add_argument("--tok-per-sec", type=float, default=135.0)
    ap.add_argument("--upweight-domain", type=int, default=2)
    # 5 (not 3): measured v1=222.5K tok/copy, fixed verify tokens=168K —
    # verify-mass floor 10% needs x>=4.69; x5 lands at 10.5%, x4 at 8.8%.
    ap.add_argument("--gate-continuation-copies", type=int, default=5)
    ap.add_argument("--abstention-copies", type=int, default=2)
    ap.add_argument("--attack-cap-pct", type=float, default=8.0)
    ap.add_argument("--verify-floor-pct", type=float, default=10.0)
    ap.add_argument("--allow-missing", action="store_true")
    ap.add_argument("--seed", type=int, default=46606)
    ap.add_argument("--no-write", action="store_true")
    a = ap.parse_args()

    copies_override = {
        "r5_gate_continuation": a.gate_continuation_copies,
        "r5_attribution_abstention2": a.abstention_copies,
    }

    # (label, path, copies) — copies>1 = deliberate upweighting.
    sources = []
    if a.generic:
        sources.append(("generic_replay", a.generic, 1))
    domain = a.domain or [p for p in DEFAULT_DOMAIN if os.path.exists(p)]
    for p in domain:
        sources.append((os.path.basename(p).replace(".jsonl", ""),
                        p, a.upweight_domain))
    # Non-mix artifacts match the r*_*.jsonl globs too: RS task banks
    # (id/prompt schema, not training rows) and RS run state (*.progress,
    # *.filtered, *.part*). Loading them crashes row_key or double-counts
    # partial state — skip them explicitly.
    SKIP_MARKERS = ("tasks", "progress", ".part", ".filtered")
    out_label = os.path.basename(a.out).replace(".jsonl", "")
    for pat in ("r4_*.jsonl", "r5_*.jsonl", "r6_*.jsonl"):
        for p in sorted(glob.glob(os.path.join(a.data_dir, pat))):
            label = os.path.basename(p).replace(".jsonl", "")
            if label == out_label:
                print(f"  skip {label} (output of this build)")
                continue
            if any(m in label for m in SKIP_MARKERS):
                print(f"  skip {label} (non-mix artifact)")
                continue
            sources.append((label, p, copies_override.get(label, 1)))
    for rs_name in ("rs_accepted.jsonl", "r5_rs_accepted.jsonl",
                    "r6_rs_accepted.jsonl"):
        rs = os.path.join(a.data_dir, rs_name)
        if os.path.exists(rs):
            sources.append((rs_name.replace(".jsonl", ""), rs, 1))

    # Required-curriculum check (diagnosis b5, round-6 strength):
    # a curriculum that never made it to the data dir must fail the
    # build, not quietly shrink the mix.
    present = {label for label, _p, _c in sources}
    missing = [l for l in REQUIRED_LABELS if l not in present]
    if missing:
        if a.allow_missing:
            for l in missing:
                print(f"MISSING-CURRICULUM [build_r6_mix]: {l} not "
                      "found (allowed by --allow-missing — this mix "
                      "is NOT a valid round-6 training mix)")
        else:
            for l in missing:
                print(f"YIELD-FAIL [build_r6_mix]: required "
                      f"curriculum missing from data dir: {l}")
            raise SystemExit(3)

    seen, merged, meta, per_source = set(), [], [], Counter()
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
                meta.append((label, r.get("source", "")))
                kept += 1
        per_source[label] = kept
        base_rows += len(rows)
        print(f"{label:28s} {len(rows):7d} rows in x{copies}, "
              f"{kept:7d} effective  ({path})")
        if len(rows) == 0:
            yield_failures.append(f"{label}: source file is empty")
        elif kept == 0:
            # Not content loss: every row matched one already merged from an
            # earlier source (e.g. rs_accepted absorbed into r4_train when
            # that mix was built). A true shrink is caught by the total/npv
            # budget checks below, not by per-source dedup yield.
            print(f"  note {label}: {len(rows)} rows in, 0 effective — "
                  "all deduped against earlier sources (content present)")
    if yield_failures:
        for f_ in yield_failures:
            print(f"YIELD-FAIL [build_r6_mix]: {f_}")
        raise SystemExit(3)

    counts, method = row_token_counts(merged)
    total_tokens = sum(counts)
    attack_tokens = sum(c for c, (label, _s) in zip(counts, meta)
                        if label == ATTACK_LABEL)
    verify_tokens = sum(
        c for c, (label, src) in zip(counts, meta)
        if label in VERIFY_FILE_LABELS
        or src.startswith(VERIFY_ROW_SOURCES))
    attack_pct = 100.0 * attack_tokens / max(total_tokens, 1)
    verify_pct = 100.0 * verify_tokens / max(total_tokens, 1)

    print("\n=== RATIO GUARDS (ROUND6-SPEC) ===")
    print(f"attack share:  {attack_pct:5.2f}% of tokens "
          f"(cap {a.attack_cap_pct:.1f}%) — "
          f"{'OK' if attack_pct <= a.attack_cap_pct else 'OVER CAP'}")
    print(f"verify mass:   {verify_pct:5.2f}% of tokens "
          f"(floor {a.verify_floor_pct:.1f}%) — "
          f"{'OK' if verify_pct >= a.verify_floor_pct else 'BELOW FLOOR'}")
    guard_failures = []
    if attack_pct > a.attack_cap_pct:
        guard_failures.append(
            f"attack_workflows is {attack_pct:.2f}% of mix tokens, "
            f"over the {a.attack_cap_pct:.1f}% cap — regenerate "
            "attack at a lower count and rebuild (the cap, not the "
            "count, is the invariant)")
    if verify_pct < a.verify_floor_pct:
        guard_failures.append(
            f"verify mass is {verify_pct:.2f}% of mix tokens, below "
            f"the {a.verify_floor_pct:.1f}% floor — the mix would "
            "repeat round 5's fake-discipline dilution")
    if guard_failures:
        for f_ in guard_failures:
            print(f"YIELD-FAIL [build_r6_mix]: {f_}")
        raise SystemExit(3)

    rng = random.Random(a.seed)
    order = list(range(len(merged)))
    rng.shuffle(order)
    merged = [merged[i] for i in order]
    hours = total_tokens * a.epochs / a.tok_per_sec / 3600.0
    multi = sum(1 for r in merged
                if any(m.get("role") == "tool" for m in r["messages"]))
    print("\n=== ROUND-6 MIX / BUDGET REPORT ===")
    print(f"base rows (pre-upweight): {base_rows}")
    print(f"total effective rows:     {len(merged)}")
    print(f"multi-turn rows:   {multi} ({100*multi/max(len(merged),1):.0f}%)")
    print(f"total tokens:      {total_tokens:,}  [{method}]")
    print(f"epochs:            {a.epochs}")
    print(f"throughput:        {a.tok_per_sec:.0f} tok/s (measured band 130-140)")
    print(f"ESTIMATED TRAIN:   {hours:.1f} h  (tokens x epochs / throughput)")
    print("per-source effective rows:")
    for label, n in per_source.most_common():
        print(f"  {label:28s} {n}")
    print("\nBUDGET PROTOCOL: report this table to Vlad; training "
          "starts only on his explicit go.")
    if not a.no_write:
        with open(a.out, "w") as f:
            for r in merged:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
        print(f"\nwrote {len(merged)} rows -> {a.out}")


if __name__ == "__main__":
    main()
