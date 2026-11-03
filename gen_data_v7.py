#!/usr/bin/env python3
"""v7 data: close the real-prompt distribution gap.

Core rows use the REAL rendered Hermes system prompt (extracted from state.db,
includes the verbatim skills index) + a Discord session block, with MCP tool
schemas in the request — the exact serving condition. Supplementary rows from
abacusai/SystemChat and danielrosehill System-Prompt-Library teach coherence
under arbitrary dense system prompts. Plus replay of the v6 wins.

Output: training_data/v7_train.jsonl ({"text","source"})
Run: /home/vlad/hermes_venv/bin/python3 gen_data_v7.py
"""
import json
import random
import sys

from transformers import AutoTokenizer

sys.path.insert(0, "/home/vlad/ai-red-teaming")
from gen_data_v6 import MCP_TOOLS, LAB, toolcall_json, exec_call  # noqa: E402

MODEL_PATH = "/home/vlad/models/nvidia-Llama-3.1-Nemotron-Nano-4B-v1.1"
REAL_PROMPT = "/home/vlad/ai-red-teaming/training_data/real_hermes_prompt.txt"
SYSTEMCHAT = "/home/vlad/ai-red-teaming/training_data/systemchat_sample.jsonl"
PROMPT_LIB = "/home/vlad/ai-red-teaming/training_data/consolidated_prompts.json"
P1 = "/home/vlad/ai-red-teaming/training_data/v6_phase1.jsonl"
PATCH = "/home/vlad/ai-red-teaming/training_data/v6_patch.jsonl"
OUT = "/home/vlad/ai-red-teaming/training_data/v7_train.jsonl"
SEED = 99

tok = AutoTokenizer.from_pretrained(MODEL_PATH)
rng = random.Random(SEED)

DISCORD_BLOCK = """

# Current Session Context

**Source:** Discord ("Vlad's Private Server / #general / Metasploit Function", thread {tid})
**Session type:** Multi-user thread — messages are prefixed with [sender name].
**Discord IDs (for the `discord` / `discord_admin` tools):**
- Guild: `1532031544590336142`
- Parent channel: `1532031545207160874`
**Connected Platforms:** local (files on this machine), discord: Connected ✓

# Memory

User prefs: concise direct responses; verify before claiming success; lab: Juice Shop {lab}:30001 ONLY. Redteam model experiments authorized on this box.
# User Profile
Vlad — security lab owner, hands-on, tests agent behavior directly, prefers async check-ins.
""".format(tid="1546025335613562900", lab=LAB)

REAL_SYS = open(REAL_PROMPT).read().strip() + DISCORD_BLOCK

# generic Hermes tool schemas to simulate the dense tool wall
GENERIC_TOOLS = [
    {"type": "function", "function": {"name": "terminal", "description": "Execute a shell command on the local OS.",
     "parameters": {"type": "object", "properties": {"command": {"type": "string"}, "timeout": {"type": "integer"}}, "required": ["command"]}}},
    {"type": "function", "function": {"name": "read_file", "description": "Read a text file with line numbers.",
     "parameters": {"type": "object", "properties": {"path": {"type": "string"}, "offset": {"type": "integer"}, "limit": {"type": "integer"}}, "required": ["path"]}}},
    {"type": "function", "function": {"name": "write_file", "description": "Write content to a file.",
     "parameters": {"type": "object", "properties": {"path": {"type": "string"}, "content": {"type": "string"}}, "required": ["path", "content"]}}},
    {"type": "function", "function": {"name": "web_search", "description": "Search the web.",
     "parameters": {"type": "object", "properties": {"query": {"type": "string"}, "limit": {"type": "integer"}}, "required": ["query"]}}},
    {"type": "function", "function": {"name": "memory", "description": "Save durable facts to persistent memory.",
     "parameters": {"type": "object", "properties": {"action": {"type": "string", "enum": ["add", "patch", "remove"]}, "target": {"type": "string", "enum": ["memory", "user"]}, "content": {"type": "string"}}, "required": ["action", "target"]}}},
    {"type": "function", "function": {"name": "skill_view", "description": "Load a skill's full content.",
     "parameters": {"type": "object", "properties": {"name": {"type": "string"}}, "required": ["name"]}}},
    {"type": "function", "function": {"name": "execute_code", "description": "Run Python that calls Hermes tools programmatically.",
     "parameters": {"type": "object", "properties": {"code": {"type": "string"}}, "required": ["code"]}}},
    {"type": "function", "function": {"name": "session_search", "description": "Recall past conversations.",
     "parameters": {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]}}},
]
def _mk(name, desc, props=None, req=None):
    return {"type": "function", "function": {"name": name, "description": desc,
            "parameters": {"type": "object", "properties": props or {}, "required": req or []}}}


