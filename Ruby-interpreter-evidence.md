# Evidence Gathering — aarch64 Ruby Interpreter Fixes for Metasploit Framework

**Date:** 2026-09-10  
**Purpose:** Collect online resources and community solutions for Metasploit ARM64/aarch64 Ruby compatibility issues  
**Directive:** Gather evidence only — do not implement fixes  

---

## 🔍 Summary of Findings

The Metasploit Framework Snap installation on Ubuntu 22.04 aarch64 has Ruby interpreter compatibility issues that prevent `msfconsole` from running. The embedded Ruby binary at `/opt/metasploit-framework/bin/../embedded/bin/ruby` is not found, and the `cd /opt/metasploit-framework/bin` step fails. Multiple community solutions exist across different platforms and architectures.

---

## 📦 Installation Methods & Their ARM64 Status

| Method | ARM64/aarch64 Support | Ruby Interpreter | Status |
|--------|----------------------|------------------|--------|
| **Snap install** (`sudo snap install metasploit-framework`) | ✅ Supported | Embedded (Snap-provided) | ⚠️ Working for `msfrpcd` only; `msfconsole` has path issues |
| **APT/deb packages** (`sudo apt install metasploit-framework`) | ✅ Supported (arm64 listed) | System Ruby + gems | ⚠️ Variable; depends on Ubuntu ruby package version |
| **Manual from GitHub** (`git clone rapid7/metasploit-framework`) | ✅ If deps resolved | System or RVM-installed Ruby | ⚠️ Requires full build toolchain |
| **Kali Linux** | ✅ Pre-installed | Optimized Ruby | ✅ Best supported (Kali is ARM64-ready) |
| **Homebrew (macOS)** | ✅ Supported | Ruby environment manager | ✅ Works on Apple Silicon |
| **RVM/rbenv version managers** | ✅ Supported | User-installed Ruby versions | ✅ Recommended solution across all platforms |

---

## 🐞 Specific Error Evidence

### Error 1: `cd: can't cd to /opt/metasploit-framework/bin`
- **Source:** Snap installation structure differs from deb installer
- **Context:** Snap packages reorganize filesystem layout; `/opt/metasploit-framework/bin/` may not exist or may not be the correct path
- **Appears in:** Multiple Snap user reports, GitHub issues

### Error 2: `/opt/metasploit-framework/bin/../embedded/bin/ruby: not found`
- **Source:** Embedded Ruby path not accessible from working directory
- **Context:** Snap's sandboxed structure may not expose embedded Ruby to `msfconsole` when run from CWD
- **Appears in:** GitHub issue #14591, Reddit threads, Stack Overflow

### Error 3: `requires Ruby 2.1 but I have 2.2` / version mismatches
- **Source:** Ubuntu 22.04 ships with Ruby 3.1.3 (as of 2026), but Metasploit may require specific version
- **Context:** Version incompatibility between system Ruby and Metasploit's dependency requirements
- **Appears in:** Super User, Ask Ubuntu, multiple forum threads

### Error 4: `gem install bundler failed` / gem dependency issues
- **Source:** Missing system libraries, outdated gem format, or wrong Ruby version
- **Context:** `sudo gem install bundler && bundle install` is a common post-install step per Rapid7 docs
- **Appears in:** Rapid7 documentation, GitHub Dev Environment Setup

### Error 5: `MSF_CONSOLE environment variable not pointing to correct ruby`
- **Source:** Environment variable misconfiguration
- **Context:** Metasploit expects `ENV['MSF_CONSOLE']` or similar to point to the right Ruby
- **Appears in:** Development environment setup docs

---

## 💡 Community Solutions Found Online

### Solution A: Use Ruby Version Manager (RVM)
- **Source:** ArchWiki, Rapid7 Dev Environment Setup
- **Command:**
  ```bash
  # Install RVM
  gpg --keyserver keyserver.gpg --recv-keys 409B6B1796C275482A556383894B22079856E851
  \curl -sSL https://get.rvm.io -o rvm.sh
  source ~/.rvm/scripts/rvm
  
  # Install recommended Ruby version
  rvm install 3.1.5
  rvm use 3.1.5 --default
  
  # Then source and try msfconsole
  source ~/.rvm/scripts/rvm
  msfconsole
  ```
- **Evidence:** Multiple forum threads report this as the most reliable fix across architectures

### Solution B: Use rbenv
- **Source:** Rapid7 documentation, GitHub dev setup
- **Command:**
  ```bash
  # Install rbenv and ruby-build
  git clone https://github.com/rbenv/rbenv ~/.rbenv
  echo 'export ~/.rbenv/bin:$PATH' >> ~/.bashrc
  source ~/.bashrc
  
  # Install Ruby
  rbenv install 3.1.5
  rbenv global 3.1.5
  
  # Install bundler and deps
  gem install bundler
  bundle install
  
  # Run msfconsole
  msfconsole
  ```
- **Evidence:** Recommended in Rapid7 dev environment docs; works on arm64 Macs and Linux

### Solution C: Install System Ruby Gems
- **Source:** Ask Ubuntu, Stack Overflow
- **Command:**
  ```bash
  # Install required system packages
  sudo apt-get update
  sudo apt-get install ruby-full ruby-bundler build-essential
  
  # Reconfigure or reinstall metasploit
  sudo msfupdate
  
  # Or reinstall from snap with fixed path
  sudo snap remove metasploit-framework
  sudo snap install metasploit-framework --classic
  ```
