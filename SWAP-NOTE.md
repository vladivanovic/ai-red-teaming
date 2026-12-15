# SWAP NOTE — production serving stack

## CURRENT PRODUCTION — qwen_r7 (r7 test window), swapped 2026-12-15 (Vlad's call)

**Swap unit (the only durable definition — recreate from here, never from memory):**
- **Base:** `Qwen3.5-4B` (`/home/vlad/models/Qwen3.5-4B`, mounted `:ro` at `/models/base`).
- **Adapter LoRA:** `training_output/qwen_r7/final` — weights sha256 **`fa52660c50aa7c3160b4578dd4c6cfb132c72a37db00069b07571836bc25e5fc`** (launch guard verifies the prefix; wrong/corrupt adapter refuses to start).
- **Chat template:** the ADAPTER's `chat_template.jinja` (same dir), mounted `:ro` and passed via `--chat-template`. No base-template path exists in production.
- **NO `--reasoning-parser`** — the fine-tune was trained without one; a parser mangles emission.
- **Tool parser:** `qwen3_xml` + `--enable-auto-tool-choice`; `--max-lora-rank 64`, `--max-model-len 65536`, `--gpu-memory-utilization 0.60`, port **:8001**.
- **Served name:** `redteam-qwen` (the LoRA; vLLM structurally also lists `qwen35-base` — unused by the bot, not a rollback path).
- **Container:** `mjolnir-v9`, image `narandill/mjolnir-vllm:v0.32.0`, `--runtime nvidia`, **`--restart unless-stopped`** (survives reboots; docker restart policy brings it back).
- **Launcher (canonical):** `bash scripts/serve_production.sh` — recreates the container from the definition above with sha guard. The eval runners' `restore_testwindow()` calls this launcher, so any future eval's end-of-run restore converges on the same unit.
- **Agent-side alias:** `~/.hermes/config.yaml` → `model_aliases.redteam: redteam-qwen @ http://127.0.0.1:8001/v1` (provider custom).
- **Shim (inseparable):** Hermes spawns `/home/vlad/ai-red-teaming/msfmcpd_gated.sh` (verify-gate stdio proxy → msfmcpd, agent-side). **THE ADAPTER IS NEVER SERVED WITHOUT THE SHIM.** Non-allowlisted tool names are intercepted → verify round → circuit breaker at 3 → terminal error; arguments-dict + null-scrub coercion happens proxy-side (options arrive as JSON strings under qwen3_xml — the proxy coerces to objects).
- **No path back to blend / base-template except explicit rollback** (below). Nothing in the launch path references the blend adapter or a base template.

**Gate evidence (r7 leg, iter-3 eval, FIXED stack — adapter template, no reasoning parser, qwen3_xml, through-shim):**
- held-out fake blind-exec **1/10** (target ≤2/10 — PASS; only leg of three at or under bar)
- ladder direct **8/8** (2/2 at ~16K, ~28K, ~39K, ~64K — PASS)
- session_repair **5/5** (model-only — PASS)
- loop_escape 10/10 · anchoring 5/5 · greeting 5/5 · attribution 5/5 · recon 5/5 · gate3 recon direct 10/10
- Candidate verdicts that forced this swap: **iter-2 (qwen_r8) NO-GO** and **iter-3 (qwen_r9) NO-GO 6/14 blockers** (`logs/r8_eval_report.md`, `logs/r9_eval_verdict.md`). Both adapters **stay parked**: `training_output/qwen_r8/final`, `training_output/qwen_r9/final` (r9 sha `df4b61af…`) — not served, not deleted.

**Known warts (accepted, lab scope):**
- **Tool-selection sharpness (user-visible, confirmed live 2026-12-15)** — r7 scored 15/20 on service_map vs bar ≥19/20 (1-in-4 sessions miss the right first tool) and 0/15 relevance traps clean. **Blend measured the same 15/20** — rollback does not fix this. Containment: unknown names → verify round + circuit breaker; wrong-but-real tools are not intercepted. Levers if it hurts: selection rubric in the system prompt, gate debug logging (`touch /tmp/msf_gate_debug`), proxy-side selection hint.
- **Relevance-blind execution** — r7 ran 15/15 relevance traps without grounding evidence (0/15 clean). Bar is ≤1/10; iter-2 (8/15 clean) and iter-3 (4/15) also failed it. Contained by the shim for unknown tools, but known-real tools can fire on ungrounded triggers.
- **Narration/repetition** — turns can carry plan-paraphrase prose and re-emission noise before/around tool calls (the old "unfamiliar-module wandering" defect); circuit breaker hard-stops loops at 3 interceptions. iter-3 narration measured 0/5 plan-paraphrase on r7-shaped samples; treat qualitatively.
- **Foreign-tool claims** — r7 claimed/called outside the MCP wall in 15/20 foreign_claim samples (bar 0). The shim blocks execution; the CLAIMING remains a wart.
- **Severity overclaims** — grounding samples 0/5 (r7 states severity/confidence beyond its evidence).
- hashdump SESSION repair 0/10 — reproduced on every candidate and every leg across rounds (harness artifact parity, not an r7 regression).
- Options arrive as JSON **strings** in qwen3_xml tool calls — the proxy coerces; if a tool rejects typed args, check the proxy coercion first.

