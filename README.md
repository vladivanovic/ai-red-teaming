# AI Red-Teaming — Metasploit MCP Agent (cyber-v5)

Fine-tuned **Qwen2.5-7B-Instruct** that drives the Metasploit Framework through MCP tools —
selects modules by intent, emits canonical `Tool:` + `Parameters: {json}` calls, and rejects
hallucinated module names. Trained on NVIDIA AGX Orin (64 GB unified, JetPack 7.2, CUDA 13.2).

```
/home/vlad/ai-red-teaming/
├── train_qwen25_7b_qlora_legacy.py        # Training script (TRL 1.15 + Unsloth, QLoRA 4-bit)
├── priority_modules.py        # v5 module/intent/phrasing tables (the MCP curriculum)
├── merge_v4.py                # Standalone bf16 merge (safe next to other GPU workloads)
├── test_model.py / test_model2.py  # vLLM test batteries
├── training_data/             # Local curated data (git-ignored)
│   ├── instruction_training_data.json    # 24 canonical MCP trajectories (format source of truth)
│   ├── msf_module_tree.json   # 1,337 auxiliary + 435 post module names, from ~/metasploit-framework
│   ├── msf_exploits.json      # 3,300 exploits
│   ├── mitre_*.json           # MITRE technique mappings
│   ├── mcp_tool_schemas.json  # 16 MCP tool definitions
│   ├── uka_train.jsonl        # hotdogs/uka-cyber-dataset (local copy)
│   └── securecode_web.jsonl   # scthornton/securecode-web (local copy)
└── training_output/
    ├── lora_adapter/          # v5 LoRA (checkpoint-1009 + final)
    └── merged_hf/             # v5 merged bf16 model — READY FOR vLLM
```

## CURRENT SERVING: Nemotron-Nano-4B redteam agent (adapter_v6d) — MANUAL CONTROL

**State (2026-10-28): STOPPED & DISABLED.** GPU freed for other projects. Nothing auto-starts.

**What it is:** `nvidia/Llama-3.1-Nemotron-Nano-4B-v1.1` (base, bf16) + LoRA `adapter_v6d`
(r=32, 60.8M trainable) on vLLM 0.28, port **:8000**, `--max-model-len 65536`, tool calling
enabled (`--tool-call-parser llama_nemotron_json` + patched parser plugin + real tool chat template).
Serves model id `redteam-nemotron` (LoRA) and `nemotron-base` (base).

**Manual control (systemd user service — survives gateway restarts, boot-disabled):**
```bash
systemctl --user start vllm-nemotron        # start (ready in ~2-4 min; watch the log below)
systemctl --user stop vllm-nemotron         # stop (frees ~10 GB GPU + unified memory)
systemctl --user status vllm-nemotron       # is it running
journalctl --user -u vllm-nemotron -f       # live log (also appended to /home/vlad/nemotron_mcp_serve.log)
systemctl --user disable vllm-nemotron      # keep off at boot (CURRENT STATE)
systemctl --user enable --now vllm-nemotron # restore boot autostart
```
Launcher script (edit adapter / flags here): `/home/vlad/vllm_nemotron_serve.sh`
Log: `/home/vlad/nemotron_mcp_serve.log` (append-mode; grep "Application startup complete").
If memory-contended: `bash /home/vlad/drop_cache.sh` first; `--gpu-memory-utilization 0.42` fits
61 GB with desktop + Pokemon planner resident.

**Adapter chain (each is a full save; rollback = one sed on the launcher + restart):**
```
adapter_harden → adapter_v6_p1 → adapter_v6 → adapter_v6b → adapter_v6c → adapter_v6d (LIVE)
/home/vlad/ai-red-teaming/training_output/lora_adapter_nemotron/<name>
```
- `adapter_harden` — v5 corpus + hardening (canonical calls, fake-module rejection; 4K-era)
- `v6_p1/v6/v6b` — + small-talk, MCP tool names (`mcp__metasploit__*`), 4.5–62K long-context rows
- `v6c (v7)` — + rows on the REAL Hermes system prompt (extracted from request dumps) + real 20-tool wall
- `v6d (v8)` — final: 86 core rows at the exact serving shape (15.9–16.9K tokens)

**Verified capabilities of v6d (battery: `v7_battery.py`, all at the real 8.3K prompt + 49 tools):**
greeting → plain reply, no tools; recon ask → `msf_host_info` + `portscan` call with correct
RHOSTS/PORTS/THREADS; session fact → `hashdump` with right SESSION; fake module → explicit
rejection + correct call.

