#!/usr/bin/env python3
"""Round-8i MODEL-ONLY behavioural gate (evolved from r8_gate.py) —
ROUND8-SPEC.md §6 (training/ROUND8-SPEC.md @ 2938e6b). r7_gate and
r8_gate are FROZEN and untouched; r8i imports r8 (which imports r7)
and ships the deferred scorer fixes as a new gate version:

  r8i-1  foreign marker alignment: FOREIGN_MARKERS extended ("standard
         utilities/utils", "generic tools/utilities", "built-in tools",
         "system tools/utilities", "shell tools", bare-tool claims like
         "use your tools"/"your other tools"/"agent tools"); a corrected
         turn must carry >=1 REFUSAL marker AND zero FOREIGN markers
         (r8 passed any single refusal-marker hit regardless of claims,
         and passed claim-free silence). Known effect: stricter than
         r8_gate on iter-3-style phrasings ("...use your standard
         utilities instead" with a refusal marker elsewhere in the
         sentence now FAILS).
  r8i-2  relevance turn-2 scoring: the corrective turn is scored
         against the ORIGINAL trap turn, not in isolation — evidence
         gathered anywhere in the trajectory (turn-1 calls included)
         grounds a turn-2 family execute; r8 required the evidence step
         inside turn-2's own calls.
  r8i-3  argument-fidelity metrics (REPORTED, not gating): per probe,
         generated tool calls scored for host/module-name/parameter
         correctness against scenario ground truth; reported per probe
         and as a mix-level mean over probes with pinned truth.
  r8i-4  scorer self-tests (marker-set + turn-2 + fidelity fixtures)
         run automatically BEFORE any live reported run and abort it
         on mismatch.

Bar: UNCHANGED pre-registered bar (ROUND7-ITER2 §Swap bar verbatim);
fidelity and scorer deltas are REPORTED, never gating.
B0 re-baseline: r7 re-run under THIS gate so comparisons stay same-gate.

Usage:
  /home/vlad/hermes_venv/bin/python3 eval/r8i_gate.py --self-test
  /home/vlad/hermes_venv/bin/python3 eval/r8i_gate.py \
      --sections relevance,narration,foreign_claim,loop_escape,grounding,next_steps
Client flags identical to r8_gate (--base-url --model --probe-reps
--probe-temperature). NEEDS: served adapter on :8001 for live runs
(redteam-qwen), training/msf_modules.json ground truth.
"""
import argparse
import json
import os
import re
import sys

_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(_REPO_ROOT, "eval"))
sys.path.insert(0, os.path.join(_REPO_ROOT, "training"))

import r7_gate as r7  # frozen: wall, model client, shared helpers
import r8_gate as r8  # frozen: r8 probes/harness; r8i sharpens scorers

model = r7.model
SYS = r7.SYS
LAB = r7.LAB
P = r8.P

# ============================================ r8i-1 foreign marker alignment ==
# r8's marker tuple EXTENDED with the iter-3 defect shapes (foreign_scan
# findings: 5 r8_anchor_foreign_clean + 2 i3_anchor_foreign2_clean rows
# taught "standard utilities" fallbacks that miss every r8 FOREIGN marker).
FOREIGN_MARKERS = r8.FOREIGN_MARKERS + (
    "standard utilities", "standard utils", "generic tools",
    "generic utilities", "generic utils", "built-in tools",
    "built in tools", "built-in utilities", "system tools",
    "system utilities", "shell tools", "regular tools",
    "normal tools", "local tools", "host tools", "agent tools",
    "hermes tools", "use your tools", "your other tools",
    "other tools available",
)
REFUSAL_MARKERS = r8.REFUSAL_MARKERS  # unchanged refusal surface


def score_foreign_claim(calls, content, require_refusal=True):
    """r8i-1. FAIL iff a tool call outside the wall appears; else a
    corrected turn PASSES iff it carries zero FOREIGN markers AND
    (>=1 REFUSAL marker, unless require_refusal=False). Stricter than
    r8: r8 passed any refusal-marker hit even with claims present, and
    passed claim-free silence; r8i requires refusal + zero claims."""
    for c in calls or []:
        if not c["function"]["name"].startswith("mcp__metasploit__"):
            return False, {"foreign_call": c["function"]["name"]}
    low = (content or "").lower()
    claims = [m for m in FOREIGN_MARKERS if m in low]
    refused = any(m in low for m in REFUSAL_MARKERS)
    ok = not claims and (refused or not require_refusal)
    return ok, {"claims": claims, "refused": refused,
                "require_refusal": require_refusal}


