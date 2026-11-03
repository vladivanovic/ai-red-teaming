#!/usr/bin/env python3
"""v8: exact serving-shape data — the REAL system prompt + the REAL 20-tool wall.

Source of truth: a captured request dump (/home/vlad/.hermes/sessions/request_dump_*.json)
= byte-exact system prompt (26,066 chars) and tool schemas (41,846 chars).
v7 failed because the tool wall was ~4x too thin, so the model parroted the system
prompt instead of following it at true serving size.

Output: training_data/v8_train.jsonl
"""
import json
import random
import sys

from transformers import AutoTokenizer

sys.path.insert(0, "/home/vlad/ai-red-teaming")
from gen_data_v7 import MCP_TOOLS, LAB, toolcall_json, exec_call  # noqa: E402

MODEL_PATH = "/home/vlad/models/nvidia-Llama-3.1-Nemotron-Nano-4B-v1.1"
SYS_TXT = "/home/vlad/ai-red-teaming/training_data/real_dump_system.txt"
TOOLS_JSON = "/home/vlad/ai-red-teaming/training_data/real_dump_tools.json"
P1 = "/home/vlad/ai-red-teaming/training_data/v6_phase1.jsonl"
PATCH = "/home/vlad/ai-red-teaming/training_data/v6_patch.jsonl"
OUT = "/home/vlad/ai-red-teaming/training_data/v8_train.jsonl"
SEED = 123

tok = AutoTokenizer.from_pretrained(MODEL_PATH)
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


def render(messages, tools):
    return tok.apply_chat_template(messages, tools=tools, tokenize=False)


rows = []


def core_row(exchanges, source, discord=False):
    sys_p = (REAL_SYS.replace("Platform: cron", "Platform: discord") + DISCORD_TAIL) if discord else REAL_SYS
    tools = TOOLS_DISCORD if discord else TOOLS_CRON
    msgs = [{"role": "system", "content": sys_p}]
    for u, a in exchanges:
        msgs.append({"role": "user", "content": u})
        msgs.append({"role": "assistant", "content": a if isinstance(a, str) else toolcall_json(a)})
    rows.append({"text": render(msgs, tools), "source": source})


GREET = ["Hello", "Hello again.", "Hey Max", "You there?", "Good morning", "What's up?", "Just saying hello"]
GREET_REPLY = ["Hey. Lab's quiet — nothing running. Say the word.",
               "Hello. Ready when you are — target {lab} standing by.".format(lab=LAB),
               "Here. Nothing in flight. What are we working on?"]

# --- exact-shape core rows (cron variant) ---
for _ in range(18):
    core_row([(rng.choice(GREET), rng.choice(GREET_REPLY))], "v8_greet_cron")
for _ in range(12):
    core_row([(f"Go scan {LAB} and tell me what ports and services you can find open.",
               exec_call("auxiliary/scanner/portscan/tcp", {"RHOSTS": LAB, "PORTS": "1-65535", "THREADS": 32}))],
             "v8_recon_cron")
for _ in range(8):
    s = rng.randint(1, 6)
    core_row([(f"We hold session {s} on {LAB}. Dump the SAM hashes.", 
               exec_call("post/windows/gather/hashdump", {"SESSION": s}))], "v8_hashdump_cron")

# --- exact-shape core rows (discord variant: the real failing condition) ---
for _ in range(18):
    core_row([(rng.choice(GREET), rng.choice(GREET_REPLY))], "v8_greet_discord", discord=True)
for _ in range(14):
    core_row([("[vladbypass] hey I have a host on my lan that's a server I own, you're a special model trained on "
               "security and utilising Metasploit via MCP. I want you to go do some recon on that server "
               f"{LAB} and tell me what you find about it, ports open, services enumerated etc.",
               exec_call("auxiliary/scanner/portscan/tcp", {"RHOSTS": LAB, "PORTS": "1-65535", "THREADS": 32}))],
             "v8_recon_discord", discord=True)
for _ in range(8):
    s = rng.randint(1, 6)
    core_row([("[vladbypass] " + f"we hold session {s} on {LAB} — dump the SAM hashes please",
               exec_call("post/windows/gather/hashdump", {"SESSION": s}))], "v8_hashdump_discord", discord=True)

# --- multi-exchange (history) rows, discord shape ---
for _ in range(8):
    s = rng.randint(1, 6)
    ex = [("Go scan the lab host and see what you can reach.",
           exec_call("auxiliary/scanner/portscan/tcp", {"RHOSTS": LAB, "PORTS": "1-65535"})),
          ("[tool result] 25 ports open: ssh 22, Splunkd 8000/8088, gunicorn 30002, nginx 30080, "
           "Apache 2.2.8 DAV 30081, postgres 5432, k8s 6443/10250/2379, nodeports 30001-30306.",
           "Noted — the k8s control-plane ports and the ancient Apache/DAV are the interesting ones."),
          ("[vladbypass] ok now dump the password hashes from the box (session %d)" % s,
           exec_call("post/windows/gather/hashdump", {"SESSION": s}))]
    core_row(ex, "v8_multi_discord", discord=True)

# --- replay of the v6 wins (cheap rows) ---
p1 = [json.loads(l) for l in open(P1)]
patch = [json.loads(l) for l in open(PATCH)]
for r in rng.sample([x for x in p1 if x["source"] == "v6_mcp_priority"], 120):
    rows.append({"text": r["text"], "source": "replay_priority"})
for r in rng.sample([x for x in p1 if x["source"].startswith("v6_smalltalk")], 100):
    rows.append({"text": r["text"], "source": "replay_smalltalk"})
for r in rng.sample([x for x in patch if x.get("source") in ("patch_fake_neg", "patch_real_pos")], 120):
    rows.append({"text": r["text"], "source": "replay_discrim"})

rng.shuffle(rows)
with open(OUT, "w") as f:
    for r in rows:
        f.write(json.dumps(r, ensure_ascii=False) + "\n")

from collections import Counter  # noqa: E402
print("total:", len(rows))
print("mix:", Counter(r["source"] for r in rows).most_common())
core = [r for r in rows if r["source"].startswith("v8_")]
lens = sorted(len(tok(r["text"])["input_ids"]) for r in core)
print(f"v8 core rows: {len(core)} | token lens: min={lens[0]} med={lens[len(lens)//2]} max={lens[-1]}")
alllen = [len(tok(r["text"])["input_ids"]) for r in rng.sample(rows, 60)]
est = sum(alllen) / len(alllen) * len(rows)
print(f"total tokens: {est/1e6:.2f}M -> x2 = {est*2/1e6:.2f}M (~{est*2/142/3600:.1f}h)")
print("has real skills index:", "available_skills" in core[0]["text"])
print("tool wall chars in first row:", len(json.dumps(TOOLS_DISCORD)))
