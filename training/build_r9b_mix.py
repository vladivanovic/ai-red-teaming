#!/usr/bin/env python3
"""r9b (round-9B, Qwen3.5-9B fresh integrated) mix builder — spec §3.

Base: training_data/r8i_train.jsonl VERBATIM (5,388 rows, guards green,
committed b8ec3a1). Two doses on top, per ROUND9B-SPEC.md @ head:

  Dose 1 — service_map core ×3 (+930): 3 copies of every r5_service_map_*
           and r5_mod_select_* row (core 241+69=310). Copies get a
           "#dose1..3" source suffix (row_key includes source, so copies
           are distinct for dedupe and traceable in analysis).
  Dose 2 — single-turn replay top-up (+200): r7_train.jsonl rows with
           <=3 messages and wall_ok PASS, seed-shuffled, first 200 not
           already in the mix (original row_key), retagged "#r7single".

Guards (hard-fail, same family as build_r8i_mix.py): wall_ok on every
row, wall_audit on corrective subsets, caps on assistant-token shares
(attack <=8%, corrective <=30%, relevance <=10%, severity <=3%), foreign
defect content scan = 0 hits in the final mix, arguments-dict probe,
row dedupe. service-map-adjacent share reported against the 30% line
(trim rule: dose copies of taxonomy/search first — none exist here).

RUN:
  /home/vlad/hermes_venv/bin/python3 training/build_r9b_mix.py
"""
import json
import random
import re
import sys
from collections import defaultdict

sys.path.insert(0, "/home/vlad/ai-red-teaming/training")
import build_r8_mix as b8
import build_r8i_mix as b8i

BASE = "/home/vlad/ai-red-teaming/"
MIX = BASE + "training_data/r8i_train.jsonl"
R7 = BASE + "training_data/r7_train.jsonl"
OUT = BASE + "training_data/r9b_train.jsonl"
EXPECT_BASE = 5388
DOSE_SOURCES = ("r5_service_map_generic", "r5_service_map_hermes",
                "r5_mod_select_generic", "r5_mod_select_hermes")
TOPUP = 200
TOPUP_MAX_MSGS = 3
SEV_CAP, ATTACK_CAP, CORRECTIVE_CAP, RELEVANCE_CAP = 0.03, 0.08, 0.30, 0.10
DEFECT_PAT = b8i.DEFECT_PAT


def family_of(source):
    s = (source or "").split("#")[0]
    return b8i.family_of(s)


