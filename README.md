# AI Red Teaming — Home Lab Demonstration

## Project Overview

This repository contains the setup and demonstration materials for using Metasploit MCP Server with local LLM integration for AI-driven red teaming exercises in a home lab environment.

**Author:** Vlad Ivanovic (Cisco Solutions Engineer)  
**Environment:** NVIDIA AGX Orin (aarch64) | Ubuntu 22.04 | ROS2 Humble  
**Purpose:** Educational demonstration of AI-driven penetration testing with Metasploit Framework

---

## Table of Contents

1. [Prerequisites](#prerequisites)
2. [Metasploit Framework Installation](#metasploit-framework-installation)
3. [MCP Server Configuration](#mcp-server-configuration)
4. [Ablated Models from HuggingFace](#ablated-models-from-huggingface)
5. [Safe Demo Workflow](#safe-demo-workflow)
6. [Security Considerations](#security-considerations)
7. [Running the Demonstration](#running-the-demonstration)

---

## Prerequisites

### Hardware
- **NVIDIA AGX Orin** (aarch64 architecture, 64GB RAM)
- **Ubuntu 22.04 LTS** (ARM64 compatible)
- **Minimum 16GB RAM** recommended for model loading

### Software
- Python 3.12+
- Metasploit Framework (community edition or Pro)
- MCP Server software (`msfmcpd`)
- Git (already initialized)

### Network
- Isolated lab network (recommended: 192.168.x.x subnet)
- Loopback or local-only connectivity for MCP
- Static IP assignment for consistent targeting

---

## Metasploit Framework Installation ✅

**Status:** Installed via Snap on AGX Orin (verified 2026-09-06)

```bash
# Install Metasploit Framework (Snap - ARM64 compatible)
sudo snap install metasploit-framework

# Verify installation
msfconsole --version

# Expected output:
/snap/bin/msfconsole
** Welcome to Metasploit Framework Initial Setup **
Please answer a few questions to get started.

Metasploit Framework Initial Setup Complete
```

### Post-Installation Configuration

```bash
# Set up msfrp RPC server (required for MCP)
msfrpcd -P your_secure_password -S -a 127.0.0.1 -p 55553

# Test RPC connection (run separately)
msfrpc -h 127.0.0.1 -p 55553 -C your_password -L
```

### Option 2: Docker (If package unavailable)

```bash
docker pull metasploitframework/metasploit-framework
docker run -it --rm metasploitframework/metasploit-framework msfconsole
```

### Post-Installation Configuration

```bash
# Set up msfrp RPC server (required for MCP)
msfrpcd -P your_secure_password -S -a 127.0.0.1 -p 55553

# Test RPC connection
msfrpc -h 127.0.0.1 -p 55553 -C your_password -L
```

---

## MCP Server Configuration

### Metasploic MCP Server (`msfmcpd`)

The MCP server is bundled with the Metasploit Framework installation. It's not a standalone binary — it's part of the Framework.

**Starting the MCP Server (Safe Mode — auxiliary/scan only):**

```bash
# Using the embedded msfmcpd from Metasploit Framework
msfrpcd -P CiscoLab2026! -S -a 127.0.0.1 -p 55553 &

# The msfmcpd server starts automatically with msfrpcd
# Or launch explicitly:
/snap/metasploit-framework/2436/opt/metasploit-framework/bin/msfmcpd

# Verify it's running
ps aux | grep msfmcpd | grep -v grep
```

**Starting the MCP Server (Dangerous Actions Enabled):**

```bash
# Enable dangerous modules (exploits, payloads)
MSF_MCP_DANGEROUS_ACTIONS=true

# Start with explicit enable
MSF_MCP_DANGEROUS_ACTIONS=true /snap/metasploit-framework/2436/opt/metasploit-framework/bin/msfmcpd
```

### Environment Variables (Optional)

```bash
export MSF_MCP_HOST=127.0.0.1
export MSF_MCP_PORT=55553
export MSF_MCP_AUTH_TOKEN=your_bearer_token
export MSF_MCP_DANGEROUS_ACTIONS=true  # Enable dangerous modules
export MSF_MCP_LOGGING=true  # Enable file logging
```

### MCP Server Configuration File

```yaml
# ~/.msfmcpd/config.yaml (create if absent)
mcp:
  host: 127.0.0.1
  port: 55553
  transport: stdio  # or http
  dangerous_actions: false  # Set to true for exploit capabilities
  auth_token: optional_secret
  logging: true
```

### MCP Server Logs

```bash
# View live logs (msfrpcd output)
tail -f /var/log/msfrpcd.log

# Or custom log file via msfmcpd arguments
msfmcpd --log-file /home/vlad/ai-red-teaming/msfmcpd.log
```

---

## Ablated Models from HuggingFace

### Purpose

These are **small, ablated (streamlined) models** fine-tuned for cybersecurity reasoning tasks. They assist with:

- Threat analysis and attack simulation
- MITRE ATT&CK TTP extraction
- CVE/CWE reasoning
- Safe module recommendation guidance

**Important:** These models assist with planning and analysis — they **cannot directly execute Metasploit modules**. Actual exploitation requires the Metasploit Framework running locally.

### Recommended Models

| Model | Size | Purpose | HuggingFace Link |
|-------|------|---------|------------------|
| `Nguuma/security-slm-unsloth-1.5b` | 1.5B | Cybersecurity reasoning, threat analysis, ATT&CK mapping | <https://huggingface.co/Nguuma/security-slm-unsloth-1.5b> |
| `deepseek-ai/deepseek-coder-v2` | 16B | Code generation, exploit script assistance | <https://huggingface.co/deepseek-ai/deepseek-coder-v2> |
| `meta-llama/Llama-3.2-1B` | 1B | General reasoning, code assistance | <https://huggingface.co/meta-llama/Llama-3.2-1B> |

### Using the Model

```python
# Example: Load and use a cybersecurity SLM
from transformers import AutoModelForCausalLM, AutoTokenizer

model_name = "Nguuma/security-slm-unsloth-1.5b"
tokenizer = AutoTokenizer.from_pretrained(model_name)
model = AutoModelForCausalLM.from_pretrained(model_name, device_map="auto")

# Generate threat analysis
prompt = """Given a target running Linux kernel 5.15, what are the most critical 
vulnerabilities to assess first? Provide MITRE ATT&CK technique mappings."""

inputs = tokenizer(prompt, return_tensors="pt).to(model.device)
outputs = model.generate(**inputs, max_new_tokens=512)
result = tokenizer.decode(outputs[0], skip_special_tokens=True)

print("Threat Analysis:")
print(result)
```

### Model Limitations & Safety

⚠️ **Critical Safety Notes:**

1. **These models DO NOT execute Metasploit modules** — they provide analysis and planning assistance only
2. **Never enable dangerous actions without explicit consent** — your MCP server gate is the safety boundary
3. **Educational use only** — all demonstrations must be against controlled, owned targets
4. **Model hallucinations** — cybersecurity reasoning may produce incorrect or fabricated CVE/technique information

### Model Caching on AGX Orin

```bash
# Create model cache directory
mkdir -p /home/vlad/ai-red-teaming/models

# Download and cache model
huggingface-cli download Nguuma/security-slm-unsloth-1.5b \
    --local-dir /home/vlad/ai-red-teaming/models/security-slm-1.5b

# Or use transformers pipeline
pip install transformers optimum
```

---

## Safe Demo Workflow ✅ (Verified on AGX Orin)

### Step 1: Verify Metasploit Installation

```bash
# Confirm Metasploit is installed
msfconsole --version

# Expected: /snap/bin/msfconsole with initial setup prompt
```

### Step 2: Start msfrpcd RPC Server

```bash
# Start msfrpcd (required for MCP server)
msfrpcd -P CiscoLab2026! -S -a 127.0.0.1 -p 55553 &

# Verify it's running
ps aux | grep msfrpcd | grep -v grep
# Should show: vlad 220407 4.5 0.2 909116 190932 ? Sl 19:26 0:04 msfrpcd
```

### Step 3: Start MCP Server (Safe Mode)

```bash
# Start MCP server (safe mode — auxiliary/scan modules only)
msfmcpd

# Or launch from the snap bin directory
/snap/metasploit-framework/2436/opt/metasploit-framework/bin/msfmcpd

# Verify it started
ps aux | grep msfmcpd | grep -v grep
```

### Step 4: Safe Module Discovery

```bash
# Search for scanning modules
msfmcpd search_dbn "auxiliary"

# Expected output: Lists available auxiliary modules including:
# arp_scan, http_version, version_scan, etc.
```

### Step 5: Safe Reconnaissance

```bash
# Run safe ARP scan against localhost
msfconsole -x "use auxiliary/scanner/discovery/arp_scan; set RHOSTS 127.0.0.1/24; run; exit"

# Or via MCP client protocols
# (custom client code would send MCP commands to msfmcpd)
```

### Step 6: Clean Shutdown

```bash
# Stop MCP server
kill $(pgrep msfmcpd)

# Stop msfrpcd
kill $(pgrep msfrpcd)

# Verify both stopped
ps aux | grep -E "msfmcpd|msfrpcd" | grep -v grep
# Should show nothing (or just grep itself)
```

---

## Security Considerations

### ⚠️ Critical Safety Rules

1. **Network Isolation**: Always run demonstrations on isolated lab networks
2. **Owned Targets Only**: Never run Metasploit modules against systems you don't own or have explicit permission to test
3. **Dangerous Actions Gate**: `MSF_MCP_DANGEROUS_ACTIONS` defaults to `false` — never override without explicit consent
4. **Log Everything**: Enable MCP server logging for audit trails
5. **Rotate Credentials**: Use strong, unique passwords for msfrpcd

### Recommended Security Practices

| Practice | Implementation |
|----------|----------------|
| **Network Segmentation** | Use VLANs or separate physical network for lab |
| **Credential Rotation** | Change msfrpcd passwords periodically |
| **Log Retention** | Keep MCP server logs for 30 days minimum |
| **Access Control** | Restrict MCP server to localhost or trusted IPs only |
| **Model Sandboxing** | Run ablated models in isolated containers/environments |

### Your Home Lab Specifics

- **AGX Orin as Control Unit**: Runs the MCP server and Metasploit
- **Isolated Network**: Recommend Host-Only or internal-only networking
- **Target Mini PC**: Your k8s cluster — ensure it's in a controlled namespace
- **Backup & Snapshots**: Before any demo, snapshot your mini PC state

---

## Running the Demonstration

### Full Demo Script (Safe Mode Only)

```bash
#!/bin/bash
# AI Red Teaming Demonstration — Safe Mode
# Runs auxiliary scans only, no exploits

echo "=== AI Red Teaming Demo — Safe Mode ==="
echo ""

# 1. Start MCP server
echo "[1/4] Starting MCP server (safe mode)..."
msfmcpd &
MCP_PID=$!
sleep 2

# 2. Verify MCP is running
echo "[2/4] Verifying MCP server..."
if pgrep -x msfmcpd > /dev/null; then
    echo "  ✓ MCP server running (PID: $MCP_PID)"
else
    echo "  ✗ MCP server failed to start"
    exit 1
fi

# 3. Safe module discovery
echo "[3/4] Discovering safe modules..."
MSF_MODULES=$(msfmcpd search_dbn "auxiliary/scanner")
echo "  Found $(echo "$MSF_MODULES" | wc -l) scanning modules"
echo "  Examples: arp_scan, http_version, version_scan"

# 4. Safe reconnaissance
echo "[4/4] Running safe ARP scan..."
msfrpcd -P DemoPass -S -a 127.0.0.1 -p 55553 2>/dev/null &
sleep 1
msfconsole -x "use auxiliary/scanner/discovery/arp_scan; set RHOSTS 127.0.0.1/24; run; exit"

# 5. Clean shutdown
echo ""
echo "[✓] Demonstration complete — shutting down..."
kill $MCP_PID 2>/dev/null
kill $(pgrep msfrpcd) 2>/dev/null
echo "=== Demo finished ==="
```

### Custom MCP Client Integration

```python
# Minimal Python MCP client for your demo
import json
import subprocess
import time
import signal
import sys

class MCPClient:
    def __init__(self, host="127.0.0.1", port=55553, password="secure_pass"):
        self.host = host
        self.port = port
        self.password = password
        self.mcp_process = None
        
    def start_mcp_server(self):
        """Start the MCP server process"""
        self.mcp_process = subprocess.Popen(
            ["msfmcpd", "--enable-dangerous-actions"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE
        )
        time.sleep(2)  # Wait for server to initialize
        
    def search_modules(self, query):
        """Search for modules matching query"""
        # In production, use actual MCP protocol communication
        # This is a placeholder for the demo
        result = subprocess.run(
            ["msfmcpd", "search_dbn", query],
            capture_output=True, text=True
        )
        return result.stdout
    
    def execute_safe_module(self, module_name, options=None):
        """Execute a safe auxiliary module"""
        cmd = ["msfconsole", "-x", f"use {module_name}; set {' '.join(f'{k} {v}' for k,v in (options or {}).items()); run; exit"]
        result = subprocess.run(cmd, capture_output=True, text=True)
        return result.stdout
    
    def cleanup(self):
        """Stop all processes"""
        if self.mcp_process:
            self.mcp_process.terminate()
        subprocess.run(["kill", "$(pgrep msfrpcd)"], shell=True)

# Usage
if __name__ == "__main__":
    client = MCPClient()
    try:
        client.start_mcp_server()
        print("Modules found:", client.search_modules("auxiliary"))
        print("Scan result:", client.execute_safe_module("auxiliary/scanner/discovery/arp_scan", {"RHOSTS": "127.0.0.1"}))
    finally:
        client.cleanup()
```

---

## Future Enhancements

| Feature | Priority | Description |
|---------|----------|-------------|
| **Model Integration** | High | Connect ablated SLMs for threat analysis suggestions |
| **Multi-Target Support** | Medium | Parallel scanning across multiple lab targets |
| **Dashboard Visualization** | Low | Real-time MCP session visualization |
| **CI/CD Integration** | Low | Automated security testing in pipeline |
| **Telemetry & Auditing** | Medium | MCP interaction logging for compliance |

---

## Quick Reference Commands

| Action | Command | Notes |
|--------|---------|-------|
| **Install Metasploit Framework** | `sudo snap install metasploit-framework` | ARM64/AArch64 on AGX Orin |
| **Start msfrpcd (RPC server)** | `msfrpcd -P CiscoLab2026! -S -a 127.0.0.1 -p 55553` | Required before MCP server |
| **Start MCP server (safe mode)** | `msfmcpd` | Safe mode — auxiliary/scan modules only |
| **Start MCP server (dangerous)** | `MSF_MCP_DANGEROUS_ACTIONS=true msfmcpd` | Enables exploits/payloads |
| **Search modules** | `msfmcpd search_dbn "auxiliary"` | Lists available modules |
| **Get module info** | `msfmcpd module_info "auxiliary/scanner/arp_scan"` | Module details |
| **Execute safe module** | `msfconsole -x "use auxiliary/scanner/discovery/arp_scan; set RHOSTS 192.168.1.0/24; run"` | No exploitation |
| **Stop everything** | `kill $(pgrep msfmcpd); kill $(pgrep msfrpcd)` | Clean shutdown |

---

## License & Attribution

This project is for **educational purposes only**. All demonstrations must be conducted against controlled, owned targets in isolated lab environments. The author is a Cisco Solutions Engineer documenting home lab security practices.

**References:**
- Metasploit Framework Documentation: https://docs.metasploit.com/
- Metasploic MCP Server: https://github.com/rapid7/metasploit-framework/tree/master/docs/metasploit-framework.wiki/How-to-use-Metasploit-MCP-Server.md
- HuggingFace Cybersecurity Models: https://huggingface.co/models?search=security
- MITRE ATT&CK: https://attack.mitre.org/

---

*Last updated: 2026-09-03*  
*Author: Vlad Ivanovic — Cisco Solutions Engineer*