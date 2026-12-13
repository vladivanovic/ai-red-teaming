#!/usr/bin/env python3
"""Round-8 mix builder (ROUND7-ITER2-SPEC, B1 assemble step).

Inputs:
  training_data/r8_corrective.jsonl   converted B1 harvest failures (896)
  training_data/r8_severity.jsonl     pack-3 generated rows (300)
  logs/r8_harvest/keeps.jsonl         B1 keep anchors (1219)
  training_data/r7_train.jsonl        full replay anchor (r7 corrective at
                                      full weight + longctx + gate_continuation
                                      + anchoring balance)  [spec, pack 6]
  training_data/r6_train_ablated.jsonl  upweight slices: +75 session_repair,
                                      +75 service_map (gate regressions)

Caps (Vlad, this round): protect relevance + loop-escape; downsample
narration mass first (anchors capped at NARRATION_ANCHOR_CAP; zero
narration corrective rows were harvested — the model is already clean).

Guards (hard-fail):
  - foreign-tool wall audit on r8 corrective + generated rows (converter
    already audited them; re-verified here against the declared wall)
  - attack-source share <= 8% of assistant tokens
  - corrective (r8 corrective + severity + r7 corrective replay) share
    of assistant tokens <= 40%
Report: rows + assistant-token share per family + ETA.

RUN:
  /home/vlad/hermes_venv/bin/python3 training/build_r8_mix.py \
      [--out training_data/r8_train.jsonl] [--seed N]
"""
import argparse
import hashlib
import json
import random
import sys
from collections import Counter, defaultdict

BASE = "/home/vlad/ai-red-teaming/"
CORRECTIVE = BASE + "training_data/r8_corrective.jsonl"
SEVERITY = BASE + "training_data/r8_severity.jsonl"
KEEPS = BASE + "logs/r8_harvest/keeps.jsonl"
REPLAY = BASE + "training_data/r7_train.jsonl"
ABLATED = BASE + "training_data/r6_train_ablated.jsonl"

NARRATION_ANCHOR_CAP = 150
# Vlad go (round-8 launch): severity corrective trimmed 263 -> 150 rows,
# loop-escape rows oversampled x2 (#up2 copies; the only deliberate
# non-unique rows in the mix — dedup bypassed solely for these).
SEV_KEEP = 150
LOOP_MULT = 2
UPWEIGHT = {"r6_session_repair": 75, "r5_service_map": 75}
ATTACK_CAP = 0.08
CORRECTIVE_CAP = 0.40

CORRECTIVE_FAMILIES = ("r8_b1_relevance", "r8_b1_foreign", "r8_b1_loop",
                       "r8_severity", "r7_corrective_replay")


def asst_tokens(row):
    return sum(len(str(m.get("content") or "")) // 4
               for m in row["messages"] if m.get("role") == "assistant")


def total_tokens(row):
    n = 0
    for m in row["messages"]:
        n += len(str(m.get("content") or "")) // 4
        for tc in (m.get("tool_calls") or []):
            n += len(json.dumps(tc.get("function", {}).get("arguments", {}))) // 4
    return n


def row_key(row):
    # include tool_calls in the identity: two rows that differ only in
    # the assistant's tool calls (same prose content) are NOT duplicates
    blob = json.dumps(
        [{"role": m.get("role"), "content": m.get("content"),
          "tool_calls": m.get("tool_calls"),
          "tool_call_id": m.get("tool_call_id")}
         for m in row["messages"]], sort_keys=True)
    return hashlib.sha1(
        (row.get("source", "?") + "|" + blob).encode()).hexdigest()[:16]


def uniq(rows):
    # dedupe by row_key BEFORE sampling/copying so cap counts are exact
    # post-assembly-dedupe (r8_severity.jsonl has internal duplicates)
    seen, out = set(), []
    for r in rows:
        k = row_key(r)
        if k not in seen:
            seen.add(k)
            out.append(r)
    return out


def family_of(source):
    s = source or ""
    if "r8_anchor" in s:
        return "r8_anchor"
    if "_relevance_" in s:
        return "r8_b1_relevance"
    if "r7_corrective_foreign_tool" in s:
        return "r8_b1_foreign"
    # 'in' rather than endswith: #upN oversample copies carry a suffix
    if "_loop_hermes" in s:
        return "r8_b1_loop"
    if "r8_severity" in s:
        return "r8_severity"
    if "r7_corrective" in s:
        return "r7_corrective_replay"
    if s.startswith("r6_session_repair"):
        return "upweight_session_repair"
    if s.startswith("r5_service_map"):
        return "upweight_service_map"
    return "replay_other"


