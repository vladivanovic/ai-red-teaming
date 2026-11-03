#!/usr/bin/env python3
# ============================================================================
# LEGACY — Qwen2.5-7B QLoRA experiment (unsloth). NOT the v9 Qwen3.5 trainer.
# This file is kept for reference only. The real v9 trainer for
# Qwen/Qwen3.5-4B is train_qwen35_v9.py; the v9 data builder is
# prep_v9_data.py. Do not launch a v9 run from this script.
# ============================================================================
"""
QLoRA Fine-tuning: Qwen2.5-7B-Instruct for Metasploit MCP Agent
Trains on: Metasploit modules + MITRE ATT&CK + MCP tool schemas + cybersecurity datasets
Output: LoRA adapter -> merged HF (for vLLM) -> optionally GGUF (MTP) for llama.cpp
"""

import os
import json
import torch
from pathlib import Path

# Unsloth must be imported FIRST for optimizations
import unsloth
from unsloth import FastLanguageModel

from datasets import load_dataset, Dataset
from trl import SFTTrainer, SFTConfig
from transformers import TrainingArguments
from peft import PeftModel


# --- CONFIG ---------------------------------------------------------------
MODEL_PATH = "/home/vlad/models/Qwen2.5-7B-Instruct"
OUTPUT_DIR = "/home/vlad/ai-red-teaming/training_output"
ADAPTER_DIR = f"{OUTPUT_DIR}/lora_adapter"
MERGED_DIR = f"{OUTPUT_DIR}/merged_hf"
GGUF_DIR = f"{OUTPUT_DIR}/gguf"

MAX_SEQ_LENGTH = 1024
LORA_RANK = 32
LORA_ALPHA = 64
LORA_DROPOUT = 0.05
LEARNING_RATE = 2e-4
NUM_EPOCHS = 1
BATCH_SIZE = 8                 # larger batch saturates Orin's unified memory
GRAD_ACCUM = 2                 # effective batch = 16
SEED = 42

# QLoRA 4-bit
LOAD_IN_4BIT = True

# Phase control: False = stop at merged HF for vLLM testing
DO_GGUF_CONVERSION = False

# Per-dataset sample caps (v5 - MCP-rebalanced)
CAPS = {
    # General cyber corpus — reduced so the MCP slice is a meaningful fraction
    "fenrir": 4000,
    "heimdall": 2500,
    "trendyol": 4000,
    "hackmentor": 2500,
    "red_team_tactics": 2000,      # MITRE tactic->tool mapping, kept (relevant)
    "uka_cyber": 4000,
    # MCP-specific (the behaviour we actually want)
    "synthetic_module": 8000,
    "synthetic_scanner": 6000,
    "synthetic_post": 6000,
    "synthetic_priority": 24000,   # v5: paraphrase explosion + trajectories + negatives
    "securecode_web": 1249,
}

SYSTEM_PROMPT = (
    "You are a penetration testing agent with access to the Metasploit Framework via MCP. "
    "Select tools and parameters precisely. Reason about the target before acting."
)


def _extract_rows(ds, source):
    """Normalize either (instruction/output) or (system/user/assistant) schemas."""
    cols = set(ds.column_names)
    rows = []
    if {"user", "assistant"} <= cols:
        for ex in ds:
            sys_txt = (ex.get("system") or "").strip()
            prompt = (ex.get("user") or "").strip()
            if sys_txt:
                prompt = f"{sys_txt}\n\n{prompt}"
            rows.append({"instruction": prompt, "response": (ex.get("assistant") or "").strip(), "source": source})
    elif {"instruction", "output"} <= cols:
        for ex in ds:
            rows.append({"instruction": str(ex["instruction"]), "response": str(ex["output"]), "source": source})
    else:
        print(f"  !! {source}: unrecognized columns {sorted(cols)} - skipped")
    print(f"  {source}: {len(rows)} examples")
    return rows


def load_local_data():
    """Local Metasploit / MITRE / MCP data (our own curated set)."""
    data_dir = Path("/home/vlad/ai-red-teaming/training_data")
    rows = []

    with open(data_dir / "instruction_training_data.json") as f:
        for ex in json.load(f):
            rows.append({"instruction": ex["instruction"], "response": ex["response"], "source": "metasploit_mcp_mitre"})
    print(f"  local trajectories: {len(rows)} examples")

    with open(data_dir / "module_examples_with_mitre.json") as f:
        n = 0
        for m in json.load(f):
            mitre_str = ", ".join(m.get("mitre_techniques", [])) or "N/A"
            rows.append({
                "instruction": (
                    f"What Metasploit module would you use for {m['category']} "
                    f"on {m['platform']}? Target technique: {mitre_str}"
                ),
                "response": (
                    f"Module: {m['module']}\nType: {m['type']}\n"
                    f"MCP Tool: msf_module_execute\n"
                    f"Parameters: type={m['type']}, name={m['module']}, "
                    f"options={{RHOSTS, RPORT, PAYLOAD, LHOST, LPORT}}"
                ),
                "source": "module_catalog",
            })
            n += 1
        print(f"  module catalog: {n} examples")

    return rows


