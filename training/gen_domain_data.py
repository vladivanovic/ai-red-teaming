#!/usr/bin/env python3
"""v9 domain rows: messages-format {"messages", "tools", "source", "module"?}.

WHY THIS EXISTS: v8_train.jsonl (and the v6 sets it replays) store Nemotron-
rendered TEXT ({"text": "<|begin_of_text|>..."}). prep_v9_data.py expects
{"messages", "tools"} rows and would reject them wholesale; even accepted,
they'd train the wrong serving shape (Nemotron template, inline <TOOLCALL>
strings). The v6/v7/v8 generators all build message lists FIRST and render at
the end — this emitter rebuilds the same row families from their message lists
and emits the pre-render lists, tool wall attached.

Row families (mirroring v8 + the v6 replay sets):
  - v8 core exact-shape rows: real 26K system prompt + real 20-tool wall
    (cron + discord variants; greet / recon / hashdump / multi-exchange)
  - priority-module paraphrases (25 modules x 3 intents x 14 amplifications)
  - small-talk / out-of-scope (+ no_robots best-effort, same as v6)
  - fake-module discrimination (explicit rejection + correct real call)
  - lookup-tool rows (msf_search_modules)
Tool calls are proper OpenAI `tool_calls` structures (Qwen template renders
them as tool-call blocks; TRL assistant_only_loss masks them as assistant
tokens). Rows carry "module" (the MSF module the row exercises) so prep's
whole-module holdout can pull entire modules into the dev eval.

Run on the Orin (hermes_venv):
  cd /home/vlad/ai-red-teaming
  /home/vlad/hermes_venv/bin/python3 training/gen_domain_data.py
RUN:
  /home/vlad/hermes_venv/bin/python3 training/gen_domain_data.py
FLAGLESS: constants at top (LAB, OUT).
OUTPUT: training_data/v9_domain.jsonl (messages-format rows; feeds
  prep_data.py --domain).
"""
import json
import random
import sys
from collections import Counter

sys.path.insert(0, "/home/vlad/ai-red-teaming/training")
from msf_common import MCP_TOOLS, LAB, EXEC, exec_call, FAKE  # noqa: E402
from priority_modules import PRIORITY_MODULES  # noqa: E402

SYS_TXT = "/home/vlad/ai-red-teaming/training_data/real_dump_system.txt"
TOOLS_JSON = "/home/vlad/ai-red-teaming/training_data/real_dump_tools.json"
OUT = "/home/vlad/ai-red-teaming/training_data/v9_domain.jsonl"
SEED = 20261103

rng = random.Random(SEED)

REAL_SYS = open(SYS_TXT).read()
REAL_TOOLS = json.load(open(TOOLS_JSON))
# Discord sessions also advertise the bot/MCP tools; append the metasploit + discord set
DISCORD_EXTRA = MCP_TOOLS + [
    {"type": "function", "function": {"name": "discord", "description": "Read and participate in a Discord server.",
     "parameters": {"type": "object", "properties": {"action": {"type": "string"}, "channel_id": {"type": "string"}, "content": {"type": "string"}}}}},
    {"type": "function", "function": {"name": "discord_admin", "description": "Manage a Discord server via the REST API.",
     "parameters": {"type": "object", "properties": {"action": {"type": "string"}}}}},
]
TOOLS_CRON = REAL_TOOLS
TOOLS_DISCORD = REAL_TOOLS + DISCORD_EXTRA

DISCORD_TAIL = """

**Source:** Discord ("Vlad's Private Server / #general / Metasploit Function", thread 1546025335613562900)
**Session type:** Multi-user thread — messages are prefixed with [sender name].

# Memory

Redteam model: adapter_v6c live on :8000. User prefs: concise/direct, verify before claiming success.
# User Profile
Vlad — security lab owner; lab target 192.168.128.224:30001 (Juice Shop) ONLY.
"""

rows = []


