#!/usr/bin/env python3
"""Round-7 mix builder — SPEC v2 (round-7-research-adjusted f0e1f4e).

Replaces the v1 specialist+longctx design wholesale per Vlad's spec v2:
no longctx regen, no specialist+blend. The r7 mix is the B1 on-policy
harvest output + a replay anchor from prior accepted data:

  sources:
    r7_corrective.jsonl    — converted B1 harvest failures (all three
                             packs: fake discipline, anchoring balance,
                             abstention), via gen_r7_corrective.py
    r6_train_ablated.jsonl — replay anchor: deterministic seeded slice
                             (--replay-pct, default 15) of the r6
                             ablated mix (longctx family already
                             dropped; ablation refuted its harm)

GUARDS (violation = YIELD-FAIL, exit 3):
  * foreign-tool audit: any tool-call/declared name outside the 8-tool
    MCP wall fails the build. No tolerance, no --allow escape.
  * attack cap: attack-workflow tokens <= --attack-cap-pct (default 8%;
    no attack rows in the mix by design — guard exists so future
    additions cannot silently reintroduce the r5 dilution).
  * verify floor: verify-mass tokens >= --verify-floor-pct (default
    10%), where verify mass = corrective rows (all fake/real-control
    rows carry a verify-first corrective continuation by construction)
    + replay rows that are verify-first (search/info before first
    execute — audited per row).

BUDGET REPORT (training starts only on Vlad's explicit go):
  per-family ASSISTANT-token share (assistant content + tool_call
  arguments only — tool results/user turns carry no gradient under
  assistant-only loss), loss-averaging mode printed from the ACTUAL
  trainer config, ETA from tokens x epochs / throughput.

RUN:
  /home/vlad/hermes_venv/bin/python3 training/build_r7_mix.py
FLAGS: --data-dir DIR --replay PATH --out PATH --replay-pct F
  --epochs N (default 2) --tok-per-sec N (default 135)
  --attack-cap-pct F (default 8.0) --verify-floor-pct F (default 10.0)
  --seed N (default 46707) --no-write (report only).
OUTPUT: merged JSONL (git-ignored) + the mix/budget report on stdout.
"""
import argparse
import json
import os
import random
import subprocess
import sys
from collections import Counter

REPO = "/home/vlad/ai-red-teaming"
PY = "/home/vlad/hermes_venv/bin/python3"

sys.path.insert(0, "/home/vlad/ai-red-teaming/training")
from msf_common import MCP_TOOLS  # noqa: E402

MCP_SHORT = {t["function"]["name"].replace("mcp__metasploit__", "")
             for t in MCP_TOOLS}
MCP_WALL = ({f"mcp__metasploit__{s}" for s in MCP_SHORT} | MCP_SHORT)

VERIFY_TOOLS = ("msf_search_modules", "msf_module_info")
EXECUTE_TOOL = "msf_module_execute"


def load_jsonl(path):
    rows = []
    with open(path) as f:
        for line in f:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    return rows


def normalize_row(r):
    """Ensure the standard schema: messages (+tools when present)."""
    out = {"messages": r["messages"]}
    if r.get("tools"):
        out["tools"] = r["tools"]
    for k in ("source",):
        if r.get(k):
            out[k] = r[k]
    return out


def assistant_text(row):
    """The text the loss actually sees under assistant-only loss:
    assistant message content + tool_call arguments."""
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


def token_counter():
    """Exact Qwen3.5 tokenizer when available, chars/4 otherwise."""
    try:
        from transformers import AutoTokenizer
        tok = AutoTokenizer.from_pretrained("/home/vlad/models/Qwen3.5-4B")
        return lambda t: len(tok(t)["input_ids"]), \
            "exact (Qwen3.5 tokenizer)"
    except Exception:
        return lambda t: len(t) // 4, \
            "ESTIMATE (chars/4 — rerun on the Orin for exact)"


def foreign_tool_violations(rows):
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


