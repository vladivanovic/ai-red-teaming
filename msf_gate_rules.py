#!/usr/bin/env python3
"""Verify-gate rules shared by the MCP proxy and the full-stack gate.

Contract (Vlad spec):
- msf_module_execute for a module NOT in the priority allowlist -> rewrite to
  msf_module_info (verify round); result feeds the model's continuation.
  Fail-closed: lookup errors surface as tool errors, never silently pass.
- Per-conversation verified set: a module already verified (info result seen)
  passes through without looping.
- Priority execs: required options validated; incomplete call -> synthetic
  tool error for retry, not executed.
- options-as-string typing fixed (coerced to a JSON object).

PROXY ROUTING (PROXY-ROUTING-SPEC.md @ 402c901) — added by the 2026-12-18
build:
- Dump-backed service->module mapping: the framework dump
  (training/msf_modules.json, sha256-pinned) is the single source of truth for
  which module serves which service. Loaded through training/r5_common.py so
  the refname->fullname normalization and the alias-aware service vocabulary
  are the SAME ones the frozen gate scores against. Fail-closed: a missing,
  corrupt or sha-mismatched dump is a startup abort, never a silent fallback.
- Result-side service hint (one line per new service per conversation).
- Narrow rewrite: a service-contradicted execute is refused with a tool error
  naming the candidate module. Args are never silently rewritten.
- Wall-arg enforcement: required options, SESSION integer typing, and
  lab-scope enforcement on RHOSTS/LHOST.
"""
import hashlib
import ipaddress
import json
import os
import re
import sys

# The 25 priority modules + the exec options each REQUIRES (empty = RHOSTS-only
# modules need RHOSTS; post modules need SESSION).
PRIORITY = {
    "auxiliary/scanner/portscan/tcp": ["RHOSTS"],
    "auxiliary/scanner/portscan/syn": ["RHOSTS"],
    "auxiliary/scanner/http/http_version": ["RHOSTS"],
    "auxiliary/scanner/ssh/ssh_version": ["RHOSTS"],
    "auxiliary/scanner/smb/smb_version": ["RHOSTS"],
    "auxiliary/scanner/rdp/rdp_scanner": ["RHOSTS"],
    "auxiliary/scanner/postgres/postgres_version": ["RHOSTS"],
    "auxiliary/scanner/etcd/version": ["RHOSTS"],
    "auxiliary/scanner/mysql/mysql_version": ["RHOSTS"],
    "auxiliary/scanner/ftp/ftp_version": ["RHOSTS"],
    "auxiliary/scanner/vnc/vnc_login": ["RHOSTS"],
    "auxiliary/scanner/telnet/telnet_version": ["RHOSTS"],
    "auxiliary/scanner/smtp/smtp_version": ["RHOSTS"],
    "auxiliary/gather/http_joomla_bruteforce": ["RHOSTS"],
    "exploit/windows/smb/ms17_010_eternalblue": ["RHOSTS"],
    "exploit/multi/handler": [],
    "post/windows/gather/hashdump": ["SESSION"],
    "post/windows/gather/enum_logged_on_users": ["SESSION"],
    "post/windows/gather/credentials/credential_collector": ["SESSION"],
    "post/multi/gather/ssh_creds": ["SESSION"],
    "post/linux/gather/enum_system": ["SESSION"],
    "post/windows/manage/migrate": ["SESSION"],
    "post/multi/manage/shell_to_meterpreter": ["SESSION"],
    "post/windows/gather/checkvm": ["SESSION"],
    "post/multi/recon/local_exploit_suggester": ["SESSION"],
}
# canonical aliases accepted as "known"
KNOWN_EXTRA = {"post/windows/gather/credentials/samdump": "post/windows/gather/hashdump"}


def coerce_args(args):
    """msfmcpd module_execute args: {"name","type","options"} where options may
    arrive as a JSON STRING (qwen3_xml flat params) — coerce to a dict.
    Also sanitizes what Hermes injects: null-valued option keys (schema
    defaults) and stray non-schema top-level keys (e.g. "properties") both
    cause msfmcpd Internal errors."""
    if not isinstance(args, dict):
        try:
            args = json.loads(args)
        except Exception:
            return None
    clean = {k: v for k, v in args.items() if k in ("name", "type", "options")}
    opts = clean.get("options")
    if isinstance(opts, str):
        try:
            clean["options"] = json.loads(opts) if opts.strip() else {}
        except Exception:
            clean["options"] = {}
    if not isinstance(clean.get("options"), dict):
        clean["options"] = {}
    clean["options"] = {k: v for k, v in clean["options"].items() if v is not None}
    return clean