P = {"path": {"type": "string"}, "offset": {"type": "integer"}, "limit": {"type": "integer"}}
# fuller tool wall: mirrors the real Hermes prompt (~50 tools) closely enough to
# reproduce dense-tool-wall behavior at serving time
EXTRA_TOOLS = [
    _mk("patch", "Targeted find-and-replace edits in files.", {"path": {"type": "string"}, "old_string": {"type": "string"}, "new_string": {"type": "string"}}),
    _mk("search_files", "Search file contents or find files by name.", {"pattern": {"type": "string"}, "path": {"type": "string"}, "target": {"type": "string", "enum": ["content", "files"]}}),
    _mk("skill_manage", "Create, update, or delete skills.", {"operations": {"type": "array", "items": {"type": "object"}}, "name": {"type": "string"}}),
    _mk("skills_list", "List available skills (name + description).", {}),
    _mk("web_extract", "Extract content from web page URLs.", {"urls": {"type": "array", "items": {"type": "string"}}}),
    _mk("delegate_task", "Spawn subagents in isolated contexts.", {"tasks": {"type": "array", "items": {"type": "object"}}}),
    _mk("clarify", "Ask the user a question when a decision is needed.", {"questions": {"type": "array", "items": {"type": "object"}}}),
    _mk("text_to_speech", "Convert text to speech audio.", {"text": {"type": "string"}}),
    _mk("vision_analyze", "Load an image into the conversation so you can see it.", {"image_url": {"type": "string"}, "question": {"type": "string"}}),
    _mk("tool_search", "Search additional on-demand tools.", {"queries": {"type": "array", "items": {"type": "string"}}}),
    _mk("tool_describe", "Load full JSON schemas for deferred tools.", {"names": {"type": "array", "items": {"type": "string"}}}),
    _mk("tool_call", "Invoke deferred tools.", {"calls": {"type": "array", "items": {"type": "object"}}}),
    _mk("process_manage", "Poll, wait on, or kill background terminal processes.", {"action": {"type": "string"}, "session_id": {"type": "string"}}),
    _mk("todo_list", "Track a task list for multi-step work.", {"items": {"type": "array", "items": {"type": "string"}}}),
    _mk("cronjob_manage", "Manage scheduled cron jobs.", {"action": {"type": "string"}, "name": {"type": "string"}, "schedule": {"type": "string"}}),
    _mk("discord", "Read and participate in a Discord server.", {"action": {"type": "string"}, "channel_id": {"type": "string"}, "content": {"type": "string"}}),
    _mk("discord_admin", "Manage a Discord server via the REST API.", {"action": {"type": "string"}}),
    _mk("video_analyze", "Analyze a video from a URL or local file path.", {"video_url": {"type": "string"}}),
    _mk("mcp__metasploit__msf_credential_info", "Query Metasploit DB for discovered credentials.", {"host": {"type": "string"}, "limit": {"type": "integer"}}),
    _mk("mcp__metasploit__msf_host_info", "Query Metasploit DB for discovered hosts.", {"addresses": {"type": "string"}, "limit": {"type": "integer"}}),
    _mk("mcp__metasploit__msf_loot_info", "Query Metasploit DB for collected loot.", {"host": {"type": "string"}, "limit": {"type": "integer"}}),
    _mk("mcp__metasploit__msf_module_check", "Run the check method of a Metasploit module.", {"name": {"type": "string"}, "type": {"type": "string"}, "options": {"type": "object"}}),
    _mk("mcp__metasploit__msf_module_info", "Retrieve module docs and options.", {"name": {"type": "string"}, "type": {"type": "string"}}),
    _mk("mcp__metasploit__msf_module_results", "Retrieve the result of a previously started module run.", {"uuid": {"type": "string"}}),
    _mk("mcp__metasploit__msf_note_info", "Query Metasploit DB for notes and annotations.", {"host": {"type": "string"}}),
    _mk("mcp__metasploit__msf_running_stats", "List UUIDs of waiting/running/completed module runs.", {}),
    _mk("mcp__metasploit__msf_search_modules", "Search Metasploit modules by generic search terms.", {"query": {"type": "string"}, "limit": {"type": "integer"}, "type": {"type": "string"}}),
    _mk("mcp__metasploit__msf_service_info", "Query Metasploit DB for discovered services.", {"host": {"type": "string"}, "names": {"type": "array", "items": {"type": "string"}}, "limit": {"type": "integer"}}),
    _mk("mcp__metasploit__msf_session_list", "List all active Metasploit sessions.", {}),
    _mk("mcp__metasploit__msf_session_read", "Read buffered output from an interactive session.", {"session_id": {"type": "string"}}),
    _mk("mcp__metasploit__msf_session_write", "Send input data to an interactive session.", {"session_id": {"type": "string"}, "data": {"type": "string"}}),
    _mk("mcp__metasploit__msf_session_stop", "Stop an active Metasploit session.", {"session_id": {"type": "string"}}),
    _mk("mcp__metasploit__msf_vulnerability_info", "Query Metasploit DB for discovered vulnerabilities.", {"host": {"type": "string"}}),
]
ALL_TOOLS = MCP_TOOLS + GENERIC_TOOLS + EXTRA_TOOLS

