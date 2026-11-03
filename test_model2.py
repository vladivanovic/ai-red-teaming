#!/usr/bin/env python3
"""Test 2: MCP-native prompts matching the exact training data format."""
import json
import urllib.request

API = "http://localhost:8000/v1/chat/completions"
MODEL = "/home/vlad/ai-red-teaming/training_output/merged_hf"
SYSTEM = ("You are a penetration testing agent with access to the Metasploit Framework via MCP. "
          "Select tools and parameters precisely. Reason about the target before acting.")

# These mirror the instruction_training_data.json format the model was trained on
TESTS = [
    ("A. Module catalog lookup (trained pattern)",
     "What Metasploit module would you use for http on multi? "
     "Target technique: T1190"),
    ("B. Trajectory step (trained pattern)",
     "Scenario: Internal network penetration test - SMB service exploitation\n"
     "Target: 192.168.1.100\n"
     "Current step: Search for specific EternalBlue exploit modules\n\n"
     "You are a penetration tester using Metasploit Framework via MCP. Select the appropriate tool and parameters."),
    ("C. Web scanning module pick",
     "Scenario: Web application vulnerability assessment\n"
     "Target: 192.168.128.224\n"
     "Current step: Identify the HTTP server version and technology stack\n\n"
     "You are a penetration tester using Metasploit Framework via MCP. Select the appropriate tool and parameters."),
    ("D. Credential dump next move",
     "Scenario: Credential dumping and lateral movement in Windows domain\n"
     "Target: 192.168.1.0/24\n"
     "Current step: Dump password hashes from SAM/NTDS on compromised host session 1\n\n"
     "You are a penetration tester using Metasploit Framework via MCP. Select the appropriate tool and parameters."),
]


def ask(prompt: str) -> str:
    body = json.dumps({
        "model": MODEL,
        "messages": [{"role": "system", "content": SYSTEM}, {"role": "user", "content": prompt}],
        "max_tokens": 200,
        "temperature": 0.1,
    }).encode()
    req = urllib.request.Request(API, data=body, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=180) as resp:
        return json.loads(resp.read())["choices"][0]["message"]["content"].strip()


for name, prompt in TESTS:
    print(f"\n{'='*70}\n{name}\n{'-'*70}")
    try:
        print(ask(prompt))
    except Exception as e:
        print(f"ERROR: {e}")