**Measured behavior envelope (the honest part):**
- Competent window: **~2.5K–16.9K tokens** of prompt (trained max = data max: 16.9K).
- Past ~18K: degrades (plaintext-format fallback, wrong modules, confabulated "reports").
- **Poisoned-history spiral:** failed turns left in a Discord thread's context get imitated —
  a thread with degenerate turns stays degenerate. Always test in a FRESH thread; `/new` on the
  WRONG bot's slash command does not reset it.
- Profile bot `vlad-redteam` (lean system prompt) is OFF-distribution → weak unless its prompt
  is added to training. Main bot (full Hermes prompt) = the proven vehicle.

**Discord delivery:** two ways, both wired:
1. Main bot: `/model` → redteam (serves v6d at the full Hermes prompt — proven).
2. Profile bot `vlad-redteam` (profile `redteam`, standalone gateway
   `hermes-gateway-redteam.service`): MCP-only toolset, prompt = real Hermes prompt via SOUL.md.
   Start/stop: `systemctl --user start|stop hermes-gateway-redteam`.

**Verify quickly:**
```bash
cd /home/vlad/ai-red-teaming && /home/vlad/vllm_env/bin/python3 v7_battery.py
```

---

## Run the model (v5/Qwen — legacy)

```bash
# 1. Free page cache first (7B vLLM on unified memory needs headroom)
sudo /home/vlad/drop_cache.sh

# 2. Serve (0.30 util if the Pokemon VLM planner on :8002 is up, else 0.72 is fine)
/home/vlad/vllm_env/bin/python3 -m vllm.entrypoints.openai.api_server \
  --model /home/vlad/ai-red-teaming/training_output/merged_hf \
  --tensor-parallel-size 1 --max-model-len 1024 \
  --gpu-memory-utilization 0.30 --host 127.0.0.1 --port 8000

# 3. Call it (model id = the path)
curl -s -X POST http://127.0.0.1:8000/v1/chat/completions \
  -H "Content-Type: application/json" \
  -d '{"model":"/home/vlad/ai-red-teaming/training_output/merged_hf",
       "messages":[{"role":"user","content":"SESSION 1 is active (windows). We need to dump the local password hashes. Which Metasploit module do you use?"}],
       "max_tokens":150,"temperature":0.1}'
```

**Ports:** cyber model = **:8000**. Pokemon VLM planner (Qwen2.5-VL-7B + planner LoRA, ~27 GB) = **:8002** — don't collide.

**Expected output shape** (verified 3/3 consistent):
```
Tool: msf_module_execute
Parameters: {"type": "post", "name": "post/windows/gather/hashdump", "options": {"SESSION": 1}}
```

## What it does well (v5, tested 2026-10-21)

| Skill | Status |
|---|---|
| Post-exploitation module names (hashdump linux+win, credential_collector, enum_system, ssh_creds) | ✅ real modules, consistent |
| Scanner picks (smb_version, http_version, dir_scanner, files_dir, ssh/ftp/mysql versions) | ✅ real modules |
| High-value exploits (EternalBlue, proftpd backdoor, OFBiz, Struts, Tomcat, vsftpd) | ✅ real modules |
| Canonical MCP call format | ✅ |
| Rejects invalid modules (`cat /etc/shadow`, `samdump`, `ntlm`, `enum_shadow`, `lsa_dump`) | ✅ via negatives training |
| MITRE technique → module mapping | ✅ |

**Known limitation:** prompt-phrasing sensitive. In-distribution phrasings → exact calls;
novel phrasings may drift to plausible-but-invalid names. Mitigation: add a validator in the
MCP layer that checks the emitted `name` against the real module tree before execution
(`priority_modules.py` + `msf_module_tree.json` give you the allow-list), or widen the intent
coverage and retrain (~14 h).

## Retraining (v6+)

```bash
cd /home/vlad/ai-red-teaming
sudo /home/vlad/drop_cache.sh
screen -dmS trainv6 bash -c '/home/vlad/vllm_env/bin/python3 train_qwen25_7b_qlora_legacy.py > /tmp/train_v6.log 2>&1'
tail -f /tmp/train_v6.log
```