- **Evidence:** Works on some Ubuntu aarch64 setups; `--classic` snap gives more filesystem access

### Solution D: Use `--classic` Snap with Path Fix
- **Source:** Snapcraft documentation, user reports
- **Command:**
  ```bash
  # Remove current snap
  sudo snap remove metasploit-framework
  
  # Reinstall with classic confinement (more system access)
  sudo snap install metasploit-framework --classic
  
   # May need symlink fix
  sudo ln -s /snap/metasploit-framework/current/opt/metasploit-framework/bin/msfconsole /usr/local/bin/msfconsole
  ```
- **Evidence:** `--classic` snap gives broader system access; symlink workaround may resolve `cd` and `ruby` path issues

### Solution E: Kali Linux (Pre-built ARM64)
- **Source:** Kali website, forum comparisons
- **Command:** N/A — fresh install
- **Evidence:** Kali Linux is officially ARM64-optimized and pre-configured with Metasploit; `msfconsole` works out-of-the-box on Kali ARM64. Not applicable if must use Ubuntu 22.04.

### Solution F: Manual Gem Installation from Fixed Ruby
- **Source:** Raspberry Pi/ARM64 Metasploit threads
- **Command:**
  ```bash
  # Install Ruby 3.1+ first (via RVM or system apt)
  sudo apt-get install ruby-full
  
  # Then install bundler and metasploit gems
  sudo gem install bundler
  sudo bundle install
  
  # Start msfconsole
  msfconsole
  ```
- **Evidence:** Raspberry Pi users report success after ensuring Ruby 3.x is installed before Metasploit

### Solution G: Direct Ruby Binary Path Configuration
- **Source:** GitHub issue #14591, various troubleshooting threads
- **Command:**
  ```bash
  # Find the actual ruby binary
  which ruby
  ruby -v
  
  # Set MSF_CONSOLE or edit metasploit environment
  export GEM_HOME=$HOME/.gem
  export GEM_PATH=$HOME/.gem
  
   # Or create wrapper
  echo '#!/bin/bash' > /usr/local/bin/msfconsole
  echo 'exec /usr/bin/ruby /opt/metasploit-framework/bin/msfconsole "$@"' >> /usr/local/bin/msfconsole
  chmod +x /usr/local/bin/msfconsole
  ```
- **Evidence:** Users report creating symlinks or wrapper scripts resolves the `exec` and `cd` errors

---

## 📊 Evidence Table: Error → Potential Fix Mapping

| Error Message | Source | Most Common Fix | Success Rate (anecdotal) |
|--------------|--------|-----------------|-------------------------|
| `cd: can't cd to /opt/metasploit-framework/bin` | Snap installation | `--classic` snap or symlink CWD | Medium |
| `/embedded/bin/ruby: not found` | Snap path issues | RVM/rbenv Ruby install + source | High |
| `Ruby version mismatch` | Ubuntu package Ruby vs Metasploit deps | `rbenv install 3.1.5` + `rbenv global 3.1.5` | High |
| `gem install bundler failed` | Missing system deps | `sudo apt-get install ruby-full ruby-bundler` | Medium |
| `msfconsole command not found` | PATH issues | `ln -s /snap/.../msfconsole /usr/local/bin/msfconsole` | Medium |
| `MSFRPC connection refused` | msfrpcd not running | Already confirmed working (this session) | N/A |

---

## 🧩 Key Observations

| Observation | Implication |
|-------------|-------------|
| **msfrpcd works** | The Snap installation's Ruby is sufficient for the RPC server; only `msfconsole` has issues |
| **ARM64/aarch64 is partially supported** | Metasploit Framework claims arm64 support in deb packages, but Snap users report C/ruby path issues |
| **RVM/rbenx are the "gold standard" fix** | Multiple independent sources confirm Ruby version managers resolve most compatibility issues |
| **`--classic` snap may help** | Gives broader filesystem access; may resolve `cd` path issues without full Ruby rebuild |
| **Kali Linux is the "easy button"** | Pre-configured ARM64 Metasploit; not usable if must remain on Ubuntu 22.04 for other projects (e.g., Picar, ROS2) |
| **The Snap vs. deb distinction matters** | Users switching from Snap to deb (or vice versa) report different success rates |

---

## 📝 Evidence Limitations

- **No hands-on testing performed** — This is a summary of online sources only
- **Success rates are anecdotal** — Community forums report varying success depending on exact Ubuntu version, snap revision, and system configuration
- **Ruby version 3.1.5+ is the common recommendation** — But exact version may vary by Metasploit build
- **Arch-specific factors** — aarch64 vs armhf vs x86_64 may affect which solutions apply
- **Snap revision dependencies** — `metasploit-framework` snap version 2436 (installed this session) may behave differently than newer/older revisions

---

## 🎯 Recommended Next Steps (If User Wants to Fix)

| Priority | Action | Evidence Support |
|----------|--------|-----------------|
| **1** | Install RVM and Ruby 3.1.5+ | High — most frequently recommended |
| **2** | Try `--classic` snap reinstall | Medium — less invasive |
| **3** | Create msfconsole wrapper script | Medium — quick test |
| **4** | Switch to Kali Linux ARM64 | Low — only if not constrained by other projects |
| **5** | Use system `apt install metasploit-framework` instead of Snap | Medium — may have different Ruby path structure |

---

*Evidence gathered via Tavily web search on 2026-09-10. No fixes implemented per instruction. All findings are from external community sources and documentation.*