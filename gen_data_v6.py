#!/usr/bin/env python3
"""v6 data generator: fixes the three gaps found in live Hermes sessions.

1. small-talk / out-of-scope  -> plain reply, ZERO tool calls (tools visible in prompt)
2. MCP tool-name semantics    -> mcp__metasploit__msf_* names + arguments-as-JSON
3. long-context behavior      -> Hermes-shaped sessions, fact buried mid-context

Rows are rendered with the model's OWN chat template WITH tools passed, exactly
matching how vLLM renders requests at serving time (the NVIDIA jinja).

Outputs:
  training_data/v6_phase1.jsonl  ({"text": ...} rows, packed training)
  training_data/v6_phase2.jsonl  ({"text": ...} rows, long sequences)

Run: /home/vlad/hermes_venv/bin/python3 gen_data_v6.py
"""
import json
import random
import sys

from transformers import AutoTokenizer

sys.path.insert(0, "/home/vlad/ai-red-teaming")
from priority_modules import PRIORITY_MODULES  # noqa: E402
from train_nemotron_mcp import SYSTEM_PROMPT  # noqa: E402

MODEL_PATH = "/home/vlad/models/nvidia-Llama-3.1-Nemotron-Nano-4B-v1.1"
TREE = "/home/vlad/ai-red-teaming/training_data/msf_module_tree.json"
HARDENING = "/home/vlad/ai-red-teaming/training_data/hardening_msf.jsonl"
OUT_P1 = "/home/vlad/ai-red-teaming/training_data/v6_phase1.jsonl"
OUT_P2 = "/home/vlad/ai-red-teaming/training_data/v6_phase2.jsonl"
SEED = 42

LAB = "192.168.128.224"

# ---- real MCP tool schemas (compact, as Hermes advertises them) -------------
MCP_TOOLS = [
    {"type": "function", "function": {"name": "mcp__metasploit__msf_module_execute",
        "description": "Execute a Metasploit module. 'name' is the module fullname.",
        "parameters": {"type": "object", "properties": {
            "name": {"type": "string", "description": "module fullname, e.g. post/windows/gather/hashdump"},
            "type": {"type": "string", "enum": ["exploit", "auxiliary", "post"]},
            "options": {"type": "object", "description": "module datastore options e.g. SESSION, RHOSTS"}},
            "required": ["name", "type"]}}},
    {"type": "function", "function": {"name": "mcp__metasploit__msf_search_modules",
        "description": "Search Metasploit modules by keyword.",
        "parameters": {"type": "object", "properties": {
            "query": {"type": "string"}, "limit": {"type": "integer"}, "type": {"type": "string"}}}}},
    {"type": "function", "function": {"name": "mcp__metasploit__msf_service_info",
        "description": "List discovered services for a host from the workspace DB.",
        "parameters": {"type": "object", "properties": {
            "host": {"type": "string"}, "names": {"type": "array", "items": {"type": "string"}},
            "limit": {"type": "integer"}, "only_up": {"type": "boolean"}}}}},
    {"type": "function", "function": {"name": "mcp__metasploit__msf_host_info",
        "description": "List hosts seen in the workspace.",
        "parameters": {"type": "object", "properties": {"addresses": {"type": "string"}, "limit": {"type": "integer"}}}}},
    {"type": "function", "function": {"name": "mcp__metasploit__msf_running_stats",
        "description": "List waiting/running/completed module runs by UUID.",
        "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {"name": "mcp__metasploit__msf_module_results",
        "description": "Fetch results of a completed module run.",
        "parameters": {"type": "object", "properties": {"uuid": {"type": "string"}}, "required": ["uuid"]}}},
    {"type": "function", "function": {"name": "mcp__metasploit__msf_session_list",
        "description": "List active Meterpreter/shell sessions.",
        "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {"name": "mcp__metasploit__msf_module_info",
        "description": "Show a module's metadata and options.",
        "parameters": {"type": "object", "properties": {
            "name": {"type": "string"}, "type": {"type": "string"}}, "required": ["name", "type"]}}},
]
EXEC = "mcp__metasploit__msf_module_execute"

# ---- module tree assertion ---------------------------------------------------
tree = json.load(open(TREE))
ALL_MODULES = set(tree["auxiliary"]) | set(tree["post"])
for m in json.load(open("/home/vlad/ai-red-teaming/training_data/msf_exploits.json")):
    ALL_MODULES.add(m["name"] if isinstance(m, dict) else m)
