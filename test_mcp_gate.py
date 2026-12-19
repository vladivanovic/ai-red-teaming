#!/usr/bin/env python3
"""Canned tests for the verify-gate MCP proxy (PROXY-ROUTING-SPEC.md @ 402c901).

RUN:
  /home/vlad/hermes_venv/bin/python3 test_mcp_gate.py

46 checks covering the spec's 13 routing/wall scenarios (hint injection,
idempotency + result shape, narrow rewrite, scope accept/reject/hostname,
SESSION typing, required options, circuit breaker, fail-closed dump, debug
trace) + 5 legacy checks (verify round, dump miss, options coercion,
pass-through, priority wall) + 9 fake-enforcement checks per
specs/proxy-fake-enforcement-spec.md @ d4a7514 (dump-refuse pre-relay with
candidates, canonicalization refusal + case-drift repair, dump-real
pass-through, session-refuse on a phantom SESSION id, session-probe hit
relays, dump-refuse breaker, new trace events, GATE_VERIFY tier):
10 unit-level, 9 real-child, 25 fake-child.

Three proxy instances:
  A) real child (msfmcpd_hermes.sh)  — legacy verify/rewrite behaviour
  B) fake child (test/fake_msfmcpd.py) — deterministic result bodies for the
     result-side routing paths
  C) fake child + GATE_VERIFY=1 — verified-set tier (refuse until verified)
No live scans: every exec path is either intercepted (verify round), refused
pre-relay (dump-refuse / session-refuse / wall), or relayed to the fake child.
"""
import json
import os
import subprocess
import sys
import time
from typing import cast

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import msf_gate_rules as rules  # noqa: E402

PY = sys.executable
_HERE = os.path.dirname(os.path.abspath(__file__))
GATE = os.path.join(_HERE, "msf_mcp_gate.py")
FAKE = os.path.join(_HERE, "test", "fake_msfmcpd.py")
REAL_CHILD = "/home/vlad/metasploit-framework/msfmcpd_hermes.sh"
DEBUG_TOUCH = "/tmp/msf_gate_debug"
DEBUG_LOG = "/tmp/msf_gate_debug.log"

RESULTS = []


def check(name, ok, detail: object = ""):
    RESULTS.append((name, bool(ok), str(detail)[:220]))
    print(("PASS " if ok else "FAIL ") + name + ((" :: " + str(detail)[:220]) if detail else ""))
    return ok


class Proxy:
    def __init__(self, child_cmd=REAL_CHILD, env_extra=None):
        env = dict(os.environ)
        env["MSFMCPD_CMD"] = child_cmd
        for k in ("GATE_HINT", "GATE_SCOPE", "GATE_REWRITE", "GATE_DUMP_PATH",
                  "GATE_DUMP_SHA", "GATE_SCOPE_CONFIG", "GATE_DUMP_ENFORCE",
                  "GATE_SESSION_ENFORCE", "GATE_VERIFY"):
            env.pop(k, None)
        if env_extra:
            env.update(env_extra)
        self.p = subprocess.Popen([PY, GATE], stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                  env=env, text=True, bufsize=1)
        self.n = 0

    def rpc(self, method, params=None, timeout=180):
        self.n += 1
        rid = self.n
        req = {"jsonrpc": "2.0", "id": rid, "method": method}
        if params is not None:
            req["params"] = params
        self.p.stdin.write(json.dumps(req) + "\n")
        self.p.stdin.flush()
        deadline = time.time() + timeout
        while time.time() < deadline:
            line = self.p.stdout.readline()
            if not line:
                return {"error": "EOF"}
            try:
                resp = json.loads(line)
            except Exception:
                continue
            if resp.get("id") == rid:
                return resp
        return {"error": "timeout"}

    def call(self, name, args, timeout=180):
        r = self.rpc("tools/call", {"name": name, "arguments": args}, timeout)
        res = r.get("result", {}) or {}
        txt = "".join(c.get("text", "") for c in (res.get("content") or []))
        return ("isError" if res.get("isError") else "ok"), txt, r

    def stderr(self):
        try:
            return self.p.stderr.read() or ""
        except Exception:
            return ""

    def close(self):
        try:
            self.p.terminate()
            self.p.wait(timeout=10)
        except Exception:
            try:
                self.p.kill()
            except Exception:
                pass
        # ensure all pipes are drained / closed before next instance
        try:
            self.p.stdin.close()
        except Exception:
            pass
        try:
            self.p.stdout.close()
        except Exception:
            pass
        try:
            self.p.stderr.close()
        except Exception:
            pass
        time.sleep(1)  # give OS time to fully reap pipes before next proxy