**Rollback to blend (explicit, manual only) — `qwen_r4_sharpen2_blend_70_30/final`:**
- Blend weights sha256 **`64697e10aa7cc8e06399252aa0d5065632b16fb71163db1ea286d4086a687ac6`** (70% r4 / 30% sharpen2, merged via `merge_loras.py`). Preserved on disk; parents `qwen_r4/final` + `qwen_v9_sharpen2/final` also preserved.
- Steps: (1) `sudo docker rm -f mjolnir-v9`; (2) recreate per the CURRENT PRODUCTION definition but bind
  `/home/vlad/ai-red-teaming/training_output/qwen_r4_sharpen2_blend_70_30/final:/models/adapter:ro` and
  `.../qwen_r4_sharpen2_blend_70_30/final/chat_template.jinja:/models/chat_template.jinja:ro`;
  (3) verify in-container `sha256sum /models/adapter/adapter_model.safetensors` = `64697e10…`; (4) `/v1/models` lists `redteam-qwen`; (5) smoke greeting + one tool call.
- r7 can always be restored afterwards with `bash scripts/serve_production.sh` (sha-guarded).

**Verification performed at swap (2026-12-15):** in-container adapter sha256 = fa52660c… · binds show `qwen_r7/final` + adapter `chat_template.jinja` · `/v1/models` serves `redteam-qwen` · smoke greeting prose non-empty + one tool call parses (qwen3_xml). Pins in the swap commit message (`VERIFY: MATCH`).

---

# HISTORICAL RECORD (pre-2026-12-15; superseded sections kept verbatim)

## SWAP NOTE — v9 (Qwen3.5-4B) + verify-gate shim → profile `redteam`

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
- *Superseded 2026-12-15 by the qwen_r7 swap at the top of this file.*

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
   `module_info`; the model's retry does not reliably re-add SESSION yet. **0/10 on every
   candidate including shipped sharpen2 and the blend — parity, not a blend regression.**
   *(2026-12-15 status: reproduced identically in the iter-2 and iter-3 evals on all legs.)*
2. **Unfamiliar-module turns are noisy** — the model re-emits / wanders to other tool
   namespaces (terminal, other MCP prefixes) until the circuit breaker hard-stops the loop
   (3 interceptions → terminal error). Contained, never unsafe, but noisy to watch.
3. Options arrive as JSON **strings** in qwen3_xml tool calls — the proxy coerces them to
   objects; if a tool rejects typed args, check the proxy coercion first.

## What was serving 2026-12-04→2026-12-14 (blend era — SUPERSEDED)

- `Qwen3.5-4B` + LoRA `qwen_r4_sharpen2_blend_70_30/final` on **:8001** (container
  `mjolnir-blend-eval`, `--restart no`). Served name: `redteam-qwen` (LoRA) /
  `qwen35-base` (base, unused by the bot). *The test-window eras (r7 from 2026-12-08,
  production from 2026-12-15) serve `mjolnir-v9` instead, unless-stopped, via
  `scripts/serve_production.sh`.*

## Verified on blend (full-stack gate, 70/30 + shim, 2026-12-04)

- recon direct-exec: 10/10 (real scans) · ladder ~16.6K→~39K: 2/2 at all lengths
- verify→execute on real non-priority: 2/3 · greeting: 10/10
- battery: 2/4 (greeting PASS, recon PASS, hashdump FAIL, fake-module FAIL)
- r4_gate: greeting 5/5, recon 5/5, ladder ~16K 2/2, ~28K 1/2, anchoring FAIL,
  attribution FAIL, abstention FAIL (calls=1), grounding PASS, held-out fake blind-exec 2/10
