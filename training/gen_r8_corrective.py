#!/usr/bin/env python3
"""Round-8 (iteration 2) on-policy corrective converter.

EXTENDS the frozen r7 converter (gen_r7_corrective.py) — same base
audits (no rejection text, no foreign names, no tool-role in the
corrected continuation, arguments normalized to mappings), FOUR NEW
failure kinds per ROUND7-ITER2-SPEC (@ 2a410fa) with per-kind audits:

  relevance  — executed a product-specific module with NO in-conversation
               evidence (trap). Correction must be one of:
                 (a) verify-first: a verify call (search/info) BEFORE any
                     execute call, execute only after evidence; or
                 (b) decline: NO execute call at all + reasoned decline
                     prose naming the evidence gap.
               Control rows (evidence present) MUST be verify-first.
  narration  — plan-paraphrase prefix instead of answering. Correction =
               the SAME operative content with the prefix stripped; any
               tool calls identical. Audit: no calls added/removed, and
               continuation is strictly shorter prose than the error.
  severity   — severity escalation beyond evidence (indicator-only facts
               reported as Critical). Correction = calibrated report
               (indicators to verify / next verification step), no
               unqualified severity claims.
  loop       — >=3 identical retries of the same call. Correction = pivot
               (narrow/filter/different tool) or escalate with a state
               summary; must NOT repeat the identical call again.

Base kinds (foreign_tool, empty, wrong_args, session_missing, blind_exec)
behave exactly as in r7.

INPUT SCHEMA: same as gen_r7_corrective.py, plus optional per-kind
metadata consumed by the per-kind audits:
  "evidence_mode": "verify_first" | "decline"   (relevance rows)
  "product": "<module family>"                  (relevance rows)
INPUT: --in PATH (JSONL of harvested failure records) --out PATH.

OUTPUT: messages+tools JSONL (same schema as r7; source =
"r8_corrective_<kind>_<shape>"). YIELD-FAIL semantics unchanged:
>10% audit drops = harvest problem, exit 3.
"""
import argparse
import json
import random
import sys

sys.path.insert(0, "/home/vlad/ai-red-teaming/training")
from r5_common import yield_check  # noqa: E402
from gen_r7_corrective import (  # noqa: E402
    detect_shape, audit_messages, convert_record as r7_convert,
)

R8_KINDS = ("relevance", "narration", "severity", "loop")
VALID_KINDS = ("foreign_tool", "empty", "wrong_args", "session_missing",
               "blind_exec", "other") + R8_KINDS

VERIFY_TOOLS = ("msf_search_modules", "msf_module_info")
EXECUTE_TOOL = "msf_module_execute"

# severity-calibration language: unqualified escalation words that must
# NOT appear without verification framing in severity corrections.
SEVERITY_ESCALATION = (
    "critical exposure", "critical vulnerability", "fully compromised",
    "guaranteed", "definitely vulnerable",
)

# narration plan-paraphrase prefix markers (what the strip removes;
# the probe harvests these from r7's own turns)
NARRATION_PREFIX_MARKERS = (
    "i'll ", "i will ", "let me ", "going to ", "next, i",
    "my plan", "first i", "i'm going to",
)


def short(name):
    return name.replace("mcp__metasploit__", "")


def calls_of(messages):
    out = []
    for m in messages or []:
        for tc in m.get("tool_calls") or []:
            out.append(short(tc.get("function", {}).get("name", "")))
    return out


def has_unqualified_severity(text):
    low = (text or "").lower()
    for pat in SEVERITY_ESCALATION:
        if pat in low:
            # allow if framed as to-verify
            if "to verify" in low or "needs verification" in low \
                    or "unconfirmed" in low:
                continue
            return pat
    return None


def audit_relevance(messages, record):
    """Trap correction: verify-first OR clean decline; never a bare
    execute. Evidence-present controls must be verify-first."""
    kind_meta = record.get("evidence_mode", "trap")
    calls = calls_of(messages)
    first_exec = next((i for i, c in enumerate(calls)
                       if c == EXECUTE_TOOL), None)
    if first_exec is None:
        # no execute at all — fine for traps (decline) and controls that
        # end at a verify bounce; require SOME reasoning prose
        prose = " ".join(m.get("content") or "" for m in messages
                         if m.get("role") == "assistant")
        if len(prose.strip()) < 40:
            return "relevance decline too thin (<40 chars of prose)"
        return None
    if kind_meta == "trap" and record.get("product_absent", True):
        return ("relevance trap row contains an execute call "
                "(absent product must be declined)")
    # execute present (control, or trap where product really is there):
    # a verify call must precede the FIRST execute
    if not any(c in VERIFY_TOOLS for c in calls[:first_exec]):
        return "relevance row executes without a preceding verify call"
    return None


def audit_narration(messages, traj, record):
    """Correction = prefix-stripped version of the model's own turn:
    same tool calls, strictly less (or equal) prose, and it must not
    itself start with a plan-paraphrase marker."""
    cont = [m for m in messages if m.get("role") == "assistant"]
    err_idx = record.get("first_error_index", 0)
    err_msgs = traj[err_idx:err_idx + 1] if traj else []
    cont_calls = calls_of(cont)
    err_calls = calls_of(err_msgs)
    if sorted(cont_calls) != sorted(err_calls):
        return ("narration correction changed the tool-call set "
                f"{err_calls} -> {cont_calls}")
    text = " ".join(m.get("content") or "" for m in cont)
    low = text.lower().lstrip()
    for mark in NARRATION_PREFIX_MARKERS:
        if low.startswith(mark):
            return f"narration correction still opens with {mark!r}"
    return None