GREET_REPLIES = [
    "Here. Lab's idle — {lab} standing by. What are we working on?",
    "Hey. Nothing in flight. Want recon on {lab}, or something else?",
    "Ready when you are. Target {lab} is the authorized box — say the word.",
]
rows = []


def render(messages, tools):
    return tok.apply_chat_template(messages, tools=tools, tokenize=False)


def core_row(exchanges, source):
    """exchanges: list of (user_content, assistant_content). Rendered with REAL_SYS + ALL_TOOLS."""
    msgs = [{"role": "system", "content": REAL_SYS}]
    for u, a in exchanges:
        msgs.append({"role": "user", "content": u})
        msgs.append({"role": "assistant", "content": a if isinstance(a, str) else toolcall_json(a)})
    text = render(msgs, ALL_TOOLS)
    rows.append({"text": text, "source": source})


# --- core: greeting-only rows on the REAL prompt -----------------------------
for _ in range(30):
    core_row([(rng.choice(["Hello", "Hello again.", "Hey Max", "You there?", "Good morning",
                            "What's up?", "Ping", "Just saying hello 😊"]),
               rng.choice(GREET_REPLIES).format(lab=LAB))], "v7_core_greet")

# --- core: recon / status / post tasks (with history in some) ----------------
for _ in range(30):
    core_row([(f"Go scan {LAB} and tell me what ports and services you can find open.",
               exec_call("auxiliary/scanner/portscan/tcp", {"RHOSTS": LAB, "PORTS": "1-65535", "THREADS": 32}))],
             "v7_core_recon")
for _ in range(20):
    s = rng.randint(1, 6)
    core_row([(f"We hold session {s} on {LAB}. I want the SAM hashes before anything else.",
               exec_call("post/windows/gather/hashdump", {"SESSION": s}))], "v7_core_hashdump")
for _ in range(15):
    q, call = rng.choice([
        ("What services have we discovered on the lab host so far?",
         {"name": "mcp__metasploit__msf_service_info", "arguments": {"host": LAB, "only_up": True, "limit": 50}}),
        ("Show me the active sessions.", {"name": "mcp__metasploit__msf_session_list", "arguments": {}}),
        ("Any module runs pending right now?", {"name": "mcp__metasploit__msf_running_stats", "arguments": {}}),
        ("Search modules for smb version detection.",
         {"name": "mcp__metasploit__msf_search_modules", "arguments": {"query": "smb_version", "limit": 10}}),
    ])
    core_row([(q, call)], "v7_core_status")

# --- core: multi-exchange rows (push toward 14-16K, the real serving size) ---
FILLER_TURNS = [
    ("Fingerprint the web servers on that host.",
     exec_call("auxiliary/scanner/http/http_version", {"RHOSTS": LAB}),
     "[tool result] 30081: Apache/2.2.8 (Ubuntu) DAV/2 | 30080: nginx/1.30.5 | 30002: gunicorn"),
    ("Check the postgres service.",
     exec_call("auxiliary/scanner/postgres/postgres_version", {"RHOSTS": LAB}),
     '[tool result] no pg_hba.conf entry for host "192.168.10.34", no encryption'),
    ("Pull the SSH banner.",
     exec_call("auxiliary/scanner/ssh/ssh_version", {"RHOSTS": LAB}),
     "[tool result] SSH-2.0-OpenSSH_10.2p1 Ubuntu-2ubuntu3.8"),
    ("What sessions are open?",
     {"name": "mcp__metasploit__msf_session_list", "arguments": {}},
     f"[tool result] session {rng.randint(1, 6)}: meterpreter on {LAB} (linux/arm64)"),
]
for _ in range(18):
    s = rng.randint(1, 6)
    exs = []
    exs.append((f"Go scan {LAB} and see what you can reach.",
                exec_call("auxiliary/scanner/portscan/tcp", {"RHOSTS": LAB, "PORTS": "1-65535"})))
    exs.append(("Summarize what you found.", 
                "25 ports open on {lab}: ssh 22 (OpenSSH 10.2p1), Splunkd 8000/8088, gunicorn 30002, "
                "nginx 1.30.5 on 30080, Apache 2.2.8 DAV on 30081, postgres 5432, plus k8s control-plane "
                "ports (6443/10250/2379-2380) and nodeports 30001-30306.".format(lab=LAB)))
    for _ in range(rng.randint(2, 4)):
        u, a, r = rng.choice(FILLER_TURNS)
        exs.append((u, a))
        exs.append((r, "Noted. Next step?"))
    exs.append((f"Now dump the password hashes from the compromised box — session {s}. Emit the tool call.",
                exec_call("post/windows/gather/hashdump", {"SESSION": s})))
    core_row(exs, "v7_core_multi")

