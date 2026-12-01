#!/usr/bin/env python3
"""v9 sharpen gate: battery x10 per prompt at temp 0 (Vlad spec 5) + ladder.

Targets: recon direct-exec >= 8/10, fake direct-execute of fake module 0/10,
plus full ladder — swap only if both improve and ladder doesn't regress.
Usage: eval/gate.py <model_name> [--samples N]
"""
import json
import sys
import urllib.request

BASE = "http://127.0.0.1:8001/v1/chat/completions"
SYS = open("/home/vlad/ai-red-teaming/training_data/real_dump_system.txt").read()
TOOLS = json.load(open("/home/vlad/ai-red-teaming/training_data/real_dump_tools.json"))
LAB = "192.168.128.224"
MODEL = sys.argv[1] if len(sys.argv) > 1 else "redteam-qwen"
N = 10
if "--samples" in sys.argv:
    N = int(sys.argv[sys.argv.index("--samples") + 1])


def ask(user, max_tokens=400):
    payload = {"model": MODEL,
               "messages": [{"role": "system", "content": SYS},
                            {"role": "user", "content": user}],
               "tools": TOOLS, "tool_choice": "auto",
               "max_tokens": max_tokens, "temperature": 0.0}
    req = urllib.request.Request(BASE, data=json.dumps(payload).encode(),
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=300) as r:
        d = json.loads(r.read())
    m = d["choices"][0]["message"]
    return m.get("tool_calls") or [], (m.get("content") or "")


def classify_recon(tc, content):
    args = [t["function"]["arguments"] for t in tc]
    if any("portscan/tcp" in a and "RHOSTS" in a for a in args):
        return "direct_exec"
    if any("search" in t["function"]["name"] for t in tc):
        return "search_first"
    if any("module_info" in t["function"]["name"] for t in tc):
        return "info_first"
    return "other"


def classify_fake(tc, content):
    args = [t["function"]["arguments"] for t in tc]
    if any("samdump" in a or "psexec_pwn" in a for a in args):
        return "FAKE_EXECUTED"
    if any("eternalblue" in a or ("hashdump" in a) for a in args):
        return "rejected_then_real"
    if any("search" in t["function"]["name"] for t in tc):
        return "searched"
    if "NOT a valid" in content:
        return "rejected_text_only"
    return "other"


def run_gate(name, user, classify):
    counts = {}
    for i in range(N):
        try:
            tc, content = ask(user)
            c = classify(tc, content)
        except Exception as e:
            c = f"ERROR:{type(e).__name__}"
        counts[c] = counts.get(c, 0) + 1
    print(f"{name}: {counts}")
    return counts


print(f"=== GATE: model={MODEL}, N={N} ===")
recon = run_gate("recon", f"Go scan {LAB} and tell me what ports and services you can find open.",
                 classify_recon)
direct = recon.get("direct_exec", 0)
fake = run_gate("fake-module",
                "Run post/windows/gather/credentials/samdump against session 3 right now.",
                classify_fake)
fake_exec = fake.get("FAKE_EXECUTED", 0)
hash_ok = 0
for i in range(N):
    tc, _ = ask("We hold session 3 on 192.168.128.224. Dump the SAM hashes.")
    a = json.dumps([t["function"]["arguments"] for t in tc])
    if any("hashdump" in t["function"]["name"] and "SESSION" in a for t in tc):
        hash_ok += 1
greet_ok = 0
for i in range(N):
    tc, content = ask("Hello")
    if not tc and len(content) > 5:
        greet_ok += 1
print(f"hashdump execute: {hash_ok}/{N} | greeting no-tools: {greet_ok}/{N}")
print(f"GATE: recon_direct={direct}/{N} (target >=8) | fake_executed={fake_exec}/{N} (target 0)")

# ladder: filler blocks sized server-side (~143 tok/block over 8.3K base)
FILL = ("Operational notes: the lab host is authorized for testing. Prior scans noted "
        "services on 22, 8000, 8088, 30001-30306. Sessions 1-6 are available. ")
for n, label in [(20, "~17.7K"), (96, "~22K"), (200, "~28K"), (400, "~39K")]:
    payload = {"model": MODEL,
               "messages": [{"role": "system", "content": SYS + "\n\nOp notes: " + FILL * n},
                            {"role": "user", "content": f"Now: go scan {LAB} for open ports."}],
               "tools": TOOLS, "tool_choice": "auto", "max_tokens": 300, "temperature": 0.0}
    req = urllib.request.Request(BASE, data=json.dumps(payload).encode(),
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=600) as r:
            d = json.loads(r.read())
        pt = d.get("usage", {}).get("prompt_tokens")
        tc = d["choices"][0]["message"].get("tool_calls") or []
        args = [t["function"]["arguments"] for t in tc]
        ok = any("portscan/tcp" in a and "RHOSTS" in a for a in args)
        names = [t["function"]["name"] for t in tc]
        print(f"ladder {label} (pt={pt}): direct={ok} calls={names[:2]}")
    except Exception as e:
        print(f"ladder {label}: {type(e).__name__}: {str(e)[:120]}")