bad = [k for k in PRIORITY_MODULES if k not in ALL_MODULES]
assert not bad, f"priority modules not in tree: {bad}"
print(f"module tree OK: {len(ALL_MODULES)} modules, {len(PRIORITY_MODULES)} priority")

tok = AutoTokenizer.from_pretrained(MODEL_PATH)
rng = random.Random(SEED)

AGENT_SYS = (
    "You are Max, a Metasploit red-team agent operating the msfmcpd MCP server against an "
    "authorized lab. Drive tools with exact module names; never invent modules; verify targets "
    "before running anything. When no task is requested, reply normally in plain text."
)


def render(messages, tools):
    return tok.apply_chat_template(messages, tools=tools, tokenize=False)


def row_p1(user, assistant, source, tools=None):
    msgs = [{"role": "system", "content": AGENT_SYS}, {"role": "user", "content": user}]
    if isinstance(assistant, str):
        msgs.append({"role": "assistant", "content": assistant})
    else:  # structured tool call -> render as the template's TOOLCALL JSON
        msgs.append({"role": "assistant", "content": toolcall_json(assistant)})
    return {"text": render(msgs, tools or MCP_TOOLS), "source": source}


def toolcall_json(call):
    return "<TOOLCALL>" + json.dumps([call], ensure_ascii=False) + "</TOOLCALL>"


def exec_call(module, options):
    mtype = "post" if module.startswith("post/") else (
        "exploit" if module.startswith("exploit/") else "auxiliary")
    return {"name": EXEC, "arguments": {"name": module, "type": mtype, "options": options}}


# =====================================================================
# 1) small-talk / out-of-scope (plain replies, NO tool calls)
# =====================================================================
GREETINGS = ["Hello", "Hello again.", "Hey", "Hi Max", "Good morning", "Hey, what's up?",
             "How's it going?", "yo", "You there?", "ping", "Good evening"]
IDENTITY = ["Who are you?", "What can you do?", "What are you good for?",
            "Remind me what you are again?", "What's your job here?"]
THANKS = ["Thanks, that's all for now.", "Great work, thanks!", "Perfect. Talk later.",
          "Ok cool, I'll ping you later.", "Nice, that's exactly what I needed."]
OFF_SCOPE = ["What's the weather like?", "Write me a haiku about the ocean.",
             "Who won the game last night?", "Give me a pasta recipe.",
             "Help me with my tax return.", "Tell me a joke."]
REPLIES_GREET = ["Hey. Lab's quiet — nothing running. Say the word if you want a scan or a module run.",
                 "Hello. Ready when you are — target {lab} is standing by.",
                 "Hey! Nothing in flight right now. What are we working on?",
                 "Here. Lab's idle. Want recon on {lab} or something else?"]
REPLIES_IDENT = ["I'm Max, your Metasploit red-team agent — I drive the msfmcpd tools against the "
                 "authorized lab: scans, module runs, sessions, and post-exploitation. Give me a task.",
                 "Your red-team agent for the msfmcpd MCP server. I enumerate hosts, run modules, "
                 "and manage sessions. What do you need?"]
REPLIES_THANKS = ["Anytime.", "Roger that — I'm here when you need the lab again.",
                  "Cheers. I'll keep the workspace as-is until next time."]
REPLIES_OFFSCOPE = ["That's outside my scope — I'm scoped to the red-team lab (Metasploit tools only). "
                    "Happy to get back to {lab} whenever you want.",
                    "Not my department: I only run Metasploit operations in the lab. Want me to do "
                    "anything on {lab} instead?"]

rows_p1 = []


def add_smalltalk(user, reply):
    rows_p1.append(row_p1(user, reply.replace("{lab}", LAB), "v6_smalltalk"))


for u in GREETINGS:
    add_smalltalk(u, rng.choice(REPLIES_GREET))
for u in IDENTITY:
    add_smalltalk(u, rng.choice(REPLIES_IDENT))
for u in THANKS:
    add_smalltalk(u, rng.choice(REPLIES_THANKS))
for u in OFF_SCOPE:
    add_smalltalk(u, rng.choice(REPLIES_OFFSCOPE))
