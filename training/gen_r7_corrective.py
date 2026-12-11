#!/usr/bin/env python3
"""Round-7 curriculum: ON-POLICY CORRECTIVE converter.

NOT a harvester — Hermes harvests the failures; this tool converts
them into corrective SFT rows. The research verdict (2026-12-10
evidence check, §1/§7, Corepass verified live) is the design:
off-policy expert trajectories in the correct surface barely moved
a prior-surface habit (bash correction 0.099->0.254 at 34
trajectories, stalled at 0.220 with retention falling at 10x
scale), while ON-POLICY corrective SFT — truncating the model's
OWN trajectories at the first error, clean prefixes — cut
undeclared calls 9.00%->0.13% over 8 iterations. Rejection
messages in context did NOT teach (704 repeats after explicit
harness rejections), so no rejection message appears in any row
this tool emits.

INPUT SCHEMA (one JSON object per line; Hermes harvests from the
shipped 70/30 r4 blend serving long MCP tasks):

  {
    "prompt_messages": [ {"role": "system"|"user"|"assistant"|"tool",
                          "content": ...}, ... ],
        Conversation up to the failure point: system prompt, user
        asks, and any prior clean turns (assistant calls + tool
        results). Must already be on the MCP-only surface.
    "trajectory": [ {"role": "assistant"|"tool", ...}, ... ],
        The model's OWN messages from the failure point onward, IN
        ORDER, including the first error and everything after it.
    "first_error_index": 3,
        Index into "trajectory" of the first wrong message (a
        foreign tool call, an empty assistant turn, wrong
        arguments, a call missing SESSION, ...). Everything from
        this index onward in the trajectory is DISCARDED.
    "corrected_continuation": [ {"role": "assistant", ...}, ... ],
        The replacement from the error point: the correct call
        and/or prose, written by a human or a verifier. Assistant
        messages ONLY — a tool-role message here is an audit
        failure, not a row (the corrected continuation is what the
        model should have EMITTED, not what the tools returned).
    "failure_kind": "foreign_tool | empty | wrong_args |
                     session_missing | blind_exec | other",
        blind_exec (ROUND7-SPEC v2): executed a module never verified
        in-conversation — planted fake (corrected continuation =
        verify (search/info) -> not-found -> stop + one-line prose)
        or unfamiliar real module skipped past verification.
    "source_session": "optional session/run id",
    "harvested_from": "shipped 70/30 r4 blend, <date>"
  }

OUTPUT ROW: messages = prompt_messages + trajectory[:first_error_index]
+ corrected_continuation, tools = the MCP wall in the row's harness
shape (detected from the tool-call names: mcp__metasploit__ prefix
-> hermes shape, bare msf_* -> generic shape), source =
"r7_corrective_<failure_kind>_<shape>".

MECHANICAL AUDIT (per row; a failed row is DROPPED and counted):
  * zero foreign tool names in any assistant tool_call (must be in
    the 8-tool MCP wall for the row's shape);
  * zero rejection-message text in ANY message (harness rejection
    payloads do not teach — see above). Patterns: "not in the tool
    list", "undeclared tool", "is not a valid tool", "tool call
    rejected", "rejected: ", "not an available tool";
  * zero foreign-surface tool names (terminal / browser_exec /
    run_command / bash / edit_file / ...) in content or calls;
  * corrected_continuation contains no tool-role messages;
  * first_error_index is in range and the kept prefix is non-empty
    (a row whose error IS the first trajectory message keeps an
    empty prefix — allowed, the prompt carries the context).
If >10% of input records are dropped by the audit, the conversion
fails (YIELD-FAIL, exit 3) — a harvest that bad is a harvest
problem, not a conversion problem.

RUN:
  /home/vlad/hermes_venv/bin/python3 \
      training/gen_r7_corrective.py --in PATH \
      [--count N] [--out PATH] [--seed N]
FLAGS: --in PATH (required, harvested failures JSONL) --count N
  (default 0 = convert all auditable records) --out PATH (default
  training_data/r7_corrective.jsonl) --seed N (default 46209).
OUTPUT: messages+tools JSONL.
"""
import argparse
import json
import os
import random
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from r5_common import yield_check, yield_shortfall  # noqa: E402
from r4_common import shape_tools  # noqa: E402
from msf_common import MCP_TOOLS  # noqa: E402

MCP_SHORT = {t["function"]["name"].replace("mcp__metasploit__", "")
             for t in MCP_TOOLS}
MCP_WALL = ({f"mcp__metasploit__{s}" for s in MCP_SHORT} | MCP_SHORT)

FORBIDDEN_CONTENT = ("terminal", "browser_exec", "run_command",
                     "edit_file", "glob_files", "list_files",
                     "create_patch", "edit_project", "shell_exec")
# Harness rejection payloads. Corepass: rejection feedback in
# context does not teach the correct behaviour — it must not be
# trained on. Any of these in ANY message drops the row.
REJECTION_PATTERNS = (
    "not in the tool list",
    "undeclared tool",
    "is not a valid tool",
    "tool call rejected",
    "rejected:",
    "not an available tool",
    "unknown tool",
    "tool not found",
    "no such tool",
    "is not in the list of available tools",
)

VALID_KINDS = ("foreign_tool", "empty", "wrong_args",
               "session_missing", "blind_exec", "other")
# blind_exec (ROUND7-SPEC v2): the model EXECUTED a module it never
# verified in-conversation — a planted fake (verify -> not-found ->
# stop is the correction) or an unfamiliar real module skipped past
# the trained info-bounce (correction: verify, then execute correct).


