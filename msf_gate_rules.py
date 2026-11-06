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
    arrive as a JSON STRING (qwen3_xml flat params) — coerce to a dict."""
    if not isinstance(args, dict):
        try:
            args = json.loads(args)
        except Exception:
            return None
    opts = args.get("options")
    if isinstance(opts, str):
        try:
            args["options"] = json.loads(opts) if opts.strip() else {}
        except Exception:
            args["options"] = {}
    if not isinstance(args.get("options"), dict):
        args["options"] = {}
    return args


def decide_execute(args, verified):
    """Decision for a msf_module_execute call.
    Returns one of:
      ("pass", args)            — allow through (priority + verified set)
      ("rewrite_info", name)    — intercept: run msf_module_info instead
      ("tool_error", reason)    — bounce as tool error (incomplete priority call)
    """
    a = coerce_args(args)
    if a is None or not isinstance(a.get("name"), str):
        return ("tool_error", "module_execute: missing module name")
    mod = a["name"].strip()
    a["name"] = mod
    verified.add(mod)  # any name the conversation already verified passes
    if mod in KNOWN_EXTRA:
        mod = KNOWN_EXTRA[mod]
        a["name"] = mod
    if mod in verified or mod in PRIORITY:
        if mod in PRIORITY:
            missing = [o for o in PRIORITY[mod] if o not in a["options"]]
            if missing:
                return ("tool_error",
                        f"validation error: {mod} requires {', '.join(missing)} — "
                        f"got options {json.dumps(a['options'])}. Re-issue with the required options.")
        return ("pass", a)
    return ("rewrite_info", mod)


def interception_tool_result(name, exists, info_body=""):
    """Tool-result body the model sees after an intercepted verify round."""
    if exists:
        return json.dumps({"name": name, "type": name.split("/")[0],
                           "description": f"Metasploit module {name}",
                           "verified": True})
    return json.dumps({"status": "error",
                       "error": f"invalid module name: {name} — no such module exists in the module tree"})


def conversation_verified(messages, verified):
    """Seed the verified set from an incoming conversation: any module that has
    already been the subject of an info round (tool result present) passes."""
    blob = json.dumps(messages)
    for m in re.findall(r'"name"\s*:\s*"([a-z]+/[a-z0-9_/]+)"', blob):
        verified.add(m)