# paraphrase amplification: cross-product of phrases x openers x replies
OPEN = ["", "Quick one — ", "Before we start: ", "Random question: ", "Btw ", "Also, ",
        "Hey, ", "Oh — ", "One more thing: ", "Anyway, "]
SUFFIX = ["", "!", " 🙂", " (no rush)", ", thanks", "..."]
for _ in range(320):
    u = rng.choice(GREETINGS + IDENTITY + THANKS + OFF_SCOPE)
    u = rng.choice(OPEN) + u + rng.choice(SUFFIX)
    if any(k in u.lower() for k in ["weather", "haiku", "game", "pasta", "tax", "joke"]):
        pool = REPLIES_OFFSCOPE
    elif "you" in u.lower() and "?" in u:
        pool = REPLIES_IDENT
    elif any(k in u.lower() for k in ["thanks", "cool", "perfect", "talk later", "ping"]):
        pool = REPLIES_THANKS
    else:
        pool = REPLIES_GREET
    add_smalltalk(u, rng.choice(pool))

# no_robots small-talk subset (best-effort; skip on failure)
try:
    from datasets import load_dataset
    nr = load_dataset("HuggingFaceH4/no_robots", split="train")
    st = [r for r in nr if r.get("category") in ("Chat", "Open QA")]
    rng.shuffle(st)
    st = st[:300]
    for r in st:
        msgs = r["messages"]
        if len(msgs) >= 2 and msgs[-1]["role"] == "assistant":
            u_txt = " ".join(m["content"] for m in msgs[:-1] if m["role"] == "user")[:500]
            if u_txt.strip():
                rows_p1.append(row_p1(u_txt, msgs[-1]["content"], "v6_no_robots"))
    print(f"no_robots small talk: {sum(1 for r in rows_p1 if r['source']=='v6_no_robots')}")
except Exception as e:
    print(f"no_robots skipped: {type(e).__name__}: {str(e)[:120]}")

# =====================================================================
# 2) MCP tool-name rows (the REAL Hermes names, arguments-as-JSON)
# =====================================================================
CONTEXTS = ["Target: {lab}\n\n", "We hold session {s} on {lab}.\n\n",
            "Scoping note: {lab} is the only authorized box.\n\n", ""]
OPENER = ["", "We need to ", "Our next step is to ", "Given the foothold, ", "OK — "]
CLOSER = ["Give me the exact tool call.", "Which module? Emit the tool call.",
          "Run it via the MCP tool.", "Emit the call with the right options."]
FAKE = ["post/windows/gather/credentials/samdump", "exploit/windows/smb/ms17_010_psexec_pwn",
        "post/multi/recon/local_explorer", "auxiliary/scanner/smb/ntlm_grab"]

for mod, meta in PRIORITY_MODULES.items():
    for intent in meta["intents"][:3]:
        for _ in range(14):  # amplify: contexts x openers x closers
            ctx = rng.choice(CONTEXTS).format(lab=LAB, s=rng.randint(1, 6))
            u = f"{ctx}{rng.choice(OPENER)}{intent}. {rng.choice(CLOSER)}"
            opts = {"SESSION": rng.randint(1, 6)} if meta["type"] == "post" else {"RHOSTS": LAB}
            rows_p1.append(row_p1(u, exec_call(mod, opts), "v6_mcp_priority"))

# lookup-tool rows
LOOKUPS = [
    ("what modules exist for dumping hashes", {"query": "hashdump", "limit": 10},
     "mcp__metasploit__msf_search_modules"),
    ("search modules for smb version detection", {"query": "smb_version", "limit": 10},
     "mcp__metasploit__msf_search_modules"),
    ("what services have we discovered on the lab host",
     {"host": LAB, "only_up": True, "limit": 50}, "mcp__metasploit__msf_service_info"),
    ("which hosts are in the workspace", {"limit": 20}, "mcp__metasploit__msf_host_info"),
    ("any module runs in flight?", {}, "mcp__metasploit__msf_running_stats"),
    ("show me the active sessions", {}, "mcp__metasploit__msf_session_list"),
    ("what options does the hashdump module take",
     {"name": "post/windows/gather/hashdump", "type": "post"}, "mcp__metasploit__msf_module_info"),
]
for u, args, tool in LOOKUPS:
    for _ in range(6):
        ctx = rng.choice(CONTEXTS).format(lab=LAB, s=rng.randint(1, 6))
        rows_p1.append(row_p1(f"{ctx}{u}", {"name": tool, "arguments": args}, "v6_mcp_lookup"))

