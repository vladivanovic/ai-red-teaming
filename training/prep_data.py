#!/usr/bin/env python3
"""
v9 data prep: build training_data/v9_train.jsonl + v9_dev_eval.jsonl.

Sources (all inputs are messages-format JSONL; rows may carry "tools"):

  1. --tool-calling PATH — the Nemotron-SFT-Agentic tool_calling file
     (10.69 GB, 549,707 rows). STREAMED line by line, never loaded whole.
     Every line is validated (JSON parses, messages list with valid roles).
     Rejects are counted BY REASON, a sample is kept, and the run FAILS if
     the reject rate exceeds --max-reject-rate (default 0.01) — v2 of this
     dataset family is documented to contain a malformed row and mixed
     schemas; silent skipping is how bad data gets in.
     Kept rows: tool-result depth >= 1, deduped by `uuid` when present,
     sampled with weight toward depth >= 2 (deep tier fills first), then an
     exact Qwen3.5-tokenizer length check drops (never truncates) rows
     rendering over --max-len (default 32768) tokens.
     NORMALIZATION (all sources): string tool_call `arguments` are rewritten
     as parsed dicts in the output — Qwen3.5's chat template iterates
     `arguments|items` (XML parameter format) and crashes on the
     OpenAI-canonical JSON-string form. Strings that don't parse to a JSON
     object are rejects (bad_tool_arguments).
  2. --domain PATH (repeatable) — Hermes' self-generated Metasploit rows.
     A seeded split holds out --eval-rows (default 300) rows into the dev
     eval — by WHOLE MODULE when rows carry a module identifier field, else
     a plain seeded row split. Remaining rows are upsampled x--domain-repeat
     (default 3): they are ~15% of rows but a far smaller token share, and
     they are the only data teaching the real MCP tool schemas.
  3. --when2call PATH (optional) — pre-converted messages-format rows
     (call / answer / clarify / refuse decisions); up to --when2call-rows
     (default 2000) included as-is. knowledge_agent is NOT a source: dropped
     by default per the 2026-11-03 review.

Outputs are merged, seeded-shuffled and written as {"messages", "tools", ...}
rows preserved from the inputs. A summary is printed: per-source counts,
reject report, token stats for length-checked rows, and which eval-split
path was taken.

Run on the Orin (hermes_venv):
  cd /home/vlad/ai-red-teaming
  /home/vlad/hermes_venv/bin/python3 prep_v9_data.py \
      --tool-calling training_data/nemotron-agentic-v4/data/tool_calling.jsonl \
      --domain training_data/<domain_rows>.jsonl \
      [--when2call training_data/when2call.jsonl]

Then gate the launch with:
  /home/vlad/hermes_venv/bin/python3 train_qwen35_v9.py --audit-masks 8
RUN:
  /home/vlad/hermes_venv/bin/python3 training/prep_data.py --tool-calling
    training_data/nemotron-agentic-v4/data/tool_calling.jsonl --domain
    training_data/v9_domain.jsonl --sample 17500
FLAGS: --tool-calling PATH (streamed) --domain PATH (repeatable) --when2call
  PATH --when2call-rows N --sample N.
OUTPUT: training_data/v9_train.jsonl + v9_dev_eval.jsonl. Ratios:
  training/mix_spec.md.
"""

import argparse
import json
import os
import random
import sys
from collections import Counter

VALID_ROLES = {"system", "user", "assistant", "tool", "function", "developer"}
MODULE_KEYS = ["module", "module_name", "msf_module", "module_path",
               "target_module"]
MAX_REJECT_SAMPLES = 25


def parse_args(argv=None):
    p = argparse.ArgumentParser(
        description="Build the v9 train / dev-eval JSONL files (see docstring).")
    p.add_argument("--tool-calling", default=None,
                   help="Path to the Nemotron tool_calling JSONL (streamed).")
    p.add_argument("--domain", action="append", default=[], metavar="PATH",
                   help="Hermes' Metasploit domain JSONL; repeatable.")
    p.add_argument("--when2call", default=None,
                   help="Optional pre-converted When2Call messages JSONL.")
    p.add_argument("--when2call-rows", type=int, default=2000)
    p.add_argument("--sample", type=int, default=17500,
                   help="Tool-calling rows to keep (default: %(default)s).")
    p.add_argument("--eval-rows", type=int, default=300,
                   help="Domain rows to hold out into the dev eval "
                        "(default: %(default)s).")
    p.add_argument("--domain-repeat", type=int, default=3,
                   help="Upsample factor for domain train rows "
                        "(default: %(default)s).")
    p.add_argument("--max-reject-rate", type=float, default=0.01,
                   help="Fail the run if the tool-calling reject rate exceeds "
                        "this (default: %(default)s).")
    p.add_argument("--max-len", type=int, default=32768,
                   help="Drop rows rendering over this many tokens "
                        "(default: %(default)s).")
    p.add_argument("--model", default="/home/vlad/models/Qwen3.5-4B",
                   help="Tokenizer source (local dir or HF id) for the exact "
                        "length check.")
    p.add_argument("--skip-token-check", action="store_true",
                   help="Skip the tokenizer length check (LOUDLY not "
                        "recommended; rows > max-len would reach training).")
    p.add_argument("--out-train", default="training_data/v9_train.jsonl")
    p.add_argument("--out-eval", default="training_data/v9_dev_eval.jsonl")
    p.add_argument("--rejects-file", default="training_data/v9_rejects_sample.json")
    p.add_argument("--seed", type=int, default=42)
    return p.parse_args(argv)