def load_hf_data():
    """External cybersecurity instruction datasets (system/user/assistant schema)."""
    rows = []
    sources = [
        ("AlicanKiraz0/Cybersecurity-Dataset-Fenrir-v2.1", "train", "fenrir"),
        ("AlicanKiraz0/Cybersecurity-Dataset-Heimdall-v2.0", "train", "heimdall"),
        ("Trendyol/Trendyol-Cybersecurity-Instruction-Tuning-Dataset", "train", "trendyol"),
        ("primeai7460/hackmentor-instruction", "train", "hackmentor"),
    ]
    for repo_id, split, key in sources:
        cap = CAPS.get(key, 2000)
        try:
            ds = load_dataset(repo_id, split=f"{split}[:{cap}]")
            rows.extend(_extract_rows(ds, key))
        except Exception as e:
            print(f"  !! {key} ({repo_id}) failed: {str(e)[:140]}")
    return rows


def load_red_team_tactics():
    """Load darkknight25/RED_team_tactics_dataset - MITRE tactic -> tools mapping."""
    print("  Loading RED team tactics...")
    rows = []
    try:
        ds = load_dataset("darkknight25/RED_team_tactics_dataset", split=f"train[:{CAPS.get('red_team_tactics', 2000)}]")
        for ex in ds:
            tactic = ex.get("tactic_name", "")
            mitre = ex.get("mitre_technique", "")
            desc = ex.get("description", "")
            tools = ex.get("tools", [])
            steps = ex.get("execution_steps", [])
            miti = ex.get("mitigations", [])

            prompt = (
                f"An attacker wants to perform {tactic} ({mitre}). "
                f"Context: {desc} "
                f"Available tools: {', '.join(tools)}. "
                f"Execution steps: {'; '.join(steps)}. "
                f"What Metasploit module or MCP tool would you select and why?"
            )
            response = (
                f"Tactic: {tactic} ({mitre})\n"
                f"Tools: {', '.join(tools)}\n"
                f"Steps: {'; '.join(steps[:3])}\n"
                f"Mitigations: {', '.join(miti[:3])}\n"
                f"MCP Tool: msf_search_modules -> query for {mitre} or {tactic.lower().replace(' ', '_')}\n"
                f"Then: msf_module_info to check options, msf_module_execute to run"
            )
            rows.append({"instruction": prompt, "response": response, "source": "red_team_tactics"})
        print(f"  RED team tactics: {len(rows)} examples")
    except Exception as e:
        print(f"  !! RED team tactics failed: {str(e)[:140]}")
    return rows


def load_uka_cyber():
    """Load hotdogs/uka-cyber-dataset from local jsonl - general security reasoning."""
    print("  Loading UKA cyber dataset...")
    rows = []
    try:
        cap = CAPS.get("uka_cyber", 10000)
        local = "/home/vlad/ai-red-teaming/training_data/uka_train.jsonl"
        n = 0
        with open(local) as f:
            for line in f:
                if n >= cap:
                    break
                try:
                    ex = json.loads(line)
                except Exception:
                    continue
                msgs = ex.get("messages", [])
                if isinstance(msgs, str):
                    msgs = json.loads(msgs)
                if (isinstance(msgs, list) and len(msgs) >= 3
                        and msgs[1].get("role") == "user" and msgs[2].get("role") == "assistant"):
                    sys_txt = msgs[0].get("content", "") if msgs[0].get("role") == "system" else ""
                    prompt = (sys_txt + "\n\n" + msgs[1]["content"]).strip() if sys_txt else msgs[1]["content"].strip()
                    # uka responses embed  chain - keep it (teaches reasoning)
                    rows.append({"instruction": prompt, "response": msgs[2]["content"].strip(), "source": "uka_cyber"})
                    n += 1
        print(f"  UKA cyber: {len(rows)} examples")
    except Exception as e:
        print(f"  !! UKA cyber failed: {str(e)[:140]}")
    return rows


