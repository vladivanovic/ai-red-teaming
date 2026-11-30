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
native toolsets were present). Mechanism (corrected twice — the two Hermes copies disagree):

- `platform_toolsets.discord: ['metasploit']` — the GATEWAY (checkout
  ~/.hermes/hermes-agent, its own venv + py3.14) resolver merges an explicitly named MCP
  server: `['metasploit'] → {homeassistant, metasploit}`, zero native toolsets. The Nov-12
  #38798 silent-drop of server names is FIXED in the updated checkout (verified through the
  gateway's own loader, 2026-11-30 15:16).
- The VENV resolver (hermes_venv py3.12 — used by `hermes -p redteam chat` one-shots) treats
  `[]` as merge-all-MCP and silently drops server names (#38798) — the OPPOSITE semantics.
  An explicitly saved EMPTY list on the checkout = ZERO toolsets, no MCP merge (#82010),
  i.e. a toolless bot. Do not use `[]` here.
- One-shot CLI tests run on the "cli" platform: platform_toolsets.discord does not bind
  them — a one-shot's full wall is expected and proves nothing about the Discord wall.

Also fixed the same day: `context_file_max_chars = 30000` (the 26,282-char trained SOUL
was truncated at the 20K dynamic floor), and the prompt-injection guard's SOUL block
(`known_c2_framework` hit) loads-with-warning on the checkout code (user_authored) but
BLOCKS unconditionally in the venv copy — behavior-true one-shots must run via
/home/vlad/.hermes/hermes-agent/.hermes/bin/hermes, not the venv hermes.

**TOOL-SEARCH BRIDGE (2026-11-30 16:47):** the checkout defers ALL MCP tools behind the
tool_search/tool_describe/tool_call bridge by default (an MCP tool is always
deferral-eligible). The trained pattern is DIRECT mcp__ tool calls — the bridge's
`tool_call(calls=[...])` JSON-string wrapper is off-distribution and the SLM's emissions
break there (`tool_call 'calls' is not valid JSON` loops). Fixed with
`tools.tool_search.enabled: "off"` in the profile config — pass-through, all tools eager
(44 schemas materialized at warm-up vs 19 bridged). The gate proxy also null-scrubs
arguments on every call now (Hermes injects schema-default nulls; msfmcpd Internal-errors
on them — commit 33309c2).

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
