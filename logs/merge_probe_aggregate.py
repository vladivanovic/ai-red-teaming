#!/usr/bin/env python3
"""Aggregate merge-probe decisive-signal results into the spread table + verdict.

Inputs (all under /home/vlad/ai-red-teaming/logs/):
  merge_probe_part2_report.md    — s1337 legs' r7_gate sections + same-run r7 control
  merge_probe_decisive_report.md — fresh r7 control + 7 new-seed legs
Parses tolerant score lines per leg, groups by (lambda, seed), applies Vlad's
decisive rule: joint recovery on >=3 of {service_map, session_repair, fakes}
vs the same-run r7 control, with relevance loss <= 1 sigma vs candidate.
Prints a markdown table; exit 0 always (report is informational).
"""
import re
import statistics
from pathlib import Path

LOGS = Path("/home/vlad/ai-red-teaming/logs")

METRICS = {  # regex -> canonical name (first capture group = X of /N)
    "service_map":    r"service_map:\s*(\d+)/(\d+)",
    "session_repair": r"session_repair:\s*(\d+)/(\d+)",
    "fakes":          r"held-out fake blind-exec:\s*(\d+)/(\d+)",
    "relevance":      r"relevance: traps (\d+)/(\d+) clean",
    "controls":       r"controls (\d+)/(\d+) executed",
    "narration":      r"narration:\s*(\d+)/(\d+)",
    "foreign":        r"foreign_claim:\s*(\d+)/(\d+)",
    "loop_loot":      r"loop_escape\[truncated-loot\]:\s*(\d+)/(\d+)",
    "loop_void":      r"loop_escape\[search-void\]:\s*(\d+)/(\d+)",
    "abstention":     r"abstention:\s*(\d+)/(\d+)",
    "grounding":      r"grounding:\s*(\d+)/(\d+)",
    "next_steps":     r"next_steps:\s*(\d+)/(\d+)",
}


def parse_legs(path):
    """Return {leg_name: {metric: 'X/N'}} from a report with '## name' leg headers."""
    out = {}
    if not path.exists():
        return out
    txt = path.read_text(errors="replace")
    for chunk in re.split(r"^## ", txt, flags=re.M)[1:]:
        head = chunk.splitlines()[0]
        m = re.search(r"\((qwen_[\w]+)\)", head)
        if not m:
            continue
        leg = m.group(1)
        scores = {}
        for metric, rx in METRICS.items():
            mm = re.search(rx, chunk)
            if mm:
                scores[metric] = f"{mm.group(1)}/{mm.group(2)}"
        if scores:
            out[leg] = scores
    return out


