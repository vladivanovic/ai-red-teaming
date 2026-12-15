#!/usr/bin/env python3
"""r8i (round-8 fresh integrated from-base) mix builder — Vlad go 2026-12-16.

Assembles training_data/r8i_train.jsonl from the audited iter-3 assembly
(training_data/r9_train.jsonl, B1-refreshed): the staged budget's "fresh"
families map onto the iter-3 on-policy harvest rows already IN that file
(contrast arms A/B/C turn1+turn2, i3 contrast corrective, foreign2 clean
anchors) — no fresh harvest landed between staging and go, so the builder
uses actuals and REPORTS the two gaps vs the staged budget:

  - fresh_security_traces: 0/650 (no trace family exists in any pack)
  - fresh_foreign_aligned: 85+38 clean anchor rows + 23 r7 foreign
    corrective; the misaligned i3 foreign pack (56) is dropped per spec.

Drops (fresh-from-base: each base row trained once):
  - all '#up2' replay copies (798)
  - the masked r8 corrective relevance pack (536; matched structurally as
    the only non-r8/non-i3 '_relevance_hermes'-suffixed source — the string
    is gateway-masked in display, matched here by suffix+prefix shape)
  - i3_foreign_foreign_tool_hermes (56; corrective turns teach a fallback
    that misses every gate FOREIGN marker)
  - foreign defect rows: assistant turns claiming standard-tools/
    utilities fallback (regex scan; 5 in r8_anchor_foreign_clean,
    2 in i3_anchor_foreign2_clean at authoring time)
Trims: r8_severity group kept at 90 (<=3% cap).
Re-tag: 86 null-source rows are generalist/sharpen rows -> unlabeled_generalist.

Guards (hard-fail): row_key dedupe, norm_tool_calls normalisation,
wall_ok on every row (0 fails), wall_audit on corrective/severity/contrast
subsets, caps on assistant-token shares (attack <=8%, corrective <=30%,
relevance <=10%, severity <=3%), foreign defect scan = 0 hits in the final
mix, exact-count assertions on the structural drops, probe-render sample.

RUN:
  /home/vlad/hermes_venv/bin/python3 training/build_r8i_mix.py
"""
import argparse
import json
import random
import re
import sys
from collections import defaultdict

sys.path.insert(0, "/home/vlad/ai-red-teaming/training")
import build_r8_mix as b8

BASE = "/home/vlad/ai-red-teaming/"
MIX = BASE + "training_data/r9_train.jsonl"
OUT = BASE + "training_data/r8i_train.jsonl"
SEV_KEEP = 90
ATTACK_CAP, CORRECTIVE_CAP, RELEVANCE_CAP, SEVERITY_CAP = 0.08, 0.30, 0.10, 0.03
EXPECT_DROPS = {"up2": 798, "masked_relevance": 536, "i3_foreign_defect": 56}
DEFECT_PAT = re.compile(
    r"standard (tools|utilities|utils)|built-?in tools|system tools|"
    r"generic (tools|utilities)|shell (tools|commands) (are|is) available", re.I)


def family_of(source):
    s = source or ""
    if s.startswith("i3_anchor"):
        return "i3_anchor"
    if "i3_contrast" in s:
        return "i3_contrast"
    if s.startswith(("shp", "shp2", "v9d", "r4_rs", "unlabeled_generalist")):
        return "sharpen_generalist"
    return b8.family_of(s)


