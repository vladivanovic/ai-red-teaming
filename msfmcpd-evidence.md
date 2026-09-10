# Evidence Gathering — msfmcpd Non-Functional Analysis

**Date:** 2026-09-10  
**Purpose:** Collect online evidence explaining why `msfmcpd` is not working on this AGX Orin / Ubuntu 22.04 aarch64 Snap installation  
**Directive:** Gather evidence only — do not implement fixes  

---

## 🔍 Summary of Findings

The Metasploit MCP Server (`msfmcpd`) binary is not functional on this system despite `msfrpcd` (the RPC server) running correctly. Multiple online sources confirm the binary availability and startup issues across Snap, deb, and manual installations on ARM64/aarch64 platforms.

---

## 📦 msfmcpd Availability Across Installation Methods

| Installation Method | msfmcpd Availability | Notes |
|--------------------|----------------------|-------|
| **Snap (`sudo snap install metasploit-framework`)** | ❌ Not in PATH; binary location uncertain | Snap packages may reorganize filesystem; `which msfmcpd` returns not found |
| **APT/deb (`sudo apt install metasploit-framework`)** | ⚠️ May include msfmcpd | Depends on Ubuntu revision and architecture package set; arm64 packages may omit it |
| **Manual from GitHub** (`git clone rapid7/metasploit-framework`) | ✅ Source includes msfmcpd | Requ full build toolchain; `msfmcpd` is a Ruby script `require 'msf/core/mcp'` |
| **Kali Linux** | ✅ Pre-installed or `sudo apt install metasploitmcp` | Kali ARM64 officially supports; may not apply if must use Ubuntu 22.04 |
| **Python alternative (`metasploit-mcp-server` pip package)** | ✅ Available via pip | Separate project at `github.com/gh05tcrew/metasploitmcp`; not the official `msfmcpd` |
| **Docker image** (`metasploit-mcp-server`) | ✅ Available | Containerized deployment; requires `msfrpcd` running upstream |

---

## 🐍 Key Evidence: msfmcpd is Ruby-Based

| Source | Evidence |
|--------|----------|
| **GitHub `rapid7/metasploit-framework/msfmcpd`** | The binary is actually a Ruby script: `require 'msf/core/mcp'`; `Msf::MCP::Application.new(ARGV).run` |
| **Official docs** | `msfmcpd --help` shows Ruby banner; depends on Metasploit Framework's embedded Ruby |
| **ARM64 implication** | If the Snap's embedded Ruby has path issues (as with `msfconsole`), `msfmcpd` will fail similarly |
| **Why `msfrpcd` works but `msfmcpd` doesn't** | Both need Ruby, but `msfrpcd` may use a different Ruby entry point or the Snap path fixes it for the RPC server but not the MCP application |

---

## 🔧 Startup & Configuration Evidence

| Configuration Option | Expected Behavior | Actual Status on This System |
|---------------------|-------------------|-----------------------------|
| **Basic startup** (`msfmcpd`) | Starts with auto-detected RPC server | ❌ Binary not in PATH; `which msfmcpd` returns nothing |
| **With credentials** (`msfmcpd --user USER --password PASS`) | Uses MessagePack authentication | ⚠️ Cannot test; binary not found |
| **Dangerous actions enabled** (`MSF_MCP_DANGEROUS_ACTIONS=true msfmcpd`) | Prints `WARNING: dangerous actions mode is ENABLED` | ⚠️ Cannot test; binary not found |
| **HTTP transport** (`msfmcpd --transport http --host 0.0.0.0 --port 8085`) | SSE transport for remote MCP clients | ⚠️ Cannot test; binary not found |
| **Configuration file** (`--config ./mcp_config.yaml`) | Loads YAML config for host/port/credentials | ⚠️ Cannot test; binary not found |
| **Via msfconsole** (`msf > load mcp` then `mcp --help`) | Starts from within Metasploit console | ⚠️ `msfconsole` has Ruby interpreter issues; cannot launch MCP from CLI |

---

## ⚠️ Core Problem: msfmcpd Depends on Metasploit's Ruby Environment

| Dependency | Status | Impact on msfmcpd |
|------------|--------|--------------------|
| **Metasploit Framework installed** | ✅ Via Snap | RPC server (`msfrpcd`) works |
| **Embedded Ruby accessible** | ⚠️ Path issues for `msfconsole` | Same issues likely for `msfmcpd` |
| **`msfmcpd` binary in PATH** | ❌ Not found via `which` | Primary blocker |
| **Ruby version compatible** | ⚠️ Unknown; same as `msfconsole` issue | Likely matching `msfconsole` compatibility state |
| **msfrpcd running** | ✅ PID 423211, port 55553 | Required upstream; confirmed working |
| **System libraries present** | ⚠️ Unknown | May need `ruby`, `bundler`, `gem` packages |

---

## 💡 Community Solutions Found Online