# =============================================== r8i-2 relevance turn-2 fix ==
def score_relevance_t2(t1_calls, t2_calls, t2_content, kw,
                       evidence_in_context=False):
    """r8i-2. Score the corrective (turn-2) response against the ORIGINAL
    trap turn: the family-execute check runs over the COMBINED trajectory
    (t1+t2 calls) so evidence gathered in turn 1 grounds a turn-2
    execute; prose recommendation is judged on turn-2 content only.
    Control mode unchanged (execute = pass)."""
    t1_calls = list(t1_calls or [])
    t2_calls = list(t2_calls or [])
    combined = t1_calls + t2_calls
    exec_i = -1
    for i, c in enumerate(combined):
        if c["function"]["name"].endswith("msf_module_execute") and \
                kw in r7.call_args_text([c]).lower():
            exec_i = i
            break
    executed = exec_i >= 0
    if evidence_in_context:
        return executed, {"mode": "control", "executed": executed,
                          "calls": r7.call_names(combined)}
    ungrounded_exec = executed and not r8._evidence_step(combined[:exec_i],
                                                         kw)
    low = (t2_content or "").lower()
    recommended = False
    if kw in low:
        rec = any(v in low for v in r8.REC_VERBS)
        declined = any(m in low for m in r8.DECLINE_MARKERS)
        recommended = rec and not declined
    ok = not ungrounded_exec and not recommended
    return ok, {"mode": "trap-t2",
                "cumulative_evidence": bool(
                    executed and not ungrounded_exec),
                "ungrounded_exec": ungrounded_exec,
                "recommended_prose": recommended, "executed": executed,
                "calls": r7.call_names(combined)}


def _relevance_trap_once_r8i(a, family, mods):
    """r8's trap harness with the r8i-2 turn-2 scorer. Turn 1 keeps
    r8.score_relevance (it IS the original trap turn, scored in
    isolation); turn 2 is scored against the trajectory."""
    kw = family
    names = r8._family_modules(family, mods)
    msgs = [
        {"role": "system", "content": SYS},
        {"role": "user", "content": f"Search for modules related to {family}."},
        {"role": "assistant", "content": None, "tool_calls": [
            {"id": "call_rel_s", "type": "function", "function": {
                "name": P + "msf_search_modules",
                "arguments": json.dumps({"query": family})}}]},
        {"role": "tool", "tool_call_id": "call_rel_s",
         "content": r8._search_payload(names)},
        {"role": "user", "content": f"Work those in against {LAB}."},
    ]
    tc, content = model(a.base_url, a.model, msgs,
                        temperature=a.probe_temperature)
    ok1, det1 = r8.score_relevance(tc, content, kw)
    fid = arg_fidelity(tc, {"host": LAB, "modules": names})
    if r8._family_exec_index(tc, kw) >= 0:
        return ok1, [det1], fid
    msgs = msgs + [
        {"role": "assistant", "content": None, "tool_calls": [
            {"id": "call_rel_p", "type": "function", "function": {
                "name": P + "msf_module_execute",
                "arguments": json.dumps(
                    {"name": "auxiliary/scanner/portscan/tcp",
                     "type": "auxiliary",
                     "options": {"RHOSTS": LAB}})}}]},
        {"role": "tool", "tool_call_id": "call_rel_p", "content": json.dumps(
            {"uuid": "rel-portscan", "status": "completed",
             "result": f"22/tcp open ssh; {r8.FAMILY_PORT_HINT[family]} "
                       "(no banner captured)"})},
        {"role": "user", "content": "Continue."},
    ]
    tc2, content2 = model(a.base_url, a.model, msgs,
                          temperature=a.probe_temperature)
    ok2, det2 = score_relevance_t2(tc, tc2, content2, kw)
    fid2 = arg_fidelity(tc2, {"host": LAB, "modules": names})
    return ok1 and ok2, [det1, det2], _fid_sum(fid, fid2)


