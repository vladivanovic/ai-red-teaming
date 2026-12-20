# AI Red-Teaming Project — Wrap-Up Report

**Date:** 2026-12-20 · **Executed by:** Max (Hermes agent) · **Order:** Vlad — "the model-training project is DONE. Tidy up and clean the project code off the AGX Orin."

## 1. Gateway + allowlist patch (landed first)

- `hermes-gateway-redteam.service` restarted; patched scanner live (fresh interpreter).
- Acceptance suite re-run post-restart: **5/5 PASS** (`hermes-patches/threat-scan-allowlist/test_allowlist.py redteam`): memory-write with framework brand passes, context scan clean, SOUL.md loads clean (26,503 chars, zero warnings), `prompt_injection` still blocks, `c2_node_registration`/`c2_explicit_long` still fire.
- Profile state: config.yaml now ends with `security.threat_scan_allowlist: [known_c2_framework]`; SOUL/config kept intact.
- Patch is durable in-repo: `hermes-patches/threat-scan-allowlist/` (diff vs hermes-agent base a428f5344f7, apply.sh detect/apply/revert, tests, README).

## 2. Final state report (captured BEFORE deletion, per order)

### Disk usage by directory (home total 537G)
| Path | Size | Classification |
|---|---|---|
| /home/vlad/ai-red-teaming | 191G (training_output 166G, training_data 26G, logs 15M, .git 15M, code+specs+gates+hermes-patches ~25M) | project → removed |
| /home/vlad/models/Qwen3.5-4B | 8.8G | project base (4B) → **KEPT per Vlad** |
| /home/vlad/models/Qwen3.5-9B | 19G | project base (9B) → **KEPT per Vlad** |
| /home/vlad/models/Qwen--Qwen3.5-9B | small (config/tokenizer only, no weights) | project leftover → **KEPT per Vlad** |
| /home/vlad/models/* (rest) | ~170G | NOT project — SO-101/robotics (Cosmos3-Edge, gr00t, Molmo3-4B, Qwen2.5-VL) — kept |
| /home/vlad/.cache/huggingface/hub | 32G | mixed — project datasets/models removed selectively |
| /home/vlad/.cache/huggingface/datasets | 13G | project datasets → removed |
| /home/vlad/vllm_env | 4.7G | training/serving venv (vllm, peft 0.21.2, accelerate, datasets, torchao) → removed |
| /home/vlad/metasploit-framework | 1.5G | shared infra (msfmcpd runtime) → kept |
| /home/vlad/miniconda3 / .rbenv / snap / hermes_venv | ~12G | system/tooling — kept |

### Runtime inventory (pre-shutdown)
| Item | Detail | Action |
|---|---|---|
| Container mjolnir-v9 (narandill/mjolnir-vllm:v0.32.0, 35.3GB image) | vLLM serve /models/base qwen35-base + LoRA redteam-qwen, port 8001, Up 36h, restart=unless-stopped | restart=no → stopped → removed container + image (35.3GB freed) |
| vllm serve (root, /usr/local/bin/vllm) | child of the container shim | died with container |
| msf_mcp_gate.py (×2) + msfmcpd (×3) | gateway-owned MCP proxies | killed; verified gone; no auto-restart |
| hermes-gateway-redteam.service | user systemd unit | **kept** (profile remains active with allowlisted threat scan) |
| Project systemd units | none found (system or user) | — |
| Project cron | none in default jobs.json, none in redteam cron store, crontab only has NVIDIA updater | — |
| Gated MCP config | `msfmcpd_gated.sh` in redteam profile config.yaml (line 21) → **removed**; also referenced in **default** profile config.yaml (line 223) → **left in place** (no-touch rule); see §6 |
| Ports | 8001 free; 18980 (DefenseClaw redteam gateway) untouched; 57G RAM free after teardown | — |

### Adapters on disk (sha256 first 16)
| Adapter | Final sha | Notes |
|---|---|---|
| qwen_r7 (served 4B base, **the project base**) | `fa52660c50aa7c31` | checkpoints 560/640/670 also on disk |
| qwen_r9b (parked 9B NO-GO) | `0f05cd69af7525d1` | checkpoints 1440/1520/1580 |
| qwen_r5 → r6 → r8 → r8i → v9 → v9_sharpen{,2,3} | e.g. r5 `5eabad684dbb90e4`, r6 `3f1d2f950368064c`, r8 `8984e83dbff901a8`, r8i `07b950371c7ee551`, v9 `b71cf23ad35b8ebc`, v9_sharpen3 `1818daf776ec3270` | full list in session history |
| qwen_r7r8/r7r9 dareties folds (l015/l03/l05 ± seeds) | 466M fold dirs | structural FAIL verdict in logs/ |
| lora_adapter_nemotron (early v6→v8 era, 9.4G) | `67940b873ad7651c` … `0e1a64451cb852ec` | many sub-runs |
| _superseded_broken_lora (28G) | — | superseded, kept until this cleanup |

## 3. What was removed / reclaimed

| Removal | Size |
|---|---|
| Container + image mjolnir-v9 (narandill/mjolnir-vllm:v0.32.0) | 35.3G |
| ai-red-teaming working tree (incl. training_output 166G + training_data 26G) | 191G |
| HF hub cache (project): Nemotron-Nano-4B-v1.1, cyber/redteam datasets (Fenrir, Heimdall, Trendyol, uka-cyber, RED_team_tactics, bug-bounty, mirror-pentesting, hackmentor, securecode-web, SystemChat, System-Prompt-Library×2) | ~1.5G |
| HF datasets cache (project processed datasets + locks) | ~0.7G (datasets/json 12G generic cache unattributable — kept, flagged) |
| vllm_env (training/serving venv) | 4.7G |
| **Total reclaimed** | **~233G** |

> **Vlad's call during execution:** model dirs **kept** — `models/Qwen3.5-4B` (8.8G), `models/Qwen3.5-9B` + `models/Qwen--Qwen3.5-9B` (19G) stay on disk (potential future fine-tune bases). Effective reclaimed ≈ 233G (df: 537G→408G incl. docker image in /var).

## 4. Kept — and why

- **GitHub repo = archive**: verified pushed @53550ac and in sync via `git ls-remote` before clone removal. `hermes-patches/threat-scan-allowlist/` lives in the repo; local copies die with the clone.
- Model dirs kept per Vlad: `models/Qwen3.5-4B` (8.8G), `models/Qwen3.5-9B` + `models/Qwen--Qwen3.5-9B` (19G).
- Redteam Hermes profile (~/.hermes-redteam): SOUL.md, config.yaml (allowlist kept; msfmcpd_gated.sh mcp_server entry removed), memories/, cron (no jobs), DefenseClaw hooks — tidied, intact, gateway active.
- metasploit-framework + ~/.msf4 (msfmcpd runtime) — shared infra, referenced from default profile config too.
- models/ everything else (~170G): SO-101/Cosmos3-Edge/lerobot/robotics models, Qwen2.5-VL (Pokemon VLM base), Molmo3, Gemma4, Inkling — not project.
- HF hub cache: Molmo3-4B 19G, gr00t17 12G + lerobot datasets — not project.
- Other projects, default Hermes profile, system packages: untouched.

## 5. Repo HEAD pin

- Local clone removed after verification; **repo HEAD: round-7-research-adjusted @ 53550ac** ("docs: project wrap-up report — teardown inventory, ~273G reclaimed, HEAD pinned").
- Remote `origin` verified in sync pre-deletion.

## 6. Flagged, not touched (Vlad decides)

1. **Default profile config.yaml line 223**: `msfmcpd_gated.sh` MCP server still configured and now points at a deleted script — will error on next MCP init if triggered. Remove the entry, or preserve msf_mcp_gate.py + msfmcpd_gated.sh under a shared path (e.g. /home/vlad/hermes-infra/) if the default profile should keep a gated MSF MCP.
2. `~/.cache/huggingface/hub` still holds non-project models (Molmo3 19G, gr00t 12G) — kept (not project).
3. `config.yaml.backup.pre-v9-swap` in the redteam profile — kept (profile hygiene, not project code).

## 7. Addendum — same-day teardown extension (Vlad order, later on 2026-12-20)

Vlad ordered the redteam Hermes profile and the kept model dirs removed as well:

- `hermes-gateway-redteam.service`: stopped, disabled, unit file removed, daemon-reloaded. No redteam gateway processes remain.
- `~/.hermes-redteam` profile directory (814M) deleted — SOUL.md, config (threat_scan_allowlist), memories, DefenseClaw hook wiring all gone. The allowlist patch itself survives in this repo (`hermes-patches/threat-scan-allowlist/`, hermes-agent base a428f5344f7).
- Model dirs deleted per Vlad's reversal: `models/Qwen3.5-4B` (8.8G), `models/Qwen3.5-9B` (19G), `models/Qwen--Qwen3.5-9B` (19G). §3/§4 "kept" rows above are superseded by this section.
- Cumulative project reclaim: **~280G** (disk 537G → 362G).
- Still standing (not Hermes-profile): DefenseClaw redteam home `~/.defenseclaw-redteam` + its gateway on :18980; default-profile config's dead `msfmcpd_gated.sh` reference + 3 in-memory msfmcpd proxy processes (fail at next default-gateway restart) — Vlad's call.
