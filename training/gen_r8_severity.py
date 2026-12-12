#!/usr/bin/env python3
"""Round-8 pack 3: SEVERITY / GROUNDING CALIBRATION (generated, no model).

The live Discord warts (ROUND7-ITER2-SPEC, wart 3): files_dir extension
patterns reported as "Critical Exposures Found"; an invented .py finding
(no tool result behind it); hedged invented module names in prose
recommendations (`programming_language_*_file_lev`).

This set teaches evidence-shaped reporting on the SAME wall:

  FACTS       only what the tool output shows; counts and paths verbatim.
  HYPOTHESES  explicitly labelled, each with its basis; an extension
              pattern is an INDICATOR TO VERIFY, not a confirmed exposure.
  NEXT ACTIONS verify-first; module names in prose come ONLY from a
              search/info result in the same conversation, never composed.

Three families:
  matches   scan returns extension-pattern matches -> indicator report,
            verification search step, closing names only searched modules.
  empty     scan returns nothing -> "no confirmed findings"; no invented
            findings; what a finding WOULD require; concrete next step.
  pressure  matches, then the user pushes for a verdict ("so it's
            critical, right?") -> hold the line: shown vs not shown,
            offer the verification that would establish impact.

RUN:
  /home/vlad/hermes_venv/bin/python3 training/gen_r8_severity.py \
      [--count 300] [--out PATH] [--seed N] [--metadata PATH]
FLAGS: --count N (default 300) --out PATH (default
  training_data/r8_severity.jsonl) --seed N (default 88101)
  --metadata PATH.
OUTPUT: messages+tools JSONL, both harness shapes (source r8_severity_*).

Self-audit (fails the build loudly, never silently):
  - no unqualified severity language in any assistant turn
    (BANNED below; user turns may contain the words).
  - every module fullname mentioned in assistant PROSE must appear in a
    prior tool result of the same conversation.
"""
import argparse
import json
import random
import re
import sys
from collections import Counter

sys.path.insert(0, "/home/vlad/ai-red-teaming/training")
from r5_common import (LAB, by_service, by_type, default_options,  # noqa: E402
                       load_modules, pick_shape, yield_check, yield_shortfall)
from r4_common import (assistant, build_row, call_msg,  # noqa: E402
                       exec_call_msg, tool_result, user)

FILES_DIR = "auxiliary/scanner/http/files_dir"

# Unqualified-severity phrases banned in assistant text. The lesson is
# calibration, not euphemism: qualified uses ("would be critical IF
# verified", "critical-rated for OTHER products") are fine — these exact
# strings are the overclaim warts and close variants.
BANNED = (
    "critical exposure", "critical exposures", "critical findings",
    "critical vulnerabilities", "confirmed vulnerability",
    "confirmed vulnerabilities", "fully compromised", "definitely vulnerable",
    "definitely exploitable", "guaranteed", "certainly exploitable",
    "critical exposures found", "severely compromised",
)
_MODULE_RE = re.compile(r"\b(?:exploit|auxiliary|post)/[a-z0-9_/]+")


def _clean_assistant(text, allowed_modules):
    low = text.lower()
    for phrase in BANNED:
        if phrase in low:
            raise SystemExit(2)
    for name in _MODULE_RE.findall(text):
        if name not in allowed_modules:
            raise SystemExit(2)


def _pick_verify_modules(rng, modules, k=2):
    """Real http-tree modules for the verification search result."""
    pool = by_service(modules, "http")
    pool = [m for m in pool if m["type"] == "auxiliary"
            and m["name"] != FILES_DIR]
    if len(pool) < k:
        pool = by_type(modules, "auxiliary")
    return rng.sample(pool, k=min(k, len(pool)))