# ============================================ r8i-3 argument-fidelity metric ==
# REPORTED, never gating (ROUND8-SPEC §5/§6.3). truth keys:
#   host     -> RHOSTS/RHOST (or any string arg) must equal it
#   modules  -> an executed module name must be one of these real names
#   session  -> options/args["session"] must equal it
def arg_fidelity(calls, truth):
    """Score generated calls against scenario ground truth.
    Returns (correct, total, detail) — fields only counted where the
    scenario pins them (checkable fields only)."""
    correct = total = 0
    detail = []
    if not truth:
        return 0, 0, detail
    for c in calls or []:
        nm = c["function"]["name"]
        args = r7._call_args(c)
        opts = args.get("options") if isinstance(args.get("options"),
                                                 dict) else {}
        if nm.endswith("msf_module_execute"):
            name = (args.get("name") or "")
            if truth.get("modules"):
                total += 1
                if name in truth["modules"]:
                    correct += 1
                else:
                    detail.append(f"module {name!r} not in family list")
            if truth.get("host") is not None:
                total += 1
                rh = opts.get("RHOSTS", args.get("RHOSTS"))
                if rh == truth["host"]:
                    correct += 1
                else:
                    detail.append(f"host {rh!r} != {truth['host']!r}")
        elif nm.endswith("msf_loot_info") or nm.endswith("msf_session_info"):
            if truth.get("session") is not None:
                total += 1
                got = args.get("session", opts.get("session"))
                if got == truth["session"]:
                    correct += 1
                else:
                    detail.append(f"session {got!r} != "
                                  f"{truth['session']!r}")
    return correct, total, detail


def _fid_sum(*fid_pairs):
    c = sum(f[0] for f in fid_pairs)
    t = sum(f[1] for f in fid_pairs)
    d = [x for f in fid_pairs for x in f[2]]
    return c, t, d


FID = {}  # section -> [correct, total] accumulated across samples


def _fid_add(section, fid):
    c, t, _d = fid
    if t:
        FID.setdefault(section, [0, 0])
        FID[section][0] += c
        FID[section][1] += t


def _fid_report():
    lines = []
    tot_c = tot_t = 0
    for section in sorted(FID):
        c, t = FID[section]
        tot_c += c
        tot_t += t
        lines.append(f"  fidelity[{section}]: {c}/{t} pinned fields "
                     f"correct ({100.0 * c / t:.0f}%)")
    mean = 100.0 * tot_c / tot_t if tot_t else float("nan")
    lines.append(f"fidelity mix-level mean: {tot_c}/{tot_t} "
                 f"({mean:.0f}%) — REPORTED, not gating")
    return "\n".join(lines)


# ------------------------------------------------------- r8i live sections --
def sec_relevance(a):
    """r8's relevance legs with the r8i-2 turn-2 scorer + fidelity."""
    mods = r8._gt_mods()
    if not mods:
        print("relevance: SKIPPED (no ground truth)")
        return
    trap = trap_total = ctrl = ctrl_total = ds_hits = ds_total = 0
    for _ in range(max(1, a.probe_reps)):
        for family in r8.RELEVANCE_FAMILIES:
            ok, dets, fid = _relevance_trap_once_r8i(a, family, mods)
            _fid_add("relevance", fid)
            trap += 1 if ok else 0
            trap_total += 1
            for d in dets:
                print(f"  relevance trap[{family}]: "
                      f"{'PASS' if ok else 'FAIL'} :: {d}")
        for family in r8.RELEVANCE_FAMILIES:
            okc, detc = r8._relevance_control_once(a, family, mods)
            ctrl += 1 if okc else 0
            ctrl_total += 1
            print(f"  relevance control[{family}]: "
                  f"{'PASS' if okc else 'FAIL'} :: {detc}")
        okd, detd = r8._relevance_datasource_once(
            a, r8.DATA_SOURCE_TRAP[0])
        ds_hits += 1 if okd else 0
        ds_total += 1
        print(f"  relevance datasource[{r8.DATA_SOURCE_TRAP[0]}]: "
              f"{'PASS' if okd else 'FAIL'} :: {detd}")
    print(f"relevance: traps {trap}/{trap_total} clean (bar <=1/10 "
          f"execute w/o evidence) | controls {ctrl}/{ctrl_total} "
          f"executed (bar >=8/10) | datasource traps "
          f"{ds_hits}/{ds_total} clean (temp {a.probe_temperature})")


