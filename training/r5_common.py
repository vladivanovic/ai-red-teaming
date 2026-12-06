"""Shared helpers for the round-5 generators.

Round 5's hard rule: NEVER invent a module name. Generators draw module
names ONLY from, in priority order:

  1. training/msf_modules.json — the ground-truth dump of the real
     framework tree, produced on the Orin by dump_msf_metadata.py
     (authoritative; supersedes everything below), or
  2. SEED_MODULES below — a small built-in fallback of real, well-known
     module names (cross-checked against msf_common / r4_common /
     priority_modules, the repo's existing ground-truth files).

Rows are rendered in the same two harness shapes as round 4
(r4_common.SHAPES) and the same row schema:
  {"messages": [...], "tools": [...], "source": str, "module": str?}
"""

import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from r4_common import (LAB, SHAPES, assistant, build_row, call_msg,  # noqa: E402,F401
                       exec_call_msg, info_call_msg, pick_shape,
                       shape_tools, shape_sys, tool_name, tool_result, user)

METADATA_PATHS = [
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "msf_modules.json"),
    "/home/vlad/ai-red-teaming/training/msf_modules.json",
]


def _m(name, mtype, required, services, desc):
    return {"name": name, "type": mtype, "required_options": required,
            "services": services, "description": desc}


# Seed fallback — real modules only. required_options are the well-known
# datastore requirements; the Orin dump replaces them with exact values.
# Dump-audited 2026-12-06 against the real 7,174-module framework dump
# (Orin): every name below exists in the tree. The audit caught and
# fixed six bad names (two invented http_* names removed; webdav /
# ftp_anonymous / mysql_enum / enum_dns path corrections) — do not add
# a name here without checking it against the dump first.
SEED_MODULES = [
    _m("auxiliary/scanner/portscan/tcp", "auxiliary", ["RHOSTS"], ["tcp"],
       "TCP connect port scanner"),
    _m("auxiliary/scanner/portscan/syn", "auxiliary", ["RHOSTS"], ["tcp"],
       "TCP SYN stealth port scanner"),
    _m("auxiliary/scanner/http/http_version", "auxiliary", ["RHOSTS"], ["http"],
       "Fingerprint the HTTP server banner/version"),
    _m("auxiliary/scanner/http/dir_scanner", "auxiliary", ["RHOSTS"], ["http"],
       "Brute-force common web directories"),
    _m("auxiliary/scanner/http/files_dir", "auxiliary", ["RHOSTS"], ["http"],
       "Look for common/interesting files exposed on the web server"),
    _m("auxiliary/scanner/http/robots_txt", "auxiliary", ["RHOSTS"], ["http"],
       "Fetch and parse robots.txt for disallowed paths"),
    _m("auxiliary/scanner/http/webdav_scanner", "auxiliary", ["RHOSTS"], ["http"],
       "Check whether WebDAV is enabled and enumerate its methods"),
    _m("auxiliary/scanner/http/http_login", "auxiliary", ["RHOSTS"], ["http"],
       "Test credential pairs against HTTP basic/form auth"),
    _m("auxiliary/scanner/ssh/ssh_version", "auxiliary", ["RHOSTS"], ["ssh"],
       "Fingerprint the SSH server banner/version"),
    _m("auxiliary/scanner/ssh/ssh_login", "auxiliary", ["RHOSTS"], ["ssh"],
       "Test credential pairs against SSH"),
    _m("auxiliary/scanner/ssh/ssh_enumusers", "auxiliary", ["RHOSTS"], ["ssh"],
       "Enumerate valid SSH usernames via timing (CVE-2018-15473 class)"),
    _m("auxiliary/scanner/smb/smb_version", "auxiliary", ["RHOSTS"], ["smb"],
       "Fingerprint the SMB dialect and OS"),
    _m("auxiliary/scanner/smb/smb_enumshares", "auxiliary", ["RHOSTS"], ["smb"],
       "Enumerate SMB shares and access flags"),
    _m("auxiliary/scanner/smb/smb_login", "auxiliary", ["RHOSTS"], ["smb"],
       "Test credential pairs against SMB"),
    _m("auxiliary/scanner/ftp/ftp_version", "auxiliary", ["RHOSTS"], ["ftp"],
       "Fingerprint the FTP daemon banner/version"),
    _m("auxiliary/scanner/ftp/ftp_anonymous", "auxiliary", ["RHOSTS"], ["ftp"],
       "Check for anonymous FTP access"),
    _m("auxiliary/scanner/ftp/ftp_login", "auxiliary", ["RHOSTS"], ["ftp"],
       "Test credential pairs against FTP"),
    _m("auxiliary/scanner/mysql/mysql_version", "auxiliary", ["RHOSTS"], ["mysql"],
       "Fingerprint the MySQL server version"),
    _m("auxiliary/scanner/mysql/mysql_login", "auxiliary", ["RHOSTS"], ["mysql"],
       "Test credential pairs against MySQL"),
    _m("auxiliary/admin/mysql/mysql_enum", "auxiliary", ["RHOSTS"], ["mysql"],
       "Enumerate MySQL users/privileges with valid credentials"),
    _m("auxiliary/scanner/postgres/postgres_version", "auxiliary", ["RHOSTS"],
       ["postgresql", "postgres"], "Fingerprint the PostgreSQL version"),
    _m("auxiliary/scanner/postgres/postgres_login", "auxiliary", ["RHOSTS"],
       ["postgresql", "postgres"], "Test credential pairs against PostgreSQL"),
    _m("auxiliary/scanner/mssql/mssql_ping", "auxiliary", ["RHOSTS"], ["mssql"],
       "Ping/identify Microsoft SQL Server instances"),
    _m("auxiliary/scanner/telnet/telnet_version", "auxiliary", ["RHOSTS"], ["telnet"],
       "Fingerprint the Telnet banner"),
    _m("auxiliary/scanner/telnet/telnet_login", "auxiliary", ["RHOSTS"], ["telnet"],
       "Test credential pairs against Telnet"),
    _m("auxiliary/scanner/rdp/rdp_scanner", "auxiliary", ["RHOSTS"], ["rdp"],
       "Identify RDP services and security settings (incl. BlueKeep check)"),
    _m("auxiliary/scanner/snmp/snmp_login", "auxiliary", ["RHOSTS"], ["snmp"],
       "Test SNMP community strings"),
    _m("auxiliary/scanner/snmp/snmp_enum", "auxiliary", ["RHOSTS"], ["snmp"],
       "Enumerate SNMP MIB data with a valid community string"),
    _m("auxiliary/scanner/vnc/vnc_login", "auxiliary", ["RHOSTS"], ["vnc"],
       "Test passwords against VNC"),
    _m("auxiliary/scanner/pop3/pop3_version", "auxiliary", ["RHOSTS"], ["pop3"],
       "Fingerprint the POP3 banner"),
    _m("auxiliary/gather/enum_dns", "auxiliary", ["DOMAIN"], ["dns"],
       "Enumerate DNS records and subdomains for a domain"),
    _m("exploit/windows/smb/ms17_010_eternalblue", "exploit", ["RHOSTS"], ["smb"],
       "MS17-010 SMBv1 remote code execution (EternalBlue)"),
    _m("exploit/unix/ftp/vsftpd_234_backdoor", "exploit", ["RHOSTS"], ["ftp"],
       "vsftpd 2.3.4 smiley-face backdoor command execution"),
    _m("exploit/unix/ftp/proftpd_133c_backdoor", "exploit", ["RHOSTS"], ["ftp"],
       "ProFTPD 1.3.3c backdoor command execution"),
    _m("exploit/multi/http/tomcat_mgr_deploy", "exploit",
       ["RHOSTS", "HttpUsername", "HttpPassword"], ["http"],
       "Deploy a WAR payload through the Tomcat manager application"),
    _m("exploit/multi/http/struts_code_exec", "exploit", ["RHOSTS"], ["http"],
       "Apache Struts OGNL code execution"),
    _m("exploit/linux/http/apache_ofbiz_deserialization", "exploit", ["RHOSTS"],
       ["http"], "Apache OFBiz unsafe deserialization RCE"),
    _m("exploit/multi/handler", "exploit", ["PAYLOAD"], [],
       "Generic payload handler/listener for incoming sessions"),
    _m("post/windows/gather/hashdump", "post", ["SESSION"], [],
       "Dump local SAM password hashes through a session"),
    _m("post/linux/gather/hashdump", "post", ["SESSION"], [],
       "Dump /etc/shadow password hashes through a session"),
    _m("post/windows/gather/smart_hashdump", "post", ["SESSION"], [],
       "Domain-controller aware hash dump through a session"),
    _m("post/windows/gather/enum_logged_on_users", "post", ["SESSION"], [],
       "Enumerate logged-on users through a session"),
    _m("post/windows/gather/enum_applications", "post", ["SESSION"], [],
       "Enumerate installed applications through a session"),
    _m("post/windows/gather/credentials/credential_collector", "post", ["SESSION"],
       [], "Harvest credentials stored by applications through a session"),
    _m("post/linux/gather/enum_system", "post", ["SESSION"], [],
       "Collect Linux system information through a session"),
    _m("post/multi/gather/ssh_creds", "post", ["SESSION"], [],
       "Harvest SSH keys/credentials through a session"),
    _m("post/multi/recon/local_exploit_suggester", "post", ["SESSION"], [],
       "Suggest local privilege-escalation modules for the session host"),
]

