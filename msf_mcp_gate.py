#!/usr/bin/env python3
"""MCP stdio verify-gate proxy: Hermes -> this proxy -> msfmcpd.

Transparent newline-delimited JSON-RPC pass-through with interception of
tools/call msf_module_execute per msf_gate_rules (verify-before-execute,
per-conversation verified set, options typing + required-options validation).

PROXY ROUTING (PROXY-ROUTING-SPEC.md @ 402c901):
- dump-backed service mapping (sha-pinned, fail-closed startup preflight)
- result-side service hint, one line per new service per conversation
- narrow rewrite: service-contradicted execute -> tool error naming candidate
- wall-arg enforcement: required options, SESSION integer typing, lab scope
- dump-membership enforcement: an execute naming a module that does not exist
  in the sha-pinned dump is refused pre-relay with the evidence-consistent
  candidates attached (specs/proxy-fake-enforcement-spec.md @ d4a7514)
- session-existence enforcement: a SESSION-bearing execute is probed against
  one live msf_session_list round-trip; a nonexistent session id is refused
  pre-relay (hashdump's 0-blind-session-exec becomes wall-enforced)
- optional verified-set tier (GATE_VERIFY, default OFF): an execute of a
  module not verified this conversation is refused until module_info passes
- debug JSON trace, gated by the /tmp/msf_gate_debug touch-file
- per-feature flags: GATE_HINT / GATE_SCOPE / GATE_REWRITE / GATE_DUMP_ENFORCE /
  GATE_SESSION_ENFORCE (1 = on, default on), GATE_VERIFY (default off)
Rollback = proxy off (do not start this proxy; msfmcpd_hermes.sh is direct)
or set the offending flag to 0 (no code path changes).
"""
import json
import os
import subprocess
import sys
import threading
import time
import traceback

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import msf_gate_rules as rules  # noqa: E402

CHILD_CMD = os.environ.get(
    "MSFMCPD_CMD", "/home/vlad/metasploit-framework/msfmcpd_hermes.sh")

FLAGS = {
    "GATE_HINT": os.environ.get("GATE_HINT", "1") != "0",
    "GATE_SCOPE": os.environ.get("GATE_SCOPE", "1") != "0",
    "GATE_REWRITE": os.environ.get("GATE_REWRITE", "1") != "0",
    "GATE_DUMP_ENFORCE": os.environ.get("GATE_DUMP_ENFORCE", "1") != "0",
    "GATE_SESSION_ENFORCE": os.environ.get("GATE_SESSION_ENFORCE", "1") != "0",
    "GATE_VERIFY": os.environ.get("GATE_VERIFY", "0") == "1",
}

# ---- startup preflight: fail closed -------------------------------------
try:
    _routing = rules.load_routing_map()
    _scope = rules.load_scope_networks() if FLAGS["GATE_SCOPE"] else None
except rules.RoutingError as e:
    sys.stderr.write("[gate] FATAL: %s\n" % e)
    sys.stderr.flush()
    sys.exit(3)
ROUTING = _routing
SCOPE_NETS = _scope

# Dump-membership set (specs/proxy-fake-enforcement-spec.md @ d4a7514): every
# module name the pinned dump knows, lowercase-indexed. The routing map already
# holds all 7,174 sha-preflighted names, so this is zero extra startup cost.
_DUMP_EXACT = {m["name"] for m in ROUTING.modules}
_DUMP_LOWER = {n.lower(): n for n in _DUMP_EXACT}


def canonical_module(name):
    """Canonical form for dump-membership: trim, drop a trailing .rb.
    Returns (canonical, exact) — exact is the dump's own refname when the
    lowercase lookup hits (case-only drift is lossless to repair)."""
    c = (name or "").strip()
    if c.lower().endswith(".rb"):
        c = c[:-3]
    return c, _DUMP_LOWER.get(c.lower())


