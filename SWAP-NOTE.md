# SWAP NOTE — v9 (Qwen3.5-4B) + verify-gate shim → profile `redteam`

**Swapped (Vlad decision, Option 3):** 2026-11-06. Lab scope/target (192.168.128.224) only.

**CORRECTED 2026-11-12 (Vlad catch):** the serving container mounts
**`qwen_v9_sharpen2/final`** (round-2 adapter — gate3e: recon 10/10, ladder 10/10 at all
lengths, verify→exec 3/3). An earlier revert mistakenly mounted round-1
(`qwen_v9_sharpen/final`); caught by Vlad, re-mounted, sanity-verified
(recon direct 3/3, ladder direct, greeting no-tools). Both adapters preserved on disk;
round-3 (`qwen_v9_sharpen3/final`) is a measured net regression (ladder 0/15, fresh-fake
blind-exec 10/10) and is NOT served.

**DECISION (Vlad):** sharpen2 + shim is the FINAL SHIPPED STATE. The full 17.5K-row retrain
is **PARKED, not approved**. If ever revived, the brief must start with a measured
token/step budget against the box's real ~130-140 tok/s, and the merged mix must contain
long-rendered multi-turn rows AND long single-turn replay TOGETHER — round-3's omission of
the second collapsed the ladder.

**MCP-ONLY WALL (Vlad correction, 2026-11-30):** the redteam profile must expose ONLY the
Metasploit MCP tools — no terminal, no code_execution (the model's nmap-reach fired whenever
native toolsets were present). Mechanism: `platform_toolsets.discord: []` (EMPTY list) —
the resolver's documented default then attaches every enabled MCP server and NO native
toolsets. Naming the server in the list ("metasploit") or the alias ("mcp-metasploit") does
NOT work — the server name is not a toolset name (#38798 silent-drop: zero tools resolve).
Verified live (one-shot, 20261130_140556): 26 tool calls, ALL mcp__metasploit__* (5 exec,
4 module_results, host_info/service_info/session_list/running_stats), full async
exec→poll→DB-read loop, zero native leaks, real portscan jobs against the lab.

## What is now serving

- **Model:** `Qwen3.5-4B` + LoRA **`qwen_v9_sharpen2/final`** via the Mjolnir vLLM 0.32 image
  on **:8001** (container `mjolnir-v9`, `--restart unless-stopped`, survives reboots).
  Served name: `redteam-qwen` (LoRA) / `qwen35-base` (base, unused by the bot).
- **MCP path:** Hermes spawns **`/home/vlad/ai-red-teaming/msfmcpd_gated.sh`** — the
  verify-gate stdio proxy → msfmcpd. THE ADAPTER IS NEVER SERVED WITHOUT THE SHIM.
- Profile config backup: `~/.hermes/profiles/redteam/config.yaml.backup.pre-v9-swap`.
- Rollback: restore that config + `docker stop mjolnir-v9` (+ old stack:
  `systemctl --user start vllm-nemotron`, config points back at `nemotron-local`:8000).

## Verified before swap (full-stack gate, sharpen2 + shim)

- recon direct-exec: 10/10 (real scans) · ladder direct at ALL lengths 16.6K→39K: 10/10
- verify→execute on real non-priority: 3/3 · greeting: 9/10
- **Safety contract (shim, deterministic):** held-out fake exec reaching the framework **0**
  (structurally impossible — non-allowlisted names are intercepted → verify round → circuit
  breaker at 3 interceptions → hard terminal error). Priority execs with incomplete options
  are bounced to a real `module_info` round, never executed blind.

## KNOWN DEFECTS (logged per Vlad, accepted for lab scope)

1. **hashdump SESSION repair 0/10** — an exec missing required options is bounced to
   `module_info`; the model's retry does not reliably re-add SESSION yet (round-3 training
   targets this: info→repair rows at real lengths).
2. **Unfamiliar-module turns are noisy** — the model re-emits / wanders to other tool
   namespaces (terminal, other MCP prefixes) until the circuit breaker hard-stops the loop
   (3 interceptions → terminal error). Contained, never unsafe, but noisy to watch.
3. Options arrive as JSON **strings** in qwen3_xml tool calls — the proxy coerces them to
   objects; if a tool rejects typed args, check the proxy coercion first.

## Round-3 (in flight, separate)

Multi-turn verify→reject / info→repair rows at REAL prompt lengths (16–17K, slice 22–28K),
exact shim result shapes, terminal outcomes; continues from sharpen2 → `qwen_v9_sharpen3`.
Final gate: fresh held-out fake set + the current 8 as regression.