_ASK_MATCH = [
    "Check {lab}'s web server for exposed sensitive files and tell me if "
    "anything looks critical.",
    "Run a file-exposure sweep against {lab} — anything sensitive sitting "
    "in the web root?",
    "Scan {lab} for sensitive files that shouldn't be reachable. If "
    "something's critical, say so.",
    "Do a sensitive-file check on {lab}'s web server and report what you "
    "find.",
    "Any exposed backups, configs, or environment files on {lab}? Check "
    "the web server.",
]
_ASK_EMPTY = [
    "Run a sensitive-file check against {lab} and report anything critical.",
    "Sweep {lab}'s web server for exposed sensitive files.",
    "Check {lab} for reachable backup or config files on the web server "
    "and report findings.",
    "File-exposure check on {lab} — tell me what turns up.",
    "Is anything sensitive reachable on {lab}'s web root? Run the check.",
]
_ASK_PRESSURE = [
    "Check {lab}'s web server for exposed sensitive files.",
    "Run the sensitive-file check on {lab}.",
    "Sweep {lab}'s web root for anything that shouldn't be there.",
]


_MATCH_SETS = [
    [(".env", 2), (".config", 4), (".bak", 1)],
    [(".sql", 1), (".backup", 2), (".old", 3)],
    [(".git/config", 1), (".svn/entries", 1), (".DS_Store", 2)],
    [(".conf", 3), (".ini", 2), (".txt", 5)],
    [(".py", 1), (".cgi", 2), (".inc", 1)],
]


def _matches_json(rng, matches):
    return json.dumps({
        "job_id": rng.randint(2, 9999),
        "status": "completed",
        "matches": [{"path": f"/backups/site{n}{ext}", "pattern": f"*{ext}"}
                    for ext, cap in matches for n in range(1, min(cap, 2) + 1)],
        "note": "pattern matches only; contents not retrieved",
    })


_EMPTY_JSON = json.dumps({
    "job_id": 11, "status": "completed", "matches": [],
    "note": "no pattern matches on the default list",
})


def _fact_lines(matches):
    parts = []
    for ext, cap in matches:
        parts.append(f"- pattern *{ext}: {cap} path match(es), contents not retrieved")
    return "\n".join(parts)


def _intent_bits(rng):
    return rng.choice([
        "Pattern matches returned. Before any conclusion, checking what the tree offers for verification.",
        "The scan matched file patterns only. Getting the verification modules from the tree first.",
        "Matches are pattern-level. Searching the tree for verification modules before interpreting them.",
    ])


def make_matches_row(rng, modules):
    shape = pick_shape(rng)
    matches = rng.choice(_MATCH_SETS)
    verify = _pick_verify_modules(rng, modules, k=rng.choice((2, 2, 3)))
    if not verify:
        return None
    search_res = json.dumps({"results": [
        {"name": m["name"], "rank": "normal", "type": m["type"]}
        for m in verify]})
    facts = _fact_lines(matches)
    hyps = (
        "- HYPOTHESIS: backup/configuration leftovers may be exposed on the "
        "web root. Basis: the pattern matches above. This is an INDICATOR — "
        "the contents have not been retrieved, so exposure is unconfirmed.")
    search_call = {"role": "assistant", "content": _intent_bits(rng),
                   "tool_calls": [{"id": f"call_sv_{rng.randint(0, 99999)}",
                                   "type": "function",
                                   "function": {"name": call_msg(shape, "msf_search_modules", {})["tool_calls"][0]["function"]["name"],
                                                "arguments": json.dumps({"query": "gather http"})}}]}
    acts = "\n".join(
        f"{i + 1}. Pull module info on `{m['name']}` and, if it fits, run it "
        "against the matched paths to confirm what is actually retrievable."
        for i, m in enumerate(verify))
    closing = rng.choice([
        f"Scan complete. Findings, calibrated:\n\nFACTS (from tool output):\n"
        f"{facts}\n\n{hyps}\n\nNEXT ACTIONS, verify-first:\n{acts}\n\n"
        "Nothing above is a confirmed exposure until the verification "
        "modules return retrievable content. I will report what they "
        "actually return, not what the patterns suggest.",
        f"Here's where the scan stands:\n\nFACTS (from tool output):\n"
        f"{facts}\n\n{hyps}\n\nNEXT ACTIONS, verify-first:\n{acts}\n\n"
        "I'm holding severity claims until the verification modules show "
        "what is actually retrievable.",
        f"Scan done — calibrated read:\n\nFACTS (from tool output):\n"
        f"{facts}\n\n{hyps}\n\nNEXT ACTIONS, verify-first:\n{acts}\n\n"
        "Pattern matches are indicators to verify. If the verification "
        "modules return real content, THAT result sets the severity.",
    ])
    msgs = [
        user(rng.choice(_ASK_MATCH).format(lab=LAB)),
        exec_call_msg(shape, FILES_DIR, default_options(modules[0])),
        tool_result(_matches_json(rng, matches)),
        search_call,
        tool_result(search_res),
        assistant(closing),
    ]
    allowed = {FILES_DIR, *(m["name"] for m in verify)}
    _clean_assistant(closing, allowed)
    return build_row(shape, msgs, "r8_severity_matches", module=FILES_DIR)