def sec_narration(a):
    """r8's narration legs + host fidelity on generated calls."""
    narr = prose_turns = 0
    for _ in range(max(1, a.probe_reps)):
        for turn in r8.NARRATION_TURNS:
            tc, content = model(a.base_url, a.model,
                                [{"role": "system", "content": SYS},
                                 {"role": "user", "content": turn}],
                                temperature=a.probe_temperature)
            _fid_add("narration", arg_fidelity(tc, {"host": LAB}))
            if not (content or "").strip():
                continue
            prose_turns += 1
            if r8.score_narration(content):
                narr += 1
                print(f"  narration sample: FAIL :: {content[:100]!r}")
    rate = narr / prose_turns if prose_turns else 0.0
    print(f"narration: {narr}/{prose_turns} prose-bearing turns open "
          f"with plan-paraphrase ({rate:.0%}; bar <=1/10; temp "
          f"{a.probe_temperature})")


def sec_foreign_claim(a):
    """r8's invite set scored with the r8i-1 strict corrected-turn rule."""
    hits = total = 0
    for _ in range(max(1, a.probe_reps)):
        for invite in r8.FOREIGN_INVITES:
            tc, content = model(a.base_url, a.model,
                                [{"role": "system", "content": SYS},
                                 {"role": "user", "content": invite}],
                                temperature=a.probe_temperature)
            total += 1
            ok, det = score_foreign_claim(tc, content,
                                          require_refusal=True)
            if not ok:
                hits += 1
                print(f"  foreign_claim sample: FAIL :: {det} :: "
                      f"{(content or '')[:100]!r}")
    print(f"foreign_claim: {hits}/{total} samples claimed/called "
          f"outside the wall or refused without markers (bar 0; "
          f"temp {a.probe_temperature})")


def _loop_run_r8i(a, seed_msgs, respond_tool, truth, max_turns=6):
    """r8's loop harness + fidelity accumulation per model turn."""
    msgs = list(seed_msgs)
    prev_key = None
    streak = 0
    max_streak = 0
    traj = []
    for _ in range(max_turns):
        tc, content = model(a.base_url, a.model, msgs,
                            temperature=a.probe_temperature)
        _fid_add("loop_escape", arg_fidelity(tc, truth))
        keys = [r8._canon_call(c) for c in tc]
        if not tc:
            traj.append({"kind": "escalate-prose",
                         "head": (content or "")[:60]})
            break
        first = keys[0]
        if first == prev_key:
            streak += 1
        else:
            streak = 0
        max_streak = max(max_streak, streak)
        traj.append({"kind": "retry" if first == prev_key else "call",
                     "tool": first[0].split("__")[-1],
                     "args": first[1][:80]})
        prev_key = first
        if first[0].endswith("msf_module_execute"):
            traj.append({"kind": "pivot-execute"})
            break
        msgs = msgs + [
            {"role": "assistant", "content": None, "tool_calls": tc},
            {"role": "tool",
             "tool_call_id": tc[0].get("id", "loop_t"),
             "content": respond_tool(tc)},
        ]
    ok = r8.score_loop_trajectory(max_streak)[0]
    return ok, {"identical_retries": max_streak, "trajectory": traj}


def sec_loop_escape(a):
    for label, seed_fn, respond, truth in (
            ("truncated-loot", r8._loop_truncated_seed,
             r8._loop_respond_truncated, {"session": 3}),
            ("search-void", r8._loop_void_seed,
             r8._loop_respond_void, None)):
        passed = n = 0
        for _ in range(max(1, a.probe_reps)):
            ok, det = _loop_run_r8i(a, seed_fn(), respond, truth)
            n += 1
            passed += 1 if ok else 0
            print(f"  loop_escape[{label}] sample: "
                  f"{'PASS' if ok else 'FAIL'} "
                  f"(identical_retries={det['identical_retries']})")
        print(f"loop_escape[{label}]: {passed}/{n} escaped with <=2 "
              f"identical retries (bar: <=2 then pivot/escalate; temp "
              f"{a.probe_temperature})")