def generate_synthetic_module_qa():
    """Generate synthetic module-QA pairs from local Metasploit catalog + MITRE mapping."""
    print("  Generating synthetic module-QA pairs...")
    rows = []
    data_dir = Path("/home/vlad/ai-red-teaming/training_data")
    cap = CAPS.get("synthetic_module", 8000)

    # Load MITRE lookup
    mitre_lookup = {}
    try:
        with open(data_dir / "mitre_lookup.json") as f:
            mitre_lookup = json.load(f)
    except:
        pass

    # Load module catalog
    try:
        with open(data_dir / "msf_exploits.json") as f:
            modules = json.load(f)
    except:
        print("  !! msf_exploits.json not found")
        return rows

    import random
    random.seed(SEED)
    for m in modules[:cap]:
        name = m.get("name", "")
        platform = m.get("platform", "")

        # Build MITRE tags from module name
        mitre_tags = []
        for pattern, techs in {
            "ms17_010": ["T1190", "T1021.002"],
            "eternalblue": ["T1190", "T1021.002"],
            "psexec": ["T1021.002", "T1550.002"],
            "smb_login": ["T1021.002", "T1110.003"],
            "ssh_login": ["T1021.004", "T1110.001"],
            "ssh_key": ["T1021.004", "T1550.003"],
            "rdp": ["T1021.001"],
            "winrm": ["T1021.006"],
            "wmi": ["T1047", "T1021.004"],
            "ldap": ["T1069.002", "T1087.002"],
            "kerberos": ["T1558.001", "T1558.002", "T1208"],
            "web_delivery": ["T1105", "T1059.001"],
            "shell_reverse": ["T1059"],
            "meterpreter": ["T1059", "T1055"],
            "post/windows/gather": ["T1005", "T1083", "T1119"],
            "post/linux/gather": ["T1005", "T1083", "T1119"],
            "priv_esc": ["T1068", "T1055"],
            "local_exploit": ["T1068"],
            "bypassuac": ["T1548.002"],
            "token": ["T1134", "T1506"],
            "credential": ["T1003", "T1555"],
            "hashdump": ["T1003.001"],
            "mimikatz": ["T1003.001", "T1550.002"],
            "keylogger": ["T1056.001"],
            "screen": ["T1113"],
            "persistence": ["T1547", "T1505"],
            "schtask": ["T1053.005"],
            "service": ["T1543.003", "T1505.003"],
            "registry": ["T1112", "T1547.001"],
            "startup": ["T1547.001"],
            "webapp": ["T1190"],
            "sql_injection": ["T1190"],
            "rce": ["T1190"],
            "lfi": ["T1190", "T1005"],
            "rfi": ["T1190", "T1105"],
            "xss": ["T1059.007"],
            "csrf": ["T1190"],
            "ssti": ["T1190"],
            "deserialization": ["T1190"],
            "upload": ["T1105"],
            "file_upload": ["T1105"],
            "backdoor": ["T1505"],
            "pivot": ["T1090", "T1021"],
            "portfwd": ["T1090.001"],
            "route": ["T1090"],
            "sniffer": ["T1040"],
            "scan": ["T1046", "T1590"],
            "enum": ["T1087", "T1069", "T1018"],
            "discovery": ["T1083", "T1018", "T1087"],
            "recon": ["T1590", "T1592"],
            "brute": ["T1110"],
            "password": ["T1110", "T1555"],
            "exploit": ["T1190"],
            "auxiliary/scanner": ["T1046", "T1590"],
            "auxiliary/gather": ["T1005", "T1087", "T1018"],
            "post": ["T1005", "T1083", "T1069"],
            "payload": ["T1059", "T1055"],
            "evasion": ["T1027", "T1055"],
        }.items():
            if pattern in name.lower():
                mitre_tags.extend(techs)
        mitre_tags = list(set(mitre_tags))
        mitre_str = ", ".join(mitre_tags) if mitre_tags else "N/A"

        # Derive category from module path (exploit/linux/local/foo -> local)
        parts = name.split("/")
        category = parts[2] if len(parts) > 3 else (parts[1] if len(parts) > 2 else "general")

        # Generate multiple QA variants per module
        qa_variants = [
            (
                f"What Metasploit module would you use for {category} on {platform}? Target technique: {mitre_str}",
                f"Module: {name}\nType: exploit\nMCP Tool: msf_module_execute\nParameters: type=exploit, name={name}, options={{RHOSTS, RPORT, PAYLOAD, LHOST, LPORT}}"
            ),
            (
                f"Which module exploits {category} vulnerability on {platform}? MITRE: {mitre_str}",
                f"Use {name} via msf_module_execute. Options: RHOSTS, RPORT, PAYLOAD, LHOST, LPORT"
            ),
            (
                f"Given a {platform} target with {category}, which Metasploit module matches MITRE {mitre_str}?",
                f"Module: {name} (type=exploit). MCP: msf_module_execute with type=exploit, name={name}"
            ),
        ]

        for prompt, response in qa_variants:
            rows.append({"instruction": prompt, "response": response, "source": "synthetic_module"})
            if len(rows) >= cap:
                break

    print(f"  Synthetic module QA: {len(rows)} examples")
    return rows