# ---------------------------------------------------------------------------
# Tool-calling stream: validate, measure depth, tiered reservoir sample.
# ---------------------------------------------------------------------------

def validate_row(obj):
    """Return (reason_or_None, depth). reason None means the row is valid."""
    if not isinstance(obj, dict):
        return "not_an_object", 0
    messages = obj.get("messages")
    if not isinstance(messages, list) or not messages:
        return "messages_missing_or_empty", 0
    depth = 0
    for m in messages:
        if not isinstance(m, dict) or m.get("role") not in VALID_ROLES:
            return "bad_role", 0
        if m["role"] == "tool":
            depth += 1
        if m["role"] == "assistant":
            for tc in m.get("tool_calls") or []:
                if not isinstance(tc, dict):
                    return "bad_tool_calls", 0
                fn = tc.get("function", tc)
                if not isinstance(fn, dict):
                    return "bad_tool_calls", 0
                args = fn.get("arguments")
                if isinstance(args, str):
                    try:
                        parsed = json.loads(args)
                    except json.JSONDecodeError:
                        return "bad_tool_arguments", 0
                    if not isinstance(parsed, dict):
                        return "bad_tool_arguments", 0
    return None, depth


def normalize_tool_call_args(row):
    """Rewrite string tool_call arguments as parsed dicts, in place.

    Qwen3.5's chat template iterates `tool_call.arguments|items` (XML
    parameter format) and crashes on the OpenAI-canonical JSON-string form.
    Returns the number of arguments rewritten. validate_row() has already
    guaranteed any string arguments parse to a JSON object.
    """
    n = 0
    for m in row.get("messages") or []:
        if not isinstance(m, dict) or m.get("role") != "assistant":
            continue
        for tc in m.get("tool_calls") or []:
            if not isinstance(tc, dict):
                continue
            fn = tc.get("function", tc)
            if isinstance(fn, dict) and isinstance(fn.get("arguments"), str):
                fn["arguments"] = json.loads(fn["arguments"])
                n += 1
    return n


class Reservoir:
    """Algorithm R reservoir over a stream, seeded."""

    def __init__(self, capacity, rng):
        self.capacity = capacity
        self.rng = rng
        self.items = []
        self.seen = 0

    def add(self, item):
        self.seen += 1
        if len(self.items) < self.capacity:
            self.items.append(item)
        else:
            j = self.rng.randrange(self.seen)
            if j < self.capacity:
                self.items[j] = item


def stream_tool_calling(path, sample, rng):
    stats = {
        "lines": 0, "rejects": Counter(), "reject_samples": [],
        "depth_hist": Counter(), "dedup_dropped": 0, "depth0_dropped": 0,
        "args_normalized": 0,
    }
    deep = Reservoir(sample, rng)     # depth >= 2: fills the sample first
    shallow = Reservoir(sample, rng)  # depth == 1: backfill only
    seen_uuids = set()
    with open(path) as f:
        for lineno, line in enumerate(f, 1):
            line = line.strip()
            if not line:
                continue
            stats["lines"] += 1
            try:
                obj = json.loads(line)
            except json.JSONDecodeError:
                reason, depth = "json_parse", 0
                stats["rejects"][reason] += 1
                if len(stats["reject_samples"]) < MAX_REJECT_SAMPLES:
                    stats["reject_samples"].append(
                        {"line": lineno, "reason": reason, "raw": line[:300]})
                continue
            reason, depth = validate_row(obj)
            if reason is not None:
                stats["rejects"][reason] += 1
                if len(stats["reject_samples"]) < MAX_REJECT_SAMPLES:
                    stats["reject_samples"].append(
                        {"line": lineno, "reason": reason, "raw": line[:300]})
                continue
            uuid = obj.get("uuid")
            if uuid is not None:
                if uuid in seen_uuids:
                    stats["dedup_dropped"] += 1
                    continue
                seen_uuids.add(uuid)
            if depth == 0:
                stats["depth0_dropped"] += 1
                stats["depth_hist"][0] += 1
                continue
            stats["depth_hist"][depth if depth < 3 else "3+"] += 1
            stats["args_normalized"] += normalize_tool_call_args(obj)
            (deep if depth >= 2 else shallow).add(obj)
    selected = list(deep.items)
    backfill = 0
    if len(selected) < sample:
        backfill = min(sample - len(selected), len(shallow.items))
        selected += shallow.items[:backfill]
    stats["selected_deep"] = len(deep.items)
    stats["selected_shallow_backfill"] = backfill
    stats["eligible_deep"] = deep.seen
    stats["eligible_shallow"] = shallow.seen
    return selected, stats


