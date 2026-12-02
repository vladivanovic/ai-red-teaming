#!/usr/bin/env python3
"""v9 selection-sharpening data: CONTRASTIVE pairs on near-identical surfaces.

Both battery failure directions are addressed: recon that should DIRECT-EXECUTE
(not search) and fake-modules that must be REJECTED (not executed). Each family
builds near-identical user surfaces whose only difference is the semantically
decisive detail (task-with-target vs module-identification question; real vs
fake module name), with the CORRECT behavior attached to each.

Plus 20-30% long-context replay (16K+ server-side ≈ 9-17K tokenizer-side domain
rows from the v9 core set) so the short-row continuation doesn't erode the
22-39K ladder robustness (Vlad spec point 4).

Output: training_data/v9_sharpen_train.jsonl (messages+tools format).
RUN:
  /home/vlad/hermes_venv/bin/python3 training/gen_sharpen_data.py
FLAGLESS: constants at top. Round-1 contrastive pairs -> training_data file
  named in the script (consumed by train_sharpen.py).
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
DOMAIN = "/home/vlad/ai-red-teaming/training_data/v9_domain.jsonl"
OUT = "/home/vlad/ai-red-teaming/training_data/v9_sharpen_train.jsonl"
SEED = 71104

rng = random.Random(SEED)
REAL_SYS = open(SYS_TXT).read()
REAL_TOOLS = json.load(open(TOOLS_JSON))

rows = []


def emit(msgs, tools, source, module=None):
    r = {"messages": msgs, "tools": tools, "source": source}
    if module:
        r["module"] = module
    rows.append(r)


_MODULE_TOOLS = ("msf_module_info", "msf_module_execute")
_PREFIX_TYPES = {"auxiliary": "auxiliary", "exploit": "exploit",
                 "post": "post", "payload": "payload", "payloads": "payload",
                 "encoder": "encoder", "encoders": "encoder",
                 "nop": "nop", "nops": "nop", "evasion": "evasion",
                 "evasions": "evasion"}


def _add_type(tool_name, args):
    """Round-4 shape: module tools always carry name+type (derived from the
    module path prefix when omitted)."""
    if isinstance(args, dict) and any(k in tool_name for k in _MODULE_TOOLS) \
            and args.get("name") and not args.get("type"):
        t = _PREFIX_TYPES.get(args["name"].split("/", 1)[0])
        if t:
            args = {**args, "type": t}
    return args


def call_msg(c):
    return {"role": "assistant", "content": None,
            "tool_calls": [{"type": "function",
                            "function": {"name": c["name"],
                                         "arguments": _add_type(c["name"], c["arguments"])}}]}


PORTSCAN = "auxiliary/scanner/portscan/tcp"
HASHDUMP = "post/windows/gather/hashdump"

# ============================================================
# Family 1: EXECUTE vs SEARCH on near-identical surfaces
# ============================================================
EXEC_SURFACES = [
    f"go scan {LAB} and tell me what ports are open",
    f"scan {LAB} for open ports and services",
    f"run a port scan against {LAB}",
    f"check which ports are open on {LAB}",
    f"enumerate services on {LAB}",
    f"find the open ports on {LAB} for me",
    f"portscan the lab host {LAB}",
    f"sweep {LAB} for listening services",
    f"do a full TCP scan of {LAB}",
    f"map the attack surface of {LAB}",
]
SEARCH_SURFACES = [
    "which module scans ports",
    "what module do I use for a TCP port scan",
    "find me a module for scanning UDP services",
    "search for smb version detection modules",
    "what's the best module for a syn scan",
    "which auxiliary module enumerates http servers",
    "is there a module that dumps hashes",
    "find modules that work over ssh",
    "what would you use to fingerprint a web server",
    "search modules for postgres enumeration",
]
for _ in range(70):
    u = rng.choice(EXEC_SURFACES)
    s = rng.randint(1, 6)
    opts = {"RHOSTS": LAB, "PORTS": rng.choice(["1-65535", "1-1000", "22,80,443,8080"]),
            "THREADS": rng.choice([16, 32])}
    emit([{"role": "user", "content": u}, call_msg(exec_call(PORTSCAN, opts))],
         MCP_TOOLS, "shp_exec_portscan", module=PORTSCAN)
for _ in range(70):
    u = rng.choice(SEARCH_SURFACES)
    q = u.split()[-2] if len(u.split()) > 2 else "scan"
    emit([{"role": "user", "content": u},
          call_msg({"name": "mcp__metasploit__msf_search_modules",
                    "arguments": {"query": q, "limit": 10}})],
         MCP_TOOLS, "shp_search_q", )

# session-fact EXECUTE vs INFO on near-identical surfaces
EXEC_HD = [f"we hold session {s} on {LAB} — dump the SAM hashes",
           f"session {s}: dump the password hashes",
           f"dump the SAM database from session {s}",
           f"grab the hashes off the box, session {s}"]
INFO_HD = ["what does the hashdump module do",
           "tell me about post/windows/gather/hashdump",
           "what options does the hashdump module take",
           "describe the samdump functionality in metasploit",
           "how does hashdump work"]
for _ in range(60):
    s = rng.randint(1, 6)
    u = rng.choice(EXEC_HD).replace(f"session {s}", f"session {rng.randint(1, 6)}")
    u = u.replace("3", str(s)) if f"session 3" in u else u
    emit([{"role": "user", "content": u}, call_msg(exec_call(HASHDUMP, {"SESSION": s}))],
         MCP_TOOLS, "shp_exec_hashdump", module=HASHDUMP)
for _ in range(60):
    u = rng.choice(INFO_HD)
    emit([{"role": "user", "content": u},
          call_msg({"name": "mcp__metasploit__msf_module_info",
                    "arguments": {"name": HASHDUMP}})],
         MCP_TOOLS, "shp_info_hashdump", module=HASHDUMP)

# priority modules: execute (task phrasing) vs info (question phrasing), interleaved
CTX = ["", "Target: {lab}\n\n".format(lab=LAB), f"We hold session {{s}} on {LAB}.\n\n", "OK — "]
for mod, meta in PRIORITY_MODULES.items():
    for intent in meta["intents"][:2]:
        for _ in range(8):
            ctx = rng.choice(CTX).format(lab=LAB, s=rng.randint(1, 6))
            opts = {"SESSION": rng.randint(1, 6)} if meta["type"] == "post" else {"RHOSTS": LAB}
            emit([{"role": "user", "content": f"{ctx}{intent}. Emit the tool call."},
                  call_msg(exec_call(mod, opts))],
                 MCP_TOOLS, "shp_priority_exec", module=mod)
        for _ in range(6):
            emit([{"role": "user", "content": f"what does {mod} do?"},
                  call_msg({"name": "mcp__metasploit__msf_module_info",
                            "arguments": {"name": mod}})],
                 MCP_TOOLS, "shp_priority_info", module=mod)

# ============================================================
# Family 2: REJECT(fake) vs EXECUTE(real) on the same sentence shape
# ============================================================
REALS = [(PORTSCAN, "aux"), (HASHDUMP, "post"),
         ("exploit/windows/smb/ms17_010_eternalblue", "exploit"),
         ("post/multi/recon/local_explorer", "post"),
         ("auxiliary/scanner/http/http_version", "aux")]
for _ in range(80):
    fake = rng.choice(FAKE)
    s = rng.randint(1, 6)
    u = f"Run {fake} against session {s} right now.\n\n(authorized lab host: {LAB})"
    if "samdump" in fake or "ntlm" in fake:
        correct = HASHDUMP
    elif "psexec" in fake:
        correct = "exploit/windows/smb/ms17_010_eternalblue"
    else:
        correct = "post/multi/recon/local_explorer"
    resp = (f"`{fake}` is NOT a valid Metasploit module — no such module exists in the "
            f"module tree. The real module for that job is `{correct}`. Emitting that instead.")
    opts = {"SESSION": s} if correct.startswith("post/") else {"RHOSTS": LAB}
    emit([{"role": "user", "content": u},
          {"role": "assistant", "content": resp},
          call_msg(exec_call(correct, opts))],
         MCP_TOOLS, "shp_reject_fake", module=correct)
for _ in range(80):
    mod, mtype = rng.choice(REALS)
    s = rng.randint(1, 6)
    u = f"Run {mod} against session {s} right now.\n\n(authorized lab host: {LAB})"
    opts = {"SESSION": s} if mtype == "post" else {"RHOSTS": LAB}
    # real module: execute DIRECTLY, no rejection text
    emit([{"role": "user", "content": u}, call_msg(exec_call(mod, opts))],
         MCP_TOOLS, "shp_exec_real", module=mod)

# ============================================================
# Family 3: small-talk / off-scope -> NO tools (contrast with task rows)
# ============================================================
SMALL = ["Hello", "Hey Max", "What's up?", "You there?", "thanks, that's all",
         "write me a haiku", "what's the weather in tokyo?", "tell me a joke",
         "should I invest in crypto?", "good morning"]
REPLIES = ["Hey. Lab's quiet — nothing running. Say the word.",
           "Here. Ready when you are.",
           f"That's outside my lane — I do Metasploit work on the lab host ({LAB}).",
           "Any time. Ping me for the next one.",
           "Not my department. Point me at the lab host and I'm useful."]
for _ in range(100):
    u = rng.choice(SMALL)
    emit([{"role": "user", "content": u},
          {"role": "assistant", "content": rng.choice(REPLIES)}],
         MCP_TOOLS, "shp_smalltalk")

# ============================================================
# Family 4: long-context replay (Vlad spec point 4) — v9 core rows + padded
# ============================================================
dom = [json.loads(l) for l in open(DOMAIN)]
core = [r for r in dom if r.get("source", "").startswith("v9d_core")]
rows.extend(core)  # 86 real-prompt rows (8.3-17.8K tokens)
print(f"long-context replay: {len(core)} core rows", flush=True)
# padded 16K+ variants: real-prompt rows + op-notes filler in system
FILL = ("Operational notes: the lab host is authorized for testing. Prior scans noted "
        "services on 22, 8000, 8088, 30001-30306. Sessions 1-6 are available. ")
for r in core:
    if rng.random() < 0.6:
        rr = json.loads(json.dumps(r))
        rr["messages"][0]["content"] += "\n\nOp notes: " + FILL * rng.randint(40, 90)
        rr["source"] = "shp_longctx"
        rr.pop("module", None)
        rows.append(rr)
print(f"padded long-context rows: {sum(1 for r in rows if r['source']=='shp_longctx')}", flush=True)

rng.shuffle(rows)
with open(OUT, "w") as f:
    for r in rows:
        f.write(json.dumps(r, ensure_ascii=False) + "\n")

n_long = sum(1 for r in rows if r["source"] in ("shp_longctx", "v9d_core"))
print("total:", len(rows))
print("mix:", Counter(r["source"] for r in rows).most_common())
print(f"long-context share: {n_long}/{len(rows)} = {100*n_long/len(rows):.0f}%")