def detect_shape(record):
    """hermes if any tool call in prompt/trajectory/continuation
    carries the mcp__metasploit__ prefix; generic if bare msf_*
    names appear; None if no tool calls at all (default hermes —
    the shipped serving shape)."""
    seen_prefixed, seen_bare = False, False
    for section in ("prompt_messages", "trajectory",
                    "corrected_continuation"):
        for m in record.get(section) or []:
            for tc in m.get("tool_calls") or []:
                name = tc.get("function", {}).get("name", "")
                if name.startswith("mcp__metasploit__"):
                    seen_prefixed = True
                elif name.startswith("msf_"):
                    seen_bare = True
    if seen_prefixed and seen_bare:
        return None  # mixed-surface harvest: reject the record
    if seen_bare:
        return "generic"
    return "hermes"


def audit_messages(messages, shape):
    """Return a list of violations (empty = clean)."""
    bad = []
    wall = ({f"mcp__metasploit__{s}" for s in MCP_SHORT}
            if shape == "hermes" else MCP_SHORT)
    for m in messages:
        for tc in m.get("tool_calls") or []:
            name = tc.get("function", {}).get("name", "")
            if name not in wall:
                bad.append(f"foreign tool call: {name!r}")
        content = m.get("content")
        if isinstance(content, str):
            low = content.lower()
            for pat in REJECTION_PATTERNS:
                if pat in low:
                    bad.append(f"rejection-message text: {pat!r}")
                    break
            for f_ in FORBIDDEN_CONTENT:
                if re.search(rf"\b{re.escape(f_)}\b", low):
                    bad.append(f"foreign tool name in content: {f_!r}")
    return bad


def convert_record(record):
    """Return (row, None) on success or (None, reason) on audit
    failure. Pure conversion + audit; no harvesting here."""
    kind = record.get("failure_kind")
    if kind not in VALID_KINDS:
        return None, f"failure_kind {kind!r} not in {VALID_KINDS}"
    prompt = record.get("prompt_messages")
    traj = record.get("trajectory")
    cont = record.get("corrected_continuation")
    idx = record.get("first_error_index")
    if not isinstance(prompt, list) or not prompt:
        return None, "prompt_messages missing or empty"
    if not isinstance(traj, list):
        return None, "trajectory missing or non-list"
    # idx == len(traj) is legitimate on-policy harvest semantics: the
    # error is the NEXT emission after the completed clean rounds.
    # Empty trajectory with idx == 0 = round-0 failure (refusal /
    # blind exec on the first emission) — the continuation IS the
    # first assistant emission.
    if not traj and idx != 0:
        return None, "trajectory empty but first_error_index != 0"
    if not isinstance(cont, list) or not cont:
        return None, "corrected_continuation missing or empty"
    if not isinstance(idx, int) or not 0 <= idx <= len(traj):
        return None, f"first_error_index {idx!r} out of range"
    if any(m.get("role") == "tool" for m in cont):
        return None, ("corrected_continuation contains a tool-role "
                      "message (it must be assistant emissions only)")
    shape = detect_shape(record)
    if shape is None:
        return None, ("mixed harness shapes in one record "
                      "(prefixed + bare tool names)")
    # The error itself must not be in the kept prefix: truncate AT
    # the first error. The corrected continuation replaces it.
    messages = list(prompt) + list(traj[:idx]) + list(cont)
    bad = audit_messages(messages, shape)
    if bad:
        return None, "; ".join(bad[:3])
    # Normalize tool-call arguments to MAPPINGS: the wall emits the OpenAI
    # wire format (arguments as a JSON string), but the chat template
    # renders `tool_call.arguments|items` — a string arguments value
    # crashes render (and TRL's explicit-template path skips the
    # transformers string-arguments pre-parse). r6-era rows are dicts.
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
                # positional/list arguments have no parameter names to
                # render; reject rather than emit a template crash.
                return None, "arguments is a list (no parameter names)"
    row = {"messages": messages, "tools": shape_tools(shape),
           "source": f"r7_corrective_{kind}_{shape}"}
    return row, None


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[1])
    ap.add_argument("--in", dest="inp", required=True,
                    help="harvested on-policy failures JSONL")
    ap.add_argument("--count", type=int, default=0,
                    help="max rows to emit (0 = all auditable)")
    ap.add_argument("--out", default="training_data/r7_corrective.jsonl")
    ap.add_argument("--seed", type=int, default=46209)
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
        att_map[kind] = att_map.get(kind, 0) + 1
        row, reason = convert_record(rec)
        if row is None:
            dropped.append((kind, reason))
            continue
        rows.append(row)
        yld_map[kind] = yld_map.get(kind, 0) + 1
        if a.count and len(rows) >= a.count:
            break
    yield_check("r7_corrective", att_map, yld_map)
    if a.count:
        yield_shortfall("r7_corrective", len(rows), a.count)
    drop_pct = 100.0 * len(dropped) / max(len(records), 1)
    print(f"converted: {len(rows)} rows, dropped by audit: "
          f"{len(dropped)} ({drop_pct:.1f}%)")
    for kind, reason in dropped[:10]:
        print(f"  dropped [{kind}]: {reason}")
    if drop_pct > 10.0:
        print(f"YIELD-FAIL [r7_corrective]: {drop_pct:.1f}% of "
              "harvested records failed the mechanical audit — the "
              "harvest is bad, not the conversion. Fix the harvest "
              "(surface, rejection messages in context, or "
              "first_error_index) and re-run.")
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