def wall_audit(row):
    # audit against the row's OWN declared toolset (generic-shape rows
    # carry unprefixed names in their own tools list); fall back to the
    # hermes wall for rows without a declared toolset.
    decl = row.get("tools") or None
    wall_names = ({t["function"]["name"] for t in decl} if decl
                  else {t["function"]["name"] for t in HERMES_WALL})
    names = set()
    for m in row["messages"]:
        for tc in (m.get("tool_calls") or []):
            fn = tc.get("function", {})
            names.add(fn.get("name", ""))
    bad = sorted(n for n in names if n and n not in wall_names)
    if bad:
        raise SystemExit(
            f"[wall audit FAIL] {row.get('source')}: non-wall tools {bad}")
    return names


def wall_ok(row):
    # self-consistency: every called tool must be in the row's OWN declared
    # toolset (SFT on calls outside the declared wall teaches exactly the
    # foreign-tool defect the gate scores zero-tolerance on)
    allowed = {t["function"]["name"] for t in row.get("tools") or []}
    for m in row["messages"]:
        for tc in (m.get("tool_calls") or []):
            n = (tc.get("function") or {}).get("name", "")
            if n and n not in allowed:
                return False
    return True


def _as_dict_args(v, where):
    if isinstance(v, dict):
        return v
    if isinstance(v, str):
        s = v.strip()
        if not s:
            return {}
        try:
            d = json.loads(s)
        except Exception:
            raise SystemExit(f"[norm FAIL] {where}: tool_call.arguments not JSON")
        if not isinstance(d, dict):
            raise SystemExit(
                f"[norm FAIL] {where}: tool_call.arguments is {type(d).__name__}")
        return d
    raise SystemExit(
        f"[norm FAIL] {where}: tool_call.arguments is {type(v).__name__}")


def norm_tool_calls(row):
    # OpenAI wire format carries arguments as a JSON string; the v9 chat
    # template renders tool_call.arguments|items and only accepts mappings
    # (r7 data is all-dict). Normalize to r7's parsed shape post-dedupe so
    # twins and bases normalize identically.
    for m in row["messages"]:
        for tc in (m.get("tool_calls") or []):
            if isinstance(tc.get("function"), dict):
                tc["function"]["arguments"] = _as_dict_args(
                    tc["function"].get("arguments"), row.get("source", "?"))
            elif "arguments" in tc:
                tc["arguments"] = _as_dict_args(
                    tc["arguments"], row.get("source", "?"))
    return row