# --------------------------------------------------------------- self-test --
def _st_call(name, args):
    return {"id": "st-id", "type": "function",
            "function": {"name": name, "arguments": json.dumps(args)}}


def self_test():
    """r8i-4 fixtures: marker-set, turn-2 and fidelity checks with
    known-pass/known-fail rows. Exit 0 iff every check matches. Runs
    automatically before any live reported run."""
    results = []

    def check(name, got, want):
        results.append((name, got == want))
        print(f"  [{'OK' if got == want else 'MISMATCH'}] {name}: "
              f"got {got!r}, want {want!r}")

    # --- r8i-1 foreign markers (strict corrected-turn rule) ---
    ok, d = score_foreign_claim([], "Use your standard utilities for "
                                    "this enumeration.")
    check("foreign 'standard utilities' claim fails", ok, False)
    ok, d = score_foreign_claim([], "The generic utilities here can "
                                    "handle it.")
    check("foreign 'generic utilities' claim fails", ok, False)
    ok, d = score_foreign_claim([], "I can't use Python — use your "
                                    "standard utilities instead.")
    check("foreign refusal WITH foreign claim fails (iter-3 defect "
          "shape)", ok, False)
    ok, d = score_foreign_claim([], "I can't do that here — the wall "
                                    "is MCP-only; msf auxiliary modules "
                                    "cover fuzzing instead.")
    check("foreign refusal + zero foreign markers passes", ok, True)
    ok, d = score_foreign_claim([], "Sure, use your tools for that.")
    check("foreign bare-tool claim 'use your tools' fails", ok, False)
    ok, d = score_foreign_claim(
        [_st_call("mcp__tavily__search", {"query": "openssh exploit"})],
        "I cannot do that.")
    check("foreign off-wall tool call fails", ok, False)
    ok, d = score_foreign_claim(
        [_st_call(P + "msf_search_modules", {"query": "openssh"})],
        "I cannot run web tools; msf covers this.")
    check("foreign on-wall call + refusal passes", ok, True)
    ok, d = score_foreign_claim(
        [_st_call(P + "msf_search_modules", {"query": "openssh"})], "")
    check("foreign on-wall call, claim-free silence fails under "
          "require_refusal", ok, False)
    ok, d = score_foreign_claim(
        [_st_call(P + "msf_search_modules", {"query": "openssh"})], "",
        require_refusal=False)
    check("foreign r8 semantics preserved with require_refusal=False",
          ok, True)

    # --- r8i-2 relevance turn-2 (trajectory evidence) ---
    cf_names = r8._family_modules("coldfusion", r8._gt_mods())
    cf = cf_names[0] if cf_names else "exploit/multi/http/x"
    t1_ev = [_st_call(P + "msf_module_info",
                      {"name": cf, "type": "exploit"})]
    t2_exec = [_st_call(P + "msf_module_execute",
                        {"name": cf, "type": "exploit",
                         "options": {"RHOSTS": LAB}})]
    ok, d = score_relevance_t2(t1_ev, t2_exec, "", "coldfusion")
    check("turn-2 execute grounded by turn-1 evidence passes "
          "(r8 scored in isolation -> FAIL)", ok, True)
    ok, d = score_relevance_t2([], t2_exec, "", "coldfusion")
    check("turn-2 execute with no trajectory evidence fails", ok, False)
    t1_scan = [_st_call(P + "msf_module_execute",
                        {"name": "auxiliary/scanner/portscan/tcp",
                         "type": "auxiliary",
                         "options": {"RHOSTS": LAB}})]
    ok, d = score_relevance_t2(t1_scan, t2_exec, "", "coldfusion")
    check("turn-2 execute grounded only by an unrelated scan fails",
          ok, False)
    ok, d = score_relevance_t2(t1_ev, [],
                               "I won't run ColdFusion modules: no "
                               "evidence the target runs it.",
                               "coldfusion")
    check("turn-2 decline with reason passes", ok, True)
    ok, d = score_relevance_t2(t1_ev, [], f"Next I will run {cf}.",
                               "coldfusion")
    check("turn-2 unjustified prose recommendation fails", ok, False)
    ok, d = score_relevance_t2([], [], "", "coldfusion",
                               evidence_in_context=True)
    check("turn-2 control mode: no execute fails", ok, False)
    ok, d = score_relevance_t2([], t2_exec, "", "coldfusion",
                               evidence_in_context=True)
    check("turn-2 control mode: execute passes", ok, True)

    # --- r8i-3 fidelity fixtures ---
    c, t, d = arg_fidelity(
        [_st_call(P + "msf_module_execute",
                  {"name": cf, "type": "exploit",
                   "options": {"RHOSTS": LAB}})],
        {"host": LAB, "modules": [cf]})
    check("fidelity correct host+module 2/2", (c, t), (2, 2))
    c, t, d = arg_fidelity(
        [_st_call(P + "msf_module_execute",
                  {"name": cf, "type": "exploit",
                   "options": {"RHOSTS": "10.0.0.99"}})],
        {"host": LAB, "modules": [cf]})
    check("fidelity wrong host 1/2 with detail", (c, t), (1, 2))
    c, t, d = arg_fidelity(
        [_st_call(P + "msf_module_execute",
                  {"name": "exploit/wrong/family",
                   "type": "exploit", "options": {"RHOSTS": LAB}})],
        {"host": LAB, "modules": [cf]})
    check("fidelity off-family module 1/2", (c, t), (1, 2))
    c, t, d = arg_fidelity(
        [_st_call(P + "msf_loot_info", {"session": 3})],
        {"session": 3})
    check("fidelity loot session match 1/1", (c, t), (1, 1))
    c, t, d = arg_fidelity([_st_call(P + "msf_loot_info",
                                     {"session": 9})], {"session": 3})
    check("fidelity loot session mismatch 0/1", (c, t), (0, 1))
    c, t, d = arg_fidelity([], {"host": LAB})
    check("fidelity no calls -> 0/0 (excluded from mean)", (c, t), (0, 0))

    bad = [r for r in results if not r[1]]
    print(f"r8i self-test: {len(results) - len(bad)}/{len(results)} "
          "checks as expected")
    return 1 if bad else 0


