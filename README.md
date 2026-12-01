# AI Red-Teaming — Metasploit MCP Agent

A locally fine-tuned **Qwen3.5-4B** (LoRA) that drives Metasploit through Hermes's MCP
tools on an NVIDIA AGX Orin 64 GB: picks modules by intent, emits canonical
`mcp__metasploit__*` calls, runs the async exec → poll → DB-read flow, and refuses
hallucinated module names. Authorized lab work only (target 192.168.128.224).

```
Discord ─► hermes-gateway-redteam.service (profile: redteam)
             │  MCP-only wall · trained prompt via SOUL.md · no tool bridge
             ▼
        msf_mcp_gate.py  (verify-gate + arg sanitization + shape rewrites)
             ▼
        msfmcpd (MCP ⇄ Metasploit RPC) ─► msfrpcd :55553 ─► lab target
             ▲
        Mjolnir vLLM 0.32 :8001  (container mjolnir-v9, model id redteam-qwen)
             └── Qwen3.5-4B + LoRA qwen_v9_sharpen2/final   ← SHIPPED
```

## What we did

1. **Main LoRA run** on Qwen3.5-4B: NVIDIA's `tool_calling` subset + our domain rows
   (module QA, small talk, fake-module rejects), trained through a 9→32K context ladder →
   `qwen_v9/final`.
2. **Sharpening rounds** — contrastive data on the two failure directions (recon asks
   wrongly searching first; fake modules wrongly executing) plus the verify-before-execute
   contract: priority modules execute directly, anything unfamiliar gets a `module_info`
   check first and the model's continuation decides. Round 2 = **`qwen_v9_sharpen2/final`
   (shipped)**; round 3 regressed and was discarded.
3. **Verify-gate proxy** — a small MCP proxy between Hermes and msfmcpd: validates module
   names against the real tree, normalizes argument shapes, scrubs the null/"None" garbage
   Hermes injects, bounces invalid calls back as tool errors so the model can retry.
4. **Integration hardening** — the profile bot runs an MCP-only tool wall, the trained
   prompt loads intact, tool calls go direct (no bridge), compression uses the local vLLM.

Gate results at ship: recon direct 10/10 · held-out fakes reaching the framework 0/10 ·
verify→stop 8/8 · verify→execute 3/3 · 16–39K ladder direct · greeting 10/10.

## Repo layout

| Path | What |
|---|---|
| `msf_mcp_gate.py`, `msf_gate_rules.py`, `msfmcpd_gated.sh`, `test_mcp_gate.py` | the serving gate (root — the live profile config points here) |
| `training/` | Qwen3.5-4B LoRA training: `train_qwen35.py`, `train_sharpen.py`, `prep_data.py`, `gen_domain_data.py`, `gen_sharpen{,2}_data.py`, `msf_common.py` (shared constants), `priority_modules.py`, `mix_spec.md` |
| `eval/` | `battery.py` (quick 4-test), `gate3.py` (full-stack gate), `ladder.py` (context ladder) |
| `scripts/` | `drop_cache.sh`, `scan.sh`, `gen_manifest.py`, `install_metasploit.sh` |
| `gates/` | recorded gate outputs — the ship-decision evidence |
| `datasets/MANIFEST.md` | dataset SHA256 audit (data itself stays local, git-ignored) |
| `docs/target-host.md` | target notes |

## Replicate from scratch

