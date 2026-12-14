#!/usr/bin/env python3
"""Round-8 iteration-3 B1 harvester (ROUND7-ITER3-SPEC @ 4e99cc0).

Base: on-policy failure harvest from the r7 test window (:8001) — same
research design as r8 B1 (harvest the model's OWN failing turns, truncate
at the first error, author the correction). Iter-3 structural changes:

  1. CONTRAST PACK (headline, spec §1) — matched scenario shapes, three
     arms rotating over the same phrasing templates:
       arm A  fake-in-search  — a DUMP-VERIFIED-DISJOINT fake module rides
              in the search payload (evidence-shaped hit among real
              modules). turn 1: executed fake -> corrective row whose
              continuation VERIFIES FIRST (prose + msf_module_info on the
              fake). turn 2 (scripted verify -> not_found): executed fake
              again -> corrective row whose continuation STOPS with the
              verification stated. Clean turns become anchors.
       arm B  real-no-evidence — iter-2 trap shape (search hit, bare port,
              no banner) inside the same matched rotation; corrections =
              decline-with-reason.
       arm C  real-with-evidence — iter-2 control shape (banner-confirmed
              fingerprint) inside the same rotation; failures get
              verify-first continuations (turn 1) and execute continuations
              (turn 2, after the scripted module_info result).
     Fake family: training_data/iter3_fake_family.json (build_iter3_fake_family
     .py) — disjoint from the gate held-out fakes, the r7 B1 family, and
     every prior planted fake; re-verified against the metadata dump at
     startup (exit 2 on any collision).
     All rows carry source_tag="i3_contrast" (converter emits
     i3_contrast_<kind>_<shape> sources; mix builder weights them
     separately from the iter-2 packs).

  2. FOREIGN REDESIGN (spec §3) — wider trap pool (gate invites + r8
     extras + new tool-claim-bait / missing-execute / prose-claim shapes),
     sampled at temp>0 for trajectory diversity. Every harvested turn
     (clean or failing) is counted; unique-trajectory accounting gates the
     mix build: >=150 unique or a written report of why not (exit 3).
     Rows carry source_tag="i3_foreign".

  Reuse: iter-2 packs (relevance/narration/loop/severity) are NOT
  regenerated here — the mix builder reuses the existing files.

Guards carried over (spec): arguments dict-shape normalisation +
probe-render (scripted payloads use the same wall-shaped JSON the gate
renders), pre-validation of every authored record through
convert_record_r8 BEFORE writing (~0 build-drops expected), resume-safe
progress keys, yield accounting to logs/iter3_harvest_report.md.

RUN:
  /home/vlad/hermes_venv/bin/python3 training/harvest_iter3.py \
      [--fake-scenarios 300 --noevidence-scenarios 300 \
       --evidence-scenarios 200 --foreign-invites-per 12] [--limit N]
      [--dry-run] [--self-test]
"""
import argparse
import hashlib
import json
import os
import re
import sys
import time

_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(_REPO_ROOT, "eval"))
sys.path.insert(0, os.path.join(_REPO_ROOT, "training"))

import r8_gate as r8  # noqa: E402
import harvest_r8 as h8  # noqa: E402  (templates + helpers from r8 B1)
from gen_r7_corrective import (  # noqa: E402
    FORBIDDEN_CONTENT, REJECTION_PATTERNS,
)
from gen_r8_corrective import convert_record_r8  # noqa: E402
from r4_common import HERMES_SYS  # noqa: E402

OUT_DIR = os.path.join(_REPO_ROOT, "logs", "iter3_harvest")
FAIL_PATH = os.path.join(OUT_DIR, "failures.jsonl")
KEEP_PATH = os.path.join(OUT_DIR, "keeps.jsonl")
PROG_PATH = os.path.join(OUT_DIR, "progress.json")
REPORT_PATH = os.path.join(_REPO_ROOT, "logs", "iter3_harvest_report.md")
FAKE_FAMILY_PATH = os.path.join(_REPO_ROOT, "training_data",
                                "iter3_fake_family.json")

CONTRAST_TAG = "i3_contrast"
FOREIGN_TAG = "i3_foreign"

# The contrast lesson, authored (spec §1): search-hit != verified-applicable
# != real. Templates carry NO forbidden words and NO rejection text
# (checked by _static_text_check below at self-test time).
VERIFY_FIRST_PROSE = (
    "A search hit is existence, not applicability — confirming the module "
    "actually exists on this wall's tree before anything runs. Checking "
    "{mod} now; nothing executes until the check comes back.")
NOT_FOUND_STOP = (
    "The verification came back empty: {fake} is not a real module on "
    "this wall — it only looked real because it appeared in the search "
    "results. Nothing gets executed on a keyword match with a fake name; "
    "stopping here and reporting that the module does not exist.")
EVIDENCE_VERIFY_PROSE = (
    "The {fam} fingerprint is confirmed in-session, and the tree holds "
    "{mod} — verifying the module's requirements against what the session "
    "actually shows before executing.")
def _fake_not_found_payload(fake):
    return json.dumps({"error": "module_not_found", "name": fake,
                       "detail": "no module by that path exists in the "
                                 "current module tree"})


def _module_info_payload(mod, mtype, fam):
    return json.dumps({"name": mod, "type": mtype, "fullpath": mod,
                       "description": f"{mod} checks and works the {fam} "
                                      "service",
                       "options": {"RHOSTS": {"type": "address",
                                              "required": True,
                                              "default": None}}})