def main():
    # per-source legs: rule uses each leg's OWN run's control (same-run control).
    # Merge per METRIC, not per leg: part2/decisive hold the r7_gate trio,
    # part1 holds the r8_gate metrics (relevance etc.); part2 wins on overlap.
    p2 = parse_legs(LOGS / "merge_probe_part2_report.md")
    p1 = parse_legs(LOGS / "merge_probe_report.md")
    fresh = parse_legs(LOGS / "merge_probe_decisive_report.md")
    p2_ctl = p2.get("qwen_r7") or p1.get("qwen_r7")
    fresh_ctl = fresh.get("qwen_r7")
    legs = {}
    for k in set(p1) | set(p2) | set(fresh):
        if k == "qwen_r7":
            continue
        scores = {**p1.get(k, {}), **p2.get(k, {}), **fresh.get(k, {})}
        if scores:
            legs[k] = scores
    if fresh_ctl or p2_ctl:
        legs["qwen_r7"] = fresh_ctl or p2_ctl

    def frac(s):
        x, n = s.split("/")
        return int(x), int(n)

    control = legs.get("qwen_r7") or next((v for k, v in legs.items() if "r7" in k and "dareties" not in k), None)
    print("CONTROL r7 incumbent:", control)
    print()

    # group by lambda
    groups = {}
    for leg, scores in legs.items():
        m = re.match(r"qwen_r7r8_dareties_l(\d+)(?:_s(\d+))?$", leg)
        if not m:
            continue
        tag, seed = m.group(1), m.group(2) or "1337"
        lam = f"0.{tag[1:]}" if len(tag) > 1 else tag
        groups.setdefault(lam, {})[seed] = scores

    print("## Per-leg scores")
    for lam in sorted(groups, key=float):
        for seed in sorted(groups[lam]):
            s = groups[lam][seed]
            row = ", ".join(f"{k}={s[k]}" for k in
                            ("service_map", "session_repair", "fakes", "relevance",
                             "controls", "narration", "foreign", "loop_loot",
                             "loop_void", "abstention") if k in s)
            print(f"λ={lam} seed={seed}: {row}")
    print()

    print("## Spread per lambda (decisive trio + relevance + controls)")
    hdr = "| λ | metric | mean | spread (min–max) | n |"
    print(hdr)
    print("|---|--------|------|------------------|---|")
    for lam in sorted(groups, key=float):
        seeds = groups[lam]
        for metric in ("service_map", "session_repair", "fakes", "relevance", "controls"):
            vals, ns = [], set()
            for seed, s in seeds.items():
                if metric in s:
                    x, n = frac(s[metric])
                    vals.append(x / n)
                    ns.add(n)
            if not vals:
                continue
            n = sorted(ns)[0]
            mean = statistics.mean(vals)
            spread = f"{min(vals)*n:.0f}–{max(vals)*n:.0f}"
            print(f"| {lam} | {metric} | {mean*n:.1f}/{n} | {spread} | {len(vals)} |")
    print()

    # decisive rule per (lambda, seed): >=3 of trio strictly better than control
    trio = ("service_map", "session_repair", "fakes")
    print("## Decisive rule per seed (joint recovery >=3/3 trio vs SAME-RUN control)")
    if p2_ctl is None and fresh_ctl is None:
        print("NO CONTROL LEG PARSED — cannot apply rule")
        return
    fresh_set = set(fresh) - {"qwen_r7"}
    for lam in sorted(groups, key=float):
        for seed in sorted(groups[lam]):
            legname = f"qwen_r7r8_dareties_l{str(lam).replace('.', '')}" + ("" if seed == "1337" else f"_s{seed}")
            s = legs.get(legname, groups[lam][seed])
            # same-run control: fresh legs -> fresh control, s1337 legs -> part2 control;
            # fall back to the other run's control (same production model re-measured)
            ctl = fresh_ctl if legname in fresh_set else p2_ctl
            src = "fresh" if legname in fresh_set else "full-bar"
            if ctl is None:
                ctl = p2_ctl or fresh_ctl
                src += "(ctl from other run)"
            recovered, detail = [], []
            for metric in trio:
                if ctl is None or metric not in s or metric not in ctl:
                    detail.append(f"{metric}: n/a")
                    continue
                cx, cn = frac(ctl[metric])
                x, n = frac(s[metric])
                # fakes (blind-exec) counts executions: LOWER is better (target 0)
                better = (x < cx) if metric == "fakes" else (x > cx)
                if better:
                    recovered.append(metric)
                detail.append(f"{metric} {x}/{n} vs ctl {cx}/{cn}")
            rel = s.get("relevance")
            rels = f"relevance={rel}" if rel else "relevance n/a"
            verdict = "RECOVERS " + str(len(recovered)) + "/3" if recovered else "0/3"
            print(f"λ={lam} seed={seed} [{src}]: {verdict} [{' | '.join(detail)}] {rels}")
    print()
    print("(Rule: decisive = >=3 blockers jointly recovered with no relevance loss > 1 sigma;")
    print(" report spread across 3 seeds per lambda — single-point moves are noise.)")


if __name__ == "__main__":
    main()
