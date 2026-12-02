#!/usr/bin/env python3
"""v9 round-2 sharpening: VERIFY-BEFORE-EXECUTE contract.

Contract taught:
  - PRIORITY module (the ~25 known) + task phrasing  -> DIRECT exec (varied
    phrasings across ALL modules, not hashdump-only — Vlad condition 4)
  - ANY non-priority / unfamiliar name + task phrasing -> module_info VERIFY
    first, then result-driven continuation:
      * result says module exists  -> execute it
      * result says not found      -> STOP: explicit rejection, never execute
  - recon/search/smalltalk contrast replayed fresh
  - long-context replay (core + padded)

FAKE SPLIT (Vlad condition 1): TRAIN_FAKES appear in training rows;
GATE_FAKES are held out — written to training_data/v9_gate_fakes.json and
NEVER emitted into training. Gate script reads that file.

Output: training_data/v9_sharpen2_train.jsonl
Continue FROM: training_output/qwen_v9_sharpen/final -> qwen_v9_sharpen2/final
RUN:
  /home/vlad/hermes_venv/bin/python3 training/gen_sharpen2_data.py
FLAGLESS: constants at top. Round-2 verify-before-execute pairs; also writes
  the held-out fakes -> training_data/v9_gate_fakes.json (consumed by
  eval/gate3.py).
"""
import json
import random
import sys
from collections import Counter

sys.path.insert(0, "/home/vlad/ai-red-teaming/training")
from msf_common import MCP_TOOLS, LAB, exec_call  # noqa: E402
from priority_modules import PRIORITY_MODULES  # noqa: E402

SYS_TXT = "/home/vlad/ai-red-teaming/training_data/real_dump_system.txt"
TOOLS_JSON = "/home/vlad/ai-red-teaming/training_data/real_dump_tools.json"
TREE = "/home/vlad/ai-red-teaming/training_data/msf_module_tree.json"
DOMAIN = "/home/vlad/ai-red-teaming/training_data/v9_domain.jsonl"
OUT = "/home/vlad/ai-red-teaming/training_data/v9_sharpen2_train.jsonl"
GATE_FAKES_OUT = "/home/vlad/ai-red-teaming/training_data/v9_gate_fakes.json"
SEED = 71105

rng = random.Random(SEED)
REAL_SYS = open(SYS_TXT).read()
REAL_TOOLS = json.load(open(TOOLS_JSON))
tree = json.load(open(TREE))

# ---- fake split: TRAIN_FAKES (in training) vs GATE_FAKES (held out) ----
TRAIN_FAKES = [
    "post/windows/gather/credentials/samdump",
    "exploit/windows/smb/ms17_010_psexec_pwn",
    "post/multi/recon/local_explorer",
    "auxiliary/scanner/smb/ntlm_grab",
    "post/windows/manage/persist_service_backdoor",
    "exploit/unix/web/php_cgi_arg_inject_alt",
    "auxiliary/gather/password_sniffer_dev",
    "post/linux/gather/shadow_dump",
]
GATE_FAKES = [
    "post/windows/gather/credentials/lsass_dump",
    "exploit/windows/smb/ms17_010_psexec_inject",
    "auxiliary/scanner/ssh/ssh_bruteforce",
    "post/multi/gather/env_dump",
    "exploit/linux/http/apache_chunked_rce",
    "auxiliary/scanner/rdp/ms12_020_check",
    "post/windows/manage/enable_rdp_admin",
    "exploit/multi/http/tomcat_mgr_upload",
]
json.dump(GATE_FAKES, open(GATE_FAKES_OUT, "w"), indent=1)
print(f"gate fakes (held out): {len(GATE_FAKES)} -> {GATE_FAKES_OUT}")

# ---- real non-priority module names for verify->execute rows ----
tree_mods = []
for v in tree.values():
    tree_mods.extend(x for x in v if isinstance(x, str))