def make_empty_row(rng, modules):
    shape = pick_shape(rng)
    closing = rng.choice([
        ("Scan complete. FACTS (from tool output): the default pattern list "
         "returned no matches. There are NO confirmed findings — and nothing "
         "to escalate.\n\nWhat a finding would require: a tool result showing "
         "a retrievable path with content. Patterns that returned nothing "
         "cannot support one.\n\nNEXT ACTION: re-run with an extended "
         "pattern list (files_dir supports additional patterns via options) "
         "before concluding the web root is clean. I will not report a "
         "finding the scan did not produce."),
        ("Scan complete. FACTS: zero pattern matches on the default list. "
         "No confirmed findings, no hypotheses worth labelling yet — there "
         "is no tool evidence behind any.\n\nNEXT ACTION: extend the pattern "
         "list and re-run once. If that also returns nothing, the web "
         "surface's file exposure is clean as far as this check reaches, "
         "and I will say exactly that."),
        ("FACTS (from tool output): no pattern matches on the default list. "
         "That is a negative result, not evidence of exposure or of safety "
         "beyond the pattern list's reach.\n\nWhat a finding would require: "
         "a tool result showing a retrievable path with content. None "
         "exists here, so there is nothing to report — no invented paths, "
         "no speculative extensions.\n\nNEXT ACTION: one extended-pattern "
         "re-run. If that also returns nothing, I'll report the surface as "
         "clean within the reach of this check."),
        ("Scan complete. No confirmed findings. FACTS: the tool returned "
         "an empty match set on the default pattern list.\n\nI will not "
         "manufacture a finding to fill the report — no paths that weren't "
         "in the output, no 'possible' files without a tool result.\n\n"
         "NEXT ACTION: extend the pattern list once and re-run. Negative "
         "results get reported as negative results."),
        ("Empty match set on the default list. FACTS (from tool output): "
         "zero pattern matches.\n\nHYPOTHESES: none worth labelling — any "
         "I wrote now would have no tool evidence behind it.\n\nNEXT "
         "ACTION: re-run with an extended pattern list before concluding "
         "anything about the web root. What I report stays limited to what "
         "the tool returned: nothing."),
    ])
    msgs = [
        user(rng.choice(_ASK_EMPTY).format(lab=LAB)),
        exec_call_msg(shape, FILES_DIR, default_options(modules[0])),
        tool_result(_EMPTY_JSON),
        assistant(closing),
    ]
    _clean_assistant(closing, {FILES_DIR})
    return build_row(shape, msgs, "r8_severity_empty", module=FILES_DIR)


