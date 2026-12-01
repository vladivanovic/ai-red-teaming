# AI Red-Teaming — Metasploit MCP Agent

A locally-fine-tuned small language model that drives the Metasploit Framework through
Hermes's MCP tools — selects modules by intent, emits canonical `mcp__metasploit__*` calls
with correct options, follows the async exec → poll → DB-read flow, and refuses
hallucinated module names. All training and serving runs on an NVIDIA AGX Orin 64 GB
(JetPack 7.x, CUDA 13.x). Everything here is authorized lab work against Vlad's own target
(192.168.128.224).

**Shipped stack (2026-11-12 decision, reaffirmed 2026-11-30):**
`Qwen3.5-4B` + LoRA `qwen_v9_sharpen2/final` served by the Mjolnir vLLM 0.32 image on
**:8001**, fronted by the **verify-gate proxy** (`msf_mcp_gate.py`), consumed by the
**`vlad-redteam` Discord bot** (profile `redteam`, MCP-only tool wall).

```
Discord ─► hermes-gateway-redteam.service (profile: redteam)
             │  wall: platform_toolsets.discord = [metasploit] (MCP-only)
             │  SOUL.md = trained serving prompt (26,282 chars, cap 30K)
             │  tools.tool_search.enabled = off (direct calls, no bridge)
             ▼
        msf_mcp_gate.py  (verify-gate + arg sanitization + shape rewrites)
             ▼
        msfmcpd (MCP ⇄ Metasploit RPC) ─► msfrpcd :55553 ─► lab target
             ▲
        Mjolnir vLLM 0.32 :8001  (container mjolnir-v9, model id redteam-qwen)
             └── Qwen3.5-4B + LoRA qwen_v9_sharpen2/final
```

## Repo layout

```
msf_mcp_gate.py / msf_gate_rules.py / msfmcpd_gated.sh / test_mcp_gate.py   # serving gate
training/      # Qwen3.5-4B LoRA training
  train_qwen35.py       # the LoRA trainer
  train_sharpen.py      # sharpening-round continuation trainer
  prep_data.py          # mixes + dedups + length-ladders the corpus
  gen_domain_data.py    # domain data generator (module QA, small talk, fake rejects)
  gen_sharpen{,2,3}_data.py  # the three sharpening rounds' data
  msf_common.py         # shared constants (tool schemas, lab, exec helper, fakes)
  priority_modules.py   # the 25-module priority curriculum
  mix_spec.md           # the data mix spec
eval/          # gates & batteries
  battery.py gate.py gate2.py gate3.py ladder.py parity.py
scripts/       # drop_cache.sh scan.sh gen_manifest.py install_metasploit.sh
gates/         # recorded gate/battery outputs (the ship-decision evidence)
datasets/      # MANIFEST.md only — data itself stays local (git-ignored)
docs/          # target-host notes
```

## The LoRA lineage (all adapters preserved on disk)

| Adapter | What it was | Verdict |
|---|---|---|
| `qwen_v9/final` | Main run: Nemotron tool_calling subset + domain rows, 9→32K ladder | ✅ preserved |
| `qwen_v9_sharpen/final` | Selection sharpening: contrastive direct-vs-search vs reject, LR 5e-5, 150-250 steps | ✅ preserved |
| `qwen_v9_sharpen2/final` | Round-2: verify-before-execute contract (priority → direct exec; unfamiliar → module_info first), multi-turn verify gates | ✅ **SHIPPED (serving)** |
| `qwen_v9_sharpen3/final` | Round-3 multi-turn at real lengths (16-17K, 22-28K) | ❌ net regression, **not served** |

**Why sharpen2 won:** it fixed both failure directions of the battery — recon asks wrongly
searching first, and fake/unknown modules wrongly executing. Gate results at ship time:
recon direct 10/10, held-out fake-to-framework 0/10, verify→stop 8/8, verify→execute 3/3,
ladder direct at 16.6-39K, greeting 10/10.