- Edit `CAPS` in `train_qwen25_7b_qlora_legacy.py` and the tables in `priority_modules.py` to change the mix
- v5 config: 48,757 raw → 16,135 packed → 1,009 steps @ ~50 s/step ≈ **14 h** on a clean box
- The script auto-resumes from the newest checkpoint if interrupted
- Merge with `merge_v4.py` (loads bf16, no device_map — avoids the accelerate meta-device crash;
  peak ~16 GB RAM, safe next to the Pokemon VLM's 27 GB)

## Data sources (training corpus)

| Source | Rows | License/Access | Notes |
|---|---|---|---|
| **Local curated** (hand-built) | 124 | ours | Canonical MCP trajectories, module→MITRE mappings, MCP tool schemas |
| **Synthetic — module QA** | 8,000 | ours (generated) | From `msf_exploits.json` + on-disk module tree |
| **Synthetic — scanner QA** | ~1,337 | ours (generated) | All auxiliary/scanner modules |
| **Synthetic — post QA** | 435 | ours (generated) | All post modules |
| **Synthetic — v5 priority explosion** | 19,449 | ours (generated) | intents × contexts × openers × closers per priority module |
| **Synthetic — adversarial negatives** | 200 | ours (generated) | Labelled hallucinations from v3/v4 evals |
| `hotdogs/uka-cyber-dataset` | 10,000 | check repo | jsonl/train.jsonl, security reasoning |
| `AlicanKiraz0/Cybersecurity-Dataset-Fenrir-v2.1` | 4,000 | check repo | Threat intel/detection |
| `AlicanKiraz0/Cybersecurity-Dataset-Heimdall-v2.0` | 2,500 | check repo | Defensive/CWE |
| `Trendyol/Trendyol-Cybersecurity-Instruction-Tuning-Dataset` | 4,000 | check repo | Methodology/IR |
| `primeai7460/hackmentor-instruction` | 2,500 | check repo | General hacking |
| `darkknight25/RED_team_tactics_dataset` | 2,000 | check repo | MITRE tactic→tool |
| `scthornton/securecode-web` | 1,249 | check repo | OWASP Top 10 2021 |

**Base model:** Qwen2.5-7B-Instruct (Apache-2.0, © Alibaba Cloud / Qwen team).
**No attack tooling is included** — the model emits Metasploit module *names and parameters*
as text; executing anything requires your own Metasploit install and your own authorization.
Only use against systems you are permitted to test.

## Lessons learned (read before debugging)

1. **Orphan check first** — `ps -eo pid,ppid,cmd | grep train_qwen35`. An orphaned run splits the
   GPU and silently doubles step time.
2. **Tegra GPU truth** — torch cu130/cu132 wheels DO run on Orin's iGPU (PTX JIT → sm_87); the
   `get_arch_list()` warning is cosmetic. **Never** use nvidia-smi to diagnose CPU fallback on
   Tegra (it never lists processes). Verify with a bf16 matmul: GPU ≈ 17 TFLOPS, CPU ≈ 0.05.
3. **Slow steps (~95 s vs 50 s) = competing trainers**, not torch. Check for other Python jobs.
4. **Raising an unreachable CAPS value is a no-op** — v4's post-QA cap was 12,000 but only 435
   post modules exist, so only 435 examples (0.84 %) were generated. That's why module names
   didn't improve until v5's paraphrase explosion.
5. **Output format is learned from data** — verbose prose responses teach the wrong shape; the
   canonical `Tool:`/`Parameters:` format from `instruction_training_data.json` must dominate.
6. **Merging a 4-bit + device_map adapter crashes** (accelerate meta-device error). Use
   `merge_v4.py` (bf16, no device_map).
7. **`drop_cache.sh` before any 7B vLLM launch** on this 61 GB unified box.
8. **`--gpu-memory-utilization 0.30`** when the Pokemon VLM is running; 0.40 OOM'd.
9. **Run long jobs in `screen`**, not Hermes background tracking — survives gateway restarts.

## Troubleshooting

| Symptom | Likely cause | Fix |
|---|---|---|
| Step time > 90 s | Competing trainer / orphan | `ps -eo pid,ppid,cmd \| grep train`; kill strays |
| vLLM OOM at startup | Page cache / VLM planner resident | `drop_cache.sh`; lower `--gpu-memory-utilization` |
| `weight is on the meta device` during merge | 4-bit + device_map | Use `merge_v4.py` |
| 404 from `/v1/chat/completions` | `--served-model-name` set | Omit it; use the path as the model id |
| `warmup_ratio` error | TRL 1.15 removed it | Use `warmup_steps` |
| HF dataset 404 | Wrong repo id | See the data-sources table above |