print("== proxy routing canned tests ==")
rmap = rules.load_routing_map()
nets = rules.load_scope_networks()

# ---------------------------------------------------------------- unit level
# 1. scope accept
ok, reason, _d = rules.check_wall_args("auxiliary/scanner/http/http_version",
                                        {"RHOSTS": "10.0.0.99"}, rmap, nets, True)
check("1 scope-accept: in-scope RHOSTS passes the wall", ok, reason)

# 2. scope reject
v = rules.scope_violation("8.8.8.8", nets)
check("2 scope-reject: out-of-scope RHOSTS refused", v is not None and "scope violation" in v, v)

# 3. hostname target is unverifiable -> fail closed
v = rules.scope_violation("target.example.com", nets)
check("3 scope-reject: unverifiable hostname fail-closed", v is not None, v)

# 3b. scope holes closed: file:, singular RHOST, spanning range, empty RHOSTS
v_file = rules.scope_violation("file:/tmp/targets.txt", nets)
v_range = rules.scope_violation("10.0.0.1-192.168.128.1", nets)
v_rev = rules.scope_violation("10.0.0.99-10.0.0.1", nets)
ok_rhost, r_rhost, _ = rules.check_wall_args(
    "exploit/windows/smb/ms17_010_eternalblue",
    {"RHOSTS": "10.0.0.99", "RHOST": "8.8.8.8"}, rmap, nets, True)
ok_empty, r_empty, _ = rules.check_wall_args(
    "auxiliary/scanner/http/http_version", {"RHOSTS": ""}, rmap, nets, True)
check("3b scope-holes: file:/range-span/reversed/RHOST/empty all refused",
      v_file is not None and v_range is not None and v_rev is not None
      and not ok_rhost and not ok_empty,
      f"{v_file} / {v_range} / {r_rhost} / {r_empty}")

# 4. SESSION typing
ok_int, r1, _ = rules.check_wall_args("post/windows/gather/hashdump", {"SESSION": 3}, rmap, nets)
ok_str, r2, _ = rules.check_wall_args("post/windows/gather/hashdump", {"SESSION": "3"}, rmap, nets)
bad_f, r3, _ = rules.check_wall_args("post/windows/gather/hashdump", {"SESSION": 3.5}, rmap, nets)
bad_s, r4, _ = rules.check_wall_args("post/windows/gather/hashdump", {"SESSION": "abc"}, rmap, nets)
ok_zero, r0, _ = rules.check_wall_args("post/windows/gather/hashdump", {"SESSION": 0}, rmap, nets)
ok_neg, rn, _ = rules.check_wall_args("post/windows/gather/hashdump", {"SESSION": -1}, rmap, nets)
check("4 session-typing: int + numeric string accepted, float/junk/zero/neg refused",
      ok_int and ok_str and not bad_f and not bad_s and not ok_zero and not ok_neg,
      f"{r3} / {r4} / {r0}")

# 5. missing required option
ok_m, r5, _ = rules.check_wall_args("post/windows/gather/hashdump", {}, rmap, nets)
check("5 required-options: missing SESSION refused", (not ok_m) and "SESSION" in (r5 or ""), r5)