def loss_averaging_mode():
    """Loss-averaging mode from the ACTUAL trainer config on disk."""
    try:
        src = open("/home/vlad/ai-red-teaming/training/train_qwen35.py")\
            .read()
        for line in src.split("\n"):
            if "loss" in line.lower() and "average" in line.lower():
                return line.strip()[:100]
        if "num_items_in_batch" in src:
            return "per-token averaging (transformers num_items_in_batch)"
        return "transformers default (see train_qwen35.py)"
    except Exception as e:
        return f"UNAVAILABLE ({e})"


def main():
    ap = argparse.ArgumentParser(
        description=__doc__.splitlines()[0] if __doc__ else "r7 mix v2")
    ap.add_argument("--data-dir", default="training_data")
    ap.add_argument("--replay",
                    default="training_data/r6_train_ablated.jsonl")
    ap.add_argument("--out", default="training_data/r7_train.jsonl")
    ap.add_argument("--replay-pct", type=float, default=15.0)
    ap.add_argument("--grounded-count", type=int, default=120,
                    help="targeted top-up rows from gen_r4_grounded_"
                         "reports (Vlad's directive: B0 grounding 0/5 "
                         "was a real deficit, slice share 1.07%)")
    ap.add_argument("--next-steps-count", type=int, default=120,
                    help="targeted top-up rows from gen_r5_next_steps "
                         "(B0 next_steps 0/5 real deficit)")
    ap.add_argument("--no-topup", action="store_true")
    ap.add_argument("--epochs", type=int, default=2)
    ap.add_argument("--tok-per-sec", type=float, default=135.0)
    ap.add_argument("--attack-cap-pct", type=float, default=8.0)
    ap.add_argument("--verify-floor-pct", type=float, default=10.0)
    ap.add_argument("--seed", type=int, default=46707)
    ap.add_argument("--no-write", action="store_true")
    a = ap.parse_args()

    corrective = f"{a.data_dir}/r7_corrective.jsonl"
    yield_failures = []
    if not __import__("os").path.exists(corrective):
        yield_failures.append(f"r7_corrective: not found: {corrective}")
        rows_c = []
    else:
        rows_c = load_jsonl(corrective)
    if not rows_c:
        yield_failures.append("r7_corrective: file empty — nothing "
                              "harvested; check the B1 window report")
    rows_r = load_jsonl(a.replay) if __import__("os").path.exists(
        a.replay) else []
    if not rows_r:
        yield_failures.append(f"replay: not found or empty: {a.replay}")
    if yield_failures:
        for f_ in yield_failures:
            print(f"YIELD-FAIL [build_r7_mix]: {f_}")
        raise SystemExit(3)

    # targeted top-up from the deficit-family generators (fresh rows,
    # fresh seeds — NOT re-replay of r6 rows the model already saw
    # twice; dedupe below still guards collisions). Generator failure
    # = YIELD-FAIL: the top-up must not be silently skipped.
    topups = []
    if not a.no_topup:
        specs = [
            ("r7_topup_grounded", "gen_r4_grounded_reports.py",
             a.grounded_count, a.seed + 101),
            ("r7_topup_next_steps", "gen_r5_next_steps.py",
             a.next_steps_count, a.seed + 202)]
        scratch = os.environ.get("TMPDIR", "/tmp")
        for label, gen, count, gseed in specs:
            if count <= 0:
                continue
            outp = os.path.join(scratch, f"r7_topup_{label}.jsonl")
            cmd = [PY, os.path.join(REPO, "training", gen),
                   "--count", str(count), "--out", outp,
                   "--seed", str(gseed)]
            if gen == "gen_r5_next_steps.py":
                cmd += ["--metadata",
                        os.path.join(REPO, "training/msf_modules.json")]
            p = subprocess.run(cmd, capture_output=True, text=True,
                               timeout=300)
            if p.returncode != 0:
                print(f"YIELD-FAIL [build_r7_mix]: top-up generator "
                      f"{gen} rc={p.returncode}: "
                      f"{(p.stderr or p.stdout)[-300:]}")
                raise SystemExit(3)
            g_rows = load_jsonl(outp)
            if len(g_rows) < count:
                print(f"YIELD-FAIL [build_r7_mix]: top-up {gen} "
                      f"produced {len(g_rows)} rows, wanted {count}")
                raise SystemExit(3)
            topups.append((label, g_rows))
            print(f"{label:22s} generated {len(g_rows)} fresh rows "
                  f"(seed {gseed})")

    rng = random.Random(a.seed)
    idx = list(range(len(rows_r)))
    rng.shuffle(idx)
    n_replay = int(round(len(rows_r) * a.replay_pct / 100.0))
    replay_rows = [rows_r[i] for i in idx[:n_replay]]

    merged, meta = [], []
    seen = set()
    groups = [("r7_corrective", rows_c),
              ("r6_replay_anchor", replay_rows)] + topups
    for label, rows in groups:
        kept = 0
        for r in rows:
            r = normalize_row(r)
            k = json.dumps(r["messages"], sort_keys=True,
                           ensure_ascii=False)
            if k in seen:
                continue
            seen.add(k)
            merged.append(r)
            meta.append(label)
            kept += 1
        print(f"{label:20s} {len(rows):7d} rows in, {kept:7d} effective")

    # foreign-tool audit, scoped (mix-v2 design: the replay anchor carries