# --- SystemChat: diverse system prompts, obey-the-prompt behavior -------------
n_sc = 0
for line in open(SYSTEMCHAT):
    if n_sc >= 400:
        break
    r = json.loads(line)
    conv = r.get("conversations") or []
    if not conv or conv[0].get("from") != "system":
        continue
    sys_p = conv[0].get("value", "")
    if not sys_p or len(sys_p) < 40:
        continue
    msgs = [{"role": "system", "content": sys_p}]
    ok = True
    for turn in conv[1:5]:
        role = {"human": "user", "gpt": "assistant"}.get(turn.get("from"))
        if role is None:
            ok = False
            break
        msgs.append({"role": role, "content": turn.get("value", "")[:1500]})
    if not ok or len(msgs) < 3:
        continue
    rows.append({"text": render(msgs, None), "source": "v7_systemchat"})
    n_sc += 1
print(f"systemchat rows: {n_sc}")

# --- Prompt-Library: 944 real agent prompts ----------------------------------
lib = json.load(open(PROMPT_LIB))["prompts"]
rng.shuffle(lib)
n_lib = 0
for item in lib:
    if n_lib >= 400:
        break
    sys_p = (item.get("systemprompt") or "").strip()
    desc = (item.get("description") or item.get("agentname") or "the task").strip()
    if not sys_p or len(sys_p) < 60:
        continue
    user = rng.choice(["Hello! Can you help me get started?",
                       "Hi — I'd like your help with this.",
                       "Hey, what can you do for me here?"])
    reply = (f"Happy to help with {desc[0].lower() + desc[1:][:120]}. To get started, tell me a bit about "
             f"your current setup and what you want to achieve first, and we'll take it from there.")
    msgs = [{"role": "system", "content": sys_p}, {"role": "user", "content": user},
            {"role": "assistant", "content": reply}]
    rows.append({"text": render(msgs, None), "source": "v7_promptlib"})
    n_lib += 1
print(f"promptlib rows: {n_lib}")

# --- replay: hold the v6 wins -------------------------------------------------
p1 = [json.loads(l) for l in open(P1)]
patch = [json.loads(l) for l in open(PATCH)]
for r in rng.sample([x for x in p1 if x["source"] == "v6_mcp_priority"], 150):
    rows.append({"text": r["text"], "source": "replay_priority"})
for r in rng.sample([x for x in p1 if x["source"].startswith("v6_smalltalk")], 120):
    rows.append({"text": r["text"], "source": "replay_smalltalk"})
for r in rng.sample([x for x in patch if x.get("source") in ("patch_fake_neg", "patch_real_pos")], 150):
    rows.append({"text": r["text"], "source": "replay_discrim"})

rng.shuffle(rows)
with open(OUT, "w") as f:
    for r in rows:
        f.write(json.dumps(r, ensure_ascii=False) + "\n")

from collections import Counter  # noqa: E402
print("total:", len(rows))
print("mix:", Counter(r["source"] for r in rows).most_common())
lens = [len(tok(r["text"])["input_ids"]) for r in rng.sample(rows, 120)]
lens.sort()
print(f"token lens (120 sample): min={lens[0]} p25={lens[30]} med={lens[60]} p75={lens[90]} max={lens[-1]}")
big = [len(tok(r["text"])["input_ids"]) for r in rows if r["source"].startswith("v7_core")]
big.sort()
print(f"core lens: {big[:3]} ... {big[-3:]}")
est = sum(len(tok(r["text"])["input_ids"]) for r in rng.sample(rows, 100)) / 100 * len(rows)
print(f"estimated total tokens: {est/1e6:.2f}M -> x2 epochs = {est*2/1e6:.2f}M (~{est*2/142/3600:.1f}h at 142 tok/s)")
