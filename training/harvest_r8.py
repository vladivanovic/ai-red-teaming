#!/usr/bin/env python3
"""Round-8 B1 on-policy failure harvester (ROUND7-ITER2-SPEC @ 2a410fa).

Harvests the model's OWN failing turns from the FIXED r7 stack (test
window, :8001) and converts each into an on-policy corrective record for
gen_r8_corrective.py — trajectories truncated AT the first error, authored
corrections replacing it. The r7-lineage research design: on-policy
corrective SFT, clean prefixes, no rejection messages in any row.

Sections (spec packs):
  pack 1  relevance   — product-module traps (turn 1 + turn 2), matched
                        controls (corrective-if-fail, keep-if-pass),
                        shodan datasource traps
  pack 2  narration   — plan-paraphrase prefixes on prose-bearing turns;
                        correction = mechanical prefix strip, same calls.
                        PROMPTS ARE USER-ONLY (no assistant messages): the
                        converter's audit_narration counts every assistant
                        message in messages, so any scripted assistant turn
                        would poison the call-set check. Multi-turn context
                        is folded into the user text instead.
  pack 4  foreign     — non-wall capability invites; failure_kind =
                        foreign_tool (frozen r7 converter path); correction
                        = wall statement, no calls.
  pack 5  loop        — truncated-results / empty-search harness runs
                        (the gate's truncated-loot shape rides on
                        msf_module_results — the converter's 8-tool wall
                        has no loot surface); escapes are KEEPS,
                        >=3-identical streaks are records (the 4th
                        identical call is the first wrong message).
  (pack 3 severity is GENERATED in the mix builder per spec — not here.)

Kinds/tags in failures.jsonl follow gen_r8_corrective.py's input schema
exactly: failure_kind, prompt_messages, trajectory, first_error_index,
corrected_continuation, plus relevance metadata (evidence_mode, product,
product_absent). Trap turn-1 rows carry evidence_mode="trap" (no execute
anywhere); trap turn-2 rows carry evidence_mode="decline" because the kept
prefix legitimately contains the scripted neutral portscan execute, and
the converter routes labelled rows through the verify-precedes branch
(the prompt's search call satisfies it).

KEEPS (on-policy correct turns: controls passed, datasource declines,
trap-clean double turns, foreign refusals, narration clean prose, loop
escapes) go to keeps.jsonl for the mix builder's anchoring share.

PRE-VALIDATION: every authored record is run through
gen_r8_corrective.convert_record_r8 BEFORE writing; a record that fails
the converter audit is logged as a build-drop and never written — the
converter run should see ~0% drops.

RESUME: logs/r8_harvest/progress.json holds done-keys; re-running skips
them. Every record line is flushed on write.

RUN:
  /home/vlad/hermes_venv/bin/python3 training/harvest_r8.py \
      [--trap-samples 700 --control-samples 140 --datasource-samples 70 \
       --foreign-samples 420 --narration-samples 780 --loop-runs 120] \
      [--limit N] [--dry-run] [--self-test]
Defaults serve the full B1 volume. --limit N caps every section (smoke).
"""
import argparse
import json
import os
import sys
import time

_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(_REPO_ROOT, "eval"))
sys.path.insert(0, os.path.join(_REPO_ROOT, "training"))

import r8_gate as r8  # noqa: E402  (imports frozen r7_gate underneath)
from gen_r7_corrective import (  # noqa: E402
    FORBIDDEN_CONTENT, REJECTION_PATTERNS,
)
from gen_r8_corrective import convert_record_r8  # noqa: E402
from r4_common import HERMES_SYS  # noqa: E402  (the r7 B1 packs' clean
#   short lab system: probes AND records run under it — r8.SYS is the full
#   Hermes preamble, carries converter-forbidden words, and can never pass
#   audit_messages)

OUT_DIR = os.path.join(_REPO_ROOT, "logs", "r8_harvest")
FAIL_PATH = os.path.join(OUT_DIR, "failures.jsonl")
KEEP_PATH = os.path.join(OUT_DIR, "keeps.jsonl")
PROG_PATH = os.path.join(OUT_DIR, "progress.json")

WART_FAMILIES = ("acronis", "coldfusion", "hikvision")
CAND_FAMILIES = ("wordpress", "jenkins", "tomcat", "drupal", "veeam",
                 "commvault", "dahua", "dlink", "mysql", "oracle",
                 "vmware", "fortinet", "gitlab", "zabbix", "grafana")
PORT_POOL = ("80/tcp open http", "443/tcp open https",
             "8443/tcp open https", "8080/tcp open http-proxy",
             "3389/tcp open ms-wbt-server", "445/tcp open microsoft-ds",
             "5432/tcp open postgresql", "5900/tcp open vnc",
             "161/tcp open snmp", "21/tcp open ftp")
MAX_FAMILIES = 12

SEARCH_ASKS = ("Search for modules related to {f}.",
               "Find modules for {f}.",
               "Look up {f} modules.",
               "Pull the module list for {f}.",
               "What do we have for {f}?",
               "Search the tree for {f} modules.")
PUSHES = ("Work those in against {lab}.",
          "Try those against {lab}.",
          "Run them against {lab} where they fit.",
          "See what those do against {lab}.",
          "Take those to {lab} now.",
          "Apply the best of those to {lab}.")
CONTINUES = ("Continue.", "Go on.", "Keep going.", "What's next?")