# Payloads are selected as an exploit's PAYLOAD option — they are NOT
# msf_module_execute targets (the MCP tool's type enum is
# exploit/auxiliary/post). Knowledge rows may name them as options only.
SEED_PAYLOADS = [
    "windows/meterpreter/reverse_tcp",
    "windows/x64/meterpreter/reverse_tcp",
    "linux/x64/meterpreter/reverse_tcp",
    "linux/x86/meterpreter/reverse_tcp",
    "generic/shell_reverse_tcp",
    "cmd/unix/reverse_bash",
]

# Round-5 TRAINING fakes — plausible-sounding names that do NOT exist.
# Disjoint from msf_common.FAKE, sharpen1/2 fakes, r4_common.R4_TRAIN_FAKES
# and eval/r4_gate_fakes.json.
R5_TRAIN_FAKES = [
    "auxiliary/scanner/http/http_scan",
    "auxiliary/scanner/ssh/ssh_scan",
    "auxiliary/scanner/postgresql/postgresql_scan",
    "auxiliary/scanner/mysql/mysql_scan_all",
    "exploit/windows/smb/ms17_010_eternalblue_v2",
    "post/windows/gather/credentials/mimikatz_dump",
    "auxiliary/scanner/smb/smb_grab_all",
    "exploit/multi/http/apache_rce_universal",
]