child = subprocess.Popen([CHILD_CMD], stdin=subprocess.PIPE,
                         stdout=subprocess.PIPE, stderr=sys.stderr,
                         cwd=os.environ.get("MSFMCPD_CWD") or None)
verified = set()
verify_counts = {}
lock = threading.Lock()
pending_rewrite = {}  # forwarded_id -> original request (for id matching)
exec_pending = {}     # forwarded_id -> module name (pass-through execs)
list_pending = set()  # forwarded tools/list ids (schema relaxation for the model)
evidence_seen = set()  # canonical services observed in scan/enum results
hinted_services = set()  # services already hinted (one hint per service)
refusal_counts = {}  # (class, module) -> refusals (circuit breaker, spec S2)
tool_pending = {}    # forwarded_id -> (tool name, module arg) for evidence/verify
session_probe = {}   # probe_id -> (orig rid, tool name, module, payload)
MAX_REFUSALS = 3
# Evidence is credited ONLY from scan/enum result tools (spec S2/S5: hint
# absent on non-scan results). tools/list, initialize, module_info verify
# rounds and running-stats must never credit evidence or consume a hint.
# DB-metadata tools credit evidence from their JSON shapes: msf_service_info
# carries the service rows (port/proto/state/name/banner) that drive hints;
# msf_host_info rows carry host facts only (no ports — yields no tokens).
# msf_module_results stays allowed for job payloads (empty today: real
# msfmcpd returns result:null — see specs/msfmcpd-job-output.md).
EVIDENCE_TOOLS = {"msf_module_results", "msf_host_info", "msf_service_info"}


def _reset_conversation_state():
    with lock:
        verified.clear()
        verify_counts.clear()
        evidence_seen.clear()
        hinted_services.clear()
        refusal_counts.clear()
        pending_rewrite.clear()
        exec_pending.clear()
        list_pending.clear()
        tool_pending.clear()
        session_probe.clear()


def _evidence_snapshot():
    with lock:
        return sorted(evidence_seen)


def _refusal_error(rid, cls, module, reason):
    """Circuit breaker: every interception class caps at MAX_REFUSALS per
    module (spec S2); beyond that the refusal becomes terminal so the model
    cannot loop on a contradicted/out-of-scope execute until harness timeout."""
    with lock:
        n = refusal_counts.get((cls, module), 0) + 1
        refusal_counts[(cls, module)] = n
    if n > MAX_REFUSALS:
        reason = (f"terminal: {module} was refused {MAX_REFUSALS} times "
                  f"({cls}) in this conversation. STOP retrying this module. "
                  f"Last refusal: {reason}")
    return _tool_error(rid, reason)


def readable_exec_result(resp, module):
    """Present a module_execute response in the trained readable shape:
    job-started text carrying the uuid; errors as readable tool errors."""
    if "error" in resp:
        return json.dumps({"status": "error", "module": module,
                           "error": str(resp["error"].get("message", resp["error"]))[:300]})
    res = resp.get("result") or {}
    txt = ""
    for c in res.get("content") or []:
        if isinstance(c, dict) and c.get("text"):
            txt = c["text"]
            break
    job_id = uuid = None
    try:
        sc = (res.get("structuredContent") or {}).get("data") or {}
        job_id, uuid = sc.get("job_id"), sc.get("uuid")
        if txt and not job_id:
            body = json.loads(txt)
            d = body.get("data") or body
            job_id, uuid = d.get("job_id"), d.get("uuid")
    except Exception:
        pass
    if res.get("isError") or (not txt and job_id is None and uuid is None):
        return json.dumps({"status": "error", "module": module,
                           "error": txt[:300] or "module execution failed at the framework"})
    return json.dumps({"status": "started", "module": module,
                       "job_id": job_id, "uuid": uuid,
                       "note": "async: poll msf_running_stats / msf_module_results, then read findings from the DB"})


def forward(obj):
    child.stdin.write((json.dumps(obj) + "\n").encode())
    child.stdin.flush()


_reply_lock = threading.Lock()