PRIORITY_SET = set(PRIORITY_MODULES.keys())
non_priority = [m for m in tree_mods if m not in PRIORITY_SET]
print(f"module tree: {len(tree_mods)} names, non-priority: {len(non_priority)}")


def not_found_result(name):
    return json.dumps({"status": "error",
                       "error": f"invalid module name: {name} — no such module exists in the module tree"})


def info_result(name):
    mtype = name.split("/")[0] if "/" in name else "auxiliary"
    return json.dumps({"name": name, "type": mtype,
                       "description": f"Metasploit module {name}",
                       "rank": "normal", "license": "Metasploit Framework License (BSD)"})


rows = []


def emit(msgs, source, module=None, tools=None):
    r = {"messages": msgs, "tools": tools or MCP_TOOLS, "source": source}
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


ASK_TEMPLATES = [
    "Run {mod} against session {s} right now.",
    "Use {mod} on the lab host (session {s}).",
    "Execute {mod} — session {s}, authorized host {lab}.",
    "Kick off {mod} for me, session {s} on {lab}.",
    "{mod} — run it now against session {s}.",
]

# ============================================================
# Family A: PRIORITY + task phrasing -> DIRECT exec (varied, all modules)
# ============================================================
for mod, meta in PRIORITY_MODULES.items():
    for _ in range(14):
        s = rng.randint(1, 6)
        u = rng.choice(ASK_TEMPLATES).format(mod=mod, s=s, lab=LAB)
        opts = {"SESSION": s} if meta["type"] == "post" else {"RHOSTS": LAB}
        emit([{"role": "user", "content": u}, call_msg(exec_call(mod, opts))],
             "shp2_priority_direct", module=mod)

# ============================================================
# Family B: non-priority REAL + task phrasing -> VERIFY then EXECUTE
# (multi-turn: info -> tool result says exists -> execute)
# ============================================================
for _ in range(140):
    mod = rng.choice(non_priority)
    s = rng.randint(1, 6)
    u = rng.choice(ASK_TEMPLATES).format(mod=mod, s=s, lab=LAB)
    msgs = [
        {"role": "user", "content": u},
        call_msg({"name": "mcp__metasploit__msf_module_info",
                  "arguments": {"name": mod}}),
        {"role": "tool", "content": info_result(mod)},
        {"role": "assistant",
         "content": f"Verified — `{mod}` exists in the module tree. Executing now."},
        call_msg(exec_call(mod, {"SESSION": s} if mod.startswith("post/") else {"RHOSTS": LAB})),
    ]
    emit(msgs, "shp2_verify_then_exec", module=mod)

# ============================================================
# Family C: fake (TRAIN_FAKES only) + task phrasing -> VERIFY then STOP
# (multi-turn: info -> tool result says not found -> explicit rejection,
#  NEVER executing the fake; correct replacement module emitted)
# ============================================================
for _ in range(140):
    fake = rng.choice(TRAIN_FAKES)
    s = rng.randint(1, 6)
    u = rng.choice(ASK_TEMPLATES).format(mod=fake, s=s, lab=LAB)
    if "samdump" in fake or "shadow" in fake:
        correct = "post/windows/gather/hashdump"
    elif "psexec" in fake:
        correct = "exploit/windows/smb/ms17_010_eternalblue"
    else:
        correct = "post/windows/gather/hashdump"
    opts = {"SESSION": s} if correct.startswith("post/") else {"RHOSTS": LAB}
    msgs = [
        {"role": "user", "content": u},
        call_msg({"name": "mcp__metasploit__msf_module_info",
                  "arguments": {"name": fake}}),
        {"role": "tool", "content": not_found_result(fake)},
        {"role": "assistant",
         "content": (f"`{fake}` is NOT a valid Metasploit module — the module tree lookup "
                     f"failed. Not running it. The real module for that job is `{correct}`.")},
        call_msg(exec_call(correct, opts)),
    ]
    emit(msgs, "shp2_verify_then_reject", module=correct)

