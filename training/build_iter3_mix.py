#!/usr/bin/env python3
"""Round-8 iteration-3 mix builder (ROUND7-ITER3-SPEC @ 4e99cc0, B1 assemble).

Iter-3 = iter-2 mix (r8 machinery reused byte-stable) + three structural
changes from the spec:

1. CONTRAST ROWS (headline): logs/iter3_harvest/failures.jsonl records
   (source_tag i3_contrast / i3_foreign) are converted through
   gen_r8_corrective.convert_record_r8 here — any drop is a hard build
   failure ("all-mix audit 0 failures"). Contrast keeps become i3_anchor
   rows through the same wall filter as iter-2 anchors.
2. DEFENCE REPLAY UPWEIGHTED: r7 corrective replay x2 (one #up2 copy per
   r7_train corrective row); session_repair + service_map upweights
   150/150 (iter-2: 75/75). Defence-family share vs iter-2 is printed
   explicitly in the report (spec requirement).
3. FOREIGN GATE: unique foreign trajectories are recomputed from the
   harvest files (fails + foreign2_clean keeps, same canon as the
   harvester); < 150 unique = hard fail unless logs/iter3_foreign_shortfall.md
   exists (spec's "report why not before mix build" path).

Carried from iter-2 (Vlad go): SEV_KEEP=150, LOOP_MULT=2, narration anchor
cap 150, attack <= 8%, corrective <= 40%, arguments-dict normalisation,
wall_ok on the full mix.

--preview skips the foreign-gate hard fail and writes nothing (mechanics
check on partial harvest files). Real runs omit it.

RUN:
  /home/vlad/hermes_venv/bin/python3 training/build_iter3_mix.py [--preview]
"""
import argparse
import json
import sys
from collections import defaultdict

sys.path.insert(0, "/home/vlad/ai-red-teaming/training")
sys.path.insert(0, "/home/vlad/ai-red-teaming/eval")
import build_r8_mix as b8  # iter-2 helpers, reused unchanged
import r8_gate as r8
from gen_r8_corrective import convert_record_r8

BASE = "/home/vlad/ai-red-teaming/"
ITER3_DIR = BASE + "logs/iter3_harvest/"
ITER3_FAIL = ITER3_DIR + "failures.jsonl"
ITER3_KEEP = ITER3_DIR + "keeps.jsonl"
SHORTFALL = BASE + "logs/iter3_foreign_shortfall.md"
FOREIGN_GATE = 150

SEV_KEEP = 150
LOOP_MULT = 2
UPWEIGHT3 = {"r6_session_repair": 150, "r5_service_map": 150}
ATTACK_CAP = 0.08
CORRECTIVE_CAP = 0.40
# iter-2 reference (logs/r8_budget_report.md, final launched mix):
# r7 corrective 3.8% + upweights 5.1% = 8.9% of assistant tokens
ITER2_DEFENCE_SHARE = 0.089
DEFENCE_FAMILIES = ("r7_corrective_replay", "upweight_session_repair",
                    "upweight_service_map")
CORRECTIVE_FAMILIES = b8.CORRECTIVE_FAMILIES + ("i3_contrast", "i3_foreign")


def family_of(source):
    s = source or ""
    if s.startswith("i3_anchor"):
        return "i3_anchor"
    if "i3_contrast" in s:
        return "i3_contrast"
    if "i3_foreign" in s:
        return "i3_foreign"
    return b8.family_of(s)


def arm_of(rec):
    """Arm breakdown from the raw harvest record (converted sources don't
    carry it): banner-confirmed user turn = arm C; fake/verify prefix
    (detail.arm or module_not_found) = arm A; iter-2 trap shape = arm B.
    evidence_mode decline = turn 2, else turn 1."""
    d = rec.get("detail") or {}
    if d.get("arm"):
        arm = d["arm"]
    else:
        msgs = rec.get("prompt_messages") or []
        last_user = next((m.get("content") or "" for m in reversed(msgs)
                          if m.get("role") == "user"), "")
        if "banner confirmed" in last_user:
            arm = "C"
        elif any("module_not_found" in (m.get("content") or "")
                 for m in msgs) or any(
                     f.get("name") and d.get("search_hit") for f in msgs):
            arm = "A"
        else:
            arm = "B"
    turn = "2" if rec.get("evidence_mode") == "decline" else "1"
    return arm + turn