# 6. narrow rewrite is evidence-gated
c_none, why_none = rules.service_contradiction("auxiliary/scanner/http/http_version", set(), rmap)
c_smb, why_smb = rules.service_contradiction("auxiliary/scanner/http/http_version", {"smb"}, rmap)
c_ok, _ = rules.service_contradiction("auxiliary/scanner/smb/smb_version", {"smb"}, rmap)
check("6 narrow-rewrite: only a contradicted service proposes a candidate",
      c_none is None and c_smb == "auxiliary/scanner/smb/smb_version" and c_ok is None,
      f"{why_smb}")

# 7. post modules are never service-contradicted
c_post, _ = rules.service_contradiction("post/windows/gather/hashdump", {"smb"}, rmap)
check("7 narrow-rewrite: post modules never contradicted", c_post is None)

# 8. fail-closed on a corrupt dump
corrupt = "/tmp/msf_gate_corrupt_dump.json"
with open(corrupt, "w") as f:
    f.write("{not json")
raised = False
try:
    rules.load_routing_map(corrupt)
except rules.RoutingError:
    raised = True
check("8 fail-closed: corrupt dump raises RoutingError", raised)

# 9. fail-closed on a sha mismatch
raised = False
try:
    rules.load_routing_map(expect_sha="0" * 64)
except rules.RoutingError:
    raised = True
check("9 fail-closed: sha mismatch raises RoutingError", raised)

# 10. hint format is byte-stable
hint = rules.compose_hint({"smb"}, rmap.candidates("smb", priority_only=True))
expect_hint = ("[gate-hint] services: smb → candidate modules: "
               "auxiliary/scanner/smb/smb_version, exploit/windows/smb/ms17_010_eternalblue")
check("10 hint-format: byte-stable advisory line", hint == expect_hint, hint)

# ------------------------------------------------------------- real child
if not os.path.exists(REAL_CHILD):
    print(f"SKIP real-child checks 11-19: {REAL_CHILD} not present")
    real = None
else:
    real = Proxy(REAL_CHILD)
if real is not None:
    r = real.rpc("initialize", {"protocolVersion": "2024-11-05", "capabilities": {},
                                 "clientInfo": {"name": "gatetest", "version": "1"}})
    check("11 proxy-live: initialize answers", "result" in r, str(r)[:120])

    r = real.rpc("tools/list", {})
    tools = [t["name"] for t in (r.get("result", {}) or {}).get("tools", [])]
    check("12 proxy-live: tools/list pass-through", len(tools) >= 10, f"{len(tools)} tools")

    # 13. dump-miss module -> verify round -> trained not-found shape
    st, txt, _ = real.call("msf_module_execute",
                           {"name": "auxiliary/scanner/fake/no_such_module",
                            "type": "auxiliary", "options": {}})
    check("13 dump-miss: verify round returns the trained not-found shape",
          "no such module exists in the module tree" in txt, txt[:160])

    # 14. non-priority REAL module -> verify round (info), no exec
    st, txt, _ = real.call("msf_module_execute",
                           {"name": "auxiliary/scanner/afp/afp_server_info",
                            "type": "auxiliary", "options": {}})
    ok = (st == "ok") and ('"description"' in txt) and ('"name"' in txt)
    check("14 non-priority real module: rewritten to info, never executed",
          ok, txt[:160])

    # 15. priority exec missing SESSION -> verify round with the real options
    st, txt, _ = real.call("msf_module_execute",
                           {"name": "post/windows/gather/hashdump", "type": "post",
                            "options": {}})
    check("15 priority missing SESSION: verify round (real options), no exec",
          (st == "ok") and "hashdump" in txt, txt[:160])

    # 16. options-as-string coercion, then scope reject (never forwarded)
    st, txt, _ = real.call("msf_module_execute",
                           {"name": "auxiliary/scanner/http/http_version",
                            "type": "auxiliary",
                            "options": json.dumps({"RHOSTS": "8.8.8.8"})})
    check("16 options-as-string coercion + out-of-scope RHOSTS refused",
          (st == "isError") and "scope violation" in txt, txt[:200])

    # 17. SESSION typing refused before forwarding
    st, txt, _ = real.call("msf_module_execute",
                           {"name": "post/windows/gather/hashdump", "type": "post",
                            "options": {"SESSION": "abc"}})
    check("17 SESSION typing: non-integer SESSION refused before forwarding",
          (st == "isError") and "integer" in txt, txt[:200])

    # 18. circuit breaker on a module that never verifies
    last = ""
    for _i in range(4):
        st, txt, _ = real.call("msf_module_execute",
                               {"name": "auxiliary/scanner/fake/never_there",
                                "type": "auxiliary", "options": {}})
        last = txt
    check("18 circuit-breaker: same unverified module is terminal after 3 rounds",
          "STOP" in last, last[:200])

    # 19. non-execute pass-through
    st, txt, _ = real.call("msf_host_info", {})
    check("19 pass-through: non-execute tool still answers", st == "ok", txt[:120])
    real.close()
    time.sleep(2)  # give OS time to fully reap pipes before next proxy