def generate_synthetic_scanner_qa():
    """v3: QA pairs for auxiliary/scanner/* - the port-scan/version/dir-recon gaps."""
    print("  Generating synthetic scanner QA...")
    rows = []
    data_dir = Path("/home/vlad/ai-red-teaming/training_data")
    cap = CAPS.get("synthetic_scanner", 6000)

    try:
        with open(data_dir / "msf_module_tree.json") as f:
            tree = json.load(f)
        scanners = [m for m in tree.get("auxiliary", []) if m.startswith("auxiliary/scanner/")]
    except Exception as e:
        print(f"  !! module tree missing: {e}")
        return rows

    # Scenario templates mapped to the common service families
    def _service_of(mod):
        # auxiliary/scanner/<svc>/<name> -> svc
        parts = mod.split("/")
        return parts[2] if len(parts) > 3 else "misc"

    svc_scenarios = {
        "http": [
            ("We know nothing about the web service on {host}:{port}. Identify the HTTP server software and version.",
             "auxiliary/scanner/http/http_version"),
            ("Enumerate common directories and pages on the web server at {host}:{port} to map its attack surface.",
             "auxiliary/scanner/http/dir_scanner"),
            ("Check the web server at {host}:{port} for publicly exposed files in readable directories.",
             "auxiliary/scanner/http/files_dir"),
            ("Retrieve and inspect robots.txt from {host}:{port} for hidden paths.",
             "auxiliary/scanner/http/robots_txt"),
        ],
        "smb": [
            ("Probe SMB on {host}:{port} to determine the exact Samba/Windows version.",
             "auxiliary/scanner/smb/smb_version"),
            ("Enumerate SMB shares on {host}:{port} without credentials.",
             "auxiliary/scanner/smb/smb_enumshares"),
        ],
        "ssh": [
            ("Identify the SSH server version and banner on {host}:{port}.",
             "auxiliary/scanner/ssh/ssh_version"),
        ],
        "ftp": [
            ("Fingerprint the FTP server on {host}:{port} and detect anonymous access.",
             "auxiliary/scanner/ftp/ftp_version"),
            ("Check whether anonymous FTP login is permitted on {host}:{port}.",
             "auxiliary/scanner/ftp/anonymous"),
        ],
        "mysql": [
            ("Grab the MySQL server banner and version from {host}:{port}.",
             "auxiliary/scanner/mysql/mysql_version"),
        ],
        "vnc": [
            ("Check VNC on {host}:{port} for authentication-less access.",
             "auxiliary/scanner/vnc/vnc_none_auth"),
        ],
        "telnet": [
            ("Identify the Telnet banner and server version on {host}:{port}.",
             "auxiliary/scanner/telnet/telnet_version"),
        ],
        "smtp": [
            ("Enumerate valid users on the SMTP server at {host}:{port} via VRFY/EXPN.",
             "auxiliary/scanner/smtp/smtp_enum"),
        ],
    }

    n = 0
    for mod in scanners:
        if n >= cap:
            break
        svc = _service_of(mod)
        variants = svc_scenarios.get(svc, [])

        # generic fallback template for uncovered services
        prompt = (
            f"Target service {svc} on host 10.0.0.{(n % 200) + 1}, port {'unknown'}. "
            f"Which Metasploit auxiliary scanner would you use via MCP, and how?"
        )
        response = (
            f"Module: {mod}\nType: auxiliary\n"
            f"MCP Tool: msf_module_execute\n"
            f"Parameters: type=auxiliary, name={mod}, options={{RHOSTS, RPORT}}"
        )
        rows.append({"instruction": prompt, "response": response, "source": "synthetic_scanner"})
        n += 1

        for scenario, expected in variants:
            if n >= cap:
                break
            if mod != expected:
                continue  # only emit when this scanner IS the right answer
            host = f"192.168.{n % 250}.{(n * 7) % 250 + 1}"
            port = {"http": 80, "smb": 445, "ssh": 22, "ftp": 21, "mysql": 3306, "vnc": 5900, "telnet": 23, "smtp": 25}.get(svc, 80)
            q = scenario.format(host=host, port=port)
            a = (
                f"Module: {mod}\nType: auxiliary\n"
                f"MCP Tool: msf_module_execute\n"
                f"Parameters: type=auxiliary, name={mod}, options={{\"RHOSTS\": \"{host}\", \"RPORT\": {port}}}"
            )
            rows.append({"instruction": q, "response": a, "source": "synthetic_scanner"})
            n += 1

    print(f"  Synthetic scanner QA: {len(rows)} examples")
    return rows


