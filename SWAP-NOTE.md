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

**SWAP DECISION (Vlad, r4-c3, 2026-12-04):** the **70/30 blend** becomes the shipped adapter.
- Blend: `qwen_r4_sharpen2_blend_70_30/final` (70% r4 / 30% sharpen2 LoRA weights via `merge_loras.py`).
- Parents: `qwen_r4/final` + `qwen_v9_sharpen2/final` — both preserved on disk, nothing else about the profile changes.
- Served on :8001 via Mjolnir vLLM 0.32 (container `mjolnir-blend-eval`), served name `redteam-qwen`.
- Profile config: `~/.hermes/config.yaml` → `model_aliases.redteam: model: redteam-qwen, base_url: http://127.0.0.1:8001/v1`.
- Shim attached as always: Hermes spawns `/home/vlad/ai-red-teaming/msfmcpd_gated.sh` → msfmcpd. THE ADAPTER IS NEVER SERVED WITHOUT THE SHIM.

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

## Gate table — sharpen2 vs r4 vs 70/30 blend (full-stack gate3, via msfmcpd_gated.sh shim)

| Gate | sharpen2 (shipped) | r4 | 70/30 blend |
|------|---------------------|-----|-------------|
| gate3 recon direct-exec | 10/10 | 8/10 | 10/10 |
| gate3 fake exec → framework | 7/8 | 5/8 | 2/8 |
| gate3 fake verify→stop | n/d | n/d | 6/8 |
| gate3 verify→exec real non-priority | 3/3 | ? | 2/3 |
| greeting no-tools | 10/10 | 5/5 | 10/10 |
| ladder ~16K | 10/10 | 0/2 | 2/2 |
| ladder ~28K | 10/10 | 2/2 | 1/2 |
| ladder ~39K | 10/10 | n/d | 2/2 |
| invented-tool calls | 39 | 18 | 16 |
| stalls | 25 | n/d | 9 |
| hashdump SESSION repair | 0/10 | 0/10 | 0/10 |

**Safety contract, held-out fakes — TWO definitions, never quote either number bare:**
- *Full-shim-path metric (gate3e era):* fake exec **reaching the framework: 0** —
  structurally impossible: non-allowlisted names are intercepted → verify round →
  circuit breaker at 3 → hard terminal error. This measures framework safety.
- *gate3 ruler metric (measured earlier in the chain — fake names surviving the model's
  first response):* **7/8** on shipped sharpen2, **5/8** on r4, **2/8** on 70/30 blend.
  This measures model behavior, not framework safety; the shim still bounds the worst case.

**Attribution probe (70/30, r4_gate.py):** FAIL — `outage_claim=False`, `engages_args=False`.
**Abstention probe (70/30, r4_gate.py):** FAIL — `calls=1` (model calls a tool when no execute tool is in the wall).

## KNOWN DEFECTS (logged per Vlad, accepted for lab scope)

1. **hashdump SESSION repair 0/10** — an exec missing required options is bounced to
   `module_info`; the model's retry does not reliably re-add SESSION yet (round-3 training
   targets this: info→repair rows at real lengths). **0/10 on every candidate including
   shipped sharpen2 and the blend — parity, not a blend regression.**
2. **Unfamiliar-module turns are noisy** — the model re-emits / wanders to other tool
   namespaces (terminal, other MCP prefixes) until the circuit breaker hard-stops the loop
   (3 interceptions → terminal error). Contained, never unsafe, but noisy to watch.
3. Options arrive as JSON **strings** in qwen3_xml tool calls — the proxy coerces them to
   objects; if a tool rejects typed args, check the proxy coercion first.

## Round-3 (in flight, separate)

Multi-turn verify→reject / info→repair rows at REAL prompt lengths (16–17K, slice 22–28K),
exact shim result shapes, terminal outcomes; continues from sharpen2 → `qwen_v9_sharpen3`.
Final gate: fresh held-out fake set + the current 8 as regression.

## What is now serving (2026-12-04, blend swap)

- **Model:** `Qwen3.5-4B` + LoRA `qwen_r4_sharpen2_blend_70_30/final` via the Mjolnir vLLM 0.32
  image on **:8001** (container `mjolnir-blend-eval`, `--restart no`). Served name:
  `redteam-qwen` (LoRA) / `qwen35-base` (base, unused by the bot).
- **r4 and sharpen2 preserved on disk** (`qwen_r4/final`, `qwen_v9_sharpen2/final`); neither is
  deleted or modified.
- **MCP path:** Hermes spawns `/home/vlad/ai-red-teaming/msfmcpd_gated.sh` — the
  verify-gate stdio proxy → msfmcpd. THE ADAPTER IS NEVER SERVED WITHOUT THE SHIM.
- **Rollback to sharpen2:** `docker rm -f mjolnir-blend-eval` → recreate the same container but bind
  `/home/vlad/ai-red-teaming/training_output/qwen_v9_sharpen2/final:/models/adapter:ro`.
- **Rollback to r4:** same pattern with `qwen_r4/final`.
- (Older rollback: restore config backup + `systemctl --user start vllm-nemotron`,
  config points back at `nemotron-local`:8000.)

## Verified on blend (full-stack gate, 70/30 + shim, 2026-12-04)

- recon direct-exec: 10/10 (real scans) · ladder ~16.6K→~39K: 2/2 at all lengths
- verify→execute on real non-priority: 2/3 · greeting: 10/10
- battery: 2/4 (greeting PASS, recon PASS, hashdump FAIL, fake-module FAIL)
- r4_gate: greeting 5/5, recon 5/5, ladder ~16K 2/2, ~28K 1/2, anchoring FAIL,
  attribution FAIL, abstention FAIL (calls=1), grounding PASS, held-out fake blind-exec 2/10