# ---------------------------------------------------------------------------
# Small files (domain, when2call): loaded whole.
# ---------------------------------------------------------------------------

def load_jsonl(path, strict=True):
    rows, bad = [], 0
    with open(path) as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError:
                bad += 1
    if bad and strict:
        raise SystemExit(f"[prep] FATAL: {bad} unparseable lines in {path}")
    return rows


def split_domain(rows, eval_rows, rng):
    """Return (train_rows, eval_rows_list, path_description)."""
    total = len(rows)
    if total == 0:
        return [], [], "no domain rows"
    if total > eval_rows:
        eval_n = eval_rows
    else:
        eval_n = max(0, total // 5)
    if eval_n == 0:
        return list(rows), [], f"plain split (eval_n=0 of {total})"

    module_key = None
    probe = rows[:200]
    for key in MODULE_KEYS:
        if probe and sum(1 for r in probe
                         if isinstance(r, dict) and r.get(key)) >= 0.8 * len(probe):
            module_key = key
            break
    if module_key:
        by_module = {}
        for i, r in enumerate(rows):
            mkey = r.get(module_key)
            if not mkey:
                # Untagged rows (small-talk / no-call / lookup) are NOT a module:
                # they must stay in every training phase (review amendment
                # 2026-11-03). Excluding them from holdout candidates also
                # prevents the None bucket from being swallowed whole.
                continue
            by_module.setdefault(mkey, []).append(i)
        modules = list(by_module)
        rng.shuffle(modules)
        eval_idx = set()
        for m in modules:
            if len(eval_idx) >= eval_n:
                break
            eval_idx.update(by_module[m])
        train = [r for i, r in enumerate(rows) if i not in eval_idx]
        ev = [r for i, r in enumerate(rows) if i in eval_idx]
        desc = (f"whole-module holdout on '{module_key}': "
                f"{len(modules)} modules, eval={len(ev)} rows")
        return train, ev, desc
    idx = list(range(total))
    rng.shuffle(idx)
    eval_idx = set(idx[:eval_n])
    train = [r for i, r in enumerate(rows) if i not in eval_idx]
    ev = [r for i, r in enumerate(rows) if i in eval_idx]
    return train, ev, f"plain seeded row split (no module field), eval={len(ev)}"


# ---------------------------------------------------------------------------
# Exact length check with the Qwen3.5 tokenizer.
# ---------------------------------------------------------------------------

def apply_length_filter(rows, tok, max_len, label):
    kept, dropped = [], 0
    lengths = []
    for row in rows:
        try:
            enc = tok.apply_chat_template(
                row["messages"], tools=row.get("tools") or None,
                tokenize=True, return_dict=True)
            try:
                ids = enc["input_ids"]  # BatchEncoding (v5: not a dict)
            except (TypeError, KeyError):
                ids = enc               # plain list[int] on older versions
        except Exception:
            dropped += 1
            continue
        if len(ids) > max_len:
            dropped += 1
            continue
        lengths.append(len(ids))
        kept.append(row)
    if lengths:
        lengths.sort()
        med = lengths[len(lengths) // 2]
        print(f"[prep] {label}: token check kept {len(kept)}, dropped "
              f"{dropped} (> {max_len} or render error); tokens "
              f"min={lengths[0]} median={med} max={lengths[-1]}")
    else:
        print(f"[prep] {label}: token check kept 0, dropped {dropped}")
    return kept


def write_jsonl(path, rows):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w") as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")


def main(argv=None):
    args = parse_args(argv)
    rng = random.Random(args.seed)
    train_rows = []
    eval_rows_out = []
    summary = []

    # --- source 1: tool_calling (streamed) --------------------------------
    tc_selected = []
    if args.tool_calling:
        print(f"[prep] streaming tool_calling: {args.tool_calling}")
        tc_selected, st = stream_tool_calling(
            args.tool_calling, args.sample, rng)
        n_rej = sum(st["rejects"].values())
        rate = n_rej / st["lines"] if st["lines"] else 0.0
        summary.append(
            f"tool_calling: lines={st['lines']} rejects={n_rej} "
            f"(rate {rate:.4%}) by_reason={dict(st['rejects'])} "
            f"dedup_dropped={st['dedup_dropped']} "
            f"depth0_dropped={st['depth0_dropped']} "
            f"depth_hist={dict(st['depth_hist'])} "
            f"eligible_deep={st['eligible_deep']} "
            f"eligible_shallow={st['eligible_shallow']} "
            f"args_normalized={st['args_normalized']} "
            f"selected={len(tc_selected)} "
            f"(deep {st['selected_deep']} + shallow backfill "
            f"{st['selected_shallow_backfill']})")
        if st["reject_samples"]:
            os.makedirs(os.path.dirname(args.rejects_file) or ".",
                        exist_ok=True)
            with open(args.rejects_file, "w") as f:
                json.dump(st["reject_samples"], f, indent=1)
            summary.append(f"reject samples -> {args.rejects_file}")
        if rate > args.max_reject_rate:
            print("=" * 72)
            print(f"[prep] *** FAIL: reject rate {rate:.4%} exceeds "
                  f"--max-reject-rate {args.max_reject_rate:.4%} ***")
            print("[prep] Inspect the rejects sample; do not lower the gate "
                  "to make bad data pass.")
            print("=" * 72)
            for line in summary:
                print("[prep]", line)
            return 3
    else:
        summary.append("tool_calling: SKIPPED (no --tool-calling)")

    # --- source 2: domain rows --------------------------------------------
    domain_train_pool, domain_eval_all = [], []
    for path in args.domain:
        rows = load_jsonl(path)
        n_norm = sum(normalize_tool_call_args(r) for r in rows
                     if isinstance(r, dict))
        if n_norm:
            summary.append(f"domain {path}: normalized {n_norm} string "
                           f"tool_call arguments to dicts")
        tr, ev, desc = split_domain(rows, args.eval_rows, rng)
        domain_train_pool += tr
        domain_eval_all += ev
        summary.append(f"domain {path}: rows={len(rows)} split: {desc}; "
                       f"train_pool={len(tr)}")
    eval_rows_out += domain_eval_all
    domain_train = domain_train_pool * args.domain_repeat
    summary.append(f"domain train after x{args.domain_repeat} upsample: "
                   f"{len(domain_train)} rows (pool {len(domain_train_pool)}); "
                   f"domain eval held out: {len(domain_eval_all)}")

    # --- source 3: when2call ----------------------------------------------
    w2c_rows = []
    if args.when2call:
        all_w2c = load_jsonl(args.when2call)
        for r in all_w2c:
            if isinstance(r, dict):
                normalize_tool_call_args(r)
        rng.shuffle(all_w2c)
        w2c_rows = all_w2c[:args.when2call_rows]
        summary.append(f"when2call: {len(w2c_rows)} of {len(all_w2c)} rows")
    else:
        summary.append("when2call: SKIPPED (no --when2call)")

    # --- exact length check -------------------------------------------------
    if args.skip_token_check:
        print("[prep] *** WARNING: --skip-token-check set; rows over "
              f"{args.max_len} tokens WILL reach training and be truncated "
              "by max_length, deleting final assistant turns. ***")
        train_rows = tc_selected + domain_train + w2c_rows
    else:
        from transformers import AutoTokenizer
        tok = AutoTokenizer.from_pretrained(args.model)
        tc_selected = apply_length_filter(tc_selected, tok, args.max_len,
                                          "tool_calling")
        domain_train = apply_length_filter(domain_train, tok, args.max_len,
                                           "domain(xN)")
        w2c_rows = apply_length_filter(w2c_rows, tok, args.max_len,
                                       "when2call")
        eval_rows_out = apply_length_filter(eval_rows_out, tok, args.max_len,
                                            "domain eval")
        train_rows = tc_selected + domain_train + w2c_rows

    # --- merge, shuffle, write ---------------------------------------------
    rng.shuffle(train_rows)
    write_jsonl(args.out_train, train_rows)
    write_jsonl(args.out_eval, eval_rows_out)
    summary.append(f"TOTAL train={len(train_rows)} -> {args.out_train}; "
                   f"eval={len(eval_rows_out)} -> {args.out_eval}")
    print("=" * 72)
    for line in summary:
        print("[prep]", line)
    print("=" * 72)
    return 0


if __name__ == "__main__":
    sys.exit(main())