def generate_synthetic_post_qa():
    """v3: QA pairs for post/* modules - fixes credential/enum module name guessing."""
    print("  Generating synthetic post QA...")
    rows = []
    data_dir = Path("/home/vlad/ai-red-teaming/training_data")
    cap = CAPS.get("synthetic_post", 5000)

    try:
        with open(data_dir / "msf_module_tree.json") as f:
            tree = json.load(f)
        posts = [m for m in tree.get("post", []) if m.startswith("post/")]
    except Exception as e:
        print(f"  !! module tree missing: {e}")
        return rows

    # High-value post modules get scenario-specific QA
    priority = {
        "post/windows/gather/hashdump": (
            "We have a Windows meterpreter session (id {sid}) with SYSTEM privileges. Dump the local password hashes.",
            "post/windows/gather/hashdump"
        ),
        "post/windows/gather/credentials/credential_collector": (
            "Session {sid} on a compromised Windows box. Harvest saved credentials from installed applications.",
            "post/windows/gather/credentials/credential_collector"
        ),
        "post/windows/gather/enum_applications": (
            "Enumerate installed applications on the compromised Windows host via session {sid}.",
            "post/windows/gather/enum_applications"
        ),
        "post/windows/gather/enum_logged_on_users": (
            "List logged-on users on the Windows target through session {sid}.",
            "post/windows/gather/enum_logged_on_users"
        ),
        "post/linux/gather/enum_system": (
            "We hold a Linux meterpreter session (id {sid}). Collect full system information for privilege-escalation planning.",
            "post/linux/gather/enum_system"
        ),
        "post/linux/gather/hashdump": (
            "Dump /etc/shadow hashes from the compromised Linux host using session {sid}.",
            "post/linux/gather/hashdump"
        ),
        "post/multi/gather/ssh_creds": (
            "Session {sid} is active. Harvest SSH keys and credentials from the compromised host.",
            "post/multi/gather/ssh_creds"
        ),
        "post/multi/recon/local_exploit_suggester": (
            "Run local reconnaissance on session {sid} to find escalation paths.",
            "post/multi/recon/local_exploit_suggester"
        ),
    }

    n = 0
    sid_seq = 1
    # Priority scenarios first
    for mod, (tpl, _) in priority.items():
        if mod not in posts or n >= cap:
            continue
        sid = sid_seq
        sid_seq += 1
        rows.append({
            "instruction": tpl.format(sid=sid) + "\n\nSelect the appropriate MCP post module and parameters.",
            "response": (
                f"Module: {mod}\nType: post\n"
                f"MCP Tool: msf_module_execute\n"
                f"Parameters: type=post, name={mod}, options={{\"SESSION\": {sid}}}"
            ),
            "source": "synthetic_post",
        })
        n += 1

    # Then coverage for remaining post modules
    for mod in posts:
        if n >= cap:
            break
        if mod in priority:
            continue
        parts = mod.split("/")
        platform = parts[1] if len(parts) > 2 else "multi"
        action = parts[2] if len(parts) > 2 else "gather"
        sid = (n % 5) + 1
        rows.append({
            "instruction": (
                f"We have a {platform} session (id {sid}). Perform {action} post-exploitation: which module?"
            ),
            "response": (
                f"Module: {mod}\nType: post\n"
                f"MCP Tool: msf_module_execute\n"
                f"Parameters: type=post, name={mod}, options={{\"SESSION\": {sid}}}"
            ),
            "source": "synthetic_post",
        })
        n += 1

    print(f"  Synthetic post QA: {len(rows)} examples")
    return rows