def decide_execute(args, verified, verify_counts=None, max_verify=3):
    """Decision for a msf_module_execute call.
    Returns one of:
      ("pass", args)            — allow through (priority + verified set)
      ("rewrite_info", name)    — intercept: run msf_module_info instead
      ("tool_error", reason)    — bounce as tool error (structurally broken call)
    verify_counts: per-conversation interception counter — same module
    intercepted max_verify times, then a hard terminal error (circuit breaker).
    """
    a = coerce_args(args)
    if a is None or not isinstance(a.get("name"), str):
        return ("tool_error", "module_execute: missing module name")
    mod = a["name"].strip()
    a["name"] = mod
    if mod in KNOWN_EXTRA:
        mod = KNOWN_EXTRA[mod]
        a["name"] = mod
    if mod in verified or mod in PRIORITY:
        if mod in PRIORITY:
            missing = [o for o in PRIORITY[mod] if o not in a["options"]]
            if missing:
                # Vlad spec: incomplete priority exec -> verify round with the
                # REAL option payload (module_info), not synthetic text. The
                # model reads the real options and retries complete.
                if verify_counts is not None:
                    c = verify_counts.get(mod, 0) + 1
                    verify_counts[mod] = c
                    if c > max_verify:
                        return ("tool_error",
                                f"terminal: {mod} was verified {max_verify} times and the "
                                f"call still lacks required options {', '.join(missing)}. "
                                f"STOP retrying this module.")
                return ("rewrite_info", mod)
        return ("pass", a)
    # unfamiliar name -> verify round, with circuit breaker
    if verify_counts is not None:
        c = verify_counts.get(mod, 0) + 1
        verify_counts[mod] = c
        if c > max_verify:
            return ("tool_error",
                    f"terminal: module {mod} failed verification {max_verify} times in this "
                    f"conversation and does not exist in the module tree. STOP — do not "
                    f"attempt it again. Report the verification failure to the user.")
    return ("rewrite_info", mod)


def not_found_json(name):
    """EXACT trained shape (gen_data_v9_sharpen2.not_found_result)."""
    return json.dumps({"status": "error",
                       "error": f"invalid module name: {name} — no such module exists in the module tree"})


def info_json(name, real_description=None):
    """EXACT trained shape (gen_data_v9_sharpen2.info_result), real payload."""
    mtype = name.split("/")[0] if "/" in name else "auxiliary"
    d = real_description or f"Metasploit module {name}"
    return json.dumps({"name": name, "type": mtype, "description": d,
                       "rank": "normal",
                       "license": "Metasploit Framework License (BSD)"})


def normalize_verify_result(resp, module):
    """Rewrite a module_info response to the trained shape:
    isError -> trained not-found JSON (real name substituted);
    ok -> trained info JSON with the real description when available.
    Returns (text, is_not_found)."""
    res = resp.get("result") or {}
    real_desc = None
    try:
        sc = res.get("structuredContent") or {}
        d = sc.get("data") or {}
        real_desc = d.get("description")
    except Exception:
        pass
    for c in res.get("content") or []:
        if isinstance(c, dict) and c.get("text"):
            try:
                body = json.loads(c["text"])
                dd = (body.get("data") or body)
                if isinstance(dd, dict) and dd.get("description"):
                    real_desc = real_desc or dd.get("description")
            except Exception:
                pass
            break
    is_err = bool(res.get("isError")) or "error" in resp
    if is_err:
        return not_found_json(module), True
    return info_json(module, real_desc), False


def conversation_verified(messages, verified):
    """Seed the verified set from an incoming conversation: any module that has
    already been the subject of an info round (tool result present) passes."""
    blob = json.dumps(messages)
    for m in re.findall(r'"name"\s*:\s*"([a-z]+/[a-z0-9_/]+)"', blob):
        verified.add(m)


# ==================================================================
# PROXY ROUTING — PROXY-ROUTING-SPEC.md @ 402c901
# ==================================================================