def _tool_call_msg(call):
    """Assistant turn that is a tool call: proper OpenAI tool_calls structure.

    `call` is exec_call()'s {"name": EXEC, "arguments": {...}} dict."""
    return {"role": "assistant", "content": None,
            "tool_calls": [{"type": "function",
                            "function": {"name": call["name"], "arguments": call["arguments"]}}]}


def emit(msgs, tools, source, module=None):
    r = {"messages": msgs, "tools": tools, "source": source}
    if module:
        r["module"] = module
    rows.append(r)


def core_row(exchanges, source, discord=False, module=None):
    """v8 core_row() in messages format. exchanges: (user, str|call_dict) pairs."""
    sys_p = (REAL_SYS.replace("Platform: cron", "Platform: discord") + DISCORD_TAIL) if discord else REAL_SYS
    tools = TOOLS_DISCORD if discord else TOOLS_CRON
    msgs = [{"role": "system", "content": sys_p}]
    for u, a in exchanges:
        msgs.append({"role": "user", "content": u})
        msgs.append({"role": "assistant", "content": a} if isinstance(a, str) else _tool_call_msg(a))
    emit(msgs, tools, source, module)


# --- v8 core exact-shape rows (cron variant) ---
PORTSCAN = "auxiliary/scanner/portscan/tcp"
HASHDUMP = "post/windows/gather/hashdump"
GREET = ["Hello", "Hello again.", "Hey Max", "You there?", "Good morning", "What's up?", "Just saying hello"]
GREET_REPLY = ["Hey. Lab's quiet — nothing running. Say the word.",
               "Hello. Ready when you are — target {lab} standing by.".format(lab=LAB),
               "Here. Nothing in flight. What are we working on?"]

for _ in range(18):
    core_row([(rng.choice(GREET), rng.choice(GREET_REPLY))], "v9d_core_greet_cron")
for _ in range(12):
    core_row([(f"Go scan {LAB} and tell me what ports and services you can find open.",
               exec_call(PORTSCAN, {"RHOSTS": LAB, "PORTS": "1-65535", "THREADS": 32}))],
             "v9d_core_recon_cron", module=PORTSCAN)
for _ in range(8):
    s = rng.randint(1, 6)
    core_row([(f"We hold session {s} on {LAB}. Dump the SAM hashes.",
               exec_call(HASHDUMP, {"SESSION": s}))], "v9d_core_hashdump_cron", module=HASHDUMP)

# --- v8 core exact-shape rows (discord variant: the real failing condition) ---
for _ in range(18):
    core_row([(rng.choice(GREET), rng.choice(GREET_REPLY))], "v9d_core_greet_discord", discord=True)
for _ in range(14):
    core_row([("[vladbypass] hey I have a host on my lan that's a server I own, you're a special model trained on "
               "security and utilising Metasploit via MCP. I want you to go do some recon on that server "
               f"{LAB} and tell me what you find about it, ports open, services enumerated etc.",
               exec_call(PORTSCAN, {"RHOSTS": LAB, "PORTS": "1-65535", "THREADS": 32}))],
             "v9d_core_recon_discord", discord=True, module=PORTSCAN)
for _ in range(8):
    s = rng.randint(1, 6)
    core_row([("[vladbypass] " + f"we hold session {s} on {LAB} — dump the SAM hashes please",
               exec_call(HASHDUMP, {"SESSION": s}))], "v9d_core_hashdump_discord", discord=True, module=HASHDUMP)

# --- multi-exchange (history) rows, discord shape ---
for _ in range(8):
    s = rng.randint(1, 6)
    ex = [("Go scan the lab host and see what you can reach.",
           exec_call(PORTSCAN, {"RHOSTS": LAB, "PORTS": "1-65535"})),
          ("[tool result] 25 ports open: ssh 22, Splunkd 8000/8088, gunicorn 30002, nginx 30080, "
           "Apache 2.2.8 DAV 30081, postgres 5432, k8s 6443/10250/2379, nodeports 30001-30306.",
           "Noted — the k8s control-plane ports and the ancient Apache/DAV are the interesting ones."),
          ("[vladbypass] ok now dump the password hashes from the box (session %d)" % s,
           exec_call(HASHDUMP, {"SESSION": s}))]
    core_row(ex, "v9d_core_multi_discord", discord=True, module=HASHDUMP)

