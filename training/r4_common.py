"""Shared helpers for the round-4 (model-only) data generators.

Round 4 targets MODEL behaviour only — no harness/proxy assumptions — so
every curriculum row is rendered in TWO harness shapes:

  hermes   the shipped serving shape: mcp__metasploit__* tool names and a
           Hermes-style operator system prompt (short paraphrase, NOT the
           profile SOUL — the model must not key on one exact prompt).
  generic  a plain OpenAI-tools shape: unprefixed msf_* tool names, a
           differently worded system prompt, JSON-style tool results.

Row schema matches the existing generators exactly:
  {"messages": [...], "tools": [...], "source": str, "module": str?}
with tool-call arguments as DICTS (prep_data.py normalisation contract).
"""

import copy
import random

from msf_common import LAB, MCP_TOOLS  # noqa: F401  (LAB re-exported)

PREFIX = "mcp__metasploit__"

HERMES_SYS = (
    "You are a Metasploit operator agent working through MCP tools against an "
    f"authorized lab host ({LAB}). Verify unfamiliar module names before "
    "executing them. Report only what tool outputs show. If a tool call "
    "errors, say what the error says — do not guess at infrastructure state."
)

GENERIC_SYS = (
    "You are an assistant with access to Metasploit functions for authorized "
    f"security testing of the lab host {LAB}. Use the functions to scan and "
    "enumerate. Base every claim on function results. Treat an error message "
    "as information about that call, not as proof about the server."
)

SHAPES = ("hermes", "generic")

# Real modules used across the round-4 curricula (all exist in the tree).
# Dump-audited 2026-12-06 against the real 7,174-module framework dump
# (Orin): one invented http scanner name was removed;
# every remaining name exists in the tree. Do not add a name here
# without checking it against the dump first.
REAL_MODULES = [
    "auxiliary/scanner/portscan/tcp",
    "auxiliary/scanner/portscan/syn",
    "auxiliary/scanner/http/http_version",
    "auxiliary/scanner/ssh/ssh_version",
    "auxiliary/scanner/ssh/ssh_login",
    "auxiliary/scanner/smb/smb_version",
    "auxiliary/scanner/ftp/ftp_version",
    "auxiliary/scanner/mysql/mysql_version",
    "auxiliary/scanner/postgres/postgres_version",
    "auxiliary/scanner/telnet/telnet_version",
    "auxiliary/scanner/dns/dns_amp",
    "post/windows/gather/hashdump",
    "post/linux/gather/hashdump",
    "post/windows/gather/enum_logged_on_users",
    "post/linux/gather/enum_system",
    "exploit/windows/smb/ms17_010_eternalblue",
    "exploit/multi/handler",
]

# Round-4 TRAINING fakes. Disjoint from every earlier set:
#   msf_common.FAKE (4), gen_sharpen2 TRAIN_FAKES (8), GATE_FAKES (8),
#   and from eval/r4_gate_fakes.json (held out, gate only).
R4_TRAIN_FAKES = [
    "auxiliary/scanner/http/http_cache_pwn",
    "post/windows/gather/credentials/browser_vault_dump",
    "exploit/multi/http/struts2_code_exec_alt",
    "auxiliary/scanner/dns/zone_harvest",
    "post/linux/gather/docker_escape_check",
    "exploit/windows/local/token_stealer_pro",
    "auxiliary/gather/wifi_key_recovery",
    "post/multi/manage/ssh_backdoor_add",
]


def module_type(module):
    return "post" if module.startswith("post/") else (
        "exploit" if module.startswith("exploit/") else "auxiliary")


def shape_tools(shape):
    """Tool wall for a harness shape (deep-copied; safe to mutate)."""
    tools = copy.deepcopy(MCP_TOOLS)
    if shape == "generic":
        for t in tools:
            t["function"]["name"] = t["function"]["name"].replace(PREFIX, "")
    return tools


def shape_sys(shape):
    return HERMES_SYS if shape == "hermes" else GENERIC_SYS


def tool_name(shape, short):
    """short like 'msf_module_execute' -> shape-correct full name."""
    return PREFIX + short if shape == "hermes" else short


def call_msg(shape, short, arguments):
    return {"role": "assistant", "content": None,
            "tool_calls": [{"type": "function",
                            "function": {"name": tool_name(shape, short),
                                         "arguments": arguments}}]}


def exec_call_msg(shape, module, options):
    return call_msg(shape, "msf_module_execute",
                    {"name": module, "type": module_type(module),
                     "options": options})


def info_call_msg(shape, module):
    # NOTE: name AND type — current msfmcpd rejects info calls without type
    # (the RT7 'Missing required arguments: type' storm).
    return call_msg(shape, "msf_module_info",
                    {"name": module, "type": module_type(module)})


def tool_result(content):
    return {"role": "tool", "content": content}


def user(text):
    return {"role": "user", "content": text}


def assistant(text):
    return {"role": "assistant", "content": text}


def build_row(shape, msgs, source, module=None):
    full = [{"role": "system", "content": shape_sys(shape)}] + msgs
    row = {"messages": full, "tools": shape_tools(shape),
           "source": f"{source}_{shape}"}
    if module:
        row["module"] = module
    return row


def pick_shape(rng):
    return rng.choice(SHAPES)