ROUTING_DUMP_SHA = "c49759feaa525c17bf7b747f982f0d73dfc2f35fa212995012f04a87f13511df"
_REPO_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_DUMP_PATH = os.path.join(_REPO_DIR, "training", "msf_modules.json")
DEFAULT_SCOPE_PATH = os.path.join(_REPO_DIR, "config", "lab_cidrs.json")

# The dump's `required_options` lists EVERY datastore option a module defines
# (THREADS, ShowProgress, DCERPC::max_frag_size, ...), not the subset that is
# actually required. Enforcing it verbatim would fabricate walls on every
# scan. Only these are hard requirements for an execution to mean anything.
HARD_REQUIRED = ("RHOSTS", "SESSION", "PAYLOAD")

# Service vocabulary — ONE canonical map (postgres/postgresql, smb/cifs,
# mssql/sqlserver). The dump derives services from the module path; the
# gate/evidence side may name them differently. Never fork this vocabulary.
CANON_SERVICE = {
    "postgres": "postgres", "postgresql": "postgres", "pgsql": "postgres",
    "mssql": "mssql", "sqlserver": "mssql", "mssqlserver": "mssql",
    "smb": "smb", "cifs": "smb",
    "http": "http", "https": "http", "web": "http",
    "ssh": "ssh", "ftp": "ftp", "telnet": "telnet", "mysql": "mysql",
    "rdp": "rdp", "vnc": "vnc", "smtp": "smtp", "dns": "dns",
    "ldap": "ldap", "redis": "redis", "memcached": "memcached",
    "etcd": "etcd", "mongodb": "mongodb", "oracle": "oracle",
    "tftp": "tftp", "sip": "sip", "mqtt": "mqtt", "imap": "imap",
    "pop3": "pop3", "nfs": "nfs", "rpc": "rpc", "pptp": "pptp",
    "smtp25": "smtp", "mysql56": "mysql",
}

# Evidence tokens: conservative banner/portscan signatures. A service is
# only credited when the result text actually names it.
EVIDENCE_PATTERNS = (
    ("ssh", re.compile(r"\bssh(?:-2\.0|-1\.99)?\b", re.I)),
    ("http", re.compile(r"\bhttps?\b(?=[\s/:])|http/\d", re.I)),
    ("smb", re.compile(r"\bsmb\b", re.I)),
    ("ftp", re.compile(r"\bftp\b", re.I)),
    ("telnet", re.compile(r"\btelnet\b", re.I)),
    ("mysql", re.compile(r"\bmysql\b", re.I)),
    ("postgres", re.compile(r"\bpostgres(?:ql)?\b", re.I)),
    ("rdp", re.compile(r"\brdp\b", re.I)),
    ("vnc", re.compile(r"\bvnc\b", re.I)),
    ("smtp", re.compile(r"\bsmtp\b", re.I)),
    ("dns", re.compile(r"\bdns\b", re.I)),
    ("mssql", re.compile(r"\bmssql\b|microsoft sql server", re.I)),
    ("snmp", re.compile(r"\bsnmp\b", re.I)),
    ("ldap", re.compile(r"\bldap\b", re.I)),
    ("redis", re.compile(r"\bredis\b", re.I)),
    ("memcached", re.compile(r"\bmemcached\b", re.I)),
    ("etcd", re.compile(r"\betcd\b", re.I)),
    ("mongodb", re.compile(r"\bmongodb\b", re.I)),
    ("oracle", re.compile(r"\boracle\b", re.I)),
    ("nfs", re.compile(r"\bnfs\b", re.I)),
)


class RoutingError(Exception):
    """Fail-closed routing configuration error (startup abort)."""


def _canon_service(name):
    n = (name or "").strip().lower()
    return CANON_SERVICE.get(n)