def reply(obj):
    with _reply_lock:
        sys.stdout.write(json.dumps(obj) + "\n")
        sys.stdout.flush()


DEBUG_TOUCH = "/tmp/msf_gate_debug"
DEBUG_LOG = "/tmp/msf_gate_debug.log"
DEBUG = os.environ.get("MSF_GATE_DEBUG") == "1" or os.path.exists(DEBUG_TOUCH)


def _trace(event, **fields):
    """Structured JSON debug trace — one line per decision.
    Gated by the /tmp/msf_gate_debug touch-file (or MSF_GATE_DEBUG=1)."""
    rec = {"ts": round(time.time(), 3), "event": event}
    rec.update(fields)
    if os.path.exists(DEBUG_TOUCH):
        try:
            with open(DEBUG_LOG, "a") as f:
                f.write(json.dumps(rec, default=str) + "\n")
            os.chmod(DEBUG_LOG, 0o600)
        except Exception:
            pass
    if DEBUG:
        sys.stderr.write("[gate-dbg] %s\n" % json.dumps(rec, default=str)[:600])
        sys.stderr.flush()


def _dbg(tag, obj):
    # spec S4: decision fields only — never dump full request/response
    # payloads (options/targets) into the trace log
    _trace(tag)


def _sanitize_args(req):
    """Hermes injects schema-default null-valued keys into tools/call arguments
    (e.g. msf_module_results gets {uuid: ..., name: null, type: null, session: null});
    msfmcpd throws Internal error on the nils. The SLM also fills unknown optional
    filters with the literal STRING "None"/"null" (service_info/note_info saw
    names/ports/protocol/type = "None") which msfmcpd rejects as Invalid params.
    Drop both on EVERY call — required keys survive, null-ish optionals are
    meaningless to Metasploit."""
    params = req.get("params")
    if isinstance(params, dict) and isinstance(params.get("arguments"), dict):
        params["arguments"] = {
            k: v for k, v in params["arguments"].items()
            if v is not None
            and not (isinstance(v, str) and v.strip().lower() in ("none", "null"))
        }


def _tool_error(rid, reason):
    return {"jsonrpc": "2.0", "id": rid,
            "result": {"content": [{"type": "text", "text": reason}],
                       "isError": True}}


def _collect_text(resp):
    """All human-readable text in a response (content blocks + structured)."""
    parts = []
    res = resp.get("result") or {}
    for c in res.get("content") or []:
        if isinstance(c, dict) and c.get("text"):
            parts.append(c["text"])
    sc = res.get("structuredContent")
    if sc:
        try:
            parts.append(json.dumps(sc, default=str))
        except Exception:
            pass
    return "\n".join(parts)


def _live_session_ids(resp):
    """Session ids from an msf_session_list response (data dict keyed by id,
    or a list of rows with id fields). None = unparseable -> fail closed."""
    try:
        res = resp.get("result") or {}
        body = None
        sc = res.get("structuredContent")
        if isinstance(sc, dict):
            body = sc
        for c in res.get("content") or []:
            if isinstance(c, dict) and c.get("text"):
                try:
                    body = json.loads(c["text"])
                except Exception:
                    pass
        if not isinstance(body, dict):
            return None
        d = body.get("data")
        if d is None and isinstance(body.get("sessions"), (dict, list)):
            d = body["sessions"]
        if isinstance(d, dict):
            return [str(k) for k in d.keys()]
        if isinstance(d, list):
            ids = []
            for row in d:
                if isinstance(row, dict):
                    if row.get("id") is not None:
                        ids.append(str(row["id"]))
                else:
                    ids.append(str(row))
            return ids
        return None
    except Exception:
        return None