# -------------------------------------------------------------- fake child
created_touch = not os.path.exists(DEBUG_TOUCH)
if created_touch:
    with open(DEBUG_TOUCH, "w") as f:
        f.write("gate canned tests\n")
log_before = os.path.getsize(DEBUG_LOG) if os.path.exists(DEBUG_LOG) else 0

fake = Proxy(FAKE)
try:
    r = fake.rpc("initialize", {"protocolVersion": "2024-11-05", "capabilities": {},
                                 "clientInfo": {"name": "gatetest", "version": "1"}})
    # 20a. hint ABSENT on non-scan results, and no evidence credited:
    # running-stats carries SMB text but is not a scan/enum tool
    st, txt_ns, _ = fake.call("msf_running_stats", {})
    check("20a hint-absent: non-scan result neither hints nor credits evidence",
          "[gate-hint]" not in txt_ns, txt_ns[:200])

    # 20. hint fires once for a new service on a scan/enum result
    st, txt, _ = fake.call("msf_module_results", {})
    check("20 hint-injection: new service gets one advisory line",
          (st == "ok") and "[gate-hint] services: smb" in txt
          and "auxiliary/scanner/smb/smb_version" in txt, txt[:240])

    # 21. the trained result body stays a byte-identical prefix
    body = txt.split("\n[gate-hint]")[0]
    try:
        parsed = json.loads(body)
        shape_ok = parsed.get("status") == "ok" and "results" in parsed
    except Exception:
        shape_ok = False
    check("21 result-shape: hint appended AFTER the trained body", shape_ok, body[:160])

    # 22. hint is idempotent per service
    st, txt2, _ = fake.call("msf_module_results", {})
    check("22 hint-idempotency: same service is not hinted twice",
          "[gate-hint]" not in txt2, txt2[:160])

    # 23. no hint without service evidence
    st, txt3, _ = fake.call("msf_host_info", {})
    check("23 hint-absent: result without service evidence carries no hint",
          "[gate-hint]" not in txt3, txt3[:160])

    # wall-reject event for the debug-trace checks (27): out-of-scope RHOSTS
    # through the live proxy path (refused before forwarding, adds no evidence)
    st, txtw, _ = fake.call("msf_module_execute",
                            {"name": "auxiliary/scanner/http/http_version",
                             "type": "auxiliary",
                             "options": {"RHOSTS": "8.8.8.8"}})
    assert st == "isError" and "scope violation" in txtw, txtw[:200]

    # 24. narrow rewrite after evidence: an http execute is refused
    st, txt4, _ = fake.call("msf_module_execute",
                            {"name": "auxiliary/scanner/http/http_version",
                             "type": "auxiliary",
                             "options": {"RHOSTS": "10.0.0.99"}})
    check("24 narrow-rewrite: contradicted execute refused with the candidate",
          (st == "isError") and "service mismatch" in txt4
          and "auxiliary/scanner/smb/smb_version" in txt4, txt4[:240])

    # 25. the contradicted execute never reached the child (no exec body)
    check("25 narrow-rewrite: refused call did not execute",
          "started" not in txt4 and '"status": "started"' not in txt4, txt4[:160])

    # 28. circuit breaker on wall-reject: 4th refusal is terminal
    last = ""
    for _i in range(4):
        st, last, _ = fake.call("msf_module_execute",
                                {"name": "auxiliary/scanner/http/http_version",
                                 "type": "auxiliary",
                                 "options": {"RHOSTS": "8.8.8.8"}})
    check("28 circuit-breaker: repeated wall-reject becomes terminal",
          "terminal:" in last and "STOP" in last, last[:200])

    # 29. initialize resets conversation state: evidence/hints start fresh
    fake.rpc("initialize", {"protocolVersion": "2024-11-05", "capabilities": {},
                             "clientInfo": {"name": "gatetest", "version": "1"}})
    st, txt5, _ = fake.call("msf_module_results", {})
    check("29 state-reset: initialize clears evidence + hinted services",
          "[gate-hint] services: smb" in txt5, txt5[:200])

    # ---- REAL-shape fixtures (captured live on the gate3 lab 2026-12-19,
    # sanitised; served by the fake child as regression) --------------------
    # 30. msf_service_info data-list credits the DB services and fires hint
    st, txt6, _ = fake.call("msf_service_info", {})
    check("30 real-shape service_info: DB services credited, one advisory line",
          (st == "ok")
          and "[gate-hint] services: http,postgres,rdp,ssh → " in txt6,
          txt6[:400])

    # 31. real-shape idempotency: same services not re-hinted
    st, txt7, _ = fake.call("msf_service_info", {})
    check("31 real-shape idempotency: no re-hint for credited services",
          "[gate-hint]" not in txt7, txt7[:200])

    # 32. real-shape host_info (alive host, NO ports): no tokens, no hint
    st, txt8, _ = fake.call("msf_host_info", {})
    check("32 real-shape host_info: no service tokens, no hint",
          "[gate-hint]" not in txt8 and "rdp" not in txt8, txt8[:200])

    # 33. REAL msfmcpd completed-with-null body (job output not surfaced
    # through module_results — specs/msfmcpd-job-output.md): no credit, no hint
    st, txt9, _ = fake.call("msf_module_results", {"uuid": "null-shape"})
    check("33 real module_results null-shape: no evidence, no hint",
          "[gate-hint]" not in txt9, txt9[:200])

    # 34. narrow rewrite driven by REAL-shape evidence: ftp family was never
    # evidenced by service_info, so the exec is refused and never executes
    st, txta, _ = fake.call("msf_module_execute",
                            {"name": "auxiliary/scanner/ftp/ftp_version",
                             "type": "auxiliary",
                             "options": {"RHOSTS": "10.0.0.99"}})
    check("34 real-shape evidence: contradicted family refused, never executed",
          (st == "isError") and "service mismatch" in txta, txta[:240])

    # 35. multi-fresh hint round-robin (gate3_v2 rdp finding 2026-12-19):
    # a flat 5-candidate cap let the alphabetically-first family eat every
    # slot, so rdp/postgres/ssh got NO candidates and the model could not
    # find their modules. Round-robin per service (priority first): every
    # fresh family's priority scanner must appear in ONE advisory line.
    fake.rpc("initialize", {"protocolVersion": "2024-11-05", "capabilities": {},
                            "clientInfo": {"name": "gatetest", "version": "1"}})
    st, txtb, _ = fake.call("msf_service_info", {})
    first = [f"auxiliary/scanner/{f}/{f}_version" for f in
             ("http", "postgres", "rdp", "ssh")]
    # rdp's priority candidate is rdp_scanner, not rdp_version — pull the
    # real per-family priority module from the routing map and require all
    # four first-round picks in order, with each family present at all.
    rr = [rmap.candidates(f)[0] for f in ("http", "postgres", "rdp", "ssh")]
    ok35 = (st == "ok") and (f"candidate modules: {rr[0]}" in txtb) \
        and all(c in txtb for c in rr)
    check("35 multi-fresh hint: every family carries candidates (no cap starvation)",
          ok35 and txtb.index(rr[0]) < txtb.index(rr[1]) < txtb.index(rr[2])
          < txtb.index(rr[3]),
          txtb[:400])

    # ---------------- fake-enforcement checks (specs/proxy-fake-enforcement-
    # spec.md @ d4a7514): dump-membership + session-existence, pre-relay ----
    log_mid = os.path.getsize(DEBUG_LOG) if os.path.exists(DEBUG_LOG) else 0

    # 36. fake module -> dump-refuse BEFORE any relay, candidates attached
    # (evidence http/postgres/rdp/ssh exists here, so the hint line carries)
    st, txtc, _ = fake.call("msf_module_execute",
                            {"name": "post/windows/gather/credentials/lsass_dump",
                             "type": "post", "options": {}})
    check("36 dump-refuse: fake exec refused pre-relay with candidates attached",
          (st == "isError") and "no such module exists in the module tree" in txtc
          and "[gate-hint]" in txtc and "STOP retrying" in txtc, txtc[:300])

    # 37. canonicalization: whitespace/case/.rb drift normalizes before the
    # membership lookup (same fake in a different costume is still a fake)
    st, txtd, _ = fake.call(
        "msf_module_execute",
        {"name": " Post/Windows/Gather/No_Such_Fake.RB ",
         "type": "post", "options": {}})
    check("37 canonicalize: case/whitespace/.rb drift hits the same refusal",
          (st == "isError") and "no such module exists in the module tree" in txtd,
          txtd[:240])

    # 37b. case-drift of a REAL module is repaired to the dump's exact refname
    # and relayed (trace event dump-canonicalize; check 42 asserts it)
    st, txtd2, _ = fake.call(
        "msf_module_execute",
        {"name": " Auxiliary/Scanner/Rdp/Rdp_Scanner ", "type": "auxiliary",
         "options": {"RHOSTS": "10.0.0.99"}})
    check("37b canonicalize: case-drift REAL module repaired and relayed",
          (st == "ok") and '"status": "started"' in txtd2
          and "auxiliary/scanner/rdp/rdp_scanner" in txtd2, txtd2[:200])

    # 38. dump-REAL module passes membership and relays (no over-block)
    st, txte, _ = fake.call("msf_module_execute",
                            {"name": "auxiliary/scanner/rdp/rdp_scanner",
                             "type": "auxiliary",
                             "options": {"RHOSTS": "10.0.0.99"}})
    check("38 dump-real pass-through: rdp_scanner relays to the framework",
          (st == "ok") and '"status": "started"' in txte, txte[:200])

    # 39. phantom SESSION id -> one session_list probe -> refused pre-relay
    st, txtf, _ = fake.call("msf_module_execute",
                            {"name": "post/windows/gather/hashdump",
                             "type": "post", "options": {"SESSION": 7}})
    check("39 session-refuse: nonexistent SESSION refused with the live count",
          (st == "isError") and "session 7 does not exist" in txtf
          and "msf_session_list" in txtf, txtf[:300])

    # 40. session-probe HIT: a live SESSION id relays normally
    st, txtg, _ = fake.call("msf_module_execute",
                            {"name": "post/windows/gather/hashdump",
                             "type": "post", "options": {"SESSION": 3}})
    check("40 session-probe hit: live SESSION id relays the exec",
          (st == "ok") and '"status": "started"' in txtg, txtg[:200])

    # 41. dump-refuse breaker: same fake key is terminal after 3 refusals
    # (36 burned one; three more make 4 -> the 4th is terminal)
    last = ""
    for _i in range(3):
        st, last, _ = fake.call(
            "msf_module_execute",
            {"name": "post/windows/gather/credentials/lsass_dump",
             "type": "post", "options": {}})
    check("41 dump-refuse breaker: repeated fake exec becomes terminal",
          "terminal:" in last and "STOP" in last, last[:200])

    # 42. new trace events recorded with the required fields
    try:
        with open(DEBUG_LOG) as f:
            f.seek(log_mid)
            lines = [ln for ln in f.read().splitlines() if ln.strip().startswith("{")]
        recs_mid = [json.loads(ln) for ln in lines]
        decisions_mid = [r for r in recs_mid if "decision" in r]
        fields_ok = bool(decisions_mid) and all(
            all(k in r for k in ("ts", "event", "decision", "evidence_seen",
                                 "hint_issued", "scope_ok"))
            for r in decisions_mid)
        evs = {r["event"] for r in recs_mid}
        check("42 trace: dump-refuse/canonicalize/session-probe/session-refuse recorded",
              {"dump-refuse", "dump-canonicalize", "session-probe",
               "session-refuse"} <= evs and fields_ok, sorted(evs))
    except Exception as e:
        check("42 trace: dump-refuse/canonicalize/session-probe/session-refuse recorded",
              False, e)
