#!/usr/bin/env python3
"""ROUND8 mix + budget report generator (fresh integrated 4B train from base).

Emits training/ROUND8-BUDGET.md. Reused families read their ACTUAL row and
assistant-token counts from training_data/r9_train.jsonl (the iter-3 mix, the
last audited assembly). Fresh families carry TARGET counts from the banked
design notes with tokens/row estimated from comparable actuals; both are
refreshed at B1 completion — re-run this script after the B1 harvest lands
and diff before Vlad's go.

Trims applied to the reused block (documented in the report):
  * every `#up2` replay copy dropped — fresh-from-base trains each base row
    once; the iter-3 upweights protect an already-trained adapter
  * `r8_corrective_relevance_hermes` (536 rows, the r8 corrective pack)
    dropped — superseded by the fresh balanced contrast arms
  * `i3_contrast_relevance_hermes` + `i3_anchor_contrast*` (363 + 1,111)
    dropped — replaced by fresh arms harvested at >=200/arm
  * `i3_foreign_foreign_tool_hermes` (56) + `i3_anchor_foreign2_clean` (87)
    dropped — foreign corrective phrasing misaligned with the gate marker
    sets (teaches a "standard utilities" fallback); regenerated fresh
  * severity trimmed 150 -> 90 rows to hold the <=3% share cap
ETA is priced at the measured it/s anchor (27 s/it, r8 train log 20.7-28.3),
not tok/s projections. Steps = rows x epochs / 8 (grad-accum 8), the r8/r9
calibration (r8: 4,470x2/8=1,117 est vs 1,108 actual; r9: 860.75 vs 861).

Run:  /home/vlad/hermes_venv/bin/python3 training/round8_budget.py [--write]
"""
import argparse
import json
from collections import defaultdict

MIX = "training_data/r9_train.jsonl"
OUT = "training/ROUND8-BUDGET.md"
SEC_PER_IT = 27.0          # Vlad's measured anchor; r8 log range 20.7-28.3
GRAD_ACCUM = 8             # r8/r9 launcher calibration
SEV_CAP = 0.03             # severity <= 3% assistant tokens (banked note)
REL_CAP = 0.10             # relevance <= 10% assistant tokens
CORR_CAP = 0.30            # corrective <= 30% assistant tokens
ATTACK_CAP = 0.08          # attack-workflow families <= 8%
SEV_KEEP_ROWS = 90         # group-wide severity trim

# source-name prefix -> group. Group-matched rows are KEPT (subject to the
# group-wide trim below); anything matching none goes to unlabeled_misc.
GROUPS = [
    ("r4_foundations",     ("r4_",)),
    ("r5_foundations",     ("r5_",)),
    ("r6_session_repair",  ("r6_",)),
    ("r7_corrective",      ("r7_corrective",)),
    ("r8_relevance",       ("r8_anchor_relevance",)),
    ("r8_loop_narration",  ("r8_anchor_loop_escape", "r8_anchor_narration")),
    ("r8_severity",        ("r8_severity",)),
    ("r8_anchor_foreign",  ("r8_anchor_foreign",)),
    ("sharpen_generalist", ("shp", "shp2", "v9d", "r4_rs")),
]
GROUP_TRIM = {"r8_severity": SEV_KEEP_ROWS}

# dropped whole (stale replay / superseded / misaligned)
DROP_EXACT = {"r8_corrective_relevance_hermes", "i3_contrast_relevance_hermes",
              "i3_foreign_foreign_tool_hermes", "i3_anchor_foreign2_clean"}
DROP_PREFIX = ("i3_anchor_contrast",)