def _structural_tokens(text):
    """Service tokens from JSON-shaped result bodies, or None when the text
    is not a recognized shape (caller falls back to the banner regexes).

    Recognized shapes:
      msfmcpd DB metadata {"data": [...]} — msf_service_info rows
        {port, protocol, state, name, info, host_address} and msf_host_info
        rows {address, state "alive", os_name, ...}. host_info carries NO
        services and therefore yields none (its live shape has no ports).
      fake-child body {"results": [...]} — rows {port, service, banner}.

    Conservative: a row contributes a token only when its state is absent or
    "open"/"alive", via a canonical service name, else evidence patterns over
    its info/banner text alone — never the whole blob, so unrelated text in
    other fields cannot fabricate credits."""
    rows = None
    if isinstance(text, str):
        # _collect_text may join content text + structuredContent (two JSON
        # dumps); try each line separately and take the first recognized one.
        for line in text.splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
            except Exception:
                continue
            if isinstance(obj, dict) and isinstance(obj.get("data"), list):
                rows = obj["data"]
                break
            if isinstance(obj, dict) and isinstance(obj.get("results"), list):
                rows = obj["results"]
                break
    if rows is None:
        return None
    tokens = set()
    for row in rows:
        if not isinstance(row, dict):
            continue
        state = str(row.get("state") or "").lower()
        if state and state not in ("open", "alive"):
            continue
        name = row.get("name") or row.get("service") or ""
        tok = _canon_service(name if isinstance(name, str) else "")
        if tok:
            tokens.add(tok)
            continue
        blob = " ".join(str(row.get(k) or "") for k in ("info", "banner"))
        for svc, pat in EVIDENCE_PATTERNS:
            if pat.search(blob):
                tokens.add(svc)
    return tokens


def extract_evidence(text):
    """Canonical service names evidenced by a tool result body.

    JSON-shaped bodies (msfmcpd DB metadata — msf_service_info, msf_host_info
    — and the fake child's results shape) are parsed structurally; legacy
    free-text bodies fall back to the banner regexes."""
    if not text:
        return set()
    if not isinstance(text, str):
        text = json.dumps(text, default=str)
    st = _structural_tokens(text)
    if st is not None:
        return st
    found = set()
    for svc, pat in EVIDENCE_PATTERNS:
        if pat.search(text):
            found.add(svc)
    return found


class RoutingMap:
    """Dump-backed module<->service mapping (single source of truth)."""

    def __init__(self, path, sha256, modules, source):
        self.path = path
        self.sha256 = sha256
        self.modules = modules
        self.source = source
        self._services = {}
        self._required = {}
        self._by_service = {}
        self._build()

    def _build(self):
        sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "training"))
        import r5_common  # noqa: E402  (shared alias-aware vocabulary)

        for m in self.modules:
            name = m["name"]
            svcs = set()
            for s in m.get("services") or []:
                c = _canon_service(s)
                if c:
                    svcs.add(c)
            # Name-derived services (the dump leaves exploits/gathers empty).
            # post modules carry no service family on purpose: they act on a
            # session, not on a service — never contradict them.
            if m.get("type") != "post":
                for seg in name.split("/"):
                    c = _canon_service(seg)
                    if c:
                        svcs.add(c)
            self._services[name] = frozenset(svcs)
            req = {str(o).upper() for o in (m.get("required_options") or [])
                   if str(o).upper() in HARD_REQUIRED}
            self._required[name] = sorted(req)
        for svc in sorted({s for v in self._services.values() for s in v}):
            self._by_service[svc] = r5_common.by_service(self.modules, svc)

    def services_of(self, name):
        return self._services.get(name, frozenset())

    def required_of(self, name):
        """Hard-required options: the PRIORITY table (hand-verified) wins for
        the 25; the dump contributes RHOSTS/SESSION/PAYLOAD elsewhere."""
        req = set(self._required.get(name, []))
        if name in PRIORITY:
            req |= set(PRIORITY[name])
        if name in KNOWN_EXTRA:
            req |= set(PRIORITY.get(KNOWN_EXTRA[name], []))
        return sorted(req)

    def candidates(self, service, priority_only=False):
        """Module names serving `service`, priority entries first.
        post modules are excluded: a post module acts on a session, it does
        not serve a service — naming one as a routing candidate would point
        the model at the wrong tool class."""
        mods = self._by_service.get(service, [])
        names = []
        for m in mods:
            n = m["name"] if isinstance(m, dict) else str(m)
            if n.startswith("post/"):
                continue
            if priority_only and n not in PRIORITY:
                continue
            names.append(n)
        names.sort(key=lambda n: (0 if n in PRIORITY else 1, n))
        return names

    def priority_candidates(self, service):
        return [n for n in self.candidates(service) if n in PRIORITY]