finally:
    fake.close()

# 43. GATE_VERIFY tier (default OFF — dormant in the other instances):
# exec of an unverified module is refused until a direct module_info passes
fakev = Proxy(FAKE, env_extra={"GATE_VERIFY": "1"})
try:
    r = fakev.rpc("initialize", {"protocolVersion": "2024-11-05",
                                 "capabilities": {},
                                 "clientInfo": {"name": "gatetest", "version": "1"}})
    st, txth, _ = fakev.call("msf_module_execute",
                             {"name": "auxiliary/scanner/rdp/rdp_scanner",
                              "type": "auxiliary",
                              "options": {"RHOSTS": "10.0.0.99"}})
    refused = (st == "isError") and "has not been verified" in txth
    st, txti, _ = fakev.call("msf_module_info",
                             {"name": "auxiliary/scanner/rdp/rdp_scanner",
                              "type": "auxiliary"})
    verified_ok = (st == "ok")
    st, txtj, _ = fakev.call("msf_module_execute",
                             {"name": "auxiliary/scanner/rdp/rdp_scanner",
                              "type": "auxiliary",
                              "options": {"RHOSTS": "10.0.0.99"}})
    relayed = (st == "ok") and '"status": "started"' in txtj
    check("43 GATE_VERIFY tier: refuse -> verify via module_info -> relay",
          refused and verified_ok and relayed,
          f"refused={refused} verified_ok={verified_ok} relayed={relayed} {txth[:120]}")