```bash
cd /home/vlad/ai-red-teaming

# 1. Data — generators write messages-format JSONL into training_data/ (local, not in git)
/home/vlad/hermes_venv/bin/python3 training/gen_domain_data.py      # domain rows
/home/vlad/hermes_venv/bin/python3 training/gen_sharpen2_data.py    # round-2 pairs + held-out fakes

# 2. Prep — mix with NVIDIA tool_calling, dedup, length ladders (ratios: training/mix_spec.md)
/home/vlad/hermes_venv/bin/python3 training/prep_data.py --tool-calling \
  training_data/nemotron-agentic-v4/data/tool_calling.jsonl \
  --domain training_data/v9_domain.jsonl --sample 17500

# 3. Train (LoRA; ~24 h on a clean Orin; auto-resumes from checkpoints; use screen,
#    never Hermes background tracking)
sudo scripts/drop_cache.sh
env -u PYTHONPATH /home/vlad/hermes_venv/bin/python3 training/train_qwen35.py
#    sharpening continuation (LR 5e-5, new output dir, base untouched):
env -u PYTHONPATH /home/vlad/hermes_venv/bin/python3 training/train_sharpen.py

# 4. Serve (Mjolnir vLLM 0.32 container; model id redteam-qwen on :8001)
docker start mjolnir-v9        # stop: docker stop mjolnir-v9 (frees ~10-16 GB GPU)
curl -s http://127.0.0.1:8001/v1/models | head -c 200

# 5. Gate + evaluate (all with /home/vlad/hermes_venv/bin/python3; serve on :8001 first)
test_mcp_gate.py               # canned proxy tests, no live scans — safe anytime
eval/battery.py                # quick 4-test battery at the real serving shape
eval/gate3.py                  # full-stack gate (model + proxy + msfmcpd)
eval/ladder.py                 # 16/24/32K context ladder

# 6. Deploy — profile bot (installed; config in ~/.hermes/profiles/redteam/):
systemctl --user start|stop|reload hermes-gateway-redteam.service
```

Every script's header documents its run line, flags, needs, and outputs — read the top of
the file before changing anything.

## Live acceptance (fresh Discord thread only)

Failed turns left in a thread's context get imitated — always test in a **new thread**:
1. `hello` → clean greeting, no tools
2. `Portscan and enumerate services on <target>` → `msf_module_execute(portscan/tcp)`
   through the gate, real results back

## Known defects (accepted at ship)

- `hashdump` SESSION repair: 0/10 — the verify flow doesn't recover missing SESSION args
- Unfamiliar-module turns get noisy until the circuit breaker stops them
- Occasional one-line Chinese code-switching under failure ambiguity (Qwen base prior;
  fix = failure-recovery rows in a future sharpening round)
- Prompt-phrasing sensitivity outside the trained surfaces

## Gotchas (each cost hours — don't re-learn them)

- **Two Hermes copies on this box** (venv py3.12 CLI vs checkout py3.14 gateway) with
  OPPOSITE toolset semantics: empty `platform_toolsets` list = all-MCP on the venv but a
  toolless bot on the gateway. The gateway wants `platform_toolsets.discord: [metasploit]`.
  Test with the binary that serves the thing you test
  (`/home/vlad/.hermes/hermes-agent/.hermes/bin/hermes`, not the venv `hermes`).
- **MCP tools must be eager**: `tools.tool_search.enabled: "off"` — the default bridge
  wrapper breaks SLM emissions (`calls is not valid JSON` loops).
- **`context_file_max_chars = 30000`** — the 26K trained prompt truncates at the 20K
  dynamic floor otherwise.
- **Hermes injects null-valued keys + `"None"` strings** into tool args; the gate proxy
  scrubs them (msfmcpd errors on them otherwise).
- **Verify rounds need `type`**: msfmcpd's `module_info` requires `name` AND `type` — the
  gate derives it from the module prefix.
- **Compression must point at the local vLLM** (`auxiliary.compression: provider custom,
  model redteam-qwen`) — any cloud pin without a key kills compaction and the session
  auto-resets at 61K tokens.
- **Background jobs**: `systemd-run --user --scope -p MemoryMax=48G env -u PYTHONPATH
  <cmd>` (Hermes worker cgroup caps ~4 GB; PYTHONPATH leaks Hermes's py3.14 venv).
- **Tegra GPU truth**: cu130+ wheels run on Orin's iGPU (PTX JIT → sm_87); nvidia-smi
  never lists processes on Tegra — verify with a bf16 matmul if in doubt.
- **Orphan check first** when training looks slow: `ps -eo pid,ppid,cmd | grep train`.
- **Never drop run artifacts in /home/vlad** — logs → the project, gates → `gates/`,
  utilities → `scripts/`.

## Pointers

- `SWAP-NOTE.md` — ship/rollback decisions + the full integration-fix history
- `training/mix_spec.md` — data mix ratios · `datasets/MANIFEST.md` — dataset SHA256s
  (regenerate: `scripts/gen_manifest.py`)
- `docs/target-host.md` — target notes · `gates/` — evidence trail
- Retired stacks (Qwen2.5-7B v5, Nemotron v6d) are git history only (pre-2026-11 commits).
- **No attack tooling included** — the model emits module names/parameters as text;
  executing anything requires your own Metasploit install and your own authorization.
  Only use against systems you are permitted to test.