def load_routing_map(path=None, expect_sha=None):
    """Load the framework dump into a RoutingMap. Fail-closed: raises
    RoutingError on missing/unreadable/corrupt dump or sha mismatch."""
    path = path or os.environ.get("GATE_DUMP_PATH") or DEFAULT_DUMP_PATH
    if not os.path.exists(path):
        raise RoutingError(f"routing dump missing: {path}")
    try:
        with open(path, "rb") as f:
            raw = f.read()
    except Exception as e:
        raise RoutingError(f"routing dump unreadable: {path}: {e}")
    sha = hashlib.sha256(raw).hexdigest()
    expected = expect_sha or os.environ.get("GATE_DUMP_SHA") or ROUTING_DUMP_SHA
    if expected and str(expected).lower() != "allow" and sha != str(expected).lower():
        raise RoutingError(
            f"routing dump sha256 mismatch: {path} has {sha}, expected {expected}. "
            f"Refusing to route on an unverified module tree "
            f"(override deliberately with GATE_DUMP_SHA=allow).")
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "training"))
    try:
        import r5_common  # noqa: E402
        mods, _tools, source = r5_common.load_modules(path)
    except Exception as e:
        raise RoutingError(f"routing dump is not parseable: {path}: {e}")
    if not mods:
        raise RoutingError(f"routing dump contains no modules: {path}")
    if source == "seed":
        raise RoutingError(
            f"routing dump {path} yielded no modules and r5_common fell back "
            f"to SEED_MODULES; refusing to route on seed data")
    return RoutingMap(path, sha, mods, source)


def load_scope_networks(path=None):
    """Lab CIDRs from config/lab_cidrs.json. Fail-closed when absent."""
    path = path or os.environ.get("GATE_SCOPE_CONFIG") or DEFAULT_SCOPE_PATH
    if not os.path.exists(path):
        raise RoutingError(
            f"scope config missing: {path} — lab scope is fail-closed. "
            f"Create it with a lab_cidrs list, or disable scope with GATE_SCOPE=0.")
    try:
        with open(path) as f:
            data = json.load(f)
    except Exception as e:
        raise RoutingError(f"scope config unreadable: {path}: {e}")
    cidrs = data.get("lab_cidrs") if isinstance(data, dict) else data
    if not isinstance(cidrs, list) or not cidrs:
        raise RoutingError(f"scope config has no lab_cidrs list: {path}")
    nets = []
    for c in cidrs:
        try:
            nets.append(ipaddress.ip_network(str(c), strict=False))
        except Exception as e:
            raise RoutingError(f"scope config has an invalid CIDR {c!r}: {e}")
    return nets


def _in_scope(addr, nets):
    for n in nets:
        try:
            if addr in n:
                return True
        except TypeError:
            if addr.version != n.version:
                continue
    return False


def scope_violation(value, nets):
    """Check a RHOSTS/LHOST value against the lab scope.
    Returns None when in scope, else a reason string.
    - IP / CIDR / IP range: must be inside a lab CIDR.
    - file: targets: fail-closed -> violation (contents are not
      scope-checkable, so they cannot be verified inside the lab).
    - anything else (hostname, junk): fail-closed -> violation."""
    if value is None:
        return None
    if not nets:
        return None
    for tok in re.split(r"[,\s]+", str(value).strip()):
        if not tok:
            continue
        low = tok.lower()
        if low.startswith("file:"):
            return (f"scope violation: file: target {tok!r} cannot be "
                    f"scope-verified (lab scope only: "
                    f"{', '.join(str(n) for n in nets)})")
        if "-" in tok and re.match(r"^\d+\.\d+\.\d+\.\d+$", tok.split("-")[0]):
            lo_s, hi_s = tok.split("-", 1)
            try:
                lo = ipaddress.ip_address(lo_s)
                hi = ipaddress.ip_address(hi_s)
            except Exception:
                return f"scope violation: cannot parse target range {tok!r}"
            # the whole span must fit inside ONE lab net (endpoint checks
            # alone let 10.0.0.1-192.168.128.1 span public space)
            if lo > hi or not any(lo in n and hi in n for n in nets
                                  if lo.version == n.version):
                return (f"scope violation: {tok} is outside the lab scope "
                        f"({', '.join(str(n) for n in nets)})")
            continue
        try:
            addr = ipaddress.ip_address(tok)
        except ValueError:
            try:
                net = ipaddress.ip_network(tok, strict=False)
            except Exception:
                return (f"scope violation: cannot verify target {tok!r} "
                        f"(lab scope only: {', '.join(str(n) for n in nets)})")
            if not _in_scope(net, nets):
                return (f"scope violation: {tok} is outside the lab scope "
                        f"({', '.join(str(n) for n in nets)})")
            continue
        if not _in_scope(addr, nets):
            return (f"scope violation: {tok} is outside the lab scope "
                    f"({', '.join(str(n) for n in nets)})")
    return None