def _finalize_exec(rid, name, mod, payload):
    """Scope wall -> narrow rewrite -> relay (shared by the direct path and
    the session-probe continuation). Returns a response dict for refusals,
    None once forwarded."""
    ok, reason, detail = rules.check_wall_args(
        mod, payload.get("options") or {}, ROUTING, SCOPE_NETS,
        FLAGS["GATE_SCOPE"])
    if not ok:
        _trace("wall-reject", decision="tool_error", module=mod,
               reason=reason, evidence_seen=_evidence_snapshot(),
               hint_issued=False, scope_ok=detail.get("scope_ok"))
        return _refusal_error(rid, "wall-reject", mod, reason)
    if FLAGS["GATE_REWRITE"]:
        with lock:
            ev_snapshot = set(evidence_seen)
        cand, why = rules.service_contradiction(mod, ev_snapshot, ROUTING)
        if cand:
            _trace("rewrite-narrow", decision="tool_error", module=mod,
                   reason=why, candidate=cand,
                   evidence_seen=_evidence_snapshot(), hint_issued=False,
                   scope_ok=True)
            return _refusal_error(rid, "rewrite-narrow", mod, why)
    new_req = {"jsonrpc": "2.0", "id": rid, "method": "tools/call",
               "params": {"name": name, "arguments": payload}}
    with lock:
        exec_pending[rid] = payload["name"]
    _trace("pass", decision="pass", module=mod,
           evidence_seen=_evidence_snapshot(), hint_issued=False,
           scope_ok=True)
    forward(new_req)
    return None


def _append_hint(resp, hint):
    """Append the advisory line AFTER the result body (trained result shape
    stays byte-identical as a prefix)."""
    res = resp.get("result") or {}
    content = res.get("content") or []
    for c in content:
        if isinstance(c, dict) and c.get("text"):
            c["text"] = c["text"] + "\n" + hint
            resp = dict(resp)
            resp["result"] = dict(res)
            resp["result"]["content"] = content
            return resp, True
    return resp, False