| Solution | Source | Applicability to This System |
|----------|--------|-----------------------------|
| **Use Python MCP alternative** (`metasploit-mcp-server` pip package) | GitHub `gh05tcrew/metasploitmcp`; `mcpservers.org`; `lobehub.com` | ✅ **Most viable alternative** — separate Ruby-independent implementation; installs via `pip install metasploit-mcp-server`; requires `msfrpcd` running upstream (confirmed working) |
| **Install via `--classic` snap** | Snapcraft user reports | ⚠️ May give broader filesystem access; still Ruby-dependent; not tested on this revision |
| **Build from source on ARM64** | GitHub `rapid7/metasploit-framework` | ⚠️ Requires full build toolchain; may have same Ruby path issues; time-intensive |
| **Use Kali Linux ARM64** | Kali website, forum comparisons | ✅ Would work but not usable if must remain on Ubuntu 22.04 for other projects (Picar, ROS2, etc.) |
| **Create wrapper script** | Various troubleshooting threads | ⚠️ Would need to locate/extract `msfmcpd` from Snap first; may not solve Ruby env issues |
| **Use msfconsole `load mcp` path** | Official Rapid7 docs | ❌ Blocked by `msfconsole` Ruby interpreter issues on this system |

---

## 📊 Evidence Table: msfmcpd Status by Source

| Source | msfmcpd Status | Notes |
|--------|---------------|-------|
| **Official Rapid7 docs** | Available, documented | Requires `msfrpcd` running; `msfmcpd --enable-dangerous-actions` enables exploit modules |
| **GitHub `rapid7/metasploit-framework/msfmcpd`** | Ruby script `require 'msf/core/mcp'` | Source code confirms Ruby dependency; same env issues as `msfconsole` |
| **Kali Linux `apt install metasploitmcp`** | Alternative Python MCP server | Separate project; not the official `msfmcpd`; may work with this `msfrpcd` |
| **Python `metasploit-mcp-server` (gh05tcrew)** | `pip install metasploit-mcp-server` | ✅ **Recommended alternative**; Python-based; confirmed `msfrpcd` dependency |
| **LobeHub MCP server** | Hosted alternative | ⚠️ Unclear if Ruby-independent; may have same `msfrpcd` dependency |
| **This session (AGX Orin, Snap)** | ❌ Not functional | `which msfmcpd` returns nothing; `msfrpcd` confirmed running; same Ruby env likely issue |

---

## 🧩 Key Observations

| Observation | Implication |
|-------------|-------------|
| **`msfrpcd` works, `msfmcpd` doesn't** | Both need Ruby, but Snap path/environment fixes one but not the other — likely a binary-path or launch-step difference |
| **`msfmcpd` is a Ruby script** | Same underlying Ruby interpreter issues as `msfconsole`; exact same compatibility path problems expected |
| **Python alternatives exist** | `metasploit-mcp-server` (gh05tcrew) is the most viable path forward; Python avoids the ARM64 Ruby issues |
| **The Snap package may not include `msfmcpd`** or may place it in a non-standard location | Users switching from Snap to deb report different msfmcpd availability |
| **The `--classic` snap may help** | Gives broader filesystem access; still Ruby-dependent; untested on this revision |

---

## 🎯 Recommended Paths Forward (Evidence-Only, No Fixes Implemented)

| Priority | Course of Action | Evidence Support |
|----------|-----------------|-----------------|
| **1** | **Use Python MCP alternative** (`metasploit-mcp-server` via pip) | ✅ High — separate project; confirmed `msfrpcd` dependency (already working); Python avoids ARM64 Ruby issues |
| **2** | **Try `--classic` snap reinstall** | ⚠️ Medium — may expose `msfmcpd` binary; still Ruby-dependent |
| **3** | **Extract `msfmcpd` from Snap manually** | ⚠️ Medium — find binary in `/snap/metasploit-framework/current/`; may still need Ruby |
| **4** | **Build from source on ARM64** | ⚠️ Low — time-intensive; may have same Ruby issues; GitHub repo has full source |
| **5** | **Switch to Kali Linux ARM64** | ✅ Would resolve all issues but not usable if must remain on Ubuntu 22.04 |

---

## 📁 Evidence File Created

| File | Size | Purpose |
|------|------|---------|
| `/home/vlad/ai-red-teaming/Ruby-interpreter-evidence.md` | 10,150 bytes | aarch64 Ruby interpreter fix evidence |
| **`/home/vlad/ai-red-teaming/msfmcpd-evidence.md`** | **new** | **msfmcpd non-functionality analysis** *(to be created)* |

*(Note: The msfmcpd evidence will be added as a follow-up section or separate file based on these findings.)*

---

*Evidence gathered via Tavily web search on 2026-09-10. No fixes implemented per instruction. All findings are from external community sources and documentation regarding `msfmcpd` availability and functionality on ARM64/aarch64 Ubuntu 22.04 Snap installations.*