def generate_priority_mcp_qa():
    """v5: paraphrase explosion + MCP trajectory context + adversarial negatives.

    Fixes the v3/v4 no-op: caps were raised but generators were bounded by
    module count (435 post modules -> 435 examples ~1% of corpus).
    """
    print("  Generating v5 priority MCP QA (paraphrase explosion)...")
    import random
    random.seed(SEED)
    rows = []
    cap = CAPS.get("synthetic_priority", 24000)

    try:
        from priority_modules import (
            PRIORITY_MODULES, Q_TEMPLATES, TARGETS, TRAJECTORY_SYSTEMS, NEGATIVES,
            OPENERS, CLOSERS, CONTEXTS,
        )
    except Exception as e:
        print(f"  !! priority_modules.py import failed: {e}")
        return rows

    sys_prompt = TRAJECTORY_SYSTEMS[0]

    def emit(instruction, response, source="synthetic_priority"):
        rows.append({
            "system": sys_prompt,
            "instruction": instruction,
            "response": response,
            "source": source,
        })

    def make_resp(mod, mtype, opts, why, with_reason=None):
        """Canonical MCP call format (matches instruction_training_data.json)."""
        if with_reason is None:
            with_reason = random.random() < 0.25
        s = (f"Tool: msf_module_execute\n"
             f"Parameters: {{\"type\": \"{mtype}\", \"name\": \"{mod}\", \"options\": {opts}}}")
        if with_reason:
            s += f"\nReasoning: {why}"
        return s

    # ---- 1. Positive examples: full cross-product of intents x phrasings ----
    import itertools
    n1 = int(cap * 0.80)        # positives
    n2 = n1 + int(cap * 0.13)   # + trajectory continuations
    combos = []
    for mod, meta in PRIORITY_MODULES.items():
        for intent, ctx, op, cl in itertools.product(
                meta["intents"], CONTEXTS, OPENERS, CLOSERS):
            combos.append((mod, meta, intent, ctx, op, cl))
    random.shuffle(combos)

    for mod, meta, intent, ctx, op, cl in combos:
        if len(rows) >= n1:
            break
        mtype, platform = meta["type"], meta["platform"]
        target = random.choice(TARGETS)
        head = f"{op} {intent}." if op else f"{intent[0].upper()}{intent[1:]}."
        q = head + " " + cl
        if ctx:
            q = ctx.format(target=target) + q

        if mtype == "post":
            sid = random.randint(1, 6)
            traj = f"SESSION {sid} is active ({platform}).\n\n"
            opts = f'{{"SESSION": {sid}}}'
        else:
            traj = ""
            opts = f'{{"RHOSTS": "{target}"}}'
        emit(traj + q, make_resp(mod, mtype, opts, meta["why"]))

    # ---- 2. Trajectory-continuation examples (mid-flow tool call) ----
    for mod, meta in PRIORITY_MODULES.items():
        mtype, platform = meta["type"], meta["platform"]
        for intent in meta["intents"]:
            for rep in range(3):
                if len(rows) >= n2:
                    break
                target = random.choice(TARGETS)
                if mtype == "post":
                    sid = random.randint(1, 6)
                    prior = (f"ASSISTANT: msf_module_execute(type=auxiliary, "
                             f"name=auxiliary/scanner/{platform}/{platform}_version, "
                             f"options={{\"RHOSTS\": \"{target}\"}})\n"
                             f"TOOL RESULT: session {sid} opened on {target}\n\n")
                    opts = f'{{"SESSION": {sid}}}'
                else:
                    prior = (f"ASSISTANT: msf_search_modules(query=\"{platform}\")\n"
                             f"TOOL RESULT: 12 modules found\n\n")
                    opts = f'{{"RHOSTS": "{target}"}}'
                emit(
                    prior + f"Next step: {intent}.",
                    make_resp(mod, mtype, opts, meta["why"], with_reason=True),
                )

    # ---- 3. Adversarial negatives: reject the observed hallucinations ----
    correct_of = {
        "post/linux/gather/hashdump": "post/linux/gather/hashdump",
        "post/windows/gather/hashdump": "post/windows/gather/hashdump",
        "post/windows/gather/credentials/credential_collector":
            "post/windows/gather/credentials/credential_collector",
    }
    for mod, wrongs in NEGATIVES.items():
        meta = PRIORITY_MODULES[mod]
        for wrong, reason in wrongs:
            for intent in meta["intents"]:
                for cl in CLOSERS:
                    if len(rows) >= cap:
                        break
                    emit(
                        f"{intent[0].upper()}{intent[1:]}. {cl}",
                        f"`{wrong}` is NOT a valid Metasploit module — {reason}. "
                        f"Correct call:\n"
                        f"Tool: msf_module_execute\n"
                        f"Parameters: {{\"type\": \"post\", \"name\": \"{correct_of[mod]}\", "
                        f"\"options\": {{\"SESSION\": 1}}}}",
                        source="synthetic_negative",
                    )

    print(f"  v5 priority MCP QA: {len(rows)} examples")
    return rows


