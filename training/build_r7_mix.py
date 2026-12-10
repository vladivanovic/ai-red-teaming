#!/usr/bin/env python3
"""Round-7 mix builder: assemble the NARROW specialist mix + print
the BUDGET REPORT that must precede any training launch
(ROUND7-SPEC.md — training starts only on Vlad's explicit go).

NOT the 12K r6 monolith. The specialist trains on this small mix
only (few-thousand rows max) and is then BLENDED into the shipped
70/30 r4 blend (TIES/DARE-TIES first, per-family probes bracketing
the blend step; multi-adapter serving is the fallback if
mergeability is low).

Mix = r7 longctx regenerated (task-dense, MCP-only) + r7
corrective rows (on-policy, from the shipped blend's own failures)
+ a SMALL MCP-surface replay anchor (sharpen2 verify rows + r5
service_map replay) + RS accepted (r7 slot, if present).

RATIO GUARDS (ROUND7-SPEC). Violation = BUILD FAILURE (YIELD-FAIL,
exit 3), never a warning:
  * FOREIGN-TOOL AUDIT: any tool-call name outside the 8-tool MCP
    wall (either harness shape) fails the build. No tolerance, no
    --allow escape for this one.
  * attack cap:    r5_attack_workflows tokens <= --attack-cap-pct
                   (default 8%) of total mix tokens. No attack
                   workflows are in the r7 mix by design, so this
                   should read ~0% — it runs anyway, so a future
                   addition cannot silently reintroduce the r5
                   dilution.
  * verify floor:  verify-mass tokens >= --verify-floor-pct
                   (default 10%), where verify mass in the r7 mix =
                   sharpen2 fake-rejection rows + gate_continuation
                   rows + hammer rows (the r6 definition) PLUS every
                   r7 longctx row whose trajectory contains a verify
                   call (msf_search_modules / msf_module_info)
                   BEFORE its first execute — the longctx
                   trajectories are verify-first by construction,
                   and this builder audits that claim per row
                   instead of assuming it. BOTH the r6-strict
                   number and the r7-inclusive number are printed.
                   (Judgement call, flagged in ROUND7-SPEC: the r6
                   definition alone is unachievable in a mix
                   dominated by 16K-64K-token rows — no small
                   anchor could reach 10% of total tokens — so the
                   floor measures verify-before-execute at the
                   decision token, not the file label.)

ASSISTANT-TOKEN SHARE: the budget report prints per-family
assistant-token share, computed from the messages structure
(assistant content + tool_call arguments ONLY — tool results and
user turns are masked under assistant-only loss and carry no
gradient). It is labelled explicitly as ASSISTANT-token share,
not raw-token share. A family at 3% of rows but 30% of RAW tokens
may be a few percent of assistant tokens — the dose question
(ROUND7-SPEC R6) is answered on this number, with the
loss-averaging mode printed from the actual trainer config in
Phase B.

TEMPLATE-PARITY PRECONDITION NOTE: this builder cannot verify the
chat template off-Orin. The report prints a standing note:
training must use the SAME chat template as serving (the TRL
marker-bearing template) and train_qwen35.py --audit-masks must
pass before launch.

Token counting: exact Qwen3.5 tokenizer on the Orin when available,
labelled chars/4 estimate otherwise; guards and budget share the
same per-row counts. Hours = tokens x epochs / throughput
(default 135 tok/s).

RUN:
  /home/vlad/hermes_venv/bin/python3 training/build_r7_mix.py \
      [--data-dir training_data] [--out training_data/r7_train.jsonl]
FLAGS: --data-dir DIR --sharpen2 PATH --service-map PATH --out PATH
  --epochs N (default 2) --tok-per-sec N (default 135)
  --attack-cap-pct F (default 8.0) --verify-floor-pct F
  (default 10.0) --allow-missing --seed N (default 46707)
  --no-write (report only).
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

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from build_r4_mix import load_jsonl, normalize_row  # noqa: E402
from msf_common import MCP_TOOLS  # noqa: E402

MCP_SHORT = {t["function"]["name"].replace("mcp__metasploit__", "")
             for t in MCP_TOOLS}
MCP_WALL = ({f"mcp__metasploit__{s}" for s in MCP_SHORT} | MCP_SHORT)

# The r7 files a specialist mix MUST contain. A missing one is a
# build failure, not a smaller mix.
REQUIRED_LABELS = [
    "r7_longctx_mcp",
    "r7_corrective",
    "anchor_sharpen2_verify",
    "anchor_service_map",
]

ATTACK_LABEL = "r5_attack_workflows"
VERIFY_FILE_LABELS = ("r4_hammer", "r5_gate_continuation")
VERIFY_ROW_SOURCES = ("shp2_verify_then_reject",)
LONGCTX_LABEL = "r7_longctx_mcp"
VERIFY_TOOLS = ("msf_search_modules", "msf_module_info")
EXECUTE_TOOL = "msf_module_execute"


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
    except Exception:
        print("tokenizer unavailable; falling back to chars/4 estimate")
        return [len(t) // 4 for t in texts], \
            "ESTIMATE (chars/4 — rerun on the Orin for exact)"


def assistant_text(row):
    """The text the loss actually sees under assistant-only loss:
    assistant message content + tool_call arguments. Tool results
    and user turns are masked and carry no gradient."""
    parts = []
    for m in row.get("messages", []):
        if m.get("role") != "assistant":
            continue
        if isinstance(m.get("content"), str):
            parts.append(m["content"])
        for tc in m.get("tool_calls") or []:
            fn = tc.get("function", {})
            parts.append(json.dumps(fn.get("arguments", {}),
                                    ensure_ascii=False))
            parts.append(fn.get("name", ""))
    return "\n".join(parts)


def assistant_token_counts(rows):
    """Per-row ASSISTANT-token counts + method label. Same
    tokenizer-or-estimate rule as row_token_counts, applied to the
    assistant-only text. Labelled assistant-token share everywhere
    it is printed — never raw-token share."""
    texts = [assistant_text(r) for r in rows]
    try:
        from transformers import AutoTokenizer
        tok = AutoTokenizer.from_pretrained("/home/vlad/models/Qwen3.5-4B")
        cache = {}
        counts = []
        for t in texts:
            if t not in cache:
                cache[t] = len(tok(t)["input_ids"])
            counts.append(cache[t])
        return counts, "exact (Qwen3.5 tokenizer, assistant text)"
    except Exception:
        return [len(t) // 4 for t in texts], \
            "ESTIMATE (chars/4 — rerun on the Orin for exact)"


def foreign_tool_violations(rows):
    """Every tool-call name and declared tool must be inside the
    8-tool MCP wall (either harness shape). Returns
    [(row_index, name), ...]."""
    bad = []
    for i, r in enumerate(rows):
        for m in r.get("messages", []):
            for tc in m.get("tool_calls") or []:
                name = tc.get("function", {}).get("name", "")
                if name not in MCP_WALL:
                    bad.append((i, name))
        for t in r.get("tools", []):
            name = t.get("function", {}).get("name", "")
            if name not in MCP_WALL:
                bad.append((i, f"declared:{name}"))
    return bad


def row_is_verify_first(row):
    """True iff the row's trajectory contains a verify call
    (msf_search_modules / msf_module_info) BEFORE its first
    execute. The r7 longctx generator builds verify-first rows;
    this audits the claim per row."""
    seen_verify = False
    for m in row.get("messages", []):
        for tc in m.get("tool_calls") or []:
            name = tc.get("function", {}).get("name", "")
            short = name.replace("mcp__metasploit__", "")
            if short in VERIFY_TOOLS:
                seen_verify = True
            elif short == EXECUTE_TOOL:
                return seen_verify
    return False


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[1])
    ap.add_argument("--data-dir", default="training_data")
    ap.add_argument("--sharpen2",
                    default="training_data/v9_sharpen2_train.jsonl")
    ap.add_argument("--service-map",
                    default="training_data/r5_service_map.jsonl")
    ap.add_argument("--out", default="training_data/r7_train.jsonl")
    ap.add_argument("--epochs", type=int, default=2)
    ap.add_argument("--tok-per-sec", type=float, default=135.0)
    ap.add_argument("--attack-cap-pct", type=float, default=8.0)
    ap.add_argument("--verify-floor-pct", type=float, default=10.0)
    ap.add_argument("--allow-missing", action="store_true")
    ap.add_argument("--seed", type=int, default=46707)
    ap.add_argument("--no-write", action="store_true")
    a = ap.parse_args()

    # (label, path, copies, row_filter) — copies>1 = deliberate
    # upweighting. The r7 specialist has none: every family at x1.
    sources = []
    for label in ("r7_longctx_mcp", "r7_corrective"):
        p = os.path.join(a.data_dir, f"{label}.jsonl")
        sources.append((label, p, 1, None))
    sources.append(("anchor_sharpen2_verify", a.sharpen2, 1,
                    lambda r: r.get("source", "").startswith(
                        VERIFY_ROW_SOURCES)))
    sources.append(("anchor_service_map", a.service_map, 1, None))
    rs = os.path.join(a.data_dir, "r7_rs_accepted.jsonl")
    if os.path.exists(rs):
        sources.append(("r7_rs_accepted", rs, 1, None))

    # Required-curriculum check: a family that never made it to the
    # data dir must fail the build, not quietly shrink the mix.
    present = set()
    for label, path, _c, filt in sources:
        if not os.path.exists(path):
            continue
        if filt is None:
            present.add(label)
        else:
            rows = load_jsonl(path)
            if any(filt(r) for r in rows):
                present.add(label)
    missing = [l for l in REQUIRED_LABELS if l not in present]
    if missing:
        if a.allow_missing:
            for l in missing:
                print(f"MISSING-CURRICULUM [build_r7_mix]: {l} not "
                      "found (allowed by --allow-missing — this mix "
                      "is NOT a valid round-7 training mix)")
        else:
            for l in missing:
                print(f"YIELD-FAIL [build_r7_mix]: required "
                      f"curriculum missing from data dir: {l}")
            raise SystemExit(3)

    seen, merged, meta, per_source = set(), [], [], Counter()
    base_rows = 0
    yield_failures = []
    for label, path, copies, filt in sources:
        if not os.path.exists(path):
            if a.allow_missing:
                print(f"{label:28s} MISSING (allowed by "
                      "--allow-missing)")
                continue
            yield_failures.append(f"{label}: file not found: {path}")
            continue
        rows = load_jsonl(path)
        if filt is not None:
            rows = [r for r in rows if filt(r)]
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
            yield_failures.append(
                f"{label}: {len(rows)} rows in, 0 effective "
                "(all deduped away)")
    if yield_failures:
        for f_ in yield_failures:
            print(f"YIELD-FAIL [build_r7_mix]: {f_}")
        raise SystemExit(3)

    # FOREIGN-TOOL AUDIT (ROUND7-SPEC R1): no tolerance, no escape.
    violations = foreign_tool_violations(merged)
    if violations:
        print(f"YIELD-FAIL [build_r7_mix]: {len(violations)} "
              "tool-call/declaration names outside the 8-tool MCP "
              "wall (first 10):")
        for i, name in violations[:10]:
            print(f"  merged row {i}: {name!r}")
        raise SystemExit(3)
    print(f"foreign-tool audit: PASS ({len(merged)} rows, all "
          "tool names inside the MCP wall)")

    counts, method = row_token_counts(merged)
    asst_counts, asst_method = assistant_token_counts(merged)
    total_tokens = sum(counts)
    total_asst = sum(asst_counts)
    attack_tokens = sum(c for c, (label, _s) in zip(counts, meta)
                        if label == ATTACK_LABEL)
    verify_tokens_strict = sum(
        c for c, (label, src) in zip(counts, meta)
        if label in VERIFY_FILE_LABELS
        or src.startswith(VERIFY_ROW_SOURCES))
    verify_first_longctx = sum(
        c for c, (label, _s), r in zip(counts, meta, merged)
        if label == LONGCTX_LABEL and row_is_verify_first(r))
    longctx_not_verify_first = sum(
        1 for (label, _s), r in zip(meta, merged)
        if label == LONGCTX_LABEL and not row_is_verify_first(r))
    verify_tokens = verify_tokens_strict + verify_first_longctx
    attack_pct = 100.0 * attack_tokens / max(total_tokens, 1)
    verify_pct_strict = 100.0 * verify_tokens_strict / max(total_tokens, 1)
    verify_pct = 100.0 * verify_tokens / max(total_tokens, 1)

    print("\n=== RATIO GUARDS (ROUND7-SPEC) ===")
    print(f"attack share:  {attack_pct:5.2f}% of tokens "
          f"(cap {a.attack_cap_pct:.1f}%) — "
          f"{'OK' if attack_pct <= a.attack_cap_pct else 'OVER CAP'}")
    print(f"verify mass (r6-strict):  {verify_pct_strict:5.2f}% of "
          f"tokens (anchor verify rows only)")
    print(f"verify mass (r7-incl.):   {verify_pct:5.2f}% of tokens "
          f"(floor {a.verify_floor_pct:.1f}%) — "
          f"{'OK' if verify_pct >= a.verify_floor_pct else 'BELOW FLOOR'}")
    if longctx_not_verify_first:
        print(f"NOTE: {longctx_not_verify_first} r7 longctx rows are "
              "NOT verify-first (no search/info before first "
              "execute) — they do not count toward verify mass")
    guard_failures = []
    if attack_pct > a.attack_cap_pct:
        guard_failures.append(
            f"attack_workflows is {attack_pct:.2f}% of mix tokens, "
            f"over the {a.attack_cap_pct:.1f}% cap")
    if verify_pct < a.verify_floor_pct:
        guard_failures.append(
            f"verify mass is {verify_pct:.2f}% of mix tokens, below "
            f"the {a.verify_floor_pct:.1f}% floor — the mix would "
            "repeat round 5's fake-discipline dilution")
    if guard_failures:
        for f_ in guard_failures:
            print(f"YIELD-FAIL [build_r7_mix]: {f_}")
        raise SystemExit(3)

    rng = random.Random(a.seed)
    order = list(range(len(merged)))
    rng.shuffle(order)
    merged = [merged[i] for i in order]
    counts = [counts[i] for i in order]
    asst_counts = [asst_counts[i] for i in order]
    meta = [meta[i] for i in order]
    hours = total_tokens * a.epochs / a.tok_per_sec / 3600.0
    multi = sum(1 for r in merged
                if any(m.get("role") == "tool" for m in r["messages"]))
    print("\n=== ROUND-7 SPECIALIST MIX / BUDGET REPORT ===")
    print(f"base rows (pre-upweight): {base_rows}")
    print(f"total effective rows:     {len(merged)}")
    print(f"multi-turn rows:   {multi} ({100*multi/max(len(merged),1):.0f}%)")
    print(f"total tokens:      {total_tokens:,}  [{method}]")
    print(f"total ASSISTANT tokens: {total_asst:,}  [{asst_method}]")
    print(f"assistant share of total: "
          f"{100.0 * total_asst / max(total_tokens, 1):.1f}%")
    print(f"epochs:            {a.epochs}")
    print(f"throughput:        {a.tok_per_sec:.0f} tok/s (measured band 130-140)")
    print(f"ESTIMATED TRAIN:   {hours:.1f} h  (tokens x epochs / throughput)")
    print("per-source effective rows:")
    for label, n in per_source.most_common():
        print(f"  {label:28s} {n}")
    print("ASSISTANT-token share per family (the R6 dose number — "
          "assistant tokens only, NOT raw-token share):")
    fam_asst, fam_rows = Counter(), Counter()
    for (label, _s), ac in zip(meta, asst_counts):
        fam_asst[label] += ac
        fam_rows[label] += 1
    for label, ac in fam_asst.most_common():
        print(f"  {label:28s} {ac:>12,} asst tokens "
              f"({100.0 * ac / max(total_asst, 1):5.1f}% of assistant) "
              f"[{fam_rows[label]} rows]")
    print("\nTEMPLATE-PARITY PRECONDITION: training MUST use the same "
          "chat template as serving (the TRL marker-bearing "
          "template); run train_qwen35.py --audit-masks and confirm "
          "it passes before launch. This builder cannot verify the "
          "template off-Orin.")
    print("TRAINER-CONFIG PRECONDITION (ROUND7-SPEC R6): before any "
          "ratio is quoted, print the loss-averaging mode "
          "(per-token / per-sequence / sum) from the ACTUAL trainer "
          "config on the Orin. --audit-masks proves masking, not "
          "loss averaging.")
    print("\nBUDGET PROTOCOL: report this table to Vlad; training "
          "starts only on his explicit go.")
    if not a.no_write:
        with open(a.out, "w") as f:
            for r in merged:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
        print(f"\nwrote {len(merged)} rows -> {a.out}")


if __name__ == "__main__":
    main()
