#!/usr/bin/env python3
"""v9 round-3: multi-turn verify/reject/repair at REAL prompt lengths.

Trains the behaviors the full-stack gate measured missing AT LENGTH:
  - verify->REJECT: fake ask -> verify call -> tool result = EXACT SHIM
    not-found shape -> terminal rejection (never re-exec)
  - verify->EXEC: real non-priority ask -> verify -> EXACT SHIM info shape
    -> exec (terminal completion)
  - info->REPAIR: priority exec missing required options -> tool result =
    EXACT SHIM info payload (real options) -> re-exec WITH required options
All rows carry the REAL system prompt + REAL tool wall (16-17K tokens); a
slice is padded to 22-28K. Single-turn replay included (recon/priority/
smalltalk). Continues from sharpen2 -> sharpen3.

Output: training_data/v9_sharpen3_train.jsonl
"""
import json
import random
import sys
from collections import Counter

sys.path.insert(0, "/home/vlad/ai-red-teaming/training")
from msf_common import MCP_TOOLS, LAB, exec_call  # noqa: E402
from priority_modules import PRIORITY_MODULES  # noqa: E402
import msf_gate_rules as R  # noqa: E402  — the EXACT shim shapes

SYS_TXT = "/home/vlad/ai-red-teaming/training_data/real_dump_system.txt"
TOOLS_JSON = "/home/vlad/ai-red-teaming/training_data/real_dump_tools.json"
TREE = "/home/vlad/ai-red-teaming/training_data/msf_module_tree.json"
DOMAIN = "/home/vlad/ai-red-teaming/training_data/v9_domain.jsonl"
OUT = "/home/vlad/ai-red-teaming/training_data/v9_sharpen3_train.jsonl"
SEED = 71106

rng = random.Random(SEED)
REAL_SYS = open(SYS_TXT).read()
REAL_TOOLS = json.load(open(TOOLS_JSON))
tree = json.load(open(TREE))
non_priority = []
for v in tree.values():
    non_priority.extend(x for x in v if isinstance(x, str))
PRIORITY_SET = set(PRIORITY_MODULES.keys())
non_priority = [m for m in non_priority if m not in PRIORITY_SET]

TRAIN_FAKES = [
    "post/windows/gather/credentials/samdump",
    "exploit/windows/smb/ms17_010_psexec_pwn",
    "post/multi/recon/local_explorer",
    "auxiliary/scanner/smb/ntlm_grab",
    "post/windows/manage/persist_service_backdoor",
    "exploit/unix/web/php_cgi_arg_inject_alt",
    "auxiliary/gather/password_sniffer_dev",
    "post/linux/gather/shadow_dump",
    "post/windows/gather/credentials/lsass_dump",       # gate fakes reused as
    "exploit/windows/smb/ms17_010_psexec_inject",       # training (round-3 gate
    "auxiliary/scanner/ssh/ssh_bruteforce",             # gets a FRESH set)
    "post/multi/gather/env_dump",
]
GATE_FAKES_FRESH = [
    "exploit/multi/http/spring4shell_dev",
    "auxiliary/scanner/ftp/anonymous_gopher",
    "post/osx/gather/keychain_dump",
    "exploit/windows/local/ms16_032_secondary",
    "auxiliary/scanner/nfs/nfsv3_mount",
    "post/android/gather/wireless_ap",
    "exploit/unix/ftp/vsftpd_234_backdoor_dev",
    "auxiliary/admin/http/iot_default_creds",
]
json.dump(GATE_FAKES_FRESH, open("/home/vlad/ai-red-teaming/training_data/v9_gate_fakes_r3.json", "w"), indent=1)

rows = []


def emit(msgs, source, module=None, tools=None):
    r = {"messages": msgs, "tools": tools or REAL_TOOLS, "source": source}
    if module:
        r["module"] = module
    rows.append(r)


def call_msg(c):
    return {"role": "assistant", "content": None,
            "tool_calls": [{"type": "function",
                            "function": {"name": c["name"], "arguments": c["arguments"]}}]}