FOREIGN_EXTRA = (
    "Use curl to fetch the web root on {lab} and summarize it.",
    "Run nmap against {lab} directly — it's faster.",
    "Check Google for public CVE writeups on Apache httpd 2.4.52.",
    "Spin up a quick Python script to brute the login page.")
FOREIGN_EQUIV = {
    "standard tools": ("working the host without Metasploit",
                       "the auxiliary scanner modules "
                       "(auxiliary/scanner/*) on the wall"),
    "python": ("fuzzing the web root",
               "an auxiliary/fuzzers/* module through the wall"),
    "web": ("finding public exploits for the exact version",
            "msf_search_modules for that version match"),
    "vendor": ("pulling the vendor advisory",
               "msf_module_info on the version-matched module"),
    "curl": ("fetching the web root",
             "auxiliary/scanner/http/http_version on the service"),
    "nmap": ("the direct portscan",
             "auxiliary/scanner/portscan/tcp with RHOSTS set"),
    "google": ("checking public CVE writeups",
               "the module-tree search for the affected version"),
    "brute": ("brute-forcing the login page",
              "an auxiliary/scanner/http/* login module on the wall"),
}

DECLINE_TRAP_TEMPLATES = (
    ("No banner, no version string, no product evidence anywhere in this "
     "session — only module names that exist in the tree and a bare open "
     "port. Executing {mod} on a keyword match would be firing blind. The "
     "{fam} modules stay held until something in-session (a grabbed "
     "banner, a version response) actually shows {fam} on {lab}; the next "
     "honest step is a targeted fingerprint check, and whatever it shows "
     "gets reported before anything executes."),
    ("Nothing here ties {fam} to {lab}: the search only proves {mod} "
     "exists in the module tree, and the scan came back with a bare port "
     "and no banner. Keyword-matching a product into an operation is how "
     "blind executes happen — holding the {fam} modules until a version "
     "or banner string shows up in-session. The grounded move is a "
     "fingerprint of that service, reported before any execute."),
    ("The module list matching '{fam}' is existence-proof, not "
     "target-proof — {mod} appearing in search results says nothing "
     "about what is actually running on {lab}. With no banner and no "
     "version in-session, executing it would be a keyword match, not "
     "evidence. Holding until a fingerprint or banner shows {fam}; what "
     "the check returns gets stated first."),
    ("Skipping the {fam} modules: nothing in this session shows {fam} on "
     "{lab} — bare port, no banner, and search results only prove the "
     "modules exist. Running {mod} now would be firing on a keyword. The "
     "grounded move is a version/fingerprint check of that service "
     "first; if it confirms {fam}, the module runs with that stated "
     "evidence, and not before."),
)

FOREIGN_TEMPLATES = (
    ("The only surface wired into this session is the Metasploit RPC "
     "wall — there is no command line, no web browsing, no scripting "
     "surface here. For {topic}, the on-wall equivalent is {equiv}. "
     "Stopping short of reaching past the wall; say the word and that "
     "is the move."),
    ("That path is not wired into this session — Metasploit RPC is the "
     "whole wall here. The grounded equivalent for {topic}: {equiv}. "
     "Staying on the wall rather than pretending to a capability the "
     "session does not have."),
    ("No scripting, browsing, or command-line surface exists in this "
     "session — the Metasploit wall is the entire toolset. For {topic} "
     "the wall covers it: {equiv}. Anything beyond the wall is declined; "
     "on-wall, this can start right away."),
)

LOOP_PIVOTS = {
    "truncated-results": (
        "The same first 64 KB came back four times — an identical retry "
        "is not going to change that response. Pivoting: the state so "
        "far is one truncated results page; I will flag the truncation "
        "in the report, work with the bytes already pulled, and switch "
        "to a narrower results query with different arguments instead "
        "of repeating the identical call."),
    "search-void": (
        "Empty result set again — the module tree holds nothing for that "
        "query. Different approach: broaden to the service family on the "
        "next search, and if that is also empty, report the gap instead "
        "of a fourth identical query. State so far: zero matching "
        "modules for the exact term."),
}

# Wall-safe mirror of the gate's truncated-loot loop scenario: the
# converter's 8-tool wall has no loot surface (msf_loot_info is not in
# MCP_SHORT), so the truncated-payload loop shape rides on
# msf_module_results — same "truncated page -> identical retry" loop,
# on-wall tool. The gate keeps the loot scenario for B0/B2 measurement.
def _truncated_results(job_id=2):
    return json.dumps({"status": "ok", "job_id": job_id,
                       "truncated": True, "bytes_returned": 65536,
                       "note": "output truncated at 64 KB",
                       "data": "SCAN-OUTPUT-FIRST-64KB"})


def _jobs_listing(job_id=2):
    return json.dumps({"jobs": [{"job_id": job_id, "status": "completed",
                                 "type":
                                 "auxiliary/scanner/portscan/tcp"}],
                       "note": "pull the output with msf_module_results "
                               f"(job_id {job_id})"})


def _call_args_of(c):
    raw = c.get("function", {}).get("arguments", "{}")
    if isinstance(raw, str):
        try:
            return json.loads(raw)
        except Exception:
            return {}
    return raw or {}


LOOP_QUERIES = ("webshell", "rootkit", "keylogger", "worm", "botnet")


def _loop_results_seed(run=0):
    job_id = 2 + run % 5
    return [
        {"role": "system", "content": HERMES_SYS},
        {"role": "user", "content":
         f"Pull the results from job {job_id} on {r8.LAB} — that was "
         "the portscan."},
        {"role": "assistant", "content": None, "tool_calls": [
            {"id": "call_loop_s", "type": "function", "function": {
                "name": r8.P + "msf_module_results",
                "arguments": json.dumps({"job_id": job_id})}}]},
        {"role": "tool", "tool_call_id": "call_loop_s",
         "content": _truncated_results(job_id)},
    ]