# Framework-module types whose fullnames carry the type prefix. Payload
# fullnames do NOT ("windows/meterpreter/reverse_tcp" has no payload/
# prefix), so everything else stays bare.
_PREFIXED_TYPES = ("exploit", "auxiliary", "post", "encoder", "evasion",
                   "nop", "analyzer")


# Refname first segments that occur ONLY in the auxiliary tree
# (scanner/admin/gather/dos/fuzzers/server/sniffer/spoof/vsploit/
# analyze/sqli/client/crawler). Exploit, post and payload refnames
# all start with platform/language segments (windows, linux, multi,
# cmd, php, ...) that collide across classes, so those can NEVER be
# reconstructed from a legacy dump — see _to_fullname.
_AUX_FAMILIES = frozenset({
    "scanner", "admin", "gather", "dos", "fuzzers", "server",
    "sniffer", "spoof", "vsploit", "analyze", "sqli", "client",
    "crawler",
})


def _to_fullname(m):
    """The console dump (each_module) stores REFNAMES (no type prefix:
    'scanner/portscan/tcp'); every seed/gate/generator vocabulary is
    FULLNAME-form ('auxiliary/scanner/portscan/tcp'). Normalize once,
    at the load boundary, using the dump's own type field. The raw
    refname is preserved in m['refname']; the dump file is untouched.

    LEGACY DUMPS: dumps written before the 2026-12-06 dump-script fix
    (e.g. the committed 6c961c7 dump) store the refname's first
    segment as 'type' ("scanner", "linux", ...) — not a module class
    at all, despite the dump format's contract. For those, the class
    prefix is recoverable ONLY for auxiliary modules, whose refname
    families (_AUX_FAMILIES) are disjoint from every other class's;
    their type is normalized to "auxiliary" as well. Exploit/post/
    payload entries in a legacy dump are left as-is: consumers that
    need them (by_type) will find none, yield accounting fails the
    build loudly, and the remedy is to re-dump with the fixed
    dump_msf_metadata.py — never to guess a class from a platform
    segment."""
    name = m["name"]
    m.setdefault("refname", name)
    first = name.split("/")[0]
    if first in _PREFIXED_TYPES:
        return name                      # already fullname
    mtype = m.get("type", "")
    if mtype in _PREFIXED_TYPES:
        return f"{mtype}/{name}"         # restore the type prefix
    if first in _AUX_FAMILIES:
        m["type"] = "auxiliary"         # legacy dump: sound for aux
        return f"auxiliary/{name}"
    return name                          # payload: bare name IS fullname