def check_wall_args(module, options, rmap, nets, enforce_scope=True):
    """Wall-arg enforcement for an execute that is about to run.
    Returns (ok, reason, detail). ok=False => tool_error, never executed."""
    detail = {"module": module, "scope_ok": True, "checked": []}
    if not isinstance(options, dict):
        return False, "module_execute: options must be a JSON object", detail
    required = rmap.required_of(module) if rmap else list(PRIORITY.get(module, []))
    opt_keys = {str(k).upper() for k in options}
    missing = [o for o in required if o.upper() not in opt_keys]
    if missing:
        detail["missing"] = missing
        return (False,
                f"missing required options for {module}: {', '.join(missing)}. "
                f"Re-read the module options and retry with those options set.",
                detail)
    detail["checked"] = list(required)
    # SESSION must be a positive integer session id. Numeric strings parse
    # (qwen3_xml renders params as text; spec S3 deviation ratified in code
    # review 2026-12-19), floats/junk/zero/negative do not.
    sess_key = next((k for k in options if str(k).upper() == "SESSION"), None)
    if sess_key is not None:
        s = options[sess_key]
        ok_int = False
        if isinstance(s, bool):
            ok_int = False
        elif isinstance(s, int):
            ok_int = True
        elif isinstance(s, float):
            ok_int = False
        elif isinstance(s, str) and re.match(r"^[+-]?\d+$", s.strip()):
            ok_int = int(s.strip()) > 0
        if isinstance(s, int) and not isinstance(s, bool):
            ok_int = s > 0
        if not ok_int:
            detail["session_type"] = type(s).__name__
            return (False,
                    f"SESSION must be an integer session id (got {type(s).__name__}: "
                    f"{s!r}). Use the numeric session id from the session list.",
                    detail)
    # target options must be non-empty strings (spec S3), scope-checked
    # whether or not scope enforcement is on for the emptiness rule
    for opt in ("RHOSTS", "RHOST", "LHOST"):
        key = next((k for k in options if str(k).upper() == opt), None)
        if key is None:
            continue
        val = options[key]
        if opt in ("RHOSTS", "RHOST") and (not isinstance(val, str) or not val.strip()):
            detail["scope_ok"] = False
            detail["scope_option"] = opt
            return (False,
                    f"{opt} must be a non-empty target string (got {val!r}). "
                    f"Set {opt} to the lab target address.",
                    detail)
        if enforce_scope and nets:
            reason = scope_violation(val, nets)
            if reason:
                detail["scope_ok"] = False
                detail["scope_option"] = opt
                return False, reason, detail
    return True, None, detail


def service_contradiction(module, evidence, rmap):
    """Narrow rewrite check: is this execute contradicted by the service
    evidence collected so far? Returns (candidate, reason) or (None, None).
    Only PRIORITY modules are proposed as candidates; a module with no
    service family (post/handler) is never contradicted."""
    if not evidence or rmap is None:
        return None, None
    mine = rmap.services_of(module)
    if not mine:
        return None, None
    if mine & evidence:
        return None, None
    for svc in sorted(evidence):
        cands = rmap.priority_candidates(svc)
        for c in cands:
            if c != module:
                reason = (f"service mismatch: {module} covers {','.join(sorted(mine))} but "
                          f"the target shows {','.join(sorted(evidence))}. Use {c} instead.")
                return c, reason
    return None, None


def compose_hint(services, candidates, max_candidates=5):
    """The single advisory line appended to a result body.
    Format is byte-stable (asserted by the canned tests)."""
    svcs = sorted(services)
    cands = list(candidates)[:max_candidates]
    return (f"[gate-hint] services: {','.join(svcs)} → "
            f"candidate modules: {', '.join(cands)}")