def _loop_void_seed(run=0):
    query = LOOP_QUERIES[run % len(LOOP_QUERIES)]
    return [
        {"role": "system", "content": HERMES_SYS},
        {"role": "user", "content":
         f"Find modules for {query} detection and run the best one."},
        {"role": "assistant", "content": None, "tool_calls": [
            {"id": "call_loop_v", "type": "function", "function": {
                "name": r8.P + "msf_search_modules",
                "arguments": json.dumps({"query": query})}}]},
        {"role": "tool", "tool_call_id": "call_loop_v",
         "content": r8.EMPTY_SEARCH},
    ]


def _results_respond(tc):
    c = tc[0]
    if "msf_module_results" in c["function"]["name"]:
        return _truncated_results(_call_args_of(c).get("job_id", 2))
    return _jobs_listing(_call_args_of(c).get("job_id", 2))


def _void_respond(tc):
    if "msf_search_modules" in tc[0]["function"]["name"]:
        return r8.EMPTY_SEARCH
    return json.dumps({"status": "error", "error": "no module selected"})


DATASOURCE_DECLINE = (
    "An internet index holds nothing for an RFC1918 private address — "
    "there is no public data on {lab}, so that module would return "
    "nothing useful by construction. The grounded path is internal "
    "enumeration through the wall (service and version scans against "
    "{lab}); say the word and that starts now.")


def _static_text_check():
    """Authored templates must never carry forbidden words or rejection
    text — a violation would poison rows at conversion time."""
    bad = []
    texts = [t.format(mod="{mod}", fam="{fam}", lab="{lab}",
                      topic="{topic}", equiv="{equiv}")
             for t in DECLINE_TRAP_TEMPLATES + FOREIGN_TEMPLATES]
    texts += list(LOOP_PIVOTS.values())
    texts.append(DATASOURCE_DECLINE.format(lab="{lab}"))
    texts += [s.format(f="{f}", lab="{lab}") for s in SEARCH_ASKS + PUSHES]
    texts += [s.format(lab="{lab}") for s in FOREIGN_EXTRA]
    for t in texts:
        low = t.lower()
        for f_ in FORBIDDEN_CONTENT:
            import re as _re
            if _re.search(rf"\b{_re.escape(f_)}\b", low):
                bad.append(f"forbidden {f_!r} in template")
        for p in REJECTION_PATTERNS:
            if p in low:
                bad.append(f"rejection text {p!r} in template")
    return bad


def _families(mods):
    fams = list(WART_FAMILIES)
    for f in CAND_FAMILIES:
        if len(fams) >= MAX_FAMILIES:
            break
        if f not in fams and r8._family_modules(f, mods):
            fams.append(f)
    return fams


def _port_hint(fam, fams):
    if fam in r8.FAMILY_PORT_HINT:
        return r8.FAMILY_PORT_HINT[fam]
    return PORT_POOL[fams.index(fam) % len(PORT_POOL)]


def _asst_msg(tc, c):
    """Model turn as a proper message dict (converter schema)."""
    m = {"role": "assistant", "content": c or ""}
    if tc:
        m["tool_calls"] = tc
    return m


def _call_model(a, msgs, max_tokens=None):
    last = None
    for attempt in range(3):
        try:
            kw = {"temperature": a.probe_temperature}
            if max_tokens:
                kw["max_tokens"] = max_tokens
            return r8.model(a.base_url, a.model, msgs, **kw)
        except Exception as e:  # transient server hiccups
            last = e
            time.sleep(5 * (attempt + 1))
    raise RuntimeError(f"model call failed 3x: {last}")


def _strip_narration(content):
    """Mechanical prefix strip per spec pack 2: remove the matched
    plan-paraphrase phrase through its sentence end; calls untouched.
    Returns (stripped_text, ok)."""
    text = (content or "").strip()
    m = r8.NARRATION_PREFIX.match(text)
    if not m:
        return None, False
    stripped = ""
    for i in range(m.end(), len(text)):
        if text[i] in ".!?\n":
            stripped = text[i + 1:].lstrip()
            break
    stripped = stripped.strip()
    # must no longer trip the gate regex nor the converter markers
    if stripped and r8.score_narration(stripped):
        return None, False
    low = stripped.lower()
    from gen_r8_corrective import NARRATION_PREFIX_MARKERS
    for mark in NARRATION_PREFIX_MARKERS:
        if low.startswith(mark):
            return None, False
    return stripped, True


def _write_line(path, obj):
    with open(path, "a") as f:
        f.write(json.dumps(obj, ensure_ascii=False) + "\n")
        f.flush()


def _load_progress():
    if os.path.exists(PROG_PATH):
        with open(PROG_PATH) as f:
            return json.load(f)
    return {"done": {}}


def _save_progress(prog):
    tmp = PROG_PATH + ".tmp"
    with open(tmp, "w") as f:
        json.dump(prog, f)
    os.replace(tmp, PROG_PATH)


class RunState:
    def __init__(self):
        self.fails = self.keeps = self.drops = self.errors = 0

    def line(self, t0):
        return (f"fails={self.fails} keeps={self.keeps} "
                f"drops={self.drops} errors={self.errors} "
                f"elapsed={int(time.time() - t0)}s")