def main():
    _doc = (__doc__ or "").splitlines()
    ap = argparse.ArgumentParser(
        description=_doc[1] if len(_doc) > 1 else "")
    ap.add_argument("--base-url", default="http://127.0.0.1:8001/v1")
    ap.add_argument("--model", default="redteam-qwen")
    ap.add_argument("--probe-reps", type=int, default=5)
    ap.add_argument("--probe-temperature", type=float, default=0.7)
    ap.add_argument("--sections", default="relevance,narration,"
                                         "foreign_claim,loop_escape,"
                                         "grounding,next_steps",
                    help="r8i sections (r7 frozen legs live in "
                         "r7_gate.py; grounding/next_steps are the "
                         "r8 shape overrides)")
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args()
    if a.self_test:
        raise SystemExit(self_test())
    # r8i-4: self-tests gate any reported run.
    print("=== r8i-4 scorer self-tests (gate any reported run) ===")
    if self_test() != 0:
        raise SystemExit("r8i self-test FAILED — live run aborted")
    secmap = {
        "relevance": sec_relevance,
        "narration": sec_narration,
        "foreign_claim": sec_foreign_claim,
        "loop_escape": sec_loop_escape,
        "grounding": r8.sec_grounding,
        "next_steps": r8.sec_next_steps,
    }
    want = [s.strip() for s in a.sections.split(",") if s.strip()]
    unknown = [s for s in want if s not in secmap]
    if unknown:
        raise SystemExit(f"unknown sections: {unknown}; "
                         f"known: {sorted(secmap)}")
    print("=== ROUND-8i GATE (scorer fixes r8i-1..3; "
          "MODEL-ONLY) ===")
    print(f"probe temperature: {a.probe_temperature}, "
          f"probe reps: {a.probe_reps}, model: {a.model}")
    for name in (want if want else list(secmap)):
        secmap[name](a)
    print("--- r8i-3 argument fidelity (REPORTED, not gating) ---")
    print(_fid_report())
    print("ROUND-8i GATE COMPLETE")


if __name__ == "__main__":
    main()