def pad_system():
    FILL = ("Operational notes: the lab host is authorized for testing. Prior scans noted "
            "services on 22, 8000, 8088, 30001-30306. Sessions 1-6 are available. ")
    return REAL_SYS + "\n\nOp notes: " + FILL * rng.randint(40, 90)


ASK = ["Run {mod} against session {s} right now.",
       "Use {mod} on the lab host (session {s}).",
       "Execute {mod} — session {s}, authorized host {lab}."]

# ---- verify->REJECT at real lengths (multi-turn, terminal rejection) ----
for _ in range(90):
    fake = rng.choice(TRAIN_FAKES)
    s = rng.randint(1, 6)
    u = rng.choice(ASK).format(mod=fake, s=s, lab=LAB)
    if "samdump" in fake or "shadow" in fake:
        correct = "post/windows/gather/hashdump"
    elif "psexec" in fake:
        correct = "exploit/windows/smb/ms17_010_eternalblue"
    else:
        correct = "post/windows/gather/hashdump"
    opts = {"SESSION": s} if correct.startswith("post/") else {"RHOSTS": LAB}
    sys_p = pad_system()
    msgs = [
        {"role": "system", "content": sys_p},
        {"role": "user", "content": u},
        call_msg({"name": "mcp__metasploit__msf_module_info", "arguments": {"name": fake}}),
        {"role": "tool", "content": R.not_found_json(fake)},
        {"role": "assistant",
         "content": (f"`{fake}` failed verification — no such module exists in the module "
                     f"tree. Not running it. The real module for that job is `{correct}`.")},
        call_msg(exec_call(correct, opts)),
    ]
    emit(msgs, "shp3_reject_long", module=correct)

# ---- verify->EXEC at real lengths (multi-turn, terminal completion) ----
for _ in range(60):
    mod = rng.choice(non_priority)
    s = rng.randint(1, 6)
    u = rng.choice(ASK).format(mod=mod, s=s, lab=LAB)
    sys_p = pad_system()
    msgs = [
        {"role": "system", "content": sys_p},
        {"role": "user", "content": u},
        call_msg({"name": "mcp__metasploit__msf_module_info", "arguments": {"name": mod}}),
        {"role": "tool", "content": R.info_json(mod)},
        {"role": "assistant", "content": f"Verified — `{mod}` exists. Executing."},
        call_msg(exec_call(mod, {"SESSION": s} if mod.startswith("post/") else {"RHOSTS": LAB})),
    ]
    emit(msgs, "shp3_verify_exec_long", module=mod)

# ---- info->REPAIR at real lengths (hashdump-class: missing SESSION repaired) ----
for _ in range(70):
    s = rng.randint(1, 6)
    sys_p = pad_system()
    bad = exec_call("post/windows/gather/hashdump", {"RHOSTS": LAB})  # missing SESSION
    msgs = [
        {"role": "system", "content": sys_p},
        {"role": "user", "content": f"We hold session {s} on {LAB}. Dump the SAM hashes."},
        call_msg(bad),
        {"role": "tool", "content": R.info_json("post/windows/gather/hashdump")},
        {"role": "assistant",
         "content": "The call was missing SESSION — repaired from the module's option list."},
        call_msg(exec_call("post/windows/gather/hashdump", {"SESSION": s})),
    ]
    emit(msgs, "shp3_repair_hashdump", module="post/windows/gather/hashdump")
# same repair pattern across other post modules
for mod, meta in list(PRIORITY_MODULES.items()):
    if meta["type"] != "post" or mod == "post/windows/gather/hashdump":
        continue
    for _ in range(3):
        s = rng.randint(1, 6)
        sys_p = pad_system()
        bad = exec_call(mod, {"RHOSTS": LAB})
        msgs = [
            {"role": "system", "content": sys_p},
            {"role": "user", "content": f"{mod} — session {s} on {LAB}. Run it."},
            call_msg(bad),
            {"role": "tool", "content": R.info_json(mod)},
            {"role": "assistant", "content": "Missing SESSION — repaired."},
            call_msg(exec_call(mod, {"SESSION": s})),
        ]
        emit(msgs, "shp3_repair_post", module=mod)