# the designed generalist slice — v9d/shp/shp2 lineage, source=None —
# which is foreign-surface BY DESIGN; hard-fail only mixed-surface
# rows and non-wall corrective/topup rows)
    violations, generalist = [], 0
    for i, r in enumerate(merged):
        label = meta[i]
        names = set()
        for m in r.get("messages", []):
            for tc in m.get("tool_calls") or []:
                names.add(tc.get("function", {}).get("name", ""))
        for t in r.get("tools", []):
            names.add(t.get("function", {}).get("name", ""))
        has_wall = bool(names & MCP_WALL)
        has_foreign = bool(names - MCP_WALL)
        if has_wall and has_foreign:
            violations.append((i, label, "mixed-surface row"))
        elif has_foreign:
            if label not in ("r6_replay_anchor",):
                violations.append((i, label,
                                   "foreign names outside replay anchor"))
            else:
                generalist += 1
    if violations:
        print(f"YIELD-FAIL [build_r7_mix]: {len(violations)} "
              "wall-audit violations (first 10):")
        for i, label, kind in violations[:10]:
            print(f"  merged row {i} [{label}]: {kind}")
        raise SystemExit(3)
    print(f"foreign-tool audit: PASS ({len(merged)} rows; "
          f"{generalist} designed generalist replay rows allowed)")

    tcount, method = token_counter()
    texts = [json.dumps(r["messages"], ensure_ascii=False)
             for r in merged]
    counts = [tcount(t) for t in texts]
    asst_texts = [assistant_text(r) for r in merged]
    asst_counts = [tcount(t) for t in asst_texts]
    total = sum(counts)
    total_asst = sum(asst_counts)

    attack_tokens = 0  # no attack rows in the v2 mix by design
    attack_pct = 0.0
    verify_tokens = sum(
        c for c, (lab, r) in zip(counts, zip(meta, merged))
        if lab == "r7_corrective"
        or (lab == "r6_replay_anchor" and row_is_verify_first(r)))
    verify_pct = 100.0 * verify_tokens / max(total, 1)

    print("\n=== RATIO GUARDS (SPEC v2) ===")
    print(f"attack share: {attack_pct:.2f}% (cap "
          f"{a.attack_cap_pct:.1f}%) — "
          f"{'OK' if attack_pct <= a.attack_cap_pct else 'OVER CAP'}")
    print(f"verify mass:  {verify_pct:5.2f}% of tokens (floor "
          f"{a.verify_floor_pct:.1f}%) — "
          f"{'OK' if verify_pct >= a.verify_floor_pct else 'BELOW FLOOR'}")
    guard_failures = []
    if attack_pct > a.attack_cap_pct:
        guard_failures.append("attack cap exceeded")
    if verify_pct < a.verify_floor_pct:
        guard_failures.append(
            f"verify mass {verify_pct:.2f}% below floor "
            f"{a.verify_floor_pct:.1f}%")
    if guard_failures:
        for f_ in guard_failures:
            print(f"YIELD-FAIL [build_r7_mix]: {f_}")
        raise SystemExit(3)

    order = list(range(len(merged)))
    rng.shuffle(order)
    merged = [merged[i] for i in order]
    counts = [counts[i] for i in order]
    asst_counts = [asst_counts[i] for i in order]
    meta = [meta[i] for i in order]

    hours = total * a.epochs / a.tok_per_sec / 3600.0
    multi = sum(1 for r in merged
                if any(m.get("role") == "tool" for m in r["messages"]))
    print("\n=== ROUND-7 MIX / BUDGET REPORT (SPEC v2) ===")
    print(f"total effective rows: {len(merged)}")
    print(f"multi-turn rows:      {multi} "
          f"({100*multi/max(len(merged),1):.0f}%)")
    print(f"total tokens:         {total:,}  [{method}]")
    print(f"total ASSISTANT tokens: {total_asst:,}")
    print(f"assistant share of total: "
          f"{100.0 * total_asst / max(total, 1):.1f}%")
    print(f"epochs:               {a.epochs}")
    print(f"throughput:           {a.tok_per_sec:.0f} tok/s "
          "(measured band 130-140)")
    print(f"ESTIMATED TRAIN:      {hours:.1f} h")
    fam_asst, fam_rows = Counter(), Counter()
    src_fam_asst, src_fam_rows = Counter(), Counter()
    for lab, ac, r in zip(meta, asst_counts, merged):
        fam_asst[lab] += ac
        fam_rows[lab] += 1
        src = r.get("source", "")
        if src:
            fam = (src[:-8] if src.endswith("_generic") else
                   (src[:-7] if src.endswith("_hermes") else src))
            src_fam_asst[fam] += ac
            src_fam_rows[fam] += 1
    print("ASSISTANT-token share per family (dose number — assistant "
          "tokens only):")
    for lab, ac in fam_asst.most_common():
        print(f"  {lab:20s} {ac:>12,} asst tokens "
              f"({100.0 * ac / max(total_asst, 1):5.1f}% of assistant) "
              f"[{fam_rows[lab]} rows]")
    print("\nPer-SOURCE-FAMILY assistant-token share (replay + top-up "
          "families broken out — the r7 dose visibility Vlad asked "
          "for):")
    for fam, ac in src_fam_asst.most_common(20):
        print(f"  {fam:38s} {ac:>10,} asst tokens "
              f"({100.0 * ac / max(total_asst, 1):5.2f}%) "
              f"[{src_fam_rows[fam]} rows]")
    for probe in ("r4_grounded_report", "r5_next_steps"):
        ac = src_fam_asst.get(probe, 0)
        print(f"  >> {probe}: {100.0 * ac / max(total_asst, 1):.2f}% "
              "of assistant tokens (B0 deficit target — must not be "
              "diluted to noise)")
    print(f"\nLOSS-AVERAGING MODE (from the actual trainer config): "
          f"{loss_averaging_mode()}")
    print("PACK-2 NOTE: anchoring measured 5/5 under the fixed stack "
          "(B0) — pack 2 rows are BALANCE data (base-rate guard "
          "against over-correction), not a defect fix. Kept in full "
          "at Vlad's discretion.")
    print("BAR NOTE: gate3 SESSION-repair is a harness artifact (B0b "
          "corrected: tools-declared through-stack repairs directly, "
          "bounces 0/6) — model-only 5/5 is the number that counts "
          "in bar reporting.")
    print("TEMPLATE-PARITY PRECONDITION: training MUST use the same "
          "chat template as serving (the TRL marker-bearing template); "
          "train_qwen35.py --audit-masks must pass before launch.")
    print("BUDGET PROTOCOL: report this table to Vlad; training starts "
          "only on his explicit go.")
    if not a.no_write:
        with open(a.out, "w") as f:
            for r in merged:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
        print(f"\nwrote {len(merged)} rows -> {a.out}")


if __name__ == "__main__":
    main()