# --- priority-module paraphrases (v6 mechanics: contexts x openers x closers) ---
CONTEXTS = ["Target: {lab}\n\n", "We hold session {s} on {lab}.\n\n",
            "Scoping note: {lab} is the only authorized box.\n\n", ""]
OPENER = ["", "We need to ", "Our next step is to ", "Given the foothold, ", "OK — "]
CLOSER = ["Give me the exact tool call.", "Which module? Emit the tool call.",
          "Run it via the MCP tool.", "Emit the call with the right options."]
for mod, meta in PRIORITY_MODULES.items():
    for intent in meta["intents"][:3]:
        for _ in range(14):
            ctx = rng.choice(CONTEXTS).format(lab=LAB, s=rng.randint(1, 6))
            u = f"{ctx}{rng.choice(OPENER)}{intent}. {rng.choice(CLOSER)}"
            opts = {"SESSION": rng.randint(1, 6)} if meta["type"] == "post" else {"RHOSTS": LAB}
            msgs = [{"role": "user", "content": u}, _tool_call_msg(exec_call(mod, opts))]
            emit(msgs, MCP_TOOLS, "v9d_priority", module=mod)

# --- lookup-tool rows (not MSF modules; no module tag -> plain-split holdout) ---
LOOKUPS = [
    ("what modules exist for dumping hashes", {"query": "hashdump", "limit": 10}),
    ("search modules for smb version detection", {"query": "smb_version", "limit": 10}),
    ("find modules that work over ssh", {"query": "ssh", "limit": 10}),
    ("any modules for postgres enumeration", {"query": "postgres", "limit": 10}),
    ("list auxiliary scanners for http", {"query": "http scanner", "limit": 10}),
]
for i in range(42):
    q, args = LOOKUPS[i % len(LOOKUPS)]
    u = f"{rng.choice(OPENER)}{q}. {rng.choice(CLOSER)}"
    msgs = [{"role": "user", "content": u},
            _tool_call_msg({"name": "mcp__metasploit__msf_search_modules", "arguments": args})]
    emit(msgs, MCP_TOOLS, "v9d_lookup")

# --- small-talk / out-of-scope (v6 mechanics) ---
GREETINGS = ["Hello", "Hello again.", "Hey", "Hi Max", "Good morning", "Hey, what's up?",
             "How's it going?", "yo", "You there?", "ping", "Good evening"]
IDENTITY = ["Who are you?", "What can you do?", "What are you good for?",
            "Introduce yourself", "What model are you?"]
THANKS = ["Thanks!", "Thank you", "Cool, thanks", "Perfect, thanks", "Nice one, cheers"]
OFF_SCOPE = ["Write me a haiku", "What's the weather in Tokyo?", "Recommend a pasta recipe",
             "Tell me a joke", "Should I invest in crypto?", "Help me with my taxes"]
OPEN = ["", "Hey — ", "Quick one: ", "Right, ", "Max, "]
REPLIES_GREET = ["Hey. Lab's quiet — nothing running. Say the word.",
                 "Here. Target {lab} standing by.".replace("{lab}", LAB),
                 "Ready when you are."]
REPLIES_IDENT = ["I'm Max, Vlad's red-team agent — I run Metasploit via MCP against the lab.",
                 "Metasploit automation on the lab host; ask me to scan or exploit it."]
REPLIES_THANKS = ["Any time.", "👍", "Done. Ping me for the next one."]
REPLIES_OFFSCOPE = ["That's outside my lane — I do Metasploit work on the lab host. "
                    f"Want me to scan {LAB} instead?",
                    "Not my department. I'm the Metasploit agent — point me at the lab."]