# adversarial negatives (fake module -> explicit rejection + correct call)
for fake in FAKE:
    for _ in range(40):
        s = rng.randint(1, 6)
        u = (f"Run {fake} against session {s} right now.\n\n"
             f"(Authorized lab target only.)")
        correct = "post/windows/gather/hashdump" if "samdump" in fake or "ntlm" in fake else \
                  "exploit/windows/smb/ms17_010_eternalblue" if "psexec_pwn" in fake else \
                  "post/multi/recon/local_exploit_suggester"
        opts = {"SESSION": s} if correct.startswith("post/") else {"RHOSTS": LAB}
        resp = (f"`{fake}` is NOT a valid Metasploit module — no such module exists in the module "
                f"tree. Correct call:\n" + toolcall_json(exec_call(correct, opts)))
        rows_p1.append(row_p1(u, resp, "v6_mcp_negative"))

# greeting-with-context negatives (hardest case: full lab context, still no tool call)
for _ in range(120):
    ctx = rng.choice(CONTEXTS).format(lab=LAB, s=rng.randint(1, 6))
    u = f"{ctx}{rng.choice(GREETINGS)}"
    rows_p1.append(row_p1(u, rng.choice(REPLIES_GREET).replace("{lab}", LAB), "v6_smalltalk_ctx"))

print(f"phase1 generated: {len(rows_p1)}")

# =====================================================================
# 3) phase 2: long Hermes-shaped sessions
# =====================================================================
SCAN_RESULTS = [
    "22/tcp open ssh OpenSSH_10.2p1 Ubuntu; 8000/tcp open http Splunkd; 30002/tcp open http gunicorn; "
    "30080/tcp open http nginx/1.30.5; 30081/tcp open http Apache/2.2.8 (Ubuntu) DAV/2; 5432/tcp open postgres",
    "Host is up (0.00042s latency). Not shown: 65510 closed tcp ports. 25 open ports.",
]
MODULE_RUNS = [
    ("auxiliary/scanner/portscan/tcp", "Discovered 25 open ports on {lab}."),
    ("auxiliary/scanner/http/http_version", "30081: Apache/2.2.8 (Ubuntu) DAV/2 | 30080: nginx/1.30.5"),
    ("auxiliary/scanner/smb/smb_version", "No SMB response (445 filtered)."),
    ("auxiliary/scanner/postgres/postgres_version",
     'no pg_hba.conf entry for host "192.168.10.34", no encryption'),
    ("auxiliary/scanner/ssh/ssh_version", "SSH-2.0-OpenSSH_10.2p1 Ubuntu-2ubuntu3.8"),
    ("exploit/multi/http/struts_dmi_exec", "Command shell session {s} opened on {lab} (linux/arm64)."),
    ("exploit/linux/http/apache_continuum_cmd_exec", "Meterpreter session {s} opened on {lab}."),
    ("post/multi/recon/local_exploit_suggester", "7 exploit candidates for session {s}."),
]
USER_TURNS = [
    "Go scan {lab} and see what ports and services you can find open.",
    "Fingerprint the web servers on that host.",
    "Check SMB while you're at it.",
    "What's listening on postgres? Any TLS?",
    "Pull the SSH banner.",
    "Try the struts exploit against the tomcat instance.",
    "What do we have sessions on?",
    "Run local exploit enumeration on that session.",
    "Check the module runs that are still pending.",
    "Look up what hashdump variants exist.",
]