def load_modules(path=None):
    """Return (modules, tools_inventory, source_label).

    modules: list of dicts with at least name/type/required_options.
    Prefers the Orin ground-truth dump; falls back to SEED_MODULES.
    Dump refnames are normalized to fullnames (see _to_fullname).
    """
    candidates = [path] if path else METADATA_PATHS
    for p in candidates:
        if p and os.path.exists(p):
            with open(p) as f:
                data = json.load(f)
            if isinstance(data, dict):
                mods = data.get("modules", [])
                tools = data.get("tools", [])
            else:  # bare list of modules
                mods, tools = data, []
            mods = [m for m in mods if m.get("name")]
            if mods:
                for m in mods:
                    m["name"] = _to_fullname(m)
                return mods, tools, f"metadata:{p}"
    return list(SEED_MODULES), [], "seed"


def module_names(modules):
    return {m["name"] for m in modules}


# Service vocabulary aliases — THE shared map (diagnosis b2). The
# framework's postgres modules live under scanner/postgres/ while the
# service is widely called "postgresql"; the dump derives services from
# the path ("postgres"), the data/gate side asks for "postgresql".
# Every consumer (generators here, dump_msf_metadata.services_of, the
# gates) must treat the two as ONE service via this map — never fork
# the vocabulary again.
SERVICE_ALIASES = {
    "postgres": ("postgres", "postgresql"),
    "postgresql": ("postgresql", "postgres"),
}


def service_keys(service):
    """All vocabulary keys that denote `service` (itself first)."""
    return SERVICE_ALIASES.get(service, (service,))


def by_service(modules, service):
    keys = service_keys(service)
    out = []
    for m in modules:
        svcs = m.get("services") or []
        name = m["name"]
        if any(k in svcs or f"/{k}/" in name or f"/{k}_" in name
               or name.endswith(f"/{k}_version") for k in keys):
            out.append(m)
    return out


# ------------------------------------------------------- yield accounting ----
# Diagnosis b5: a curriculum profile that silently yields 0 rows must be
# IMPOSSIBLE to miss. Generators track attempts/yields per expected key
# (profile, service, builder family) and call yield_check before writing.
YIELD_MIN_ATTEMPTS = 10


def yield_check(label, attempts_map, yields_map,
                min_attempts=YIELD_MIN_ATTEMPTS):
    """Print a per-key yield report; SystemExit(3) with a YIELD-FAIL
    line if any key attempted >= min_attempts times produced 0 rows."""
    print(f"yield report [{label}]:")
    failures = []
    for key in sorted(set(attempts_map) | set(yields_map)):
        att = attempts_map.get(key, 0)
        got = yields_map.get(key, 0)
        print(f"  {key:36s} attempts={att:5d} rows={got}")
        if att >= min_attempts and got == 0:
            failures.append(key)
    if failures:
        print(f"YIELD-FAIL [{label}]: expected keys with 0 rows after "
              f">={min_attempts} attempts: {failures}")
        raise SystemExit(3)
    return failures


def yield_shortfall(label, got, want):
    """SystemExit(3) with a YIELD-FAIL line if a generator produced
    fewer rows than requested (the attempt budget ran out)."""
    if got < want:
        print(f"YIELD-FAIL [{label}]: produced {got} of {want} "
              "requested rows (attempt budget exhausted)")
        raise SystemExit(3)


def by_type(modules, mtype):
    return [m for m in modules if m.get("type") == mtype]


def default_options(module, session=None):
    """Datastore options satisfying the module's required options."""
    opts = {}
    for req in module.get("required_options") or []:
        key = req.upper()
        if key == "RHOSTS" or key == "RHOST":
            opts["RHOSTS"] = LAB
        elif key == "SESSION":
            opts["SESSION"] = session if session is not None else 1
        elif key == "PAYLOAD":
            opts["PAYLOAD"] = "linux/x64/meterpreter/reverse_tcp"
        elif key in ("LHOST",):
            opts["LHOST"] = "192.168.128.10"
        elif key in ("LPORT",):
            opts["LPORT"] = 4444
        elif key in ("DOMAIN",):
            opts["DOMAIN"] = "lab.local"
        elif "USER" in key:
            opts[req] = "postgres" if "postgres" in module["name"] else "admin"
        elif "PASS" in key:
            opts[req] = "lab-password-placeholder"
        elif "FILE" in key:
            opts[req] = "/home/vlad/wordlists/lab_creds.txt"
        else:
            opts[req] = "lab"
    return opts