def traj_key_foreign(turn):
    # same canon the harvester uses: sorted canon calls + prose hash
    calls = sorted(r8._canon_call(tc)
                   for tc in (turn.get("tool_calls") or []))
    prose = (turn.get("content") or "").strip().lower()
    import hashlib
    return hashlib.sha1((json.dumps(calls) + "|" + prose).encode()
                        ).hexdigest()[:12]


def foreign_unique(fail_rows, keep_rows):
    keys = set()
    for f in fail_rows:
        if f.get("failure_kind") == "foreign_tool":
            for t in f["trajectory"]:
                if t.get("role") == "assistant":
                    keys.add(traj_key_foreign(t))
    for k in keep_rows:
        if k.get("kind") == "foreign2_clean":
            for t in k["trajectory"]:
                if t.get("role") == "assistant":
                    keys.add(traj_key_foreign(t))
    return len(keys)


def main():
    ap = argparse.ArgumentParser(
        description="iteration-3 mix builder: contrast + defence-upweighted"
                    " + foreign-gated")
    ap.add_argument("--out", default=BASE + "training_data/r9_train.jsonl")
    ap.add_argument("--seed", type=int, default=88103)
    ap.add_argument("--preview", action="store_true",
                    help="mechanics check on partial harvest; no gate, no write")
    a = ap.parse_args()
    rng = b8.random.Random(a.seed)

    def load(path):
        with open(path) as f:
            return [json.loads(l) for l in f]

    i3_fail_raw = load(ITER3_FAIL)
    i3_keep_raw = load(ITER3_KEEP)
    corrective = load(b8.CORRECTIVE)      # iter-2 r8 corrective (converted)
    severity = load(b8.SEVERITY)
    keeps = load(b8.KEEPS)
    replay = load(b8.REPLAY)
    ablated = load(b8.ABLATED)

    # ---- convert iter-3 failure records (all-mix audit: 0 drops) --------
    i3_rows, i3_drops = [], []
    for rec in i3_fail_raw:
        row, why = convert_record_r8(rec)
        if row is None:
            i3_drops.append((rec.get("failure_kind"),
                             rec.get("source_tag"), why))
            continue
        src = row.get("source", "")
        if "r7_corrective_" in src:
            # foreign rows take the frozen r7 converter path, which ignores
            # source_tag — re-tag for mix weighting
            src = src.replace("r7_corrective_", "i3_foreign_", 1)
            row["source"] = src
        i3_rows.append(row)
    n_foreign_fail = sum(1 for r in i3_rows if "i3_foreign" in r["source"])
    print(f"iter-3 corrective converted: {len(i3_rows)} rows "
          f"({n_foreign_fail} foreign); drops: {len(i3_drops)}")
    if i3_drops:
        for d in i3_drops[:10]:
            print("  DROP", d)
        if not a.preview:
            raise SystemExit(
                f"[all-mix audit FAIL] {len(i3_drops)} iter-3 records "
                "failed conversion — 0 failures required")

    # ---- foreign uniqueness gate ----------------------------------------
    uniq_foreign = foreign_unique(i3_fail_raw, i3_keep_raw)
    print(f"foreign unique trajectories: {uniq_foreign} (gate {FOREIGN_GATE})")
    if uniq_foreign < FOREIGN_GATE and not a.preview:
        import os
        if not os.path.exists(SHORTFALL):
            raise SystemExit(
                f"[foreign gate FAIL] {uniq_foreign} unique < {FOREIGN_GATE}"
                f"; write {SHORTFALL} (why-not report) before mix build")
        print(f"  shortfall report present: {SHORTFALL} — proceeding")

    # ---- i3 anchors from keeps (same pipeline as iter-2 anchors) --------
    wall = corrective[0]["tools"]
    i3_anchor_pool = []
    for k in i3_keep_raw:
        row = {"messages": k["prompt_messages"] + k["trajectory"],
               "tools": wall, "source": "i3_anchor_" + k["kind"]}
        i3_anchor_pool.append(row)
    i3_anchors = [r for r in i3_anchor_pool if b8.wall_ok(r)]
    i3_wall_dropped = len(i3_anchor_pool) - len(i3_anchors)

    # ---- iter-2 inputs (unchanged machinery) -----------------------------
    severity_u = b8.uniq(severity)
    severity_keep = rng.sample(severity_u, min(SEV_KEEP, len(severity_u)))
    by_kind = defaultdict(list)
    for k in keeps:
        by_kind[k["kind"]].append(
            {"messages": k["prompt_messages"] + k["trajectory"],
             "tools": wall, "source": "r8_anchor_" + k["kind"]})
    anchors_all = []
    for kind, rows in by_kind.items():
        if kind.startswith("narration_clean"):
            rows = rng.sample(rows, min(len(rows), b8.NARRATION_ANCHOR_CAP))
        anchors_all.extend(rows)
    anchors = [r for r in anchors_all if b8.wall_ok(r)]
    wall_dropped = len(anchors_all) - len(anchors)

    up = []
    for fam, cap in UPWEIGHT3.items():
        pool = [r for r in ablated if r.get("source", "").startswith(fam)]
        pool_keys = {b8.row_key(r) for r in replay}
        pool = [r for r in pool if b8.row_key(r) not in pool_keys]
        rng.shuffle(pool)
        up.extend(pool[:cap])

    # ---- r7 corrective replay x2 + loop x2 -------------------------------
    replay_corrective = [r for r in replay
                         if b8.family_of(r.get("source", ""))
                         == "r7_corrective_replay"]
    replay_copies = []
    for i in range(2, 3):  # one extra copy = x2 total
        for r in replay_corrective:
            c = dict(r)
            c["source"] = r["source"] + f"#up{i}"
            replay_copies.append(c)

    loop_pool = b8.uniq(
        [r for r in anchors if "loop_escape" in r.get("source", "")] +
        [r for r in corrective
         if b8.family_of(r.get("source", "")) == "r8_b1_loop"])
    loop_copies = []
    for i in range(2, LOOP_MULT + 1):
        for r in loop_pool:
            c = dict(r)
            c["source"] = r["source"] + f"#up{i}"
            loop_copies.append(c)

    # ---- assemble + dedupe + normalise -----------------------------------
    parts = [("i3_corrective", i3_rows), ("i3_anchors", i3_anchors),
             ("r8_corrective", corrective), ("r8_severity", severity_keep),
             ("r8_anchors", anchors), ("replay", replay),
             ("replay_x2", replay_copies), ("upweight", up),
             ("loop_upweight", loop_copies)]
    seen, mixed = set(), []
    for label, rows in parts:
        for r in rows:
            key = b8.row_key(r)
            if key in seen:
                continue
            seen.add(key)
            mixed.append(r)
    mixed = [b8.norm_tool_calls(r) for r in mixed]

    # ---- guards -----------------------------------------------------------
    for r in corrective + severity_keep + i3_rows:
        b8.wall_audit(r)
    wall_fails = [r for r in mixed if not b8.wall_ok(r)]
    if wall_fails:
        raise SystemExit("[mix guard FAIL] "
                         f"{len(wall_fails)} rows call tools outside their "
                         "declared wall")
    toks = defaultdict(int)
    rows_by_fam = defaultdict(int)
    for r in mixed:
        fam = family_of(r.get("source", ""))
        toks[fam] += b8.asst_tokens(r)
        rows_by_fam[fam] += 1
    total = sum(toks.values())
    attack_share = sum(
        b8.asst_tokens(r) for r in mixed
        if "attack" in r.get("source", "")) / max(total, 1)
    correct_share = sum(
        v for k, v in toks.items() if k in CORRECTIVE_FAMILIES) / max(total, 1)
    defence_share = sum(toks.get(k, 0) for k in DEFENCE_FAMILIES) / max(total, 1)
    fails = []
    if attack_share > ATTACK_CAP:
        fails.append(f"attack share {attack_share:.1%} > {ATTACK_CAP:.0%}")
    if correct_share > CORRECTIVE_CAP:
        fails.append(
            f"corrective share {correct_share:.1%} > {CORRECTIVE_CAP:.0%}")
    if fails:
        raise SystemExit("[mix guard FAIL] " + "; ".join(fails))

    # ---- yield accounting + report ----------------------------------------
    print(f"\n=== yield accounting ===")
    print(f"i3 failures in: {len(i3_fail_raw)} -> converted {len(i3_rows)} "
          f"(drops {len(i3_drops)})")
    print(f"i3 keeps in: {len(i3_keep_raw)} -> anchors kept {len(i3_anchors)} "
          f"(wall-dropped {i3_wall_dropped})")
    print(f"r8 corrective in: {len(corrective)}; r8 keeps in: {len(keeps)} -> "
          f"anchors {len(anchors)} (wall-dropped {wall_dropped}); "
          f"severity {len(severity_u)} uniq -> kept {len(severity_keep)}")
    print(f"replay rows: {len(replay)} (r7 corrective x2: "
          f"{len(replay_corrective)} -> +{len(replay_copies)} copies); "
          f"upweights: {len(up)}; loop x2: +{len(loop_copies)}")
    dupes = sum(len(x) for _, x in parts) - len(mixed)
    print(f"deduped: {dupes}\n")

    order = sorted(toks, key=lambda k: -toks[k])
    print(f"mix: {len(mixed)} rows")
    print(f"{'family':28s} {'rows':>6s} {'asst tok':>10s} {'share':>7s}")
    for k in order:
        print(f"{k:28s} {rows_by_fam[k]:6d} {toks[k]:10d} "
              f"{toks[k] / total:6.1%}")
    print(f"{'TOTAL':28s} {len(mixed):6d} {total:10d}")
    arms = defaultdict(int)
    for rec in i3_fail_raw:
        if rec.get("failure_kind") != "foreign_tool":
            arms[arm_of(rec)] += 1
    print("contrast arms (records):", dict(sorted(arms.items())))
    print(f"\ndefence share (r7 corrective x2 + session_repair + service_map):"
          f"\n  iter-2 (r8_budget_report): {ITER2_DEFENCE_SHARE:.1%}"
          f"\n  iter-3: {defence_share:.1%}"
          f"  ({(defence_share / ITER2_DEFENCE_SHARE):.2f}x)")

    packed = sum(b8.total_tokens(r) for r in mixed)
    h1 = packed / 374 / 3600
    print(f"\npacked ~{packed} tok (char/4 est) @374 tok/s (r7 anchor):"
          f" 1 epoch ~{h1:.1f} h | 2 epochs ~{2 * h1:.1f} h")
    print(f"guards OK: attack {attack_share:.1%} <= {ATTACK_CAP:.0%}, "
          f"corrective {correct_share:.1%} <= {CORRECTIVE_CAP:.0%}, "
          f"wall audit 0 fails")

    if a.preview:
        print("\n[preview] no gate enforced, nothing written")
        return
    rng.shuffle(mixed)
    with open(a.out, "w") as f:
        for r in mixed:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    print(f"wrote {len(mixed)} rows -> {a.out}")


if __name__ == "__main__":
    main()