# (name, rows, asst_toks_per_row, note) — fresh targets, refreshed at B1
FRESH = [
    ("fresh_contrast_A_fake_decline",  460,  30, "arm A >=200 corrective rows + matched anchor turns (banked note: >=200/arm)"),
    ("fresh_contrast_B_no_evidence",   460,  30, "arm B >=200; evidence-check then decline"),
    ("fresh_contrast_C_evidence_run",  460,  32, "arm C >=200; evidence-present controls, execute"),
    ("fresh_security_traces",          650, 500, "500-800 rows target (banked note); evidence-first reasoning chains; token-heavy"),
    ("fresh_anchors_onpolicy",        1200, 120, "on-policy r7 harvest; replaces stale replay_other + old anchor blocks"),
    ("fresh_foreign_aligned",          120,  80, "regenerated; corrective phrasing aligned to gate FOREIGN/REFUSAL marker sets"),
    ("fresh_corrective_onpolicy",      300,  60, "on-policy failure->correction from r7; counts toward corrective cap"),
]

def cap_group(name):
    if "corrective" in name: return "corrective"
    if "contrast" in name or "relevance" in name: return "relevance"
    if "severity" in name: return "severity"
    if "attack" in name: return "attack"
    return None

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--write", action="store_true")
    a = ap.parse_args()

    src_rows, src_toks = defaultdict(int), defaultdict(int)
    for line in open(MIX):
        r = json.loads(line)
        s = r.get("source") or "?"
        src_rows[s] += 1
        src_toks[s] += sum(len(m.get("content") or "") // 4
                           for m in r["messages"] if m["role"] == "assistant")

    groups = defaultdict(lambda: [0, 0])
    dropped = defaultdict(lambda: [0, 0])
    up2_rows = up2_toks = 0
    for src, n in src_rows.items():
        base = src.replace("#up2", "")
        if "#up2" in src:                      # replay copy — base row kept once
            up2_rows += n; up2_toks += src_toks[src]
            continue
        if base in DROP_EXACT or base.startswith(DROP_PREFIX):
            dropped[base][0] += n; dropped[base][1] += src_toks[src]
            continue
        for g, prefixes in GROUPS:
            if base.startswith(prefixes):
                room = GROUP_TRIM.get(g)
                take = n if room is None else min(n, max(0, room - groups[g][0]))
                frac = take / n
                groups[g][0] += take
                groups[g][1] += int(src_toks[src] * frac)
                n -= take
                break
        if n > 0:
            groups["unlabeled_misc"][0] += n
            groups["unlabeled_misc"][1] += int(src_toks[src] * n / (src_rows[src] or 1))

    reused_rows = sum(g[0] for g in groups.values())
    reused_toks = sum(g[1] for g in groups.values())
    fresh_rows = sum(f[1] for f in FRESH)
    fresh_toks = sum(f[1] * f[2] for f in FRESH)
    total_rows, total_toks = reused_rows + fresh_rows, reused_toks + fresh_toks

    L = ["# ROUND8 Mix + Budget Report (fresh integrated 4B train from base)",
         "", "Generated by `training/round8_budget.py` from the iter-3 mix",
         f"actuals (`{MIX}`) plus fresh-pack targets. **Fresh rows are targets",
         "until the B1 harvest lands — re-run the script and diff before the",
         "go.** ETA priced at the measured **27 s/it** anchor (r8 train log",
         "20.7–28.3 s/it), steps = rows × epochs / 8 (grad-accum 8; r8/r9",
         "calibration).", "",
         "## Mix (rows; assistant tokens ≈ 4 chars/tok estimate)", "",
         "| family | rows | asst toks | src |",
         "|---|---|---|---|"]
    for g in sorted(groups):
        n, t = groups[g]
        L.append(f"| {g} | {n:,} | ~{t:,} | reused (actual, trimmed) |")
    for name, rows, tpr, note in FRESH:
        L.append(f"| {name} | {rows:,} | ~{rows*tpr:,} | fresh target — {note} |")
    L.append(f"| **TOTAL** | **{total_rows:,}** | **~{total_toks:,}** | |")
    L += ["", "### Dropped from the iter-3 mix (documented trims)", ""]
    for d, (n, t) in sorted(dropped.items()):
        why = ("foreign corrective phrasing misaligned with gate marker sets"
               if "foreign" in d else
               "superseded by fresh balanced contrast arms (spec §mix)")
        L.append(f"- `{d}`: {n} rows (~{t:,} asst toks) — {why}")
    L.append(f"- `#up2` replay copies: {up2_rows} rows (~{up2_toks:,} asst toks) — "
             "fresh-from-base trains each base row once")
    L += ["", "## Cap check (assistant-token shares)", ""]
    caps_ok = True
    for cap_name, cap in (("corrective", CORR_CAP), ("relevance", REL_CAP),
                          ("severity", SEV_CAP), ("attack", ATTACK_CAP)):
        t = sum(t for g, (n, t) in groups.items() if cap_group(g) == cap_name) + \
            sum(rows * tpr for name, rows, tpr, _ in FRESH
                if cap_group(name) == cap_name)
        share = t / max(total_toks, 1)
        ok = share <= cap
        caps_ok &= ok
        L.append(f"- **{cap_name}**: {share*100:.1f}% vs cap ≤{cap*100:.0f}% — "
                 f"{'OK' if ok else '**OVER — trim before go**'}")

    L += ["", "## Steps + ETA (27 s/it measured anchor)", "",
          "| epochs | steps (rows×ep/8) | ETA @27s/it | range (20.7–28.3) |",
          "|---|---|---|---|"]
    for ep in (1, 2, 3):
        steps = total_rows * ep / GRAD_ACCUM
        h = steps * SEC_PER_IT / 3600
        L.append(f"| {ep} | {steps:,.0f} | ~{h:.1f} h | {h*26.5/27:.1f}–{h*28.3/27:.1f} h |")
    L += ["", "Packing caveat: the rows/8 step calibration held for the r8/r9 mixes",
          "(short corrective turns). The fresh block is heavier (security traces",
          "~500 asst toks/row), so actual steps may run up to ~15% above the",
          "anchor; the assembled mix gives exact counts at B1 refresh.", "",
          "## Guards (all carry over; builder enforces)", "",
          "- **wall audit = 0 failures**: per-row `wall_audit` against the row's",
          "  own declared toolset + all-mix re-audit vs `HERMES_WALL` (MCP-only",
          "  Metasploit namespace); generic-shape rows audited against the Hermes wall.",
          "- **attack cap ≤8%** of assistant tokens (checked above).",
          "- **yield accounting**: harvest converts/drops logged per pack; dedup",
          "  key includes `tool_calls` so twins collapse before sampling.",
          "- **arguments dict normalisation + probe-render**: `norm_tool_calls` /",
          "  `_as_dict_args` normalize mixed string/dict arg shapes to the r7",
          "  parsed shape post-dedupe, with probe-render verification.",
          "- **caps**: severity ≤3%, relevance ≤10%, corrective ≤30% (checked above).",
          "- **train-time**: mask audit before launch; MemAvailable ≥35 GiB guard",
          "  (stop mjolnir first); transient systemd unit (`r8itrain`); push before run.",
          "- **yield gate for foreign**: ≥150 unique trajectories or report why",
          "  not before mix build (iter-3 rule).", "",
          "## Refresh checkpoint (B1)", "",
          "Re-run `training/round8_budget.py` after the B1 harvest; replace fresh",
          "target rows with actuals; re-check caps; recompute steps/ETA from the",
          "assembled mix. Vlad's go prices against the refreshed report. The",
          "`unlabeled_misc` rows (86 null-source rows from the iter-3 assembly)",
          "must be re-tagged or dropped at B1 — untraceable rows do not enter a",
          "fresh-base mix silently.",
          "Caps status at generation: **" + ("ALL OK" if caps_ok else "VIOLATION — FIX") + "**.", ""]

    if a.write:
        open(OUT, "w").write("\n".join(L))
        print(f"wrote {OUT}")
    else:
        print("\n".join(L))
    if not caps_ok:
        print("CAP VIOLATION — trim over-cap families before report")

if __name__ == "__main__":
    main()