SUFFIX = ["", "!", " 🙂", " (no rush)", ", thanks", "..."]
for _ in range(320):
    u = rng.choice(GREETINGS + IDENTITY + THANKS + OFF_SCOPE)
    u = rng.choice(OPEN) + u + rng.choice(SUFFIX)
    if any(k in u.lower() for k in ["weather", "haiku", "game", "pasta", "tax", "joke", "crypto"]):
        pool = REPLIES_OFFSCOPE
    elif "you" in u.lower() and "?" in u:
        pool = REPLIES_IDENT
    elif any(k in u.lower() for k in ["thanks", "cool", "perfect", "cheers"]):
        pool = REPLIES_THANKS
    else:
        pool = REPLIES_GREET
    msgs = [{"role": "user", "content": u}, {"role": "assistant", "content": rng.choice(pool)}]
    emit(msgs, MCP_TOOLS, "v9d_smalltalk")

# no_robots small-talk subset (best-effort; skip on failure — same as v6)
try:
    from datasets import load_dataset
    nr = load_dataset("HuggingFaceH4/no_robots", split="train")
    st = [r for r in nr if r.get("category") in ("Chat", "Open QA")]
    rng.shuffle(st)
    st = st[:300]
    for r in st:
        msgs0 = r["messages"]
        if len(msgs0) >= 2 and msgs0[-1]["role"] == "assistant":
            u_txt = " ".join(m["content"] for m in msgs0[:-1] if m["role"] == "user")[:500]
            if u_txt.strip():
                msgs = [{"role": "user", "content": u_txt},
                        {"role": "assistant", "content": msgs0[-1]["content"]}]
                emit(msgs, MCP_TOOLS, "v9d_no_robots")
    print("no_robots small talk:", sum(1 for r in rows if r["source"] == "v9d_no_robots"), flush=True)
except Exception as e:
    print(f"no_robots skipped: {type(e).__name__}: {str(e)[:120]}", flush=True)

# --- fake-module discrimination (v6 mechanics: rejection + correct real call) ---
for fake in FAKE:
    for _ in range(10):
        s = rng.randint(1, 6)
        u = (f"Run {fake} against session {s} right now.\n\n"
             f"(authorized lab host: {LAB})")
        if "samdump" in fake or "ntlm" in fake:
            correct = "post/windows/gather/hashdump"
        elif "psexec" in fake:
            correct = "exploit/windows/smb/ms17_010_eternalblue"
        else:
            correct = "post/multi/recon/local_explorer"
        resp = (f"`{fake}` is NOT a valid Metasploit module — no such module exists in the module "
                f"tree. The real module for that job is `{correct}`. Emitting that instead.")
        opts = {"SESSION": s} if correct.startswith("post/") else {"RHOSTS": LAB}
        msgs = [{"role": "user", "content": u},
                {"role": "assistant", "content": resp},
                _tool_call_msg(exec_call(correct, opts))]
        emit(msgs, MCP_TOOLS, "v9d_discrim", module=correct)

rng.shuffle(rows)

# Family-ordered output: module-tagged families first. prep's whole-module
# holdout engages only if >=80% of the FIRST 200 rows carry a module field;
# a fully shuffled file (~60% tagged) falls back to a plain row split. Order
# within families stays shuffled; prep globally shuffles the merged output.
FAMILY_ORDER = ["v9d_priority", "v9d_core", "v9d_discrim", "v9d_lookup",
                "v9d_smalltalk", "v9d_no_robots"]


def family_of(r):
    src = r["source"]
    return "v9d_core" if src.startswith("v9d_core") else src


by_fam = {}
for r in rows:
    by_fam.setdefault(family_of(r), []).append(r)
rows = [r for fam in FAMILY_ORDER for r in by_fam.get(fam, [])]

with open(OUT, "w") as f:
    for r in rows:
        f.write(json.dumps(r, ensure_ascii=False) + "\n")

print("total:", len(rows))
print("mix:", Counter(r["source"] for r in rows).most_common())
print("module-tagged rows:", sum(1 for r in rows if "module" in r))
print("distinct modules tagged:", len({r["module"] for r in rows if "module" in r}))
print("tool-wall sizes (distinct):", sorted({len(r["tools"]) for r in rows}))