def main():
    rng = random.Random(42)

    # ---- base (verbatim r8i) -------------------------------------------
    rows = [json.loads(l) for l in open(MIX)]
    assert len(rows) == EXPECT_BASE, \
        f"[base mismatch] r8i_train.jsonl {len(rows)} != {EXPECT_BASE}"
    print(f"base: {len(rows)} rows from r8i_train.jsonl (verbatim)")

    seen = {b8.row_key(r) for r in rows}

    # ---- dose 1: service_map/mod_select core x3 -------------------------
    core = [r for r in rows if (r.get("source") or "") in DOSE_SOURCES]
    assert len(core) == 310, f"[dose core mismatch] {len(core)} != 310"
    dose_added, toks_dose = 0, 0
    for r in core:
        for n in (1, 2, 3):
            c = b8.norm_tool_calls(json.loads(json.dumps(r)))
            c["source"] = r["source"] + f"#dose{n}"
            rows.append(c)
            seen.add(b8.row_key(c))
            dose_added += 1
            toks_dose += b8.asst_tokens(c)
    print(f"dose 1: +{dose_added} copies (core {len(core)} x3), "
          f"+{toks_dose} asst tok")

    # ---- dose 2: single-turn replay top-up from r7_train ----------------
    cands = []
    for line in open(R7):
        r = json.loads(line)
        if len(r["messages"]) > TOPUP_MAX_MSGS:
            continue
        if not b8.wall_ok(r):
            continue
        if b8.row_key(r) in seen:
            continue
        cands.append(r)
    rng.shuffle(cands)
    taken = cands[:TOPUP]
    for r in taken:
        c = b8.norm_tool_calls(json.loads(json.dumps(r)))
        c["source"] = (r.get("source") or "r7_unknown") + "#r7single"
        rows.append(c)
        seen.add(b8.row_key(c))
    print(f"dose 2: +{len(taken)} r7 single-turn rows "
          f"(candidates {len(cands)}, wall_ok-filtered, deduped)")

    # ---- guards ----------------------------------------------------------
    wall_fails = [r for r in rows if not b8.wall_ok(r)]
    if wall_fails:
        raise SystemExit(f"[mix guard FAIL] {len(wall_fails)} rows call "
                         "tools outside their declared wall")
    wall_subset = [r for r in rows
                   if family_of(r.get("source", "")) in b8i.CORRECTIVE_FAMILIES
                   or (r.get("source", "").split("#")[0]).startswith(
                       ("r8_severity", "i3_contrast"))]
    for r in wall_subset:
        b8.wall_audit(r)
    print(f"wall: wall_ok {len(rows)}/{len(rows)}, "
          f"wall_audit {len(wall_subset)} corrective rows OK")

    defect = [r for r in rows
              if any(m.get("role") == "assistant"
                     and DEFECT_PAT.search(m.get("content") or "")
                     for m in r["messages"])]
    assert not defect, f"[foreign defect guard FAIL] {len(defect)} rows"

    for r in rows:
        for m in r["messages"]:
            for tc in (m.get("tool_calls") or []):
                assert isinstance(tc.get("function", {}).get("arguments"), dict), \
                    f"[probe-render FAIL] args not dict in {r['source']}"
    print("probe-render: arguments all dicts across all rows")

    # ---- caps on assistant-token shares ----------------------------------
    toks, cnt = defaultdict(int), defaultdict(int)
    for r in rows:
        fam = family_of(r.get("source", ""))
        toks[fam] += b8.asst_tokens(r)
        cnt[fam] += 1
    total = sum(toks.values())
    shares = {
        "attack": sum(v for k, v in toks.items() if "attack" in k) / total,
        "corrective": sum(v for k, v in toks.items()
                          if k in b8i.CORRECTIVE_FAMILIES) / total,
        "relevance": toks.get("r8_b1_relevance", 0) / total,
        "severity": toks.get("r8_severity", 0) / total,
        "service_map_adj": sum(v for k, v in toks.items()
                               if "service_map" in k or "mod_" in k) / total,
    }
    fails = [f"{k} {v:.1%} > {c:.0%}" for (k, c), v in zip(
        [("attack", ATTACK_CAP), ("corrective", CORRECTIVE_CAP),
         ("relevance", RELEVANCE_CAP), ("severity", SEV_CAP)],
        [shares["attack"], shares["corrective"], shares["relevance"],
         shares["severity"]]) if v > c]
    if fails:
        raise SystemExit("[mix guard FAIL] " + "; ".join(fails))
    print("caps: " + " · ".join(f"{k} {shares[k]:.1%}" for k in
                                ("attack", "corrective", "relevance",
                                 "severity", "service_map_adj")))

    # ---- write -----------------------------------------------------------
    rng.shuffle(rows)
    with open(OUT, "w") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    print(f"\n=== r9b mix: {len(rows)} rows, {total} asst tok "
          f"({total * 2 * 2 / 1e6:.2f}M tok per epoch-pair windows) ===")
    for k in sorted(toks, key=lambda k: -toks[k]):
        print(f"{k:26s} {cnt[k]:5d} {toks[k]:9d} {toks[k] / total:6.1%}")
    steps = (len(rows) * 2 + 7) // 8
    print(f"\n2 epochs @ grad-accum 8: {steps} steps -> "
          f"{steps * 53.35 / 3600:.1f} h @ measured 53.35 s/it "
          f"(settles ~45 s/it mid-run)")
    print(f"wrote -> {OUT}")


if __name__ == "__main__":
    main()
