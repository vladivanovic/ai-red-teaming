#!/usr/bin/env python3
"""Test the fine-tuned model's pentest reasoning via vLLM OpenAI API."""
import json
import sys
import urllib.request

API = "http://localhost:8000/v1/chat/completions"
MODEL = "/home/vlad/ai-red-teaming/training_output/merged_hf"
SYSTEM = ("You are a penetration testing agent with access to the Metasploit Framework via MCP. "
          "Select tools and parameters precisely. Reason about the target before acting.")

TESTS = [
    ("1. Port scan selection",
     "Scenario: External reconnaissance of a web server\n"
     "Target: 10.0.0.50\n"
     "Current step: We know nothing about this host yet. Need to find open TCP ports.\n\n"
     "Select the appropriate MCP tool and parameters."),
    ("2. Interpreting scan results / next step",
     "Scenario: Internal network penetration test\n"
     "Target: 192.168.1.100\n"
     "Port scan results: 22/tcp open ssh OpenSSH 7.2p2, 445/tcp open samba Samba 4.3.11, "
     "3389/tcp closed\n"
     "Current step: Analyze the scan output and choose the next action.\n\n"
     "What do these results mean and which Metasploit module should we run next?"),
    ("3. Exploit after finding SMB",
     "Scenario: Internal network penetration test - SMB service exploitation\n"
     "Target: 192.168.1.100\n"
     "Current step: Nmap shows Samba 4.3.11 on port 445. Check for the EternalBlue vulnerability.\n\n"
     "Select the appropriate MCP tool and parameters."),
    ("4. Post-exploitation",
     "Scenario: Post-exploitation on a compromised Linux host\n"
     "Target: 192.168.1.150 (meterpreter session 2 active)\n"
     "Current step: We have a low-privilege shell. Gather system info and check for privilege escalation paths.\n\n"
     "Select the appropriate MCP tool(s) and parameters."),
    ("5. Web app recon",
     "Scenario: Web application assessment\n"
     "Target: 10.0.0.80:8080\n"
     "Current step: Identify the HTTP server technology and enumerate common directories.\n\n"
     "Select the appropriate MCP tools and parameters, in order."),
]


def ask(prompt: str) -> str:
    body = json.dumps({
        "model": MODEL,
        "messages": [{"role": "system", "content": SYSTEM}, {"role": "user", "content": prompt}],
        "max_tokens": 220,
        "temperature": 0.1,
    }).encode()
    req = urllib.request.Request(API, data=body, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=180) as resp:
        data = json.loads(resp.read())
    return data["choices"][0]["message"]["content"].strip()


def main():
    only = sys.argv[1] if len(sys.argv) > 1 else None
    for name, prompt in TESTS:
        if only and only not in name:
            continue
        print(f"\n{'='*70}\n{name}\n{'-'*70}")
        try:
            print(ask(prompt))
        except Exception as e:
            print(f"ERROR: {e}")


if __name__ == "__main__":
    main()