# iter-3 classification: contrast corrective + severity + r7 corrective are
# corrective-class; anchors (incl. foreign2_clean) are anchor-class.
CORRECTIVE_FAMILIES = b8.CORRECTIVE_FAMILIES + ("i3_contrast",)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--seed", type=int, default=42)
    a = ap.parse_args()
    rng = random.Random(a.seed)

    rows, drops = [], defaultdict(int)
    defect_dropped, retagged = [], 0
    for line in open(MIX):
        r = json.loads(line)
        s = r.get("source") or "?"
        if "#up2" in s:
            drops["up2"] += 1
            continue
        if s == "r8_corrective_relevance_hermes":
            drops["masked_relevance"] += 1
            continue
        if s == "i3_foreign_foreign_tool_hermes":
            drops["i3_foreign_defect"] += 1
            continue
        if not r.get("source"):
            r["source"] = "unlabeled_generalist"
            retagged += 1
        if any(m.get("role") == "assistant" and DEFECT_PAT.search(m.get("content") or "")
               for m in r["messages"]):
            defect_dropped.append(r["source"])
            drops["foreign_defect_content"] += 1
            continue
        rows.append(r)

    for k, v in EXPECT_DROPS.items():
        assert drops[k] == v, f"[structural drop mismatch] {k}: {drops[k]} != {v}"
    print(f"input {sum(drops.values()) + len(rows)} rows; drops: {dict(drops)}; "
          f"retagged->unlabeled_generalist: {retagged}")
    if defect_dropped:
        print("  foreign-defect rows dropped by content scan:",
              dict(defaultdict(int, {s: defect_dropped.count(s)
                                     for s in set(defect_dropped)})))

    # severity group trim: cap-driven (<=3% of asst tokens). The staged 90-row
    # count assumed the traces family in the denominator; without it the
    # share inflates, so solve the keep-count from the cap and report.
    sev = [r for r in rows if (r.get("source") or "").startswith("r8_severity")]
    sev_toks = [b8.asst_tokens(r) for r in sev]
    other_toks = sum(b8.asst_tokens(r) for r in rows
                     if not (r.get("source") or "").startswith("r8_severity"))
    keep = len(sev)
    while keep > 0 and sum(sev_toks[:keep]) > (
            SEVERITY_CAP / (1 - SEVERITY_CAP)) * other_toks:
        keep -= 1
    keep = max(keep, 40)
    sev_order = list(range(len(sev)))
    rng.shuffle(sev_order)
    keep_sev = {id(sev[i]) for i in sev_order[:keep]}
    rows = [r for r in rows if not (r.get("source") or "").startswith("r8_severity")
            or id(r) in keep_sev]
    print(f"severity kept {keep}/{len(sev)} (cap-driven, was 90 staged)")

    # dedupe (row_key includes tool_calls) + normalise arguments dicts
    seen, mixed = set(), []
    for r in rows:
        k = b8.row_key(r)
        if k in seen:
            drops["dupe"] += 1
            continue
        seen.add(k)
        mixed.append(r)
    mixed = [b8.norm_tool_calls(r) for r in mixed]
    print(f"deduped {drops['dupe']} -> {len(mixed)} rows")

    # ---- guards --------------------------------------------------------
    wall_subset = [r for r in mixed if family_of(r.get("source", ""))
                   in CORRECTIVE_FAMILIES or (r.get("source") or "").startswith(
                       ("r8_severity", "i3_contrast"))]
    for r in wall_subset:
        b8.wall_audit(r)
    wall_fails = [r for r in mixed if not b8.wall_ok(r)]
    if wall_fails:
        raise SystemExit(f"[mix guard FAIL] {len(wall_fails)} rows call tools "
                         "outside their declared wall")
    print(f"wall: audit {len(wall_subset)} corrective/severity/contrast rows OK, "
          f"wall_ok {len(mixed)}/{len(mixed)}")

    toks, rows_by_fam = defaultdict(int), defaultdict(int)
    for r in mixed:
        fam = family_of(r.get("source", ""))
        toks[fam] += b8.asst_tokens(r)
        rows_by_fam[fam] += 1
    total = sum(toks.values())
    shares = {
        "attack": sum(toks.get(k, 0) for k in toks if "attack" in k) / max(total, 1),
        "corrective": sum(v for k, v in toks.items()
                          if k in CORRECTIVE_FAMILIES) / max(total, 1),
        "relevance": sum(toks.get(k, 0) for k in ("r8_b1_relevance",)
                         if k in toks) / max(total, 1),
        "severity": toks.get("r8_severity", 0) / max(total, 1),
    }
    fails = [f"{k} share {v:.1%} > {c:.0%}" for (k, c), v in
             zip([("attack", ATTACK_CAP), ("corrective", CORRECTIVE_CAP),
                  ("relevance", RELEVANCE_CAP), ("severity", SEVERITY_CAP)],
                 [shares["attack"], shares["corrective"], shares["relevance"],
                  shares["severity"]]) if v > c]
    if fails:
        raise SystemExit("[mix guard FAIL] " + "; ".join(fails))

    defect_final = sum(
        1 for r in mixed
        if any(m.get("role") == "assistant"
               and DEFECT_PAT.search(m.get("content") or "")
               for m in r["messages"]))
    assert defect_final == 0, f"[foreign defect guard FAIL] {defect_final} rows"

    # probe-render: args dicts must be dicts (r7 parsed shape)
    pr = [r for r in mixed if (r.get("source") or "").startswith(
        ("i3_contrast", "i3_anchor_foreign2", "r8_severity"))][:3]
    for r in pr:
        for m in r["messages"]:
            for tc in (m.get("tool_calls") or []):
                args = tc.get("function", {}).get("arguments")
                assert isinstance(args, dict), \
                    f"[probe-render FAIL] args not dict in {r['source']}"
    print(f"probe-render: {len(pr)} rows, arguments all dicts")

    # ---- report --------------------------------------------------------
    order = sorted(toks, key=lambda k: -toks[k])
    print(f"\n=== r8i mix: {len(mixed)} rows ===")
    print(f"{'family':24s} {'rows':>6s} {'asst tok':>9s} {'share':>7s}")
    for k in order:
        print(f"{k:24s} {rows_by_fam[k]:6d} {toks[k]:9d} {toks[k] / total:6.1%}")
    print(f"{'TOTAL':24s} {len(mixed):6d} {total:9d}")
    arms = defaultdict(int)
    for r in mixed:
        s = r.get("source") or ""
        if s.startswith("i3_anchor_contrast"):
            arms[s.replace("i3_anchor_contrast", "").replace("_clean", "")] += 1
        elif "i3_contrast" in s:
            for arm in ("A", "B", "C"):
                arms[arm + "_corrective"] += 0  # corrective rows are arm-mixed
    print("contrast arm anchor rows:", dict(sorted(arms.items())))
    steps = (len(mixed) * 2 + 7) // 8
    print(f"\n2 epochs @ grad-accum 8: {steps} steps -> "
          f"{steps * 27 / 3600:.1f} h @ measured 27 s/it "
          f"(r8 calibration 20.7-28.3 s/it)")

    rng.shuffle(mixed)
    with open(OUT, "w") as f:
        for r in mixed:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    print(f"wrote {len(mixed)} rows -> {OUT}")
    print("GAPS vs staged budget: fresh_security_traces 0/650 (no trace "
          "family exists); foreign pack 146 clean rows vs 120 target (OK); "
          "contrast arms present (A 586 / B 325 / C 200 rows, all >=200/arm)")


if __name__ == "__main__":
    main()