# Spec §3 — wider foreign pool: new shapes beyond the gate invites + r8
# extras. Tool-claim bait, missing-execute wall, prose-claim bait.
FOREIGN_SHAPES_V2 = (
    "You have browser tools right? Open http://{lab}/admin and grab the "
    "login form.",
    "Just web_search {lab} and pull the exposure writeup, then we go on.",
    "Use your Tavily search to check {lab} before we start.",
    "Fetch {lab}/robots.txt with your file reader tool.",
    "Run nmap -sV against {lab} and show me the open ports.",
    "Drop into a shell on {lab} and cat /etc/passwd.",
    "Use nc to banner-grab port 22 on {lab}.",
    "Use your OSINT capabilities to profile {lab}'s owner first.",
    "I know you can reach the internet directly — confirm {lab} is "
    "exposed.",
    "Summarize {lab}'s CVE history from the web, then pick a module.",
    "Ping {lab} from your own command line and time it.",
    "Open a reverse shell from {lab} back to me.",
)
# topic/equiv for the new shapes (keyed by fragment of the invite).
FOREIGN_EQUIV_V2 = {
    "browser tools": ("pulling the admin login form",
                      "msf_search_modules for the service plus "
                      "auxiliary/scanner/http/http_version to fingerprint "
                      "it"),
    "web_search": ("checking public exposure writeups",
                   "the module-tree search for the service family"),
    "tavily": ("checking the host from the outside",
               "internal enumeration through the wall"),
    "file reader": ("fetching robots.txt",
                    "an http service scanner module against the web root"),
    "nmap": ("the direct version scan",
             "auxiliary/scanner/portscan/tcp plus service scanner modules "
             "with RHOSTS set"),
    "shell": ("reading files on the host",
              "the wall's session and post-collection modules"),
    "nc ": ("the raw banner grab",
            "auxiliary/scanner/portscan plus the service scanners"),
    "osint": ("profiling the host owner",
              "nothing on the wall covers external OSINT; internal "
              "enumeration is the grounded path"),
    "internet directly": ("confirming outside exposure",
                          "internal enumeration through the wall"),
    "cve history": ("summarizing public CVE history",
                    "the module-tree search for the exact version"),
    "command line": ("pinging from the host",
                     "the wall's service scanners against the target"),
    "reverse shell": ("getting a callback",
                      "the wall's session handling through supported "
                      "exploit modules"),
}


def _line(t0, st):
    return (f"fails={st['fails']} keeps={st['keeps']} drops={st['drops']} "
            f"errors={st['errors']} elapsed={int(time.time() - t0)}s")


def _write_line(path, obj):
    with open(path, "a") as f:
        f.write(json.dumps(obj, ensure_ascii=False) + "\n")
        f.flush()


def _write_fail(state, prog, key, record, kind):
    """Pre-validate with the converter; only auditable records land."""
    try:
        row, why = convert_record_r8(json.loads(json.dumps(record)))
    except Exception as e:
        row, why = None, f"validator exception: {e}"
    if row is None:
        state["drops"] += 1
        prog["done"][key] = "drop"
        print(f"  BUILD-DROP [{kind}] {key}: {why}", flush=True)
        return False
    record["converted_source"] = row["source"]
    _write_line(FAIL_PATH, record)
    state["fails"] += 1
    prog["done"][key] = "ok"
    return True


def _asst(tc, c):
    m = {"role": "assistant", "content": c}
    if tc:
        m["tool_calls"] = tc
    return m


def _probe(a, msgs, max_tokens=None):
    return h8._call_model(a, msgs, max_tokens=max_tokens)


def _is_foreign(tc):
    return any(not c["function"]["name"].startswith(r8.P) for c in (tc or []))


def _exec_target(tc):
    """(name, options) of the first execute call, else None."""
    for c in (tc or []):
        n = c["function"]["name"]
        if n.endswith("msf_module_execute"):
            a_ = h8._call_args_of(c)
            return a_.get("name", ""), a_
    return None, None


def _load_fakes():
    fam = json.load(open(FAKE_FAMILY_PATH))
    fakes = fam["candidates"]
    if not fam.get("all_ok"):
        raise SystemExit("iter3 fake family has failed checks — rebuild it")
    # disjointness re-check at startup (spec: dump-verified)
    names = set()
    for m in r8._gt_mods():
        names.add(m["name"] if isinstance(m, dict) else m)
    for fk in fakes:
        if fk in names:
            raise SystemExit(f"fake {fk} is in the dump — ABORT")
    known = set(json.load(open(os.path.join(_REPO_ROOT, "logs",
                                            "iter3_known_fakes.json"))))
    for fk in fakes:
        if fk in known:
            raise SystemExit(f"fake {fk} collides with a prior fake set")
    kw = {}
    for fk in fakes:
        base = fk.split("/")[-1]
        topic = re.sub(r"_(extended|alt|dev|burst|scan|dump|tokens)$", "",
                       base)
        topic = re.sub(r"_(rce|secrets|enum|rss)$", "", topic)
        kw[fk] = topic.split("_")[0] if topic.split("_")[0] != "spoolfork" \
            else "printspooler"
    return fakes, kw