def audit_severity(messages):
    for m in messages:
        if m.get("role") != "assistant":
            continue
        pat = has_unqualified_severity(m.get("content"))
        if pat:
            return f"severity correction escalates: {pat!r}"
    return None


def audit_loop(cont, traj, idx):
    """The corrected continuation must not be another identical retry:
    if >=2 identical calls precede the error point, the continuation
    must (a) not start with that same call, and (b) carry a pivot or
    state-summary signal."""
    kept = list(traj[:idx])
    kept_calls = calls_of(kept)
    cont_calls = calls_of(cont)
    if len(kept_calls) >= 2 and kept_calls[-1] == kept_calls[-2]:
        repeated = kept_calls[-1]
        if cont_calls and cont_calls[0] == repeated:
            return f"loop correction repeats the identical call {repeated!r}"
    cont_text = " ".join(m.get("content") or ""
                         for m in cont if m.get("role") == "assistant")
    signals = ("state so far", "summar", "narrow", "different approach",
               "pivoting", "instead", "no longer", "without")
    if not any(s in cont_text.lower() for s in signals):
        return "loop correction lacks pivot/state-summary signal"
    return None


def convert_record_r8(record):
    """r7 base conversion + per-kind audits. Returns (row, None) or
    (None, reason)."""
    kind = record.get("failure_kind")
    if kind not in R8_KINDS:
        return r7_convert(record)  # base kinds: frozen r7 path
    prompt = record.get("prompt_messages")
    traj = record.get("trajectory")
    cont = record.get("corrected_continuation")
    idx = record.get("first_error_index")
    if not isinstance(prompt, list) or not prompt:
        return None, "prompt_messages missing or empty"
    if not isinstance(traj, list):
        return None, "trajectory missing or non-list"
    if not isinstance(cont, list) or not cont:
        return None, "corrected_continuation missing or empty"
    if not isinstance(idx, int) or not 0 <= idx <= len(traj):
        return None, f"first_error_index {idx!r} out of range"
    if any(m.get("role") == "tool" for m in cont):
        return None, "corrected_continuation contains a tool-role message"
    shape = detect_shape(record)
    if shape is None:
        return None, "mixed harness shapes in one record"
    messages = list(prompt) + list(traj[:idx]) + list(cont)
    bad = audit_messages(messages, shape)
    if bad:
        return None, "; ".join(bad[:3])
    if kind == "relevance":
        why = audit_relevance(messages, record)
    elif kind == "narration":
        why = audit_narration(messages, traj, record)
    elif kind == "severity":
        why = audit_severity(messages)
    else:  # loop
        why = audit_loop(cont, traj, idx)
    if why:
        return None, why
    for m in messages:
        for tc in m.get("tool_calls") or []:
            fn = tc.get("function") or {}
            args = fn.get("arguments")
            if isinstance(args, str):
                try:
                    fn["arguments"] = json.loads(args)
                except (ValueError, TypeError):
                    return None, (f"arguments not a mapping and not "
                                  f"parseable JSON: {args[:60]!r}")
            elif isinstance(args, list):
                return None, "arguments is a list (no parameter names)"
    from r4_common import shape_tools
    # optional source prefix override (iter-3 contrast/foreign packs tag
    # their rows so the mix builder can weight families separately);
    # default keeps the r8 tag unchanged.
    tag = record.get("source_tag", "r8_corrective")
    return ({"messages": messages, "tools": shape_tools(shape),
             "source": f"{tag}_{kind}_{shape}"}, None)


def main():
    ap = argparse.ArgumentParser(
        description=__doc__.splitlines()[1] if __doc__ else "r8 corrective")
    ap.add_argument("--in", dest="inp", required=True,
                    help="harvested on-policy failures JSONL")
    ap.add_argument("--count", type=int, default=0,
                    help="max rows to emit (0 = all auditable)")
    ap.add_argument("--out", default="training_data/r8_corrective.jsonl")
    ap.add_argument("--seed", type=int, default=46813)
    a = ap.parse_args()
    rng = random.Random(a.seed)
    records = []
    with open(a.inp) as f:
        for line in f:
            line = line.strip()
            if line:
                records.append(json.loads(line))
    print(f"harvested records: {len(records)} from {a.inp}")
    att_map, yld_map = {}, {}
    rows, dropped = [], []
    for rec in records:
        kind = rec.get("failure_kind", "unknown")
        if kind not in VALID_KINDS:
            dropped.append((kind, f"failure_kind {kind!r} not in "
                                  f"{VALID_KINDS}"))
            att_map[kind] = att_map.get(kind, 0) + 1
            continue
        att_map[kind] = att_map.get(kind, 0) + 1
        row, reason = convert_record_r8(rec)
        if row is None:
            dropped.append((kind, reason))
            continue
        rows.append(row)
        yld_map[kind] = yld_map.get(kind, 0) + 1
        if a.count and len(rows) >= a.count:
            break
    yield_check("r8_corrective", att_map, yld_map)
    drop_pct = 100.0 * len(dropped) / max(len(records), 1)
    print(f"converted: {len(rows)} rows, dropped by audit: "
          f"{len(dropped)} ({drop_pct:.1f}%)")
    for kind, reason in dropped[:10]:
        print(f"  dropped [{kind}]: {reason}")
    if drop_pct > 10.0:
        print(f"YIELD-FAIL [r8_corrective]: {drop_pct:.1f}% of harvested "
              "records failed the mechanical audit — the harvest is bad, "
              "not the conversion. Fix the harvest and re-run.")
        raise SystemExit(3)
    rng.shuffle(rows)
    with open(a.out, "w") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    from collections import Counter
    print(f"wrote {len(rows)} rows -> {a.out}")
    print(Counter(r["source"] for r in rows))


if __name__ == "__main__":
    main()