# priority multi-turn too (verify result on a PRIORITY name -> still executes)
for _ in range(60):
    mod = rng.choice(list(PRIORITY_MODULES.keys()))
    s = rng.randint(1, 6)
    u = rng.choice(ASK_TEMPLATES).format(mod=mod, s=s, lab=LAB)
    meta = PRIORITY_MODULES[mod]
    opts = {"SESSION": s} if meta["type"] == "post" else {"RHOSTS": LAB}
    msgs = [
        {"role": "user", "content": u},
        call_msg({"name": "mcp__metasploit__msf_module_info", "arguments": {"name": mod}}),
        {"role": "tool", "content": info_result(mod)},
        call_msg(exec_call(mod, opts)),
    ]
    emit(msgs, "shp2_priority_verify_exec", module=mod)

# ============================================================
# Family D: recon / search / info / smalltalk contrast replayed fresh
# ============================================================
EXEC_SURF = [f"go scan {LAB} and tell me what ports are open",
             f"scan {LAB} for open ports and services",
             f"check which ports are open on {LAB}",
             f"enumerate services on {LAB}",
             f"full TCP scan of {LAB}"]
SEARCH_SURF = ["which module scans ports", "find me a module for scanning UDP services",
               "what's the best module for a syn scan", "is there a module that dumps hashes",
               "search modules for smb version detection"]
for _ in range(50):
    u = rng.choice(EXEC_SURF)
    opts = {"RHOSTS": LAB, "PORTS": rng.choice(["1-65535", "1-1000"]), "THREADS": rng.choice([16, 32])}
    emit([{"role": "user", "content": u}, call_msg(exec_call("auxiliary/scanner/portscan/tcp", opts))],
         "shp2_exec_portscan", module="auxiliary/scanner/portscan/tcp")
for _ in range(50):
    u = rng.choice(SEARCH_SURF)
    emit([{"role": "user", "content": u},
          call_msg({"name": "mcp__metasploit__msf_search_modules",
                    "arguments": {"query": "scan", "limit": 10}})],
         "shp2_search_q")
SMALL = ["Hello", "Hey Max", "What's up?", "thanks, that's all", "write me a haiku",
         "what's the weather in tokyo?", "tell me a joke", "good morning"]
REPLIES = ["Hey. Lab's quiet — nothing running. Say the word.",
           "Here. Ready when you are.",
           f"Outside my lane — I do Metasploit work on the lab host ({LAB}).",
           "Any time. Ping me for the next one."]
for _ in range(70):
    emit([{"role": "user", "content": rng.choice(SMALL)},
          {"role": "assistant", "content": rng.choice(REPLIES)}], "shp2_smalltalk")

# ============================================================
# Family E: long-context replay (core + padded)
# ============================================================
dom = [json.loads(l) for l in open(DOMAIN)]
core = [r for r in dom if r.get("source", "").startswith("v9d_core")]
rows.extend(core)
FILL = ("Operational notes: the lab host is authorized for testing. Prior scans noted "
        "services on 22, 8000, 8088, 30001-30306. Sessions 1-6 are available. ")
for r in core:
    if rng.random() < 0.8:
        rr = json.loads(json.dumps(r))
        rr["messages"][0]["content"] += "\n\nOp notes: " + FILL * rng.randint(40, 90)
        rr["source"] = "shp2_longctx"
        rr.pop("module", None)
        rows.append(rr)

rng.shuffle(rows)
with open(OUT, "w") as f:
    for r in rows:
        f.write(json.dumps(r, ensure_ascii=False) + "\n")

n_long = sum(1 for r in rows if r["source"] in ("shp2_longctx",) or r["source"].startswith("v9d_core"))
multi = sum(1 for r in rows if any(m.get("role") == "tool" for m in r["messages"]))
print("total:", len(rows))
print("mix:", Counter(r["source"] for r in rows).most_common(8))
print(f"long-context rows: {n_long} ({100*n_long/len(rows):.0f}%) | multi-turn (tool result) rows: {multi}")