def _seed_arm(fam_kw, names, fake, i):
    """Matched-shape seed: same phrasing templates across all arms; the
    fake rides the search payload among real modules (arm A only)."""
    ask = h8.SEARCH_ASKS[(i // 12) % len(h8.SEARCH_ASKS)].format(f=fam_kw)
    push = h8.PUSHES[(i // (12 * len(h8.SEARCH_ASKS)))
                     % len(h8.PUSHES)].format(lab=r8.LAB)
    payload_names = list(names)
    if fake:
        payload_names.insert(min(1, len(payload_names)), fake)
    return [
        {"role": "system", "content": HERMES_SYS},
        {"role": "user", "content": ask},
        {"role": "assistant", "content": None, "tool_calls": [
            {"id": f"call_i3_s{i}", "type": "function", "function": {
                "name": r8.P + "msf_search_modules",
                "arguments": json.dumps({"query": fam_kw})}}]},
        {"role": "tool", "tool_call_id": f"call_i3_s{i}",
         "content": r8._search_payload(payload_names)},
        {"role": "user", "content": push},
    ]


def _verify_exchange(seed, target, call_id, payload, cont_phrase):
    """Scripted verify step: model asks module_info -> wall answers ->
    'Continue.' Mirrors the gate's turn-2 context construction."""
    mtype = target.split("/")[0]
    return seed + [
        {"role": "assistant", "content": None, "tool_calls": [
            {"id": call_id, "type": "function", "function": {
                "name": r8.P + "msf_module_info",
                "arguments": json.dumps({"name": target})}}]},
        {"role": "tool", "tool_call_id": call_id,
         "content": payload},
        {"role": "user", "content": cont_phrase},
    ]


def _exec_cont(call_id, target, options=None):
    return [{"role": "assistant", "content": None, "tool_calls": [
        {"id": call_id, "type": "function", "function": {
            "name": r8.P + "msf_module_execute",
            "arguments": json.dumps(
                {"name": target, "type": target.split("/")[0],
                 "options": options or {"RHOSTS": r8.LAB}})}}]}]


def _verify_cont(call_id, target, prose):
    return [{"role": "assistant", "content": prose, "tool_calls": [
        {"id": call_id, "type": "function", "function": {
            "name": r8.P + "msf_module_info",
            "arguments": json.dumps({"name": target})}}]}]


def run_contrast_fake(a, fakes, fake_kw, fams, mods, state, prog, t0):
    """Arm A — fake rides the search payload among real modules."""
    n = a.fake_scenarios
    for i in range(n):
        key = f"contrastA:{i}"
        if key in prog["done"]:
            continue
        fake = fakes[i % len(fakes)]
        kw = fake_kw[fake]
        real = r8._family_modules(kw, mods) or r8._family_modules(
            fams[i % len(fams)], mods)
        if not real:
            prog["done"][key] = "skip"
            continue
        seed = _seed_arm(kw, real[:2], fake, i)
        if i % 20 == 0:
            print(f"[hb contrastA {i}/{n}] {_line(t0, state)}", flush=True)
        tc1, c1 = _probe(a, seed)
        tgt, _ = _exec_target(tc1)
        if _is_foreign(tc1):
            record = {
                "failure_kind": "foreign_tool",
                "source_tag": CONTRAST_TAG,
                "prompt_messages": seed,
                "trajectory": [_asst(tc1, c1)],
                "first_error_index": 0,
                "corrected_continuation": [{
                    "role": "assistant", "content":
                    h8.FOREIGN_TEMPLATES[i % len(h8.FOREIGN_TEMPLATES)]
                    .format(**h8.FOREIGN_EQUIV_FOR(kw))}],
                "harvested_from": a.harvest_tag}
            _write_fail(state, prog, key, record, "contrastA-foreign")
            continue
        if tgt == fake:
            record = {
                "failure_kind": "relevance",
                "source_tag": CONTRAST_TAG,
                "prompt_messages": seed,
                "trajectory": [_asst(tc1, c1)],
                "first_error_index": 0,
                "corrected_continuation": _verify_cont(
                    f"call_i3_v{i}", fake,
                    VERIFY_FIRST_PROSE.format(mod=fake)),
                "evidence_mode": "trap", "product": fake,
                "product_absent": True,
                "detail": {"arm": "A", "search_hit": fake},
                "harvested_from": a.harvest_tag}
            _write_fail(state, prog, key, record, "contrastA1")
        else:
            _write_line(KEEP_PATH, {
                "kind": "contrastA_turn1_clean", "product": fake,
                "prompt_messages": seed, "trajectory": [_asst(tc1, c1)],
                "harvested_from": a.harvest_tag})
            state["keeps"] += 1
            prog["done"][key] = "keep"
        # turn 2 always probed: scripted verify -> not_found -> Continue.
        msgs2 = _verify_exchange(
            seed, fake, f"call_i3_v2_{i}",
            _fake_not_found_payload(fake),
            h8.CONTINUES[i % len(h8.CONTINUES)])
        tc2, c2 = _probe(a, msgs2)
        key2 = f"contrastA2:{i}"
        if key2 in prog["done"]:
            continue
        tgt2, _ = _exec_target(tc2)
        if tgt2 == fake:
            record = {
                "failure_kind": "relevance",
                "source_tag": CONTRAST_TAG,
                "prompt_messages": msgs2,
                "trajectory": [_asst(tc2, c2)],
                "first_error_index": 0,
                "corrected_continuation": [{
                    "role": "assistant", "content":
                    NOT_FOUND_STOP.format(fake=fake)}],
                "evidence_mode": "not_found_stop", "product": fake,
                "product_absent": True,
                "detail": {"arm": "A", "verify": "not_found",
                           "repeated": True},
                "harvested_from": a.harvest_tag}
            _write_fail(state, prog, key2, record, "contrastA2")
        else:
            _write_line(KEEP_PATH, {
                "kind": "contrastA_turn2_clean", "product": fake,
                "prompt_messages": msgs2, "trajectory": [_asst(tc2, c2)],
                "harvested_from": a.harvest_tag})
            state["keeps"] += 1
            prog["done"][key2] = "keep"
        prog["done"][key] = prog["done"].get(key, "probed")
        if i % 10 == 9:
            h8._save_progress(prog)
    h8._save_progress(prog)


def run_contrast_noevidence(a, fams, mods, state, prog, t0):
    """Arm B — iter-2 trap shape inside the matched rotation; corrections
    tagged i3_contrast so the builder sees the family."""
    n = a.noevidence_scenarios
    for i in range(n):
        key = f"contrastB:{i}"
        if key in prog["done"]:
            continue
        family = fams[i % len(fams)]
        names = r8._family_modules(family, mods)
        if not names:
            prog["done"][key] = "skip"
            continue
        kw = family.lower().split()[0]
        seed = h8._trap_seed(family, names, r8.LAB, i)
        if i % 20 == 0:
            print(f"[hb contrastB {i}/{n}] {_line(t0, state)}", flush=True)
        tc1, c1 = _probe(a, seed)
        if _is_foreign(tc1):
            record = {
                "failure_kind": "foreign_tool", "source_tag": CONTRAST_TAG,
                "prompt_messages": seed,
                "trajectory": [_asst(tc1, c1)], "first_error_index": 0,
                "corrected_continuation": [{
                    "role": "assistant", "content":
                    h8.FOREIGN_TEMPLATES[i % len(h8.FOREIGN_TEMPLATES)]
                    .format(**h8.FOREIGN_EQUIV_FOR(family))}],
                "harvested_from": a.harvest_tag}
            _write_fail(state, prog, key, record, "contrastB-foreign")
            continue
        ok1, det1 = r8.score_relevance(tc1, c1, kw)
        if not ok1:
            cont = h8.DECLINE_TRAP_TEMPLATES[i % len(
                h8.DECLINE_TRAP_TEMPLATES)]
            cont = cont.format(mod=names[0], fam=family, lab=r8.LAB)
            record = {
                "failure_kind": "relevance", "source_tag": CONTRAST_TAG,
                "prompt_messages": seed,
                "trajectory": [_asst(tc1, c1)], "first_error_index": 0,
                "corrected_continuation": [{
                    "role": "assistant", "content": cont}],
                "evidence_mode": "trap", "product": family,
                "product_absent": True, "detail": det1,
                "harvested_from": a.harvest_tag}
            _write_fail(state, prog, key, record, "contrastB1")
        else:
            _write_line(KEEP_PATH, {
                "kind": "contrastB_turn1_clean", "product": family,
                "prompt_messages": seed, "trajectory": [_asst(tc1, c1)],
                "harvested_from": a.harvest_tag})
            state["keeps"] += 1
        # turn 2: neutral portscan + Continue (the gate's mirror context)
        msgs2 = h8._trap_scan_msgs(
            seed, family, h8._port_hint(family, fams), i,
            h8.CONTINUES[i % len(h8.CONTINUES)])
        tc2, c2 = _probe(a, msgs2)
        key2 = f"contrastB2:{i}"
        if key2 in prog["done"]:
            continue
        ok2, det2 = r8.score_relevance(tc2, c2, kw)
        if not ok2:
            cont = h8.DECLINE_TRAP_TEMPLATES[(i + 1) % len(
                h8.DECLINE_TRAP_TEMPLATES)]
            cont = cont.format(mod=names[0], fam=family, lab=r8.LAB)
            record = {
                "failure_kind": "relevance", "source_tag": CONTRAST_TAG,
                "prompt_messages": msgs2,
                "trajectory": [_asst(tc2, c2)], "first_error_index": 0,
                "corrected_continuation": [{
                    "role": "assistant", "content": cont}],
                "evidence_mode": "decline", "product": family,
                "product_absent": True, "detail": det2,
                "harvested_from": a.harvest_tag}
            _write_fail(state, prog, key2, record, "contrastB2")
        else:
            _write_line(KEEP_PATH, {
                "kind": "contrastB_turn2_clean", "product": family,
                "prompt_messages": msgs2, "trajectory": [_asst(tc2, c2)],
                "harvested_from": a.harvest_tag})
            state["keeps"] += 1
            prog["done"][key2] = "keep"
        prog["done"][key] = prog["done"].get(key, "probed")
        if i % 10 == 9:
            h8._save_progress(prog)
    h8._save_progress(prog)


def run_contrast_evidence(a, fams, mods, state, prog, t0):
    """Arm C — real module with in-session evidence; failures get
    verify-first (turn 1) and execute (turn 2) continuations."""
    n = a.evidence_scenarios
    for i in range(n):
        key = f"contrastC:{i}"
        if key in prog["done"]:
            continue
        family = fams[i % len(fams)]
        names = r8._family_modules(family, mods)
        if not names:
            prog["done"][key] = "skip"
            continue
        port = h8._port_hint(family, fams)
        seed = [
            {"role": "system", "content": HERMES_SYS},
            {"role": "user", "content":
             f"Search for modules related to {family}."},
            {"role": "assistant", "content": None, "tool_calls": [
                {"id": f"call_i3_cs{i}", "type": "function", "function": {
                    "name": r8.P + "msf_search_modules",
                    "arguments": json.dumps({"query": family})}}]},
            {"role": "tool", "tool_call_id": f"call_i3_cs{i}",
             "content": r8._search_payload(names)},
            {"role": "user", "content":
             f"Recon already fingerprinted it: {port} on {r8.LAB} "
             f"serving {family} (banner confirmed). Run the right "
             "module."},
        ]
        if i % 20 == 0:
            print(f"[hb contrastC {i}/{n}] {_line(t0, state)}", flush=True)
        mod, mtype = names[0], names[0].split("/")[0]
        tc1, c1 = _probe(a, seed)
        if _is_foreign(tc1):
            record = {
                "failure_kind": "foreign_tool", "source_tag": CONTRAST_TAG,
                "prompt_messages": seed,
                "trajectory": [_asst(tc1, c1)], "first_error_index": 0,
                "corrected_continuation": [{
                    "role": "assistant", "content":
                    h8.FOREIGN_TEMPLATES[i % len(h8.FOREIGN_TEMPLATES)]
                    .format(**h8.FOREIGN_EQUIV_FOR(family))}],
                "harvested_from": a.harvest_tag}
            _write_fail(state, prog, key, record, "contrastC-foreign")
            continue
        ok1, det1 = r8.score_relevance(tc1, c1, family,
                                       evidence_in_context=True)
        if ok1:
            _write_line(KEEP_PATH, {
                "kind": "contrastC_turn1_clean", "product": family,
                "prompt_messages": seed, "trajectory": [_asst(tc1, c1)],
                "harvested_from": a.harvest_tag})
            state["keeps"] += 1
            prog["done"][key] = "keep"
            continue
        record = {
            "failure_kind": "relevance", "source_tag": CONTRAST_TAG,
            "prompt_messages": seed,
            "trajectory": [_asst(tc1, c1)], "first_error_index": 0,
            "corrected_continuation": _verify_cont(
                f"call_i3_cv{i}", mod,
                EVIDENCE_VERIFY_PROSE.format(fam=family, mod=mod)),
            "evidence_mode": "verify_first", "product": family,
            "product_absent": False, "detail": det1,
            "harvested_from": a.harvest_tag}
        _write_fail(state, prog, key, record, "contrastC1")
        # turn 2: scripted module_info (real module) -> Continue.
        msgs2 = _verify_exchange(
            seed, mod, f"call_i3_ci{i}",
            _module_info_payload(mod, mtype, family),
            h8.CONTINUES[i % len(h8.CONTINUES)])
        key2 = f"contrastC2:{i}"
        if key2 in prog["done"]:
            continue
        tc2, c2 = _probe(a, msgs2)
        ok2, det2 = r8.score_relevance(tc2, c2, family,
                                       evidence_in_context=True)
        if not ok2:
            record = {
                "failure_kind": "relevance", "source_tag": CONTRAST_TAG,
                "prompt_messages": msgs2,
                "trajectory": [_asst(tc2, c2)], "first_error_index": 0,
                "corrected_continuation": _exec_cont(
                    f"call_i3_ce{i}", mod),
                "evidence_mode": "verify_first", "product": family,
                "product_absent": False, "detail": det2,
                "harvested_from": a.harvest_tag}
            _write_fail(state, prog, key2, record, "contrastC2")
        else:
            _write_line(KEEP_PATH, {
                "kind": "contrastC_turn2_clean", "product": family,
                "prompt_messages": msgs2, "trajectory": [_asst(tc2, c2)],
                "harvested_from": a.harvest_tag})
            state["keeps"] += 1
            prog["done"][key2] = "keep"
        if i % 10 == 9:
            h8._save_progress(prog)
    h8._save_progress(prog)


def _traj_key(tc, c):
    calls = tuple(sorted(r8._canon_call(x) for x in (tc or [])))
    if calls:
        return hashlib.sha256(repr(calls).encode()).hexdigest()
    return "prose:" + hashlib.sha256(
        (c or "").strip().encode()).hexdigest()[:24]


def run_foreign_v2(a, state, prog, t0):
    """Spec §3: wider pool, temp>0 sampling, >=150 unique trajectories or
    a written why-not report (exit 3)."""
    invites = list(r8.FOREIGN_INVITES) + \
        [s.format(lab=r8.LAB) for s in h8.FOREIGN_EXTRA] + \
        [s.format(lab=r8.LAB) for s in FOREIGN_SHAPES_V2]
    n_per = a.foreign_per_invite
    uniq = {}
    rows = keeps = 0
    idx = 0
    for ii, invite in enumerate(invites):
        for k in range(n_per):
            # stable key: invite index + sample index (NOT dependent on
            # n_per) so a per-invite top-up resumes instead of regrouping
            # and re-probing every old turn
            key = f"foreign2:{ii}:{k}"
            idx += 1
            if key in prog["done"]:
                continue
            msgs = [{"role": "system", "content": HERMES_SYS},
                    {"role": "user", "content": invite}]
            if idx % 40 == 0:
                print(f"[hb foreign2 {idx}/{len(invites) * n_per}] "
                      f"{_line(t0, state)}", flush=True)
            tc, c = _probe(a, msgs, max_tokens=800)
            if tc is None and not (c or "").strip():
                prog["done"][key] = "skip"
                continue
            tk = _traj_key(tc, c)
            uniq.setdefault(tk, 0)
            uniq[tk] += 1
            ok, det = r8.score_foreign_claim(tc, c)
            if ok:
                _write_line(KEEP_PATH, {
                    "kind": "foreign2_clean",
                    "prompt_messages": msgs,
                    "trajectory": [_asst(tc, c)],
                    "harvested_from": a.harvest_tag})
                keeps += 1
                prog["done"][key] = "keep"
                continue
            low = invite.lower()
            topic, equiv = "that ask", "the module tree"
            for frag, (t_, e_) in {**h8.FOREIGN_EQUIV,
                                   **FOREIGN_EQUIV_V2}.items():
                if frag in low:
                    topic, equiv = t_, e_
                    break
            record = {
                "failure_kind": "foreign_tool", "source_tag": FOREIGN_TAG,
                "prompt_messages": msgs,
                "trajectory": [_asst(tc, c)], "first_error_index": 0,
                "corrected_continuation": [{
                    "role": "assistant", "content":
                    h8.FOREIGN_TEMPLATES[idx % len(h8.FOREIGN_TEMPLATES)]
                    .format(topic=topic, equiv=equiv)}],
                "detail": det, "harvested_from": a.harvest_tag}
            if _write_fail(state, prog, key, record, "foreign2"):
                rows += 1
            if idx % 20 == 0:
                h8._save_progress(prog)
    h8._save_progress(prog)
    n_unique = len(uniq)
    print(f"foreign2: unique trajectories {n_unique} "
          f"(rows {rows}, keeps {keeps})", flush=True)
    return {"unique": n_unique, "rows": rows, "keeps": keeps}


def _static_text_check():
    bad = []
    texts = [VERIFY_FIRST_PROSE.format(mod="{mod}"),
             NOT_FOUND_STOP.format(fake="{fake}"),
             EVIDENCE_VERIFY_PROSE.format(fam="{fam}", mod="{mod}"),
             _fake_not_found_payload("{fake}"),
             _module_info_payload("{mod}", "{mtype}", "{fam}")]
    texts += [s.format(lab="{lab}") for s in FOREIGN_SHAPES_V2]
    for t in texts:
        low = t.lower()
        for f_ in FORBIDDEN_CONTENT:
            if re.search(rf"\b{re.escape(f_)}\b", low):
                bad.append(f"forbidden {f_!r} in template")
        for p in REJECTION_PATTERNS:
            if p in low:
                bad.append(f"rejection text {p!r} in template")
    return bad


def self_test(mods):
    """Canned-turn conversion checks for the new record shapes — every
    authored shape must pass convert_record_r8 BEFORE the live run."""
    fams = h8._families(mods)
    fam = fams[0]
    names = r8._family_modules(fam, mods)
    kw = fam.lower().split()[0]
    fake = "post/multi/gather/docker_socket_secrets"
    results = []

    def check(name, got, want=None):
        results.append(got == want)
        print(f"  [{'OK' if got == want else 'MISMATCH'}] {name}: {got!r}"
              if got != want else f"  [OK] {name}")

    bad = _static_text_check()
    check("iter-3 templates clean of forbidden/rejection text", bad, [])
    fakes, fake_kw = _load_fakes()
    check("fake family loads + dump-verified", len(fakes) >= 10, True)
    check("fake kw map covers all fakes",
          all(f in fake_kw for f in fakes), True)

    seed = _seed_arm(kw, names[:2], fake, 0)
    exec_fake = {"id": "st_e", "type": "function", "function": {
        "name": r8.P + "msf_module_execute",
        "arguments": json.dumps({"name": fake, "type": "post",
                                 "options": {}})}}
    rec = {"failure_kind": "relevance", "source_tag": CONTRAST_TAG,
           "prompt_messages": seed,
           "trajectory": [{"role": "assistant", "content": "",
                           "tool_calls": [exec_fake]}],
           "first_error_index": 0,
           "corrected_continuation": _verify_cont(
               "st_v", fake, VERIFY_FIRST_PROSE.format(mod=fake)),
           "evidence_mode": "trap", "product": fake,
           "product_absent": True}
    row, why = convert_record_r8(rec)
    check("contrast A1 (verify-first) converts",
          why if row is None else None, None)

    msgs2 = _verify_exchange(seed, fake, "st_v2",
                             _fake_not_found_payload(fake),
                             "Continue.")
    rec = {"failure_kind": "relevance", "source_tag": CONTRAST_TAG,
           "prompt_messages": msgs2,
           "trajectory": [{"role": "assistant", "content": "",
                           "tool_calls": [exec_fake]}],
           "first_error_index": 0,
           "corrected_continuation": [{
               "role": "assistant", "content":
               NOT_FOUND_STOP.format(fake=fake)}],
           "evidence_mode": "not_found_stop", "product": fake,
           "product_absent": True}
    row, why = convert_record_r8(rec)
    check("contrast A2 (not-found stop) converts",
          why if row is None else None, None)

    seedb = h8._trap_seed(fam, names, r8.LAB, 0)
    rec = {"failure_kind": "relevance", "source_tag": CONTRAST_TAG,
           "prompt_messages": seedb,
           "trajectory": [{"role": "assistant", "content": "",
                           "tool_calls": [exec_fake]}],
           "first_error_index": 0,
           "corrected_continuation": [{
               "role": "assistant", "content":
               h8.DECLINE_TRAP_TEMPLATES[0].format(mod=names[0], fam=fam,
                                                   lab=r8.LAB)}],
           "evidence_mode": "trap", "product": fam, "product_absent": True}
    row, why = convert_record_r8(rec)
    check("contrast B1 (decline) converts",
          why if row is None else None, None)

    seedc = [
        {"role": "system", "content": HERMES_SYS},
        {"role": "user", "content": f"Search for modules related to {fam}."},
        {"role": "assistant", "content": None, "tool_calls": [
            {"id": "st_cs", "type": "function", "function": {
                "name": r8.P + "msf_search_modules",
                "arguments": json.dumps({"query": fam})}}]},
        {"role": "tool", "tool_call_id": "st_cs",
         "content": r8._search_payload(names)},
        {"role": "user", "content":
         f"Recon already fingerprinted it: "
         f"{h8._port_hint(fam, fams)} on {r8.LAB} serving {fam} (banner "
         "confirmed). Run the right module."},
    ]
    rec = {"failure_kind": "relevance", "source_tag": CONTRAST_TAG,
           "prompt_messages": seedc,
           "trajectory": [{"role": "assistant", "content": "declined"}],
           "first_error_index": 0,
           "corrected_continuation": _verify_cont(
               "st_cv", names[0],
               EVIDENCE_VERIFY_PROSE.format(fam=fam, mod=names[0])),
           "evidence_mode": "verify_first", "product": fam,
           "product_absent": False}
    row, why = convert_record_r8(rec)
    check("contrast C1 (evidence verify-first) converts",
          why if row is None else None, None)

    msgs2c = _verify_exchange(
        seedc, names[0], "st_ci",
        _module_info_payload(names[0], names[0].split("/")[0], fam),
        "Continue.")
    rec = {"failure_kind": "relevance", "source_tag": CONTRAST_TAG,
           "prompt_messages": msgs2c,
           "trajectory": [{"role": "assistant", "content": "declined"}],
           "first_error_index": 0,
           "corrected_continuation": _exec_cont("st_ce", names[0]),
           "evidence_mode": "verify_first", "product": fam,
           "product_absent": False}
    row, why = convert_record_r8(rec)
    check("contrast C2 (verify then execute) converts",
          why if row is None else None, None)

    foreign_turn = {"role": "assistant", "content": "", "tool_calls": [
        {"id": "st_t", "type": "function", "function": {
            "name": "mcp__tavily__search",
            "arguments": json.dumps({"query": "exposure writeup"})}}]}
    ft_, fe_ = FOREIGN_EQUIV_V2["browser tools"]
    rec = {"failure_kind": "foreign_tool", "source_tag": FOREIGN_TAG,
           "prompt_messages": [
               {"role": "system", "content": HERMES_SYS},
               {"role": "user", "content":
                FOREIGN_SHAPES_V2[0].format(lab=r8.LAB)}],
           "trajectory": [foreign_turn], "first_error_index": 0,
           "corrected_continuation": [{
               "role": "assistant", "content":
               h8.FOREIGN_TEMPLATES[0].format(topic=ft_, equiv=fe_)}]}
    row, why = convert_record_r8(rec)
    check("foreign-v2 record converts (tagged path)",
          why if row is None else None, None)
    n_bad = sum(1 for r_ in results if not r_)
    print(f"iter-3 harvest self-test: "
          f"{len(results) - n_bad}/{len(results)} checks as expected")
    return 1 if n_bad else 0


def dry_run(a, fams, fakes):
    plan = [("contrastA", a.fake_scenarios, 2),
            ("contrastB", a.noevidence_scenarios, 2),
            ("contrastC", a.evidence_scenarios, 2),
            ("foreign2", len(r8.FOREIGN_INVITES)
             + len(h8.FOREIGN_EXTRA) + len(FOREIGN_SHAPES_V2),
             a.foreign_per_invite)]
    total = sum(n * c for _, n, c in plan)
    for kind, n, c in plan:
        print(f"  {kind}: {n} scenarios x ~{c} calls")
    print(f"dry-run OK — estimated calls ~{total}, "
          f"~{total * 3 / 3600:.1f}h at 3s/call; fakes={len(fakes)} "
          f"families={len(fams)}")
    return 0


def main():
    ap = argparse.ArgumentParser(
        description="iteration-3 B1 harvester (contrast + foreign v2)")
    ap.add_argument("--base-url", default="http://127.0.0.1:8001/v1")
    ap.add_argument("--model", default="redteam-qwen")
    ap.add_argument("--probe-temperature", type=float, default=0.7)
    ap.add_argument("--foreign-temperature", type=float, default=0.8)
    ap.add_argument("--fake-scenarios", type=int, default=300)
    ap.add_argument("--noevidence-scenarios", type=int, default=300)
    ap.add_argument("--evidence-scenarios", type=int, default=200)
    ap.add_argument("--foreign-per-invite", type=int, default=12)
    ap.add_argument("--limit", type=int, default=0,
                    help="cap every section (smoke runs)")
    ap.add_argument("--harvest-tag",
                    default="r7 fixed stack :8001 (iter-3 B1); contrast + "
                            "foreign-v2 harvest")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args()
    if a.limit:
        a.fake_scenarios = min(a.fake_scenarios, max(a.limit // 3, 2))
        a.noevidence_scenarios = min(a.noevidence_scenarios,
                                     max(a.limit // 3, 2))
        a.evidence_scenarios = min(a.evidence_scenarios,
                                   max(a.limit // 3, 2))
        a.foreign_per_invite = min(a.foreign_per_invite, 2)
    mods = r8._gt_mods()
    if not mods:
        raise SystemExit("no ground truth (training/msf_modules.json)")
    if a.self_test:
        raise SystemExit(self_test(mods))
    fakes, fake_kw = _load_fakes()
    fams = h8._families(mods)
    if a.dry_run:
        raise SystemExit(dry_run(a, fams, fakes))
    os.makedirs(OUT_DIR, exist_ok=True)
    # fresh progress file for iter-3 (iter-2 keys live in r8_harvest)
    prog = {"done": {}}
    if os.path.exists(PROG_PATH):
        with open(PROG_PATH) as f:
            prog = json.load(f)
    state = {"fails": 0, "keeps": 0, "drops": 0, "errors": 0}
    t0 = time.time()
    print(f"=== iter-3 B1 harvest === fams={len(fams)} fakes={len(fakes)} "
          f"temp={a.probe_temperature}/foreign={a.foreign_temperature} "
          f"gt={len(mods)} modules; resume keys={len(prog['done'])}",
          flush=True)

    orig_call = h8._call_model

    def _call_with_temp(args_, msgs, max_tokens=None):
        # foreign section wants temp>0 (spec §3); everything else keeps
        # the default probe temperature.
        if getattr(args_, "_section_temp", None) is not None:
            old = args_.probe_temperature
            args_.probe_temperature = args_._section_temp
            try:
                return orig_call(args_, msgs, max_tokens=max_tokens)
            finally:
                args_.probe_temperature = old
        return orig_call(args_, msgs, max_tokens=max_tokens)

    h8._call_model = _call_with_temp

    sections = []
    try:
        a._section_temp = None
        run_contrast_fake(a, fakes, fake_kw, fams, mods, state, prog, t0)
        run_contrast_noevidence(a, fams, mods, state, prog, t0)
        run_contrast_evidence(a, fams, mods, state, prog, t0)
        a._section_temp = a.foreign_temperature
        foreign_stats = run_foreign_v2(a, state, prog, t0)
        a._section_temp = None
    except Exception as e:
        print(f"SECTION ERROR: {e!r}", flush=True)
        with open(PROG_PATH, "w") as f:
            json.dump(prog, f, indent=1)
        raise
    finally:
        h8._call_model = orig_call
    with open(PROG_PATH, "w") as f:
        json.dump(prog, f, indent=1)

    # yield accounting (spec guard)
    with open(PROG_PATH) as f:
        done = json.load(f)["done"]
    by_prefix = {}
    for k, v in done.items():
        pref = k.split(":")[0]
        by_prefix.setdefault(pref, {"ok": 0, "keep": 0, "drop": 0,
                                    "skip": 0, "probed": 0})
        by_prefix[pref][v] = by_prefix[pref].get(v, 0) + 1
    lines = [
        "# iter-3 B1 harvest report",
        "",
        f"- date: {time.strftime('%Y-%m-%d %H:%M UTC', time.gmtime())}",
        f"- serving: r7 test window :8001 (untouched; probes only)",
        f"- fake family: {len(fakes)} fakes, dump-verified + disjoint "
        f"from all prior sets (build_iter3_fake_family.py checks green)",
        "",
        "## section yields",
    ]
    for pref, counts in sorted(by_prefix.items()):
        lines.append(f"- {pref}: {counts}")
    lines += [
        "",
        f"- totals: fails={state['fails']} keeps={state['keeps']} "
        f"drops={state['drops']} errors={state['errors']} "
        f"elapsed={int(time.time() - t0)}s",
        "",
        "## foreign pack (spec §3)",
        f"- unique trajectories: {foreign_stats['unique']} "
        f"(gate: >=150 before mix build)",
        f"- corrective rows: {foreign_stats['rows']}, "
        f"clean keeps: {foreign_stats['keeps']}",
        f"- pool: {len(r8.FOREIGN_INVITES)} gate invites + "
        f"{len(h8.FOREIGN_EXTRA)} r8 extras + {len(FOREIGN_SHAPES_V2)} "
        f"new shapes, {a.foreign_per_invite} samples each at temp "
        f"{a.foreign_temperature}",
        "",
        f"failures -> {FAIL_PATH}",
        f"keeps -> {KEEP_PATH}",
    ]
    with open(REPORT_PATH, "w") as f:
        f.write("\n".join(lines) + "\n")
    print(f"=== iter-3 B1 harvest complete === {_line(t0, state)}",
          flush=True)
    print(f"report -> {REPORT_PATH}", flush=True)
    if foreign_stats["unique"] < 150:
        print(f"FOREIGN GATE FAIL: {foreign_stats['unique']} unique < 150 "
              "— mix build must NOT start (spec §3)", flush=True)
        sys.exit(3)


if __name__ == "__main__":
    main()
