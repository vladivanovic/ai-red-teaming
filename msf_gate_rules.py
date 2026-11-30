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
"""
import json
import re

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
