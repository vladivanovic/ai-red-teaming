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
- debug JSON trace, gated by the /tmp/msf_gate_debug touch-file
- per-feature flags: GATE_HINT / GATE_SCOPE / GATE_REWRITE (1 = on, default on)
Rollback = proxy off (do not start this proxy; msfmcpd_hermes.sh is direct).
"""
import json
import os
import subprocess
import sys
import threading
import time
import traceback

sys.path.insert(0, "/home/vlad/ai-red-teaming")
import msf_gate_rules as rules  # noqa: E402

CHILD_CMD = os.environ.get(
    "MSFMCPD_CMD", "/home/vlad/metasploit-framework/msfmcpd_hermes.sh")

FLAGS = {
    "GATE_HINT": os.environ.get("GATE_HINT", "1") != "0",
    "GATE_SCOPE": os.environ.get("GATE_SCOPE", "1") != "0",
    "GATE_REWRITE": os.environ.get("GATE_REWRITE", "1") != "0",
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

child = subprocess.Popen([CHILD_CMD], stdin=subprocess.PIPE,
                         stdout=subprocess.PIPE, stderr=sys.stderr,
                         cwd="/home/vlad/metasploit-framework")
verified = set()
verify_counts = {}
lock = threading.Lock()
pending_rewrite = {}  # forwarded_id -> original request (for id matching)
exec_pending = {}     # forwarded_id -> module name (pass-through execs)
list_pending = set()  # forwarded tools/list ids (schema relaxation for the model)
evidence_seen = set()  # canonical services observed in tool results so far
hinted_services = set()  # services already hinted (one hint per service)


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


def reply(obj):
    sys.stdout.write((json.dumps(obj) + "\n").encode().decode())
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
    _trace(tag, payload=obj)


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
            return resp
    return resp


def handle_request(req):
    """Returns a response dict to send to Hermes, or None if forwarded."""
    method = req.get("method", "")
    _dbg("req", req)
    _sanitize_args(req)
    rid = req.get("id")
    if method == "tools/call" and isinstance(req.get("params"), dict):
        name = req["params"].get("name")
        arguments = req["params"].get("arguments") or {}
        # Hermes-style prefixed names -> msfmcpd's unprefixed tool names
        if isinstance(name, str) and name.startswith("mcp__metasploit__"):
            name = name[len("mcp__metasploit__"):]
        if name == "msf_module_execute":
            decision, payload = rules.decide_execute(arguments, verified, verify_counts)
            if decision == "tool_error":
                _trace("gate-decision", decision="tool_error",
                       module=(payload.get("name") if isinstance(payload, dict) else None),
                       reason=payload if isinstance(payload, str) else str(payload),
                       evidence_seen=sorted(evidence_seen), hint_issued=False,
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
                       evidence_seen=sorted(evidence_seen), hint_issued=False,
                       scope_ok=None)
                return _tool_error(rid, "module_execute: malformed arguments")
            mod = payload.get("name")
            ok, reason, detail = rules.check_wall_args(
                mod, payload.get("options") or {}, ROUTING, SCOPE_NETS,
                FLAGS["GATE_SCOPE"])
            if not ok:
                _trace("wall-reject", decision="tool_error", module=mod,
                       reason=reason, evidence_seen=sorted(evidence_seen),
                       hint_issued=False, scope_ok=detail.get("scope_ok"))
                return _tool_error(rid, reason)
            if FLAGS["GATE_REWRITE"]:
                cand, why = rules.service_contradiction(mod, evidence_seen, ROUTING)
                if cand:
                    _trace("rewrite-narrow", decision="tool_error", module=mod,
                           reason=why, candidate=cand,
                           evidence_seen=sorted(evidence_seen), hint_issued=False,
                           scope_ok=True)
                    return _tool_error(rid, why)
            new_req = dict(req)
            new_req["params"] = {"name": name, "arguments": payload}
            with lock:
                exec_pending[rid] = payload["name"]
            _trace("pass", decision="pass", module=mod,
                   evidence_seen=sorted(evidence_seen), hint_issued=False,
                   scope_ok=True)
            forward(new_req)
            return None
        # tools/list: relay, then relax msf_module_execute's options schema so
        # Hermes's client-side validation accepts the model's string-typed
        # options (qwen3_xml renders params as text); the proxy coerces.
        if method == "tools/list":
            with lock:
                list_pending.add(rid)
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
            try:
                res = resp.get("result") or {}
                if res and not res.get("isError"):
                    ev = rules.extract_evidence(_collect_text(resp))
                    if ev:
                        fresh = ev - hinted_services
                        with lock:
                            evidence_seen |= ev
                        if fresh and FLAGS["GATE_HINT"]:
                            cands = []
                            for svc in sorted(fresh):
                                for c in ROUTING.candidates(svc, priority_only=True):
                                    if c not in cands:
                                        cands.append(c)
                                if not cands:
                                    for c in ROUTING.candidates(svc):
                                        if c not in cands:
                                            cands.append(c)
                            hint = rules.compose_hint(fresh, cands)
                            resp = _append_hint(resp, hint)
                            with lock:
                                hinted_services |= fresh
                            _trace("hint", decision="hint", module=None,
                                   reason=hint, services=sorted(fresh),
                                   evidence_seen=sorted(evidence_seen),
                                   hint_issued=True, scope_ok=True)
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
