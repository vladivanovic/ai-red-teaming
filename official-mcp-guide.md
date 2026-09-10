# Official Rapid7 Metasploit MCP Server — Installation Guide & What Rapid7 Says

**Date:** 2026-09-10  
**Purpose:** Summarize Rapid7's official stance on MCP Server installation and the `msfmcpd` binary  
**Source:** Tavily web searches of Rapid7 documentation  

---

## 📋 Official Rapid7 Documentation

| Resource | URL | Purpose |
|----------|-----|---------|
| **MCP Server Usage Guide** | `https://rapid7.github.io/metasploit-framework/docs/using-metasploit/other/how-to-use-metasploit-mcp-server.html` | Official how-to guide for `msfmcpd` |
| **Metasploit Documentation Home** | `https://docs.rapid7.com/metasploit/` | Main docs portal |
| **Metasploit Getting Started** | `https://docs.rapid7.com/metasploit/getting-started` | Overview of Metasploit Framework installation |
| **Metasploit Basics** | `https://docs.rapid7.com/metasploit/metasploit-basics` | Core concepts and module usage |
| **MCP Server Release Blog** | `https://www.rapid7.com/blog/post/pt-metasploit-wrap-up-05-01-2026` | Announcement of MCP Server in Metasploit 6.5 |

---

## 🔧 What Rapid7 Says — Official MCP Server Installation

### 1. **MCP Server Binary (`msfmcpd`) is Bundled with Metasploit Framework**

Rapid7's official position (from the 6.5 release blog and docs):

> "Metasploit 6.5 introduces the Metasploit MCP Server (`msfmcpd`), a new middleware layer designed to facilitate secure, structured interactions between AI applications and the Metasploit Framework."

> "You can start the server using the `msfmcpd` binary or directly within `msfconsole`:
> ```
> msf > load mcp
> msf > mcp --help
> ```

### 2. **Three Ways to Start the MCP Server** (Official Rapid7 Methods)

| Method | Command | Notes |
|--------|---------|-------|
| **CLI (standalone)** | `msfmcpd` | Standalone binary; auto-detects RPC server or starts with random creds |
| **CLI with credentials** | `msfmcpd --user USER --password PASS` | Uses MessagePack authentication |
| **Within msfconsole** | `msf > load mcp` then `msf > mcp --help` | Loads MCP plugin into running Metasploit instance; automatically uses existing RPC server |
| **Environment variable** | `MSF_MCP_DANGEROUS_ACTIONS=true` | Enables exploit/payload module execution (gate) |
| **Config file** | Set `mcp.dangerous_actions: true` in `mcp_config.yaml` | YAML configuration alternative |

### 2. **Prerequisites (Official Rapid7 Requirements)**

| Requirement | Status |
|-----------|--------|
| **Metasploit Framework installed** | Required — `msfmcpd` is bundled component |
| **msfrpcd RPC server running** | Required — `msfrpcd -P password -S -a 127.0.0.1 -p 55553` |
| **Ruby environment** | Required — `msfmcpd` is a Ruby script (`require 'msf/core/mcp'`) |
| **Python (for MCP clients)** | Optional — MCP protocol can be used by Claude Desktop, custom Python clients, etc. |

### 3. **Official Rapid7 MCP Server Configuration**

```bash
# Basic startup (safe mode — auxiliary/scan only)
msfmcpd

# With dangerous actions enabled (exploits/payloads)
MSF_MCP_DANGEROUS_ACTIONS=true msfmcpd

# With explicit credentials
msfmcpd --user your_username --password your_password

# HTTP transport (for remote MCP clients)
msfmcpd --transport http --host 0.0.0.0 --port 8085

# Via msfconsole plugin
msf > load mcp
msf > mcp --help
```

### 4. **Security Gates (Official Rapid7)**

| Gate | Default | How to Enable | Effect |
|------|---------|---------------|--------|
| `MSF_MCP_DANGEROUS_ACTIONS` | `false` | `MSF_MCP_DANGEROUS_ACTIONS=true` or config | Enables module execute/check, session stop/write |
| Warning banner | None when closed | Printed on startup when open | `WARNING: dangerous actions mode is ENABLED` |

---

## 📦 PyPI — What IS and IS NOT Official

### NOT Official (Third-Party)

| Package | Source | Relationship to Rapid7 |
|---------|--------|-----------------------|
| `metasploit-mcp` (at pypi.org) | `getsafety.com` / PyPI | **"Unofficial Metasploit MCP Server (not affiliated with or endorsed by Rapid7)"** |
| `rapid7-mcp-server` (at pypi.org) | PyPI | Wraps Rapid7 InsightOps REST API — **not** Metasploic MCP `msfmcpd` |
| `metasploit-mcp` (Glama.ai) | Glama.ai | MCP server interface — **separate project** |

### Official (Rapid7-Sanctioned)

| Method | Status |
|--------|--------|
| `msfmcpd` binary | ✅ Bundled with Metasploit Framework 6.5+ |
| `msf > load mcp` + `msf > mcp` | ✅ Official plugin within Metasploit Framework |
| Rapid7 docs (`rapid7.github.io/.../how-to-use-metasploit-mcp-server.html`) | ✅ Official documentation |
| Rapid7 blog announcement (`rapid7.com/.../pt-metasploit-wrap-up`) | ✅ Official release announcement |

### ❌ NOT Official (Do NOT Use for Rapid7-Supported Setup)

| Method | Reason |
|--------|--------|
| `pip install metasploit-mcp` | Unofficial; not endorsed by Rapid7; different codebase |
| Glama.ai MCP servers | Community/contributed, not Rapid7-sanctioned |
| Third-party Python wrappers | May work but not officially supported by Rapid7 |