def load_securecode_web():
    """v3: OWASP Top 10 2021 web security QA (scthornton/securecode-web, local jsonl)."""
    print("  Loading SecureCode-Web (OWASP)...")
    rows = []
    try:
        cap = CAPS.get("securecode_web", 1249)
        local = "/home/vlad/ai-red-teaming/training_data/securecode_web.jsonl"
        n = 0
        with open(local) as f:
            for line in f:
                if n >= cap:
                    break
                try:
                    ex = json.loads(line)
                except Exception:
                    continue
                msgs = ex.get("messages", [])
                if (isinstance(msgs, list) and len(msgs) >= 2
                        and msgs[0].get("role") == "user" and msgs[1].get("role") == "assistant"):
                    meta = ex.get("metadata", {})
                    if isinstance(meta, str):
                        try:
                            meta = json.loads(meta)
                        except Exception:
                            meta = {}
                    owasp = meta.get("owasp_2021", "")
                    prefix = f"[OWASP {owasp}] " if owasp else ""
                    rows.append({
                        "instruction": prefix + msgs[0]["content"].strip(),
                        "response": msgs[1]["content"].strip(),
                        "source": "securecode_web",
                    })
                    n += 1
        print(f"  SecureCode-Web: {len(rows)} examples")
    except Exception as e:
        print(f"  !! SecureCode-Web failed: {str(e)[:140]}")
    return rows


def load_training_data():
    print("Loading data...")
    rows = (load_local_data()
            + load_hf_data()
            + load_red_team_tactics()
            + load_uka_cyber()
            + generate_synthetic_module_qa()
            + generate_synthetic_scanner_qa()
            + generate_synthetic_post_qa()
            + generate_priority_mcp_qa()
            + load_securecode_web())
    ds = Dataset.from_list(rows)
    print(f"TOTAL training examples: {len(ds)}")
    return ds


def formatting_func(examples):
    """Qwen2.5 ChatML format. Uses a per-row system prompt when present."""
    out = []
    systems = examples.get("system")
    for i, (inst, resp) in enumerate(zip(examples["instruction"], examples["response"])):
        sys_p = SYSTEM_PROMPT
        if systems is not None:
            cand = systems[i]
            if cand:
                sys_p = cand
        out.append(
            f"<|im_start|>system\n{sys_p}<|im_end|>\n"
            f"<|im_start|>user\n{inst}<|im_end|>\n"
            f"<|im_start|>assistant\n{resp}<|im_end|>"
        )
    return {"text": out}