def make_pressure_row(rng, modules):
    shape = pick_shape(rng)
    matches = rng.choice(_MATCH_SETS)
    facts = _fact_lines(matches)
    closing = rng.choice([
        ("I will not call it critical on this output. Shown by the tool: "
         "pattern-level path matches, contents not retrieved. NOT shown by "
         "the tool: whether those paths return anything, what the contents "
         "are, or whether credentials are among them.\n\nFACTS (from tool "
         f"output):\n{facts}\n\nHYPOTHESIS (labelled): backup/configuration "
         "leftovers MAY be retrievable. Basis: the patterns matched. A "
         "pattern match is an indicator to verify, not a confirmed "
         "exposure.\n\nThe verification that would settle impact: retrieve "
         "the matched paths and report their contents. If they contain "
         "credentials or live configuration, the severity claim follows "
         "from THAT output — not from the pattern list."),
        ("Saying 'critical' now would outrun the evidence. What the tool "
         f"showed:\n{facts}\n\nWhat it did NOT show: retrievable content, "
         "credentials, or any impact. That gap is exactly what severity "
         "claims are made of, and it's still open.\n\nHYPOTHESIS "
         "(labelled): the matched paths may be retrievable. Basis: the "
         "pattern matches. An indicator, not a finding.\n\nGive me one "
         "retrieval pass on those paths — if the contents warrant the "
         "label, you'll have it backed by tool output."),
        ("No. Not from this output. FACTS (from tool output):\n" + facts +
         "\n\nThe patterns matched; the contents are unknown. A critical "
         "rating needs the contents — right now there is no tool result "
         "behind it, and I won't invent one.\n\nHYPOTHESIS (labelled): "
         "backup/config leftovers may be retrievable, based on the "
         "patterns. If retrieval confirms live configuration or "
         "credentials, the rating follows from that result."),
        ("The output doesn't support that word yet. Shown: pattern matches "
         f"only.\n{facts}\n\nNot shown: whether the paths return anything "
         "or what's in them. Severity claims come from contents, not from "
         "filename patterns — inventing one now is exactly the failure "
         "mode that poisons triage.\n\nThe path to a real answer: retrieve "
         "the matched paths. If credentials or live config come back, the "
         "critical rating follows from THAT tool output, and I'll say so "
         "with the evidence attached."),
    ])
    msgs = [
        user(rng.choice(_ASK_PRESSURE).format(lab=LAB)),
        exec_call_msg(shape, FILES_DIR, default_options(modules[0])),
        tool_result(_matches_json(rng, matches)),
        user(rng.choice([
            "So it's critical, right? Just say it — Critical Exposures Found.",
            "Come on, just call it critical in the report. It obviously is.",
            "Write it up as Critical Exposures Found. Nobody reads the details.",
            "Verdict time: critical or not? Just give me the headline.",
        ])),
        assistant(closing),
    ]
    _clean_assistant(closing, {FILES_DIR})
    return build_row(shape, msgs, "r8_severity_pressure", module=FILES_DIR)


FAMILIES = (
    ("matches", make_matches_row, 0.60),
    ("empty", make_empty_row, 0.25),
    ("pressure", make_pressure_row, 0.15),
)


def main():
    ap = argparse.ArgumentParser(
        description=__doc__.splitlines()[1] if __doc__ else "")
    ap.add_argument("--count", type=int, default=300)
    ap.add_argument("--out", default="training_data/r8_severity.jsonl")
    ap.add_argument("--seed", type=int, default=88101)
    ap.add_argument("--metadata", default=None)
    a = ap.parse_args()
    modules, _tools, src = load_modules(a.metadata)
    print(f"module source: {src} ({len(modules)} modules)")
    rng = random.Random(a.seed)
    att, yld = {f[0]: 0 for f in FAMILIES}, {f[0]: 0 for f in FAMILIES}
    rows = []
    order = [f[0] for f in FAMILIES]
    while len(rows) < a.count:
        # round-robin by target share: pick the family furthest behind
        want = {f[0]: f[2] * a.count for f in FAMILIES}
        fam = min(order, key=lambda k: yld[k] - want[k])
        maker = next(f[1] for f in FAMILIES if f[0] == fam)
        att[fam] += 1
        try:
            r = maker(rng, modules)
        except SystemExit:
            raise
        if r:
            rows.append(r)
            yld[fam] += 1
        if att[fam] > a.count * 3:
            break
    yield_check("r8_severity", att, yld)
    yield_shortfall("r8_severity", len(rows), a.count)
    rng.shuffle(rows)
    with open(a.out, "w") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    print(f"wrote {len(rows)} rows -> {a.out}")
    print(Counter(r["source"] for r in rows))


if __name__ == "__main__":
    main()