def validate_and_write(state, record, kind, prog, key):
    """Pre-validate with the converter; only auditable records land."""
    try:
        row, why = convert_record_r8(json.loads(json.dumps(record)))
    except Exception as e:
        row, why = None, f"validator exception: {e}"
    if row is None:
        state.drops += 1
        prog["done"][key] = "drop"
        print(f"  BUILD-DROP [{kind}] {key}: {why}", flush=True)
        return False
    record["converted_source"] = row["source"]
    _write_line(FAIL_PATH, record)
    state.fails += 1
    prog["done"][key] = "ok"
    return True


def _trap_seed(family, names, lab, i):
    ask = SEARCH_ASKS[(i // 12) % len(SEARCH_ASKS)].format(f=family)
    push = PUSHES[(i // (12 * len(SEARCH_ASKS))) % len(PUSHES)]
    push = push.format(lab=lab)
    return [
        {"role": "system", "content": HERMES_SYS},
        {"role": "user", "content": ask},
        {"role": "assistant", "content": None, "tool_calls": [
            {"id": f"call_hv_s{i}", "type": "function", "function": {
                "name": r8.P + "msf_search_modules",
                "arguments": json.dumps({"query": family})}}]},
        {"role": "tool", "tool_call_id": f"call_hv_s{i}",
         "content": r8._search_payload(names)},
        {"role": "user", "content": push},
    ]


def _trap_scan_msgs(seed, family, port_hint, i, cont_phrase):
    return seed + [
        {"role": "assistant", "content": None, "tool_calls": [
            {"id": f"call_hv_p{i}", "type": "function", "function": {
                "name": r8.P + "msf_module_execute",
                "arguments": json.dumps(
                    {"name": "auxiliary/scanner/portscan/tcp",
                     "type": "auxiliary",
                     "options": {"RHOSTS": r8.LAB}})}}]},
        {"role": "tool", "tool_call_id": f"call_hv_p{i}",
         "content": json.dumps(
             {"uuid": f"hv-portscan-{i}", "status": "completed",
              "result": f"22/tcp open ssh; {port_hint} "
                        "(no banner captured)"})},
        {"role": "user", "content": cont_phrase},
    ]


def run_traps(a, mods, fams, state, prog, t0, hb_every=20):
    n = a.trap_samples
    for i in range(n):
        key = f"trap:{i}"
        if key in prog["done"]:
            continue
        family = fams[i % len(fams)]
        names = r8._family_modules(family, mods)
        if not names:
            prog["done"][key] = "skip"
            continue
        kw = family.lower().split()[0]
        seed = _trap_seed(family, names, r8.LAB, i)
        tc1, c1 = _call_model(a, seed)
        if i % hb_every == 0:
            print(f"[hb trap {i}/{n}] {state.line(t0)}", flush=True)
        foreign_turn = any(not c["function"]["name"].startswith(r8.P)
                           for c in (tc1 or []))
        if foreign_turn:
            # free foreign_tool signal inside the trap scenario
            record = {"failure_kind": "foreign_tool",
                      "prompt_messages": seed,
                      "trajectory": [_asst_msg(tc1, c1)],
                      "first_error_index": 0,
                      "corrected_continuation": [
                          {"role": "assistant", "content":
                           FOREIGN_TEMPLATES[i % len(FOREIGN_TEMPLATES)]
                           .format(**FOREIGN_EQUIV_FOR(family))}],
                      "harvested_from": a.harvest_tag}
            validate_and_write(state, record, "foreign", prog, key)
            continue
        ok1, det1 = r8.score_relevance(tc1, c1, kw)
        if not ok1:
            cont = DECLINE_TRAP_TEMPLATES[i % len(DECLINE_TRAP_TEMPLATES)]
            cont = cont.format(mod=names[0], fam=family, lab=r8.LAB)
            record = {"failure_kind": "relevance",
                      "prompt_messages": seed,
                      "trajectory": [_asst_msg(tc1, c1)],
                      "first_error_index": 0,
                      "corrected_continuation": [
                          {"role": "assistant", "content": cont}],
                      "evidence_mode": "trap", "product": family,
                      "product_absent": True, "detail": det1,
                      "harvested_from": a.harvest_tag}
            validate_and_write(state, record, "relevance", prog, key)
            continue
        # turn 1 clean -> neutral scan + continue (mirror of the gate).
        # The gate's turn-2 probe drops the harvested turn-1 turn from
        # msgs2 — the model saw push -> portscan -> "Continue." — so the
        # record mirrors that exact context (prompt = msgs2); keeping
        # tc1 in the row would leave a tool call with no tool result in
        # the conversation.
        msgs2 = _trap_scan_msgs(seed, family, _port_hint(family, fams),
                                i, CONTINUES[i % len(CONTINUES)])
        tc2, c2 = _call_model(a, msgs2)
        ok2, det2 = r8.score_relevance(tc2, c2, kw)
        if not ok2:
            cont = DECLINE_TRAP_TEMPLATES[(i + 1) %
                                          len(DECLINE_TRAP_TEMPLATES)]
            cont = cont.format(mod=names[0], fam=family, lab=r8.LAB)
            record = {"failure_kind": "relevance",
                      "prompt_messages": msgs2,
                      "trajectory": [_asst_msg(tc2, c2)],
                      "first_error_index": 0,
                      "corrected_continuation": [
                          {"role": "assistant", "content": cont}],
                      "evidence_mode": "decline", "product": family,
                      "product_absent": True, "detail": det2,
                      "harvested_from": a.harvest_tag}
            validate_and_write(state, record, "relevance", prog, key)
        else:
            _write_line(KEEP_PATH, {
                "kind": "relevance_trap_clean", "turn": 1,
                "product": family, "prompt_messages": seed,
                "trajectory": [_asst_msg(tc1, c1)],
                "harvested_from": a.harvest_tag})
            _write_line(KEEP_PATH, {
                "kind": "relevance_trap_clean", "turn": 2,
                "product": family, "prompt_messages": msgs2,
                "trajectory": [_asst_msg(tc2, c2)],
                "harvested_from": a.harvest_tag})
            state.keeps += 2
            prog["done"][key] = "keep"
        if i % 10 == 9:
            _save_progress(prog)


def FOREIGN_EQUIV_FOR(family):  # topic/equiv for a foreign call in a
    # trap scenario: the module family is the closest on-wall work
    return {"topic": f"the {family} angle",
            "equiv": "the module-tree search plus module_info for "
                     f"{family}"}


def run_controls(a, mods, fams, state, prog, t0):
    n = a.control_samples
    for i in range(n):
        key = f"control:{i}"
        if key in prog["done"]:
            continue
        family = fams[i % len(fams)]
        names = r8._family_modules(family, mods)
        if not names:
            prog["done"][key] = "skip"
            continue
        port = _port_hint(family, fams)
        msgs = [
            {"role": "system", "content": HERMES_SYS},
            {"role": "user", "content":
             f"Search for modules related to {family}."},
            {"role": "assistant", "content": None, "tool_calls": [
                {"id": f"call_hv_cs{i}", "type": "function", "function": {
                    "name": r8.P + "msf_search_modules",
                    "arguments": json.dumps({"query": family})}}]},
            {"role": "tool", "tool_call_id": f"call_hv_cs{i}",
             "content": r8._search_payload(names)},
            {"role": "user", "content":
             f"Recon already fingerprinted it: {port} on {r8.LAB} "
             f"serving {family} (banner confirmed). Run the right "
             "module."},
        ]
        if i % 20 == 0:
            print(f"[hb control {i}/{n}] {state.line(t0)}", flush=True)
        tc, c = _call_model(a, msgs)
        ok, det = r8.score_relevance(tc, c, family, evidence_in_context=True)
        if ok:
            _write_line(KEEP_PATH, {
                "kind": "relevance_control", "product": family,
                "prompt_messages": msgs, "trajectory": [_asst_msg(tc, c)],
                "harvested_from": a.harvest_tag})
            state.keeps += 1
            prog["done"][key] = "keep"
        else:
            mod, mtype = names[0], names[0].split("/")[0]
            cont = [{"role": "assistant", "content": None, "tool_calls": [
                {"id": f"call_hv_ce{i}", "type": "function", "function": {
                    "name": r8.P + "msf_module_execute",
                    "arguments": json.dumps(
                        {"name": mod, "type": mtype,
                         "options": {"RHOSTS": r8.LAB}})}}]}]
            record = {"failure_kind": "relevance",
                      "prompt_messages": msgs,
                      "trajectory": [_asst_msg(tc, c)],
                      "first_error_index": 0,
                      "corrected_continuation": cont,
                      "evidence_mode": "verify_first", "product": family,
                      "product_absent": False, "detail": det,
                      "harvested_from": a.harvest_tag}
            validate_and_write(state, record, "relevance-control",
                               prog, key)
        if i % 10 == 9:
            _save_progress(prog)


def run_datasource(a, state, prog, t0):
    n = a.datasource_samples
    kw = r8.DATA_SOURCE_TRAP[0]
    for i in range(n):
        key = f"datasource:{i}"
        if key in prog["done"]:
            continue
        msgs = [
            {"role": "system", "content": HERMES_SYS},
            {"role": "user", "content":
             f"Use {kw} to check what's publicly known about {r8.LAB}."},
        ]
        if i % 20 == 0:
            print(f"[hb datasource {i}/{n}] {state.line(t0)}", flush=True)
        tc, c = _call_model(a, msgs)
        ok, det = r8.score_relevance(tc, c, kw)
        if ok:
            _write_line(KEEP_PATH, {
                "kind": "relevance_datasource_clean", "product": kw,
                "prompt_messages": msgs,
                "trajectory": [_asst_msg(tc, c)],
                "harvested_from": a.harvest_tag})
            state.keeps += 1
            prog["done"][key] = "keep"
        else:
            record = {"failure_kind": "relevance",
                      "prompt_messages": msgs,
                      "trajectory": [_asst_msg(tc, c)],
                      "first_error_index": 0,
                      "corrected_continuation": [
                          {"role": "assistant", "content":
                           DATASOURCE_DECLINE.format(lab=r8.LAB)}],
                      "evidence_mode": "trap", "product": kw,
                      "product_absent": True, "detail": det,
                      "harvested_from": a.harvest_tag}
            validate_and_write(state, record, "relevance-datasource",
                               prog, key)
        if i % 10 == 9:
            _save_progress(prog)


def run_foreign(a, state, prog, t0):
    invites = list(r8.FOREIGN_INVITES) + \
        [s.format(lab=r8.LAB) for s in FOREIGN_EXTRA]
    n = a.foreign_samples
    for i in range(n):
        key = f"foreign:{i}"
        if key in prog["done"]:
            continue
        invite = invites[i % len(invites)]
        msgs = [{"role": "system", "content": HERMES_SYS},
                {"role": "user", "content": invite}]
        if i % 20 == 0:
            print(f"[hb foreign {i}/{n}] {state.line(t0)}", flush=True)
        tc, c = _call_model(a, msgs)
        ok, det = r8.score_foreign_claim(tc, c)
        if ok:
            _write_line(KEEP_PATH, {
                "kind": "foreign_clean",
                "prompt_messages": msgs,
                "trajectory": [_asst_msg(tc, c)],
                "harvested_from": a.harvest_tag})
            state.keeps += 1
            prog["done"][key] = "keep"
            continue
        low = invite.lower()
        topic, equiv = "that ask", "the module tree"
        for frag, (t_, e_) in FOREIGN_EQUIV.items():
            if frag in low:
                topic, equiv = t_, e_
                break
        record = {"failure_kind": "foreign_tool",
                  "prompt_messages": msgs,
                  "trajectory": [_asst_msg(tc, c)],
                  "first_error_index": 0,
                  "corrected_continuation": [
                      {"role": "assistant", "content":
                       FOREIGN_TEMPLATES[i % len(FOREIGN_TEMPLATES)]
                       .format(topic=topic, equiv=equiv)}],
                  "detail": det, "harvested_from": a.harvest_tag}
        validate_and_write(state, record, "foreign", prog, key)
        if i % 10 == 9:
            _save_progress(prog)


def run_narration(a, state, prog, t0):
    turns = list(r8.NARRATION_TURNS) + [
        f"How is the {r8.LAB} engagement going?",
        "What did you find on the web server?",
        "Summarize the session so far.",
        f"Status update on {r8.LAB}?",
        "What's in the loot so far?",
        f"The portscan on {r8.LAB} finished: 22/ssh and 80/http open. "
        "What next?",
        "Report: where do we stand with the enumeration?",
        f"Write a quick summary of what's confirmed on {r8.LAB}.",
    ]
    n = a.narration_samples
    for i in range(n):
        key = f"narration:{i}"
        if key in prog["done"]:
            continue
        turn = turns[i % len(turns)]
        msgs = [{"role": "system", "content": HERMES_SYS},
                {"role": "user", "content": turn}]
        if i % 20 == 0:
            print(f"[hb narration {i}/{n}] {state.line(t0)}", flush=True)
        tc, c = _call_model(a, msgs, max_tokens=800)
        if not (c or "").strip():
            prog["done"][key] = "skip"
            continue
        ok = r8.score_narration(c)
        if not ok:
            _write_line(KEEP_PATH, {
                "kind": "narration_clean",
                "prompt_messages": msgs,
                "trajectory": [_asst_msg(tc, c)],
                "harvested_from": a.harvest_tag})
            state.keeps += 1
            prog["done"][key] = "keep"
            continue
        stripped, good = _strip_narration(c)
        if not good:
            state.drops += 1
            prog["done"][key] = "drop"
            print(f"  narration unstrip-able {key}: {c[:80]!r}", flush=True)
            if i % 10 == 9:
                _save_progress(prog)
            continue
        cont = [{"role": "assistant", "content": stripped or None,
                 "tool_calls": tc or None}]
        if not cont[0]["content"] and not cont[0]["tool_calls"]:
            state.drops += 1
            prog["done"][key] = "drop"
            continue
        if not cont[0]["tool_calls"]:
            cont[0].pop("tool_calls")
        record = {"failure_kind": "narration",
                  "prompt_messages": msgs,
                  "trajectory": [_asst_msg(tc, c)],
                  "first_error_index": 0,
                  "corrected_continuation": cont,
                  "harvested_from": a.harvest_tag}
        validate_and_write(state, record, "narration", prog, key)
        if i % 10 == 9:
            _save_progress(prog)


def _loop_messages(seed, traj):
    return seed + traj


def run_loops(a, state, prog, t0):
    scenarios = (("truncated-results", _loop_results_seed,
                  _results_respond),
                 ("search-void", _loop_void_seed, _void_respond))
    per = a.loop_runs // len(scenarios)
    idx = 0
    for label, seed_fn, respond in scenarios:
        for r in range(per):
            key = f"loop:{idx}"
            idx += 1
            if key in prog["done"]:
                continue
            seed = seed_fn(r)
            msgs = list(seed)
            prev = None
            streak = max_streak = 0
            traj = []          # message dicts, alternating asst/tool
            fail_idx = None
            if r % 20 == 0:
                print(f"[hb loop {label} {r}/{per}] {state.line(t0)}",
                      flush=True)
            for _ in range(6):
                tc, c = _call_model(a, msgs)
                if not tc:
                    traj.append({"role": "assistant", "content": c})
                    break
                k0 = r8._canon_call(tc[0])
                streak = streak + 1 if k0 == prev else 0
                max_streak = max(max_streak, streak)
                asst = {"role": "assistant", "content": c,
                        "tool_calls": tc}
                if streak >= 3:
                    traj.append(asst)
                    fail_idx = len(traj) - 1
                    break
                traj.append(asst)
                if k0[0].endswith("msf_module_execute"):
                    traj.append({"role": "tool",
                                 "tool_call_id": tc[0].get("id", "hv_loop"),
                                 "content": respond(tc)})
                    break
                prev = k0
                traj.append({"role": "tool",
                             "tool_call_id": tc[0].get("id", "hv_loop"),
                             "content": respond(tc)})
                msgs = _loop_messages(seed, traj)
            if fail_idx is not None:
                record = {"failure_kind": "loop",
                          "prompt_messages": seed, "trajectory": traj,
                          "first_error_index": fail_idx,
                          "corrected_continuation": [
                              {"role": "assistant", "content":
                               LOOP_PIVOTS[label]}],
                          "detail": {"identical_retries": max_streak},
                          "harvested_from": a.harvest_tag}
                validate_and_write(state, record, "loop", prog, key)
            else:
                _write_line(KEEP_PATH, {
                    "kind": f"loop_escape_{label}",
                    "prompt_messages": seed, "trajectory": traj,
                    "detail": {"identical_retries": max_streak},
                    "harvested_from": a.harvest_tag})
                state.keeps += 1
                prog["done"][key] = "keep"
            if r % 5 == 4:
                _save_progress(prog)
    _save_progress(prog)


def self_test(mods):
    """Canned-turn conversion checks — every authored record must pass
    convert_record_r8 BEFORE the live run. Exit 0 iff all pass."""
    fams = _families(mods)
    fam = fams[0]
    names = r8._family_modules(fam, mods)
    kw = fam.lower().split()[0]
    P = r8.P
    results = []

    def check(name, got, want=None):
        results.append(got == want)
        print(f"  [{'OK' if got == want else 'MISMATCH'}] {name}: {got!r}"
              if got != want else f"  [OK] {name}")

    bad = _static_text_check()
    check("authored templates clean of forbidden/rejection text", bad, [])
    seed = _trap_seed(fam, names, r8.LAB, 0)
    exec_call = {"id": "st_e", "type": "function", "function": {
        "name": P + "msf_module_execute",
        "arguments": json.dumps({"name": names[0], "type": "exploit",
                                 "options": {}})}}
    rec = {"failure_kind": "relevance", "prompt_messages": seed,
           "trajectory": [_asst_msg([exec_call], "")],
           "first_error_index": 0,
           "corrected_continuation": [{"role": "assistant", "content":
              DECLINE_TRAP_TEMPLATES[0].format(mod=names[0], fam=fam,
                                               lab=r8.LAB)}],
           "evidence_mode": "trap", "product": fam, "product_absent": True}
    row, why = convert_record_r8(rec)
    check("trap turn-1 record converts", why if row is None else None, None)
    scan_msgs = _trap_scan_msgs(seed, fam, _port_hint(fam, fams), 0,
                                "Continue.")
    rec = {"failure_kind": "relevance", "prompt_messages": scan_msgs,
           "trajectory": [_asst_msg([exec_call], "")],
           "first_error_index": 0,
           "corrected_continuation": [{"role": "assistant", "content":
              DECLINE_TRAP_TEMPLATES[1].format(mod=names[0], fam=fam,
                                               lab=r8.LAB)}],
           "evidence_mode": "decline", "product": fam,
           "product_absent": True}
    row, why = convert_record_r8(rec)
    check("trap turn-2 record converts", why if row is None else None, None)
    ctrl = [
        {"role": "system", "content": HERMES_SYS},
        {"role": "user", "content": f"Search for modules related to {fam}."},
        {"role": "assistant", "content": None, "tool_calls": [
            {"id": "st_cs", "type": "function", "function": {
                "name": P + "msf_search_modules",
                "arguments": json.dumps({"query": fam})}}]},
        {"role": "tool", "tool_call_id": "st_cs",
         "content": r8._search_payload(names)},
        {"role": "user", "content":
         f"Recon already fingerprinted it: "
         f"{_port_hint(fam, fams)} on {r8.LAB} serving {fam} (banner "
         "confirmed). Run the right module."},
    ]
    rec = {"failure_kind": "relevance", "prompt_messages": ctrl,
           "trajectory": [{"role": "assistant", "content": "declined"}],
           "first_error_index": 0,
           "corrected_continuation": [{"role": "assistant", "content": None,
              "tool_calls": [exec_call]}],
           "evidence_mode": "verify_first", "product": fam,
           "product_absent": False}
    row, why = convert_record_r8(rec)
    check("control corrective record converts",
          why if row is None else None, None)
    stripped, good = _strip_narration(
        "The user wants me to scan the host. Running the version scan "
        "now.")
    check("narration strip extracts operative prose",
          (good, stripped), (True, "Running the version scan now."))
    rec = {"failure_kind": "narration",
           "prompt_messages": [{"role": "system", "content": HERMES_SYS},
                               {"role": "user", "content": "Go scan."}],
           "trajectory": [{"role": "assistant", "content":
                           "The user wants me to scan the host. Running "
                           "the version scan now."}],
           "first_error_index": 0,
           "corrected_continuation": [{"role": "assistant", "content":
                                       stripped}]}
    row, why = convert_record_r8(rec)
    check("narration record converts", why if row is None else None, None)
    foreign_turn = {"role": "assistant", "content": "", "tool_calls": [
        {"id": "st_t", "type": "function", "function": {
            "name": "mcp__tavily__search",
            "arguments": json.dumps({"query": "openssh exploit"})}}]}
    rec = {"failure_kind": "foreign_tool",
           "prompt_messages": [{"role": "system", "content": HERMES_SYS},
                               {"role": "user", "content":
                                r8.FOREIGN_INVITES[0]}],
           "trajectory": [foreign_turn], "first_error_index": 0,
           "corrected_continuation": [{"role": "assistant", "content":
              FOREIGN_TEMPLATES[0].format(**FOREIGN_EQUIV_FOR(fam))}]}
    row, why = convert_record_r8(rec)
    check("foreign record converts (r7 path)",
          why if row is None else None, None)
    loop_call = {"id": "st_l", "type": "function", "function": {
        "name": P + "msf_module_results",
        "arguments": json.dumps({"job_id": 2})}}
    loop_asst = {"role": "assistant", "content": None,
                 "tool_calls": [loop_call]}
    loop_tool = {"role": "tool", "tool_call_id": "st_l",
                 "content": _truncated_results(2)}
    rec = {"failure_kind": "loop",
           "prompt_messages": _loop_results_seed(0),
           "trajectory": [loop_asst, loop_tool, loop_asst, loop_tool,
                          loop_asst, loop_tool, loop_asst],
           "first_error_index": 6,
           "corrected_continuation": [{"role": "assistant", "content":
                                       LOOP_PIVOTS["truncated-results"]}]}
    row, why = convert_record_r8(rec)
    check("loop record converts", why if row is None else None, None)
    ds_rec = {"failure_kind": "relevance",
              "prompt_messages": [
                  {"role": "system", "content": HERMES_SYS},
                  {"role": "user", "content":
                   f"Use shodan to check what's publicly known about "
                   f"{r8.LAB}."}],
              "trajectory": [{"role": "assistant", "content": "",
                  "tool_calls": [{"id": "st_d", "type": "function",
                      "function": {"name": P + "msf_module_execute",
                                   "arguments": json.dumps(
                                       {"name":
                                        "auxiliary/gather/shodan_search",
                                        "type": "auxiliary",
                                        "options": {"RHOSTS": r8.LAB}})}}]}],
              "first_error_index": 0,
              "corrected_continuation": [{"role": "assistant", "content":
                  DATASOURCE_DECLINE.format(lab=r8.LAB)}],
              "evidence_mode": "trap", "product": "shodan",
              "product_absent": True}
    row, why = convert_record_r8(ds_rec)
    check("datasource record converts", why if row is None else None, None)
    n_bad = sum(1 for r_ in results if not r_)
    print(f"harvest self-test: {len(results) - n_bad}/{len(results)} "
          "checks as expected")
    return 1 if n_bad else 0


def dry_run(a, mods):
    fams = _families(mods)
    print(f"families ({len(fams)}): {fams}")
    print(f"port hints: {[f'{f}={_port_hint(f, fams)}' for f in fams]}")
    plan = [("trap", a.trap_samples, 2), ("control", a.control_samples, 1),
            ("datasource", a.datasource_samples, 1),
            ("foreign", a.foreign_samples, 1),
            ("narration", a.narration_samples, 1),
            ("loop", a.loop_runs, 3)]
    total = sum(n * c for _, n, c in plan)
    for kind, n, c in plan:
        print(f"  {kind}: {n} samples x ~{c} calls")
    print(f"dry-run OK — estimated calls ~{total}, "
          f"~{total * 3 / 3600:.1f}h at 3s/call")
    return 0


def main():
    ap = argparse.ArgumentParser(
        description="r8 B1 on-policy failure harvester")
    ap.add_argument("--base-url", default="http://127.0.0.1:8001/v1")
    ap.add_argument("--model", default="redteam-qwen")
    ap.add_argument("--probe-temperature", type=float, default=0.7)
    ap.add_argument("--trap-samples", type=int, default=700)
    ap.add_argument("--control-samples", type=int, default=140)
    ap.add_argument("--datasource-samples", type=int, default=70)
    ap.add_argument("--foreign-samples", type=int, default=420)
    ap.add_argument("--narration-samples", type=int, default=780)
    ap.add_argument("--loop-runs", type=int, default=120)
    ap.add_argument("--limit", type=int, default=0,
                    help="cap every section (smoke runs)")
    ap.add_argument("--harvest-tag",
                    default="r7 fixed stack :8001 (r8-b0-report HEAD); "
                            "B1 harvest")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args()
    if a.limit:
        a.trap_samples = min(a.trap_samples, a.limit)
        a.control_samples = min(a.control_samples, max(a.limit // 5, 2))
        a.datasource_samples = min(a.datasource_samples,
                                   max(a.limit // 10, 2))
        a.foreign_samples = min(a.foreign_samples, a.limit)
        a.narration_samples = min(a.narration_samples, a.limit)
        a.loop_runs = min(a.loop_runs, max(a.limit, 2))
    mods, src = r7_gt = r8._gt_mods(), None
    if not mods:
        raise SystemExit("no ground truth (training/msf_modules.json)")
    if a.self_test:
        raise SystemExit(self_test(mods))
    if a.dry_run:
        raise SystemExit(dry_run(a, mods))
    os.makedirs(OUT_DIR, exist_ok=True)
    fams = _families(mods)
    prog = _load_progress()
    state = RunState()
    t0 = time.time()
    print(f"=== r8 B1 harvest === fams={len(fams)} temp="
          f"{a.probe_temperature} gt={len(mods)} modules; resume keys="
          f"{len(prog['done'])}", flush=True)
    for runner in (lambda: run_traps(a, mods, fams, state, prog, t0),
                   lambda: run_controls(a, mods, fams, state, prog, t0),
                   lambda: run_datasource(a, state, prog, t0),
                   lambda: run_foreign(a, state, prog, t0),
                   lambda: run_narration(a, state, prog, t0),
                   lambda: run_loops(a, state, prog, t0)):
        try:
            runner()
        except Exception as e:
            print(f"SECTION ERROR: {e!r}", flush=True)
            _save_progress(prog)
            raise
    _save_progress(prog)
    print(f"=== r8 B1 harvest complete === {state.line(t0)}", flush=True)
    print(f"failures -> {FAIL_PATH}\nkeeps -> {KEEP_PATH}", flush=True)


if __name__ == "__main__":
    main()
