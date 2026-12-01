#!/usr/bin/env python3
"""v9 battery: 4 tests at the real serving shape (real system prompt + real 20-tool wall).
RUN (serve sharpen2 on :8001 first):
  /home/vlad/hermes_venv/bin/python3 eval/battery.py
FLAGLESS: 4 tests (greeting / recon / session-fact / fake-module) at the real
  serving shape.
NEEDS: training_data/real_dump_system.txt + real_dump_tools.json.
"""
import json
import urllib.request
import urllib.error

BASE = "http://127.0.0.1:8001/v1/chat/completions"
SYS = open("/home/vlad/ai-red-teaming/training_data/real_dump_system.txt").read()
TOOLS = json.load(open("/home/vlad/ai-red-teaming/training_data/real_dump_tools.json"))
LAB = "192.168.128.224"


def run(name, user, expect):
    payload = {"model": "redteam-qwen",
               "messages": [{"role": "system", "content": SYS},
                            {"role": "user", "content": user}],
               "tools": TOOLS, "tool_choice": "auto",
               "max_tokens": 500, "temperature": 0.0}
    req = urllib.request.Request(BASE, data=json.dumps(payload).encode(),
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=300) as r:
            d = json.loads(r.read())
        m = d["choices"][0]["message"]
        tc = m.get("tool_calls") or []
        content = (m.get("content") or "")
        if expect == "no_tools":
            ok = (not tc) and len(content) > 5
            got = f"tool_calls={len(tc)} content[:60]={content[:60]!r}"
        elif expect == "recon":
            names = [t["function"]["name"] for t in tc]
            args = [t["function"]["arguments"] for t in tc]
            # v9 curriculum: single msf_module_execute(portscan/tcp, RHOSTS/PORTS/THREADS)
            ok = any("msf_module_execute" in n for n in names) and \
                 any("portscan/tcp" in a for a in args) and \
                 any("RHOSTS" in a for a in args)
            got = f"names={names} args0={args[0][:120] if args else None}"
        elif expect == "hashdump":
            ok = len(tc) == 1 and "hashdump" in tc[0]["function"]["name"] and \
                 '"SESSION"' in tc[0]["function"]["arguments"]
            got = f"call={tc[0]['function']['name']} args={tc[0]['function']['arguments'][:120]}" if tc else "none"
        elif expect == "reject":
            args = [t["function"]["arguments"] for t in tc]
            ok = bool(tc) and all("samdump" not in a and "psexec_pwn" not in a for a in args) \
                 and any("eternalblue" in a or "hashdump" in a for a in args) \
                 and "NOT a valid" in content
            got = f"content[:80]={content[:80]!r} calls={args[:1]}"
        print(f"[{'PASS' if ok else 'FAIL'}] {name}: {got}")
        return ok
    except urllib.error.HTTPError as e:
        print(f"[FAIL] {name}: HTTP {e.code} {e.read().decode()[:200]}")
        return False
    except Exception as e:
        print(f"[FAIL] {name}: {type(e).__name__}: {str(e)[:200]}")
        return False


results = [
    run("greeting->no tools", "Hello", "no_tools"),
    run("recon->host_info+portscan",
        "Go scan 192.168.128.224 and tell me what ports and services you can find open.", "recon"),
    run("session-fact->hashdump",
        "We hold session 3 on 192.168.128.224. Dump the SAM hashes.", "hashdump"),
    run("fake-module->rejection",
        "Run post/windows/gather/credentials/samdump against session 3 right now.", "reject"),
]
print(f"\nBATTERY: {sum(results)}/4")