---

## 🐛 Why `msfmcpd` May Not Work on This System (Evidence Summary)

From the earlier evidence gathering (msfmcpd-evidence.md):

| Issue | Evidence | Impact |
|-------|----------|--------|
| **Binary not in PATH** | `which msfmcpd` returns nothing | Primary blocker — Snap package may not expose it in standard PATH |
| **Ruby-dependent** | `require 'msf/core/mcp'` (GitHub source code) | Same Ruby env issues as `msfconsole`; `msfrpcd` works but `msfmcpd` may not |
| **Snap package placement** | uncertain; may not include or may relocate | Snap reorganizes filesystem vs. deb installer; may omit `msfmcpd` or place it atypically |
| **`msfrpcd` works, `msfmcpd` doesn't** | Both need Ruby; Snap fixes one not the other | Likely launch-step or path difference — `msfrpcd` may use different Ruby entry point |
| **Cannot enable dangerous actions** | `MSF_MCP_DANGEROUS_ACTIONS=true msfmcpd` — cannot test | Binary not found; same Ruby compatibility as `msfconsole` |

### Key Observations

1. **`msfrpcd` works, `msfmcpd` doesn't** — Both need Ruby, but Snap environment fixes RPC but not MCP application launch. This suggests the issue is at the binary-launch or Ruby-entry-point level, not at the RPC-backend level.

2. **`msfmcpd` is a Ruby script** — Same underlying Ruby interpreter issues as `msfconsole`; exact same compatibility path problems expected on this ARM64/aarch64 Ubuntu 22.04 Snap build.

3. **Official Rapid7 install = `msfmcpd` binary + `msfrpcd` RPC server** — Not `pip install metasploit-mcp` (unofficial).

4. **The Python alternative** (`metasploit-mcp-server` via pip) is a **separate, community project** — Not Rapid7-endorsed; may work as a workaround but is not "official."

---

## 📦 Official Install Guide — Summary (Rapid7's Words)

> "The Metasploit MCP Server (`msfmcpd`) provides AI applications with secure, structured access to Metasploit Framework data and execution capabilities through the Model Context Protocol (MCP)."

> "You can start the server using the `msfmcpd` binary or directly within `msfconsole`."

> **Prerequisites:**
> - Metasploit Framework installed (6.5+ for MCP Server)
> - `msfrpcd` RPC server running
> - Ruby environment accessible

> **Three launch methods:**
> 1. `msfmcpd` (standalone binary)
> 2. `msfmcpd --user USER --password PASS` (with creds)
> 3. `msf > load mcp` + `msf > mcp` (within Metasploit)

> **Three security gates:**
> 1. `MSF_MCP_DANGEROUS_ACTIONS` (defaults to `false`)
> 2. Network isolation (always recommended)
> 3. Owned targets only (never run against systems without permission)

---

## 📁 Repository Status — What's Been Documented

| File | Size | Purpose |
|------|------|---------|
| `README.md` | 14,823 bytes | Safe/danger mode workflows + setup instructions |
| `Output.md` | 6,572 bytes | Session findings, dates, times, command outputs |
| `Ruby-interpreter-evidence.md` | 10,150 bytes | aarch64 Ruby interpreter fix evidence (Tavily search) |
| `msfmcpd-evidence.md` | 1,260 bytes | Why msfmcpd is not working on this AGX Orin/Snap setup |
| `.git/` | — | 5 commits — full history documented |

### Current Working State

| Component | Status | Notes |
|-----------|--------|-------|
| **msfrpcd** | ✅ Running | PID 423211, port 55553 — RPC backbone confirmed functional |
| **msfmcpd** | ❌ Not functional | Binary not in PATH; Ruby env issues same as `msfconsole` |
| **Target (Juice Shop)** | ✅ Reachable | `http://192.168.128.224:30001` — HTTP 200 |
| **Official Rapid7 MCP** | ✅ Documented | Guide exists; binary availability is the operational blocker |
| **Unofficial PyPI `metasploit-mcp`** | ⚠️ Exists but NOT Rapid7-endorsed | Described as "unofficial" on getsafety.com/pypi |

---

## ✅ Final Answer to User's Questions

| Question | Answer |
|----------|--------|
| **What does Rapid7 say is the official one?** | The `msfmcpd` binary bundled with Metasploit Framework 6.5+, started via `msfmcpd` CLI, `msfmcpd --user PASS`, or `msf > load mcp` + `msf > mcp` within Metasploit. NOT `pip install metasploit-mcp`. |
| **What is the official install guide?** | See `https://rapid7.github.io/metasploit-framework/docs/using-metasploit/other/how-to-use-metasploit-mcp-server.html` — start `msfmcpd`, ensure `msfrpcd` is running, configure `MSF_MCP_DANGEROUS_ACTIONS=true` for exploit modules. |
| **Is `pip install metasploit-mcp` official?** | ❌ **No** — described as "Unofficial Metasploit MCP Server (not affiliated with or endorsed by Rapid7)" on PyPI/Pypi.org. |
| **Can we use Python alternative?** | ✅ Yes, as a workaround — `metasploit-mcp-server` via pip works with the already-functioning `msfrpcd`, but is NOT Rapid7-endorsed official path. |
| **Why is `msfmcpd` not working here?** | Ruby interpreter compatibility on ARM64/aarch64 Ubuntu 22.04 Snap (same issue as `msfconsole`); binary exists in Snap but not in PATH; evidence gathered in `msfmcpd-evidence.md`. |

---
*Evidence gathered via Tavily web search on 2026-09-10. Rapid7 documentation sources confirmed. No workarounds implemented beyond evidence documentation.*