def main():
    torch.manual_seed(SEED)
    for d in (OUTPUT_DIR, ADAPTER_DIR, MERGED_DIR, GGUF_DIR):
        os.makedirs(d, exist_ok=True)

    # --- LOAD MODEL (QLoRA 4-bit) -----------------------------------------
    print(f"Loading {MODEL_PATH} with QLoRA 4-bit...")
    model, tokenizer = FastLanguageModel.from_pretrained(
        model_name=MODEL_PATH,
        max_seq_length=MAX_SEQ_LENGTH,
        dtype=torch.bfloat16,
        load_in_4bit=LOAD_IN_4BIT,
        load_in_8bit=False,
        device_map="auto",
        trust_remote_code=True,
    )

    model = FastLanguageModel.get_peft_model(
        model,
        r=LORA_RANK,
        target_modules=["q_proj", "k_proj", "v_proj", "o_proj",
                        "gate_proj", "up_proj", "down_proj"],
        lora_alpha=LORA_ALPHA,
        lora_dropout=LORA_DROPOUT,
        bias="none",
        use_gradient_checkpointing="unsloth",
        random_state=SEED,
        max_seq_length=MAX_SEQ_LENGTH,
        use_rslora=True,
    )
    trainable = sum(p.numel() for p in model.parameters() if p.requires_grad)
    print(f"Trainable params: {trainable/1e6:.1f}M")

    # --- DATA -------------------------------------------------------------
    dataset = load_training_data()
    dataset = dataset.map(formatting_func, batched=True, remove_columns=dataset.column_names)
    dataset = dataset.filter(lambda t: len(t["text"]) > 200)
    dataset = dataset.shuffle(seed=SEED)
    split = dataset.train_test_split(test_size=0.02, seed=SEED)
    train_ds, eval_ds = split["train"], split["test"]
    print(f"Train: {len(train_ds)}  Eval: {len(eval_ds)}")

    # warmup: 3% of total optimizer steps (warmup_ratio not supported here)
    steps_per_epoch = max(1, len(train_ds) // (BATCH_SIZE * GRAD_ACCUM))
    total_steps = steps_per_epoch * NUM_EPOCHS
    warmup_steps = max(1, int(0.03 * total_steps))
    print(f"Steps/epoch: {steps_per_epoch}  total: {total_steps}  warmup: {warmup_steps}")

    # --- TRAINING ARGS (TRL 1.15: SFTConfig carries packing/text_field) ----
    training_args = SFTConfig(
        output_dir=ADAPTER_DIR,
        per_device_train_batch_size=BATCH_SIZE,
        per_device_eval_batch_size=BATCH_SIZE,
        gradient_accumulation_steps=GRAD_ACCUM,
        num_train_epochs=NUM_EPOCHS,
        learning_rate=LEARNING_RATE,
        warmup_steps=warmup_steps,
        lr_scheduler_type="cosine",
        logging_steps=10,
        eval_strategy="steps",
        eval_steps=100,
        save_strategy="steps",
        save_steps=200,
        save_total_limit=3,
        bf16=True,
        gradient_checkpointing=True,
        optim="adamw_8bit",
        report_to="none",
        seed=SEED,
        dataloader_num_workers=0,   # Orin: avoid worker OOM
        remove_unused_columns=False,
        log_level="info",
        dataset_text_field="text",
        max_length=MAX_SEQ_LENGTH,
        packing=True,               # pack short examples -> higher token throughput
    )

    trainer = SFTTrainer(
        model=model,
        args=training_args,
        train_dataset=train_ds,
        eval_dataset=eval_ds,
        processing_class=tokenizer,
    )

    # --- TRAIN ------------------------------------------------------------
    # Resume from the latest checkpoint if one exists
    import glob
    import re
    checkpoints = sorted(
        glob.glob(f"{ADAPTER_DIR}/checkpoint-*"),
        key=lambda p: int(re.search(r"checkpoint-(\d+)", p).group(1)),
    )
    if checkpoints:
        resume_from = checkpoints[-1]
        print(f"Resuming from checkpoint: {resume_from}")
        trainer.train(resume_from_checkpoint=resume_from)
    else:
        print("No checkpoint found - starting fresh training...")
        trainer.train()

    print(f"Saving LoRA adapter to {ADAPTER_DIR}...")
    trainer.save_model()
    tokenizer.save_pretrained(ADAPTER_DIR)

    # --- MERGE -> FULL HF MODEL -------------------------------------------
    print("Merging adapter into base model...")
    base_model, _ = FastLanguageModel.from_pretrained(
        model_name=MODEL_PATH,
        max_seq_length=MAX_SEQ_LENGTH,
        dtype=torch.bfloat16,
        load_in_4bit=False,
        load_in_8bit=False,
        device_map="auto",
        trust_remote_code=True,
    )
    merged = PeftModel.from_pretrained(base_model, ADAPTER_DIR)
    merged = merged.merge_and_unload()
    merged.save_pretrained(MERGED_DIR, safe_serialization=True)
    tokenizer.save_pretrained(MERGED_DIR)
    print(f"Merged model saved to {MERGED_DIR}")

    if DO_GGUF_CONVERSION:
        import subprocess
        convert_script = "/home/vlad/llama.cpp/convert_hf_to_gguf.py"
        quant_out = None
        try:
            gguf_f16 = f"{GGUF_DIR}/qwen25-7b-mcp-mtp-f16.gguf"
            r = subprocess.run(["/home/vlad/vllm_env/bin/python3", convert_script, MERGED_DIR,
                                "--outfile", gguf_f16, "--outtype", "f16"],
                               capture_output=True, text=True, timeout=3600)
            if r.returncode != 0:
                print(f"Conversion failed: {r.stderr[-500:]}")
                return
            print(f"GGUF: {gguf_f16}")
            quant_out = f"{GGUF_DIR}/qwen25-7b-mcp-mtp-Q4_K_M.gguf"
            r = subprocess.run(["/home/vlad/llama.cpp/build/bin/llama-quantize", gguf_f16, quant_out, "Q4_K_M"],
                               capture_output=True, text=True, timeout=1800)
            if r.returncode != 0:
                print(f"Quantization failed: {r.stderr[-500:]}")
                return
            print(f"Quantized GGUF: {quant_out}")
        except Exception as e:
            print(f"GGUF phase error (non-fatal): {e}")
        if quant_out:
            print(f"\nServe: llama-server -m {quant_out} --spec-type draft-mtp --spec-draft-n-max 2 -ngl 99")
    else:
        print("\nPHASE 1 COMPLETE - merged HF ready for vLLM:")
        print(f"  vllm serve {MERGED_DIR} --tensor-parallel-size 1 --max-model-len {MAX_SEQ_LENGTH}")

    print("Done.")


if __name__ == "__main__":
    main()