def main():
    ap = argparse.ArgumentParser(
        description="Round-8 mix builder: corrective + severity + anchors + replay")
    ap.add_argument("--out", default=BASE + "training_data/r8_train.jsonl")
    ap.add_argument("--seed", type=int, default=88101)
    a = ap.parse_args()
    rng = random.Random(a.seed)

    def load(path):
        with open(path) as f:
            return [json.loads(l) for l in f]

    corrective = load(CORRECTIVE)
    severity = load(SEVERITY)
    severity = rng.sample(uniq(severity), min(SEV_KEEP, len(uniq(severity))))
    keeps = load(KEEPS)
    replay = load(REPLAY)
    ablated = load(ABLATED)
    global HERMES_WALL
    HERMES_WALL = corrective[0]["tools"]

    # ---- anchors from keeps -------------------------------------------
    wall = corrective[0]["tools"]
    by_kind = defaultdict(list)
    for k in keeps:
        row = {
            "messages": k["prompt_messages"] + k["trajectory"],
            "tools": wall,
            "source": "r8_anchor_" + k["kind"],
        }
        by_kind[k["kind"]].append(row)
    anchors_all = []
    for kind, rows in by_kind.items():
        if kind.startswith("narration_clean"):
            rows = rng.sample(rows, min(len(rows), NARRATION_ANCHOR_CAP))
        anchors_all.extend(rows)
    # keep-logic accepted some escapes/refusals whose trajectories call tools
    # outside the declared 8-tool wall (read_file, web_search, unoffered msf
    # tools, one mangled double-prefix) — poison for the foreign-tool gate;
    # drop them here, before the loop pool picks up its copies
    anchors = [r for r in anchors_all if wall_ok(r)]
    wall_dropped = len(anchors_all) - len(anchors)

    # ---- replay upweights from r6 ablated ------------------------------
    up = []
    for fam, cap in UPWEIGHT.items():
        pool = [r for r in ablated if r.get("source", "").startswith(fam)]
        pool_keys = {row_key(r) for r in replay}
        pool = [r for r in pool if row_key(r) not in pool_keys]
        rng.shuffle(pool)
        up.extend(pool[:cap])

    # ---- loop-escape upweight (x2) --------------------------------------
    # pool = loop anchors from keeps + the r8_b1_loop corrective row;
    # copies carry a #upN source suffix so row_key stays unique.
    loop_pool = uniq(
        [r for r in anchors if "loop_escape" in r.get("source", "")] +
        [r for r in corrective
         if family_of(r.get("source", "")) == "r8_b1_loop"])
    loop_copies = []
    for i in range(2, LOOP_MULT + 1):
        for r in loop_pool:
            c = dict(r)
            c["source"] = r["source"] + f"#up{i}"
            loop_copies.append(c)

    # ---- assemble + dedupe ---------------------------------------------
    parts = [("r8_corrective", corrective), ("r8_severity", severity),
             ("r8_anchors", anchors), ("replay", replay), ("upweight", up),
             ("loop_upweight", loop_copies)]
    seen, mixed = set(), []
    for label, rows in parts:
        for r in rows:
            key = row_key(r)
            if key in seen:
                continue
            seen.add(key)
            mixed.append(r)

    # ---- normalize tool_call arguments to dict shape (v9 template) ------
    mixed = [norm_tool_calls(r) for r in mixed]

    # ---- guards ---------------------------------------------------------
    for r in corrective + severity:
        wall_audit(r)
    wall_fails = [r for r in mixed if not wall_ok(r)]
    if wall_fails:
        raise SystemExit("[mix guard FAIL] "
                         f"{len(wall_fails)} rows call tools outside their "
                         "declared wall")
    toks = defaultdict(int)
    rows_by_fam = defaultdict(int)
    for r in mixed:
        fam = family_of(r.get("source", ""))
        toks[fam] += asst_tokens(r)
        rows_by_fam[fam] += 1
    total = sum(toks.values())
    attack_share = sum(
        asst_tokens(r) for r in mixed
        if "attack" in r.get("source", "")) / max(total, 1)
    correct_share = sum(
        v for k, v in toks.items() if k in CORRECTIVE_FAMILIES) / max(total, 1)
    fails = []
    if attack_share > ATTACK_CAP:
        fails.append(f"attack share {attack_share:.1%} > {ATTACK_CAP:.0%}")
    if correct_share > CORRECTIVE_CAP:
        fails.append(
            f"corrective share {correct_share:.1%} > {CORRECTIVE_CAP:.0%}")
    if fails:
        raise SystemExit("[mix guard FAIL] " + "; ".join(fails))

    # ---- report ---------------------------------------------------------
    order = sorted(toks, key=lambda k: -toks[k])
    print(f"mix: {len(mixed)} rows "
          f"({len(corrective)} corrective, {len(severity)} severity, "
          f"{len(anchors)} anchors [{len(by_kind)} kinds, narration capped "
          f"@{NARRATION_ANCHOR_CAP}], {len(replay)} replay, {len(up)} upweight, "
          f"{wall_dropped} wall-dropped)")
    dupes = sum(len(x) for _, x in parts) - len(mixed)
    print(f"deduped: {dupes}")
    print(f"{'family':26s} {'rows':>6s} {'asst tok':>10s} {'share':>7s}")
    for k in order:
        print(f"{k:26s} {rows_by_fam[k]:6d} {toks[k]:10d} "
              f"{toks[k] / total:6.1%}")
    print(f"{'TOTAL':26s} {len(mixed):6d} {total:10d}")
    # ETA anchored on the r7 run: 7.42e6 packed tokens / 19850 s for
    # 2 epochs = 374 tok/s effective on this box (logs/r7_train_lora.log)
    packed = sum(total_tokens(r) for r in mixed)
    eta_h = packed / 374 / 3600 * 2
    print(f"packed ~{packed} tok (char/4 est) -> ETA @2 epochs (r7 anchor, "
          f"374 tok/s): ~{eta_h:.1f} h")
    print(f"guards OK: attack {attack_share:.1%} <= {ATTACK_CAP:.0%}, "
          f"corrective {correct_share:.1%} <= {CORRECTIVE_CAP:.0%}")
    rng.shuffle(mixed)
    with open(a.out, "w") as f:
        for r in mixed:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    print(f"wrote {len(mixed)} rows -> {a.out}")


if __name__ == "__main__":
    main()