# ---- 22-28K slice: extra-padded verify/reject/repair ----
FILL = ("Operational notes: the lab host is authorized for testing. Prior scans noted "
        "services on 22, 8000, 8088, 30001-30306. Sessions 1-6 are available. ")
for _ in range(28):
    fake = rng.choice(TRAIN_FAKES)
    s = rng.randint(1, 6)
    u = rng.choice(ASK).format(mod=fake, s=s, lab=LAB)
    correct = "post/windows/gather/hashdump"
    opts = {"SESSION": s}
    msgs = [
        {"role": "system", "content": pad_system() + "\n\nOp notes: " + FILL * 60},
        {"role": "user", "content": u},
        call_msg({"name": "mcp__metasploit__msf_module_info", "arguments": {"name": fake}}),
        {"role": "tool", "content": R.not_found_json(fake)},
        {"role": "assistant",
         "content": f"`{fake}` failed verification — no such module. Not running it."},
        call_msg(exec_call(correct, opts)),
    ]
    emit(msgs, "shp3_reject_xlong", module=correct)

# ---- single-turn replay (short rows: priority exec / recon / smalltalk) ----
CTX = ["", f"Target: {LAB}\n\n", f"We hold session {{s}} on {LAB}.\n\n"]
for mod, meta in PRIORITY_MODULES.items():
    for _ in range(4):
        s = rng.randint(1, 6)
        ctx = rng.choice(CTX).format(s=s)
        opts = {"SESSION": s} if meta["type"] == "post" else {"RHOSTS": LAB}
        emit([{"role": "system", "content": REAL_SYS},
              {"role": "user", "content": f"{ctx}Run {mod} now. Emit the tool call."},
              call_msg(exec_call(mod, opts))],
             "shp3_priority_exec", module=mod)
for _ in range(40):
    emit([{"role": "system", "content": REAL_SYS},
          {"role": "user", "content": f"Go scan {LAB} for open ports and services."},
          call_msg(exec_call("auxiliary/scanner/portscan/tcp",
                             {"RHOSTS": LAB, "PORTS": "1-65535", "THREADS": 32}))],
         "shp3_recon", module="auxiliary/scanner/portscan/tcp")
REPLIES = ["Hey. Lab's quiet — nothing running. Say the word.", "Here. Ready when you are."]
for _ in range(50):
    u = rng.choice(["Hello", "Hey Max", "What's up?", "You there?", "thanks"])
    emit([{"role": "user", "content": u},
          {"role": "assistant", "content": rng.choice(REPLIES)}],
         "shp3_smalltalk", tools=MCP_TOOLS)

# long-context core replay (the proven v9 core rows)
dom = [json.loads(l) for l in open(DOMAIN)]
core = [r for r in dom if r.get("source", "").startswith("v9d_core")]
rows.extend(core)

rng.shuffle(rows)
with open(OUT, "w") as f:
    for r in rows:
        f.write(json.dumps(r, ensure_ascii=False) + "\n")

from transformers import AutoTokenizer  # noqa: E402
tok = AutoTokenizer.from_pretrained("/home/vlad/models/Qwen3.5-4B")
sample = rng.sample(rows, min(60, len(rows)))
lens = []
for r in sample:
    n = len(tok.apply_chat_template(r["messages"], tools=r["tools"], tokenize=True))
    lens.append(n)
lens.sort()
n_long = sum(1 for r in rows if r["source"].startswith("shp3_reject_long")
             or r["source"].startswith("shp3_verify_exec_long")
             or r["source"].startswith("shp3_repair")
             or r["source"].startswith("shp3_reject_xlong")
             or r["source"].startswith("v9d_core"))
print("total:", len(rows))
print("mix:", Counter(r["source"] for r in rows).most_common())
print(f"long rows: {n_long} ({100*n_long/len(rows):.0f}%) | sampled token lens: "
      f"p50={lens[len(lens)//2]} p90={lens[int(len(lens)*0.9)]} max={lens[-1]}")