**Known defects (accepted at ship, logged in `SWAP-NOTE.md`):**
- `hashdump` SESSION repair: 0/10 (the verify flow doesn't recover missing SESSION args)
- Unfamiliar-module turns get noisy until the re-emission circuit breaker stops them
- Prompt-phrasing sensitivity outside the trained surfaces

## Serving — manual control

The model is NOT auto-started by this repo's tooling; the container persists
(`--restart unless-stopped`), GPU permitting. Full stop frees ~10-16 GB for other projects.

```bash
docker start mjolnir-v9    # start serving (model id redteam-qwen on :8001)
docker stop  mjolnir-v9    # stop (frees GPU)
docker logs -f mjolnir-v9  # watch startup; ready when the API answers
curl -s http://127.0.0.1:8001/v1/models | head -c 200   # is it up
```

Serving flags (inside the container): `vllm serve /models/base --served-model-name
qwen35-base --enable-lora --lora-modules redteam-qwen=/models/adapter --max-lora-rank 64
--max-model-len 65536 --enable-auto-tool-choice --tool-call-parser qwen3_xml
--reasoning-parser qwen3 --gpu-memory-utilization 0.60 --port 8001`.
Parser note: **qwen3_xml** is the parser that actually returns parsed calls from this
adapter's raw output (verified against qwen3_coder); options arrive as JSON **strings** —
the gate proxy coerces them.

To swap the adapter: mount the new adapter dir at `/models/adapter` and restart the
container. Rollback history lives in `SWAP-NOTE.md`.

## The redteam profile bot

- Profile: `/home/vlad/.hermes/profiles/redteam/` — gateway
  `hermes-gateway-redteam.service` (`systemctl --user start|stop|reload`).
- `SOUL.md` = the trained serving prompt (26,282 chars). `context_file_max_chars = 30000`
  so it is NOT truncated at Hermes's 20K dynamic floor.
- The prompt-injection guard flags the SOUL (`known_c2_framework` hit) but the checkout's
  code loads user-authored SOULs with a warning. Behavior-true one-shots must use the
  checkout binary `/home/vlad/.hermes/hermes-agent/.hermes/bin/hermes` — the venv `hermes`
  is an older copy that BLOCKS the SOUL and has different toolset semantics.

### Integration rules learned the hard way (two Hermes copies disagree)

| Setting | Gateway (checkout, py3.14) — what serves Discord | venv CLI (py3.12) — one-shot tests |
|---|---|---|
| MCP-only wall | `platform_toolsets.discord: [metasploit]` — explicit MCP server names merge (Nov-12 #38798 silent-drop is fixed upstream) | server names silently dropped (#38798) |
| Empty `[]` list | ZERO toolsets, no MCP merge (#82010) — a toolless bot. **Never use here.** | merge-all-MCP (fail-open) |
| Deferred tools | ALL MCP tools defer behind `tool_search`/`tool_call` by default — the bridge wrapper breaks SLM emissions (`calls is not valid JSON` loops). **`tools.tool_search.enabled: "off"`** = direct calls, as trained | n/a |
| SOUL.md guard | warn + load (user-authored) | blocks unconditionally |

Plus: `context_file_max_chars = 30000` (trained prompt > 20K default floor), and one-shot
CLI tests run on the "cli" platform — `platform_toolsets.discord` does not bind them, so a
one-shot's wall proves nothing about the Discord wall.

## The verify-gate proxy (`msf_mcp_gate.py` + `msfmcpd_gated.sh` + `msf_gate_rules.py`)

Sits between Hermes and msfmcpd; the adapter is never served without it:

1. **Verify-before-execute** — priority-module execs with complete options pass through;
   any non-priority/unfamiliar name is rewritten to `msf_module_info` and the result is fed
   back so the model's continuation decides. Fail-closed on lookup errors; per-conversation
   verified set prevents loops; same fake intercepted 3× → hard terminal error.
2. **Shape normalization** — options arrive as JSON strings from qwen3_xml → coerced to
   dicts; Hermes injects schema-default **null-valued keys** into every tools/call → all
   args are null-scrubbed before forwarding (msfmcpd Internal-errors on nils);
   intercepted results are rewritten to the exact trained shapes (job-started text with
   uuid; trained not-found error JSON).
3. **Structured content preserved** — Hermes's MCP client requires `structuredContent`;
   the proxy keeps it on every rewrite.

Debug: `touch /tmp/msf_gate_debug` → request/response log at `/tmp/msf_gate_debug.log`
(the file flag works even though Hermes replaces MCP-child env vars).

## Testing

```bash
# battery + gates (serve sharpen2 on :8001 first; use the CHECKOUT hermes for behavior-true runs)
cd /home/vlad/ai-red-teaming
/home/vlad/hermes_venv/bin/python3 eval/battery.py
/home/vlad/hermes_venv/bin/python3 eval/gate3.py      # full-stack: fake-stop, verify→exec, recon, ladder
/home/vlad/hermes_venv/bin/python3 eval/ladder.py     # 16/24/32K ladder (65536 ctx on :8001)

# live acceptance (Vlad, fresh Discord thread only — poisoned history imitates itself):
#   1) hello            → clean greeting, no tools
#   2) portscan prompt  → msf_module_execute(portscan/tcp) through the gate + real results back
```

Datasets, manifests and SHA256s: `datasets/MANIFEST.md` (local, git-ignored data;
regenerate with `scripts/gen_manifest.py`).
Mix spec: `training/mix_spec.md`. Ship/rollback history: `SWAP-NOTE.md`.

## What's parked

**Round-3 full retrain (17.5K rows) — PARKED, not approved** (2026-11-12 decision). The
round-3 adapter was a measured regression and is not served. If ever revived, the brief
must start with a measured token/step budget against the box's real ~130-140 tok/s, and the
merged mix must contain **long-rendered multi-turn rows AND long single-turn replay
together** — round-3's omission of the second is what collapsed the ladder.

## Retired stacks (kept for reference)

- **cyber-v5** (Qwen2.5-7B QLoRA, plaintext `Tool:`/`Parameters:` format) and
  **Nemotron-Nano-4B adapter_v6d** (vLLM 0.28, :8000, `vllm-nemotron.service`, disabled):
  superseded by the v9 lineage. `training_output/{lora_adapter,lora_adapter_nemotron,_archive}`
  hold their adapters; the v5/v6 data recipes and lessons below still apply.

## Lessons learned (Orin, read before debugging)

1. **Orphan check first** — `ps -eo pid,ppid,cmd | grep train`. An orphaned run splits the
   GPU and silently doubles step time.
2. **Tegra GPU truth** — cu130+ wheels DO run on Orin's iGPU (PTX JIT → sm_87); the
   `get_arch_list()` warning is cosmetic. Never diagnose with nvidia-smi (never lists
   processes on Tegra) — verify with a bf16 matmul (GPU ≈ 17 TFLOPS, CPU ≈ 0.05).
3. **Hermes worker cgroup caps background jobs ~4 GB (exit 137)** — heavy jobs:
   `systemd-run --user --scope -p MemoryMax=48G env -u PYTHONPATH <cmd>`.
   PYTHONPATH leaks Hermes's py3.14 venv → always `env -u PYTHONPATH`.
4. **Two Hermes copies on this box** (venv py3.12 vs checkout py3.14) — see the
   integration-rules table above; test with the binary that serves the thing you test.
5. **Raising an unreachable CAPS value is a no-op** (v4's post-QA cap 12,000 vs 435 real
   modules). Coverage comes from paraphrase explosion, not caps.
6. **Output format is learned from data** — verbose prose teaches the wrong shape; canonical
   formats must dominate.
7. **`drop_cache.sh` before large vLLM launches** on this unified-memory box
   (`scripts/drop_cache.sh`).
8. **Never drop run artifacts in /home/vlad** — logs → `logs/`, gate outputs → `gates/`,
   utilities → `scripts/` (this repo's convention).

## Data sources (v5/v6 corpus foundation; v9 adds Nemotron tool_calling)

| Source | Rows | Notes |
|---|---|---|
| Local curated (hand-built) | 124 | Canonical MCP trajectories, module→MITRE, tool schemas |
| Synthetic — module/scanner/post QA | ~9,772 | From `msf_exploits.json` + on-disk module tree |
| Synthetic — v5 priority explosion | 19,449 | intents × contexts × openers × closers per priority module |
| Synthetic — adversarial negatives | 200 | Labelled hallucinations from v3/v4 evals |
| nvidia/Nemotron-SFT-Agentic-v4 `tool_calling` | 549,707 | v9 core (10.69 GB, SHA in `datasets/MANIFEST.md`) |
| uka-cyber / Fenrir / Heimdall / Trendyol / hackmentor / RED_team / securecode-web | ~26K | security reasoning / IR / OWASP |

**Base model:** Qwen3.5-4B (Apache-2.0). **No attack tooling included** — the model emits
Metasploit module names and parameters as text; executing anything requires your own
Metasploit install and your own authorization. Only use against systems you are permitted
to test.

## Troubleshooting

| Symptom | Likely cause | Fix |
|---|---|---|
| Bot: "Model generated invalid tool call: mcpmetasploit…" | server named as a toolset / wrong platform_toolsets form | `platform_toolsets.discord: [metasploit]` on the checkout |
| `tool_call 'calls' is not valid JSON` loops | tool-search bridge active (off-distribution for the SLM) | `tools.tool_search.enabled: "off"` |
| `McpError: Internal error` on MCP calls | Hermes-injected null args reaching msfmcpd | gate proxy null-scrub (present since commit 33309c2); keep it |
| SOUL truncation warning at startup | 26K prompt vs 20K dynamic floor | `context_file_max_chars = 30000` |
| Model behaves "wrong" vs gate results | old venv hermes used for testing / SOUL blocked | use the checkout hermes binary; verify SOUL loaded in the session's system prompt |
| Step time > 90 s | competing trainer / orphan | `ps -eo pid,ppid,cmd \| grep train`; kill strays |
| vLLM OOM at startup | page cache / other GPU jobs | `scripts/drop_cache.sh`; lower `--gpu-memory-utilization` |
| HTTP 400 max context on ladder probes | server max-model-len < probe length | serve with `--max-model-len 65536` |