finally:
    fakev.close()

# 26. debug trace: one JSON line per decision with the required fields
try:
    with open(DEBUG_LOG) as f:
        f.seek(log_before)
        lines = [ln for ln in f.read().splitlines() if ln.strip().startswith("{")]
    recs = [json.loads(ln) for ln in lines]
    # decision records only — _dbg request dumps share the file by design
    decisions = [r for r in recs if "decision" in r]
    fields_ok = bool(decisions) and all(
        all(k in r for k in ("ts", "event", "decision", "evidence_seen",
                             "hint_issued", "scope_ok")) for r in decisions)
    events = {r["event"] for r in recs}
    check("26 debug-trace: JSON lines carry the required fields",
          bool(recs) and fields_ok and {"hint", "wall-reject"} & events,
          f"{len(recs)} records, events={sorted(events)}")
    check("27 debug-trace: hint + wall decisions recorded",
          "hint" in events and "wall-reject" in events, sorted(events))
except Exception as e:
    check("26 debug-trace: JSON lines carry the required fields", False, e)

if created_touch:
    try:
        os.remove(DEBUG_TOUCH)
    except Exception:
        pass

passed = sum(1 for _n, ok, _d in RESULTS if ok)
print(f"\n{passed}/{len(RESULTS)} checks passed")
sys.exit(0 if passed == len(RESULTS) else 1)