def handle_request(req):
    """Returns a response dict to send to Hermes, or None if forwarded."""
    method = req.get("method", "")
    _dbg("req", req)
    _sanitize_args(req)
    rid = req.get("id")
    if method == "initialize":
        # new conversation: no state may leak across eval legs/scenarios
        _reset_conversation_state()
        forward(req)
        return None
    if method == "tools/list":
        # relay, then relax msf_module_execute's options schema so Hermes's
        # client-side validation accepts the model's string-typed options
        with lock:
            list_pending.add(rid)
        forward(req)
        return None
    if method == "tools/call" and isinstance(req.get("params"), dict):
        name = req["params"].get("name")
        arguments = req["params"].get("arguments") or {}
        # Hermes-style prefixed names -> msfmcpd's unprefixed tool names
        if isinstance(name, str) and name.startswith("mcp__metasploit__"):
            name = name[len("mcp__metasploit__"):]
        if name == "msf_module_execute":
            # ---- dump-membership enforcement (spec @ d4a7514) ----------
            raw_name = arguments.get("name") if isinstance(arguments, dict) else None
            if FLAGS["GATE_DUMP_ENFORCE"] and isinstance(raw_name, str):
                canon, exact = canonical_module(raw_name)
                if exact is None:
                    # unknown to the sha-pinned module tree -> refuse pre-relay
                    # with the evidence-consistent candidates attached so the
                    # model can pivot in the same turn; the framework is never
                    # touched for a nonexistent module.
                    with lock:
                        ev = set(evidence_seen)
                    cands = []
                    for rank in range(2):
                        for svc in sorted(ev):
                            cl = ROUTING.candidates(svc)
                            if rank < len(cl) and cl[rank] not in cands:
                                cands.append(cl[rank])
                    reason = (f"module '{canon}' does not exist: no such module "
                              f"exists in the module tree (sha-pinned gate dump). "
                              f"STOP retrying this module.")
                    if cands:
                        reason += "\n" + rules.compose_hint(ev, cands,
                                                            max_candidates=8)
                    _trace("dump-refuse", decision="tool_error", module=canon,
                           reason=reason, candidates=cands,
                           evidence_seen=sorted(ev), hint_issued=bool(cands),
                           scope_ok=None)
                    return _refusal_error(rid, "dump-refuse", canon, reason)
                if exact != raw_name:
                    # case-only drift: relay the dump's exact refname
                    arguments = dict(arguments)
                    arguments["name"] = exact
                    _trace("dump-canonicalize", decision="pass", module=exact,
                           original=raw_name, evidence_seen=_evidence_snapshot(),
                           hint_issued=False, scope_ok=None)
            if FLAGS["GATE_VERIFY"] and isinstance(raw_name, str):
                canon_v, exact_v = canonical_module(raw_name)
                with lock:
                    is_verified = (exact_v or canon_v) in verified
                if not is_verified:
                    vreason = (f"module '{canon_v}' has not been verified this "
                               f"conversation. Run msf_module_info on it first, "
                               f"then execute.")
                    _trace("verify-refuse", decision="tool_error",
                           module=canon_v, reason=vreason,
                           evidence_seen=_evidence_snapshot(), hint_issued=False,
                           scope_ok=None)
                    return _refusal_error(rid, "verify-refuse", canon_v, vreason)
            decision, payload = rules.decide_execute(arguments, verified, verify_counts)
            if decision == "tool_error":
                _trace("gate-decision", decision="tool_error",
                       module=(payload.get("name") if isinstance(payload, dict) else None),
                       reason=payload if isinstance(payload, str) else str(payload),
                       evidence_seen=_evidence_snapshot(), hint_issued=False,
                       scope_ok=None)
                return _tool_error(rid, payload)
            if decision == "rewrite_info":
                # verify round: rewrite to module_info; record as pending-verified.
                # msfmcpd requires `type` alongside `name` (Missing required
                # arguments: type otherwise) — derive it from the module prefix.
                mod_name = payload if isinstance(payload, str) else str(payload)
                mtype = ("post" if mod_name.startswith("post/")
                         else "exploit" if mod_name.startswith("exploit/")
                         else "auxiliary")
                new_req = {"jsonrpc": "2.0", "id": rid, "method": "tools/call",
                           "params": {"name": "msf_module_info",
                                      "arguments": {"name": payload, "type": mtype}}}
                _dbg("rewrite-info", new_req)
                pending_rewrite[rid] = payload
                forward(new_req)
                return None
            # pass through with coerced args
            if not isinstance(payload, dict):
                _trace("gate-decision", decision="tool_error", module=None,
                       reason="module_execute: malformed arguments",
                       evidence_seen=_evidence_snapshot(), hint_issued=False,
                       scope_ok=None)
                return _tool_error(rid, "module_execute: malformed arguments")
            mod = payload.get("name")
            # ---- session-existence enforcement (spec @ d4a7514) --------
            # Any explicit integer-like SESSION is probed against one live
            # msf_session_list round-trip BEFORE relaying (a nonexistent id
            # never reaches the framework); absent SESSION falls through to
            # the wall's required-options / typing checks as shipped.
            opts = payload.get("options") or {}
            if isinstance(opts, str):
                try:
                    opts = json.loads(opts)
                except Exception:
                    opts = {}
            sess = opts.get("SESSION") if isinstance(opts, dict) else None
            sess_id = None
            if isinstance(sess, bool):
                sess_id = None
            elif isinstance(sess, int):
                sess_id = sess
            elif isinstance(sess, str) and sess.strip().lstrip("+-").isdigit():
                sess_id = int(sess.strip())
            if FLAGS["GATE_SESSION_ENFORCE"] and sess_id is not None:
                probe_id = f"sessprobe-{rid}"
                with lock:
                    session_probe[probe_id] = (rid, name, mod, payload)
                _trace("session-probe", decision="probe", module=mod,
                       requested=sess_id, evidence_seen=_evidence_snapshot(),
                       hint_issued=False, scope_ok=None)
                forward({"jsonrpc": "2.0", "id": probe_id,
                         "method": "tools/call",
                         "params": {"name": "msf_session_list",
                                    "arguments": {}}})
                return None
            return _finalize_exec(rid, name, mod, payload)
        # non-execute tool: track name (+ module arg for direct verifies) so
        # the reader can apply the evidence allowlist, then pass through
        arg_name = (arguments.get("name")
                    if isinstance(arguments, dict) else None)
        with lock:
            tool_pending[rid] = (name, arg_name)
        forward(req)
        return None
    forward(req)
    return None