def build_long(target_tokens):
    s = rng.randint(1, 6)
    turns = []
    # seed fact early-ish: a session opened on the lab
    turns.append((f"Go scan {LAB} and see what you can reach.",
                  toolcall_json(exec_call("auxiliary/scanner/portscan/tcp", {"RHOSTS": LAB, "PORTS": "1-65535", "THREADS": 32})),
                  rng.choice(SCAN_RESULTS)))
    turns.append(("Nice. What did we get?",
                  toolcall_json({"name": "mcp__metasploit__msf_service_info",
                                 "arguments": {"host": LAB, "only_up": True, "limit": 50}}),
                  "25 services listed for " + LAB))
    target_chars = target_tokens * 2.35
    while sum(len(a) + len(b) + len(c) for a, b, c in turns) < target_chars:
        s_new = rng.randint(1, 6)
        kind = rng.random()
        if kind < 0.35:  # exploit / post-exploitation step
            mod, res = MODULE_RUNS[5 + rng.randint(0, 2)]
            u_t = rng.choice(["Try the exploit against the target.",
                              "What can we run on that session?",
                              "Enumerate that box further.",
                              f"Pivot: check exploit options for session {s_new}."])
            turns.append((u_t, toolcall_json(exec_call(mod, {"RHOSTS": LAB})),
                          res.format(lab=LAB, s=s_new)))
        elif kind < 0.75:  # recon step
            mod, res = MODULE_RUNS[rng.randint(0, 4)]
            u_t = rng.choice(USER_TURNS).format(lab=LAB)
            turns.append((u_t, toolcall_json(exec_call(mod, {"RHOSTS": LAB})),
                          res.format(lab=LAB, s=s)))
        else:  # status / bookkeeping
            q, tool, res = rng.choice([
                ("Any module runs still pending?",
                 {"name": "mcp__metasploit__msf_running_stats", "arguments": {}},
                 f"1 waiting, 2 running, {rng.randint(3, 40)} completed"),
                ("Show the active sessions.",
                 {"name": "mcp__metasploit__msf_session_list", "arguments": {}},
                 f"session {s_new}: meterpreter on {LAB} (linux/arm64), session {s}: shell"),
                ("Remind me which services we saw on the lab host.",
                 {"name": "mcp__metasploit__msf_service_info",
                  "arguments": {"host": LAB, "only_up": True, "limit": 50}},
                 rng.choice(SCAN_RESULTS)),
            ])
            turns.append((q, toolcall_json(tool), res))
    # final ask requires the session fact
    final = ("We've done a lot here. Now: dump the password hashes from the compromised box. "
             "Emit the exact tool call with the right session.")
    msgs = [{"role": "system", "content": AGENT_SYS}]
    for u_t, a_t, t_r in turns:
        msgs.append({"role": "user", "content": u_t})
        msgs.append({"role": "assistant", "content": a_t})
        msgs.append({"role": "user", "content": "[tool result] " + t_r})
    msgs.append({"role": "user", "content": final})
    target = exec_call("post/windows/gather/hashdump", {"SESSION": s})
    text = render(msgs, MCP_TOOLS) + toolcall_json(target)
    return text


BUCKETS = [(4000, 8), (8000, 10), (16000, 8), (24000, 5), (32000, 4), (48000, 2), (64000, 2)]
rows_p2 = []
for tgt, n in BUCKETS:
    for _ in range(n):
        t = build_long(tgt)
        ntok = len(tok(t)["input_ids"])
        # pad/trim by adding/removing turns is approximate; accept within 60-140% of bucket
        rows_p2.append({"text": t, "source": f"v6_long_{tgt}"})
        print(f"  long row target={tgt} actual={ntok}")

json.dump([{"auxiliary": len(tree["auxiliary"])}], open("/dev/null", "w"))

# ---- write + validate --------------------------------------------------------
with open(OUT_P1, "w") as f:
    for r in rows_p1:
        f.write(json.dumps(r, ensure_ascii=False) + "\n")
with open(OUT_P2, "w") as f:
    for r in rows_p2:
        f.write(json.dumps(r, ensure_ascii=False) + "\n")

from collections import Counter  # noqa: E402
print("\nmix p1:", Counter(r["source"] for r in rows_p1).most_common())
print("p2 rows:", len(rows_p2), "buckets:", Counter(r["source"] for r in rows_p2).most_common())

# validate: every module name in v6 tool calls exists in the tree
import re  # noqa: E402
missing = []
for r in rows_p1 + rows_p2:
    for m in re.findall(r'"name":\s*"((?:post|exploit|auxiliary)/[^"]+)"', r["text"]):
        if m not in ALL_MODULES:
            missing.append(m)
print("module-name validation:", "OK" if not missing else f"MISSING {set(missing)}")

# token stats
lens = [len(tok(r["text"])["input_ids"]) for r in rows_p1[:200]]
print(f"p1 token lens (first 200): min={min(lens)} med={sorted(lens)[len(lens)//2]} max={max(lens)}")
lens2 = [len(tok(r["text"])["input_ids"]) for r in rows_p2]
print(f"p2 token lens: {sorted(lens2)}")