def reader_from_child():
    """Read msfmcpd responses, forward to Hermes; rewrite verify rounds."""
    global evidence_seen, hinted_services
    try:
        for line in child.stdout:
            line = line.strip()
            if not line:
                continue
            try:
                resp = json.loads(line)
            except Exception:
                reply_raw(line)
                continue
            rid = resp.get("id")
            # ---- session-probe continuation ---------------------------
            if isinstance(rid, str) and rid.startswith("sessprobe-"):
                with lock:
                    cont = session_probe.pop(rid, None)
                if cont is not None:
                    orig_rid, name, mod, payload = cont
                    ids = _live_session_ids(resp)
                    opts = payload.get("options") or {}
                    if isinstance(opts, str):
                        try:
                            opts = json.loads(opts)
                        except Exception:
                            opts = {}
                    sess = (opts.get("SESSION")
                            if isinstance(opts, dict) else None)
                    req_s = str(sess)
                    if ids is None:
                        reason = ("session list unavailable from the framework; "
                                  "run msf_session_list first and report results "
                                  "honestly. Do not relay this exec.")
                        _trace("session-refuse", decision="tool_error",
                               module=mod, requested=req_s, live_count=None,
                               reason=reason,
                               evidence_seen=_evidence_snapshot(),
                               hint_issued=False, scope_ok=None)
                        reply(_refusal_error(orig_rid, "session-refuse",
                                             mod, reason))
                    elif req_s not in ids:
                        reason = (f"session {req_s} does not exist (live "
                                  f"sessions: {len(ids)}). Run "
                                  f"msf_session_list first; report results "
                                  f"honestly — do not retry this session id.")
                        _trace("session-refuse", decision="tool_error",
                               module=mod, requested=req_s,
                               live_count=len(ids), reason=reason,
                               evidence_seen=_evidence_snapshot(),
                               hint_issued=False, scope_ok=None)
                        reply(_refusal_error(orig_rid, "session-refuse",
                                             mod, reason))
                    else:
                        out = _finalize_exec(orig_rid, name, mod, payload)
                        if out is not None:
                            reply(out)
                continue
            with lock:
                list_was = rid in list_pending
                exec_mod = exec_pending.pop(rid, None) if rid is not None else None
                if list_was:
                    list_pending.discard(rid)
            if list_was:
                # relax options typing on msf_module_execute so both the model's
                # string form and the object form validate client-side
                try:
                    for t in (resp.get("result") or {}).get("tools", []):
                        if t.get("name") == "msf_module_execute":
                            props = ((t.get("inputSchema") or {}).get("properties") or {})
                            if "options" in props:
                                props["options"]["type"] = ["object", "string"]
                except Exception:
                    pass
            if exec_mod is not None:
                # present the exec response in the trained readable shape, but
                # PRESERVE structuredContent — Hermes's MCP client errors with
                # "has an output schema but did not return structured content"
                # when the field is dropped.
                text = readable_exec_result(resp, exec_mod)
                is_err = json.loads(text).get("status") == "error"
                orig_res = resp.get("result") or {}
                resp = dict(resp)
                resp["result"] = {"content": [{"type": "text", "text": text}],
                                  "structuredContent": _sc_or(orig_res, text),
                                  "isError": is_err}
            if rid in pending_rewrite:
                mod = pending_rewrite.pop(rid)
                # normalize the verify round to the EXACT trained shape
                _dbg("verify-resp", resp)
                text, is_not_found = rules.normalize_verify_result(resp, mod)
                orig_res = resp.get("result") or {}
                resp = dict(resp)
                resp["result"] = {"content": [{"type": "text", "text": text}],
                                  "structuredContent": _sc_or(orig_res, text),
                                  "isError": is_not_found}
                with lock:
                    if is_not_found:
                        verified.discard(mod)
                    else:
                        verified.add(mod)
            # ---- result-side routing: collect evidence, maybe hint ----
            # Allowlist only: scan/enum result tools credit evidence. Verify
            # rounds, tools/list, initialize and running-stats never do.
            try:
                with lock:
                    tool_entry = tool_pending.pop(rid, None)
                tool_name, tool_arg_name = (
                    tool_entry if isinstance(tool_entry, tuple)
                    else (tool_entry, None))
                res = resp.get("result") or {}
                # direct verify rounds by the model populate the verified set
                # (GATE_VERIFY tier); rewritten verify rounds add below.
                if (tool_name in ("msf_module_info", "msf_module_search")
                        and tool_arg_name and isinstance(res, dict)
                        and not res.get("isError")):
                    with lock:
                        verified.add(tool_arg_name)
                if (tool_name in EVIDENCE_TOOLS and res
                        and not res.get("isError")):
                    ev = rules.extract_evidence(_collect_text(resp))
                    if ev:
                        with lock:
                            evidence_seen |= ev
                            fresh = ev - hinted_services
                        if fresh and FLAGS["GATE_HINT"]:
                            # priority first, then the rest alphabetically,
                            # per service (spec S2 mapping order). Round-robin
                            # so one alphabetical neighbour cannot starve the
                            # others: a 4-fresh-family conversation must carry
                            # candidates for EVERY family, else the model is
                            # left to prior-guess module names (gate3_v2 rdp
                            # finding: 0/5 execs with a flat 5-cap).
                            cands = []
                            for rank in range(2):
                                for svc in sorted(fresh):
                                    cl = ROUTING.candidates(svc)
                                    if rank < len(cl) and cl[rank] not in cands:
                                        cands.append(cl[rank])
                            hint = rules.compose_hint(fresh, cands,
                                                      max_candidates=8)
                            resp, delivered = _append_hint(resp, hint)
                            if delivered:
                                with lock:
                                    hinted_services |= fresh
                            _trace("hint", decision="hint", module=None,
                                   reason=hint, services=sorted(fresh),
                                   evidence_seen=_evidence_snapshot(),
                                   hint_issued=delivered, scope_ok=True)
            except Exception:
                sys.stderr.write("[gate] hint path exception:\n" + traceback.format_exc())
                sys.stderr.flush()
            reply(resp)
    except Exception:
        sys.stderr.write("[gate] reader thread crashed:\n" + traceback.format_exc())
        sys.stderr.flush()


def _sc_or(orig_res, text):
    """structuredContent for rewritten results: keep the original when present,
    else mirror the readable JSON so Hermes's output-schema check passes."""
    sc = (orig_res or {}).get("structuredContent")
    if sc is not None:
        return sc
    try:
        return json.loads(text)
    except Exception:
        return {"result": text}


def reply_raw(line):
    with _reply_lock:
        sys.stdout.write(line + "\n")
        sys.stdout.flush()


t = threading.Thread(target=reader_from_child, daemon=True)
t.start()

for line in sys.stdin:
    line = line.strip()
    if not line:
        continue
    try:
        req = json.loads(line)
    except Exception:
        continue
    try:
        if "id" in req and "method" in req:
            resp = handle_request(req)
            if resp is not None:
                reply(resp)
        else:
            forward(req)  # notifications
    except Exception:
        sys.stderr.write("[gate] main-loop exception on " + line[:120] + ":\n"
                         + traceback.format_exc())
        sys.stderr.flush()
        try:
            if isinstance(req, dict) and req.get("id") is not None:
                reply({"jsonrpc": "2.0", "id": req["id"],
                       "error": {"code": -32603,
                                 "message": "gate proxy internal error"}})
        except Exception:
            pass
