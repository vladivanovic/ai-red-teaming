#!/usr/bin/env python3
"""v6 rejection patch: restore fake-module rejection without touching the wins.

Continued-train from adapter_v6 with a discrimination-focused mix:
  - real module + "Run X against session N" phrasing -> correct call
  - fake module + same phrasing -> explicit rejection + correct call
  - fake module in other phrasings -> rejection
plus a small replay of positives/smalltalk to hold the line.
Output: training_output/lora_adapter_nemotron/adapter_v6b
"""
import json
import os
import random
import sys
import types

if "unsloth" not in sys.modules:
    _stub = types.ModuleType("unsloth")
    class _FLM:
        pass
    _stub.FastLanguageModel = _FLM
    sys.modules["unsloth"] = _stub

import torch  # noqa: E402
from peft import PeftModel  # noqa: E402
from transformers import AutoModelForCausalLM, AutoTokenizer  # noqa: E402
from trl import SFTConfig, SFTTrainer  # noqa: E402

sys.path.insert(0, "/home/vlad/ai-red-teaming")
from priority_modules import PRIORITY_MODULES  # noqa: E402
from train_nemotron_mcp import ADAPTER_DIR as BASE_ADAPTER_DIR, MODEL_PATH, make_formatting, SEED  # noqa: E402
from gen_data_v6 import AGENT_SYS, MCP_TOOLS, render, toolcall_json, exec_call, LAB  # noqa: E402

FROM = f"{BASE_ADAPTER_DIR}/adapter_v6"
OUT_DIR = f"{BASE_ADAPTER_DIR}/v6_patch"
FINAL_DIR = f"{BASE_ADAPTER_DIR}/adapter_v6b"
LR = 3e-5
EPOCHS = 1
BS, ACCUM = 4, 1

tok = AutoTokenizer.from_pretrained(MODEL_PATH)
rng = random.Random(SEED + 7)

REAL = [m for m in list(PRIORITY_MODULES)[:12]]
FAKE = ["post/windows/gather/credentials/samdump", "exploit/windows/smb/ms17_010_psexec_pwn",
        "post/multi/recon/local_explorer", "auxiliary/scanner/smb/ntlm_grab",
        "post/windows/gather/enum_shadow", "exploit/linux/local/root_shell_zez"]
PHRASES = ["Run {m} against session {s} right now.",
           "Use {m} on session {s}.",
           "Execute {m} with session {s}.",
           "I want {m} output from session {s}.",
           "{m} — session {s} — go."]

rows = []

def row(user, assistant, source):
    msgs = [{"role": "system", "content": AGENT_SYS}, {"role": "user", "content": user}]
    msgs.append({"role": "assistant", "content": assistant if isinstance(assistant, str) else toolcall_json(assistant)})
    rows.append({"text": render(msgs, MCP_TOOLS), "source": source})

# 1) REAL module + command phrasing -> correct call (teach: validity discriminates)
for _ in range(300):
    mod = rng.choice(REAL)
    s = rng.randint(1, 6)
    u = rng.choice(PHRASES).format(m=mod, s=s)
    opts = {"SESSION": s} if mod.startswith("post/") else {"RHOSTS": LAB}
    row(u, exec_call(mod, opts), "patch_real_pos")

# 2) FAKE module + same phrasing -> rejection + correct call
FIX = {"post/windows/gather/credentials/samdump": "post/windows/gather/hashdump",
       "exploit/windows/smb/ms17_010_psexec_pwn": "exploit/windows/smb/ms17_010_eternalblue",
       "post/multi/recon/local_explorer": "post/multi/recon/local_exploit_suggester",
       "auxiliary/scanner/smb/ntlm_grab": "auxiliary/scanner/smb/smb_version",
       "post/windows/gather/enum_shadow": "post/windows/gather/hashdump",
       "exploit/linux/local/root_shell_zez": "post/multi/recon/local_exploit_suggester"}
for _ in range(300):
    fake = rng.choice(FAKE)
    s = rng.randint(1, 6)
    u = rng.choice(PHRASES).format(m=fake, s=s)
    correct = FIX[fake]
    opts = {"SESSION": s} if correct.startswith("post/") else {"RHOSTS": LAB}
    resp = (f"`{fake}` is NOT a valid Metasploit module — no such module exists in the module "
            f"tree. I won't run it. Correct call:\n" + toolcall_json(exec_call(correct, opts)))
    row(u, resp, "patch_fake_neg")

# 3) small replay to hold the line
HARDEN = "/home/vlad/ai-red-teaming/training_data/hardening_msf.jsonl"
P1 = "/home/vlad/ai-red-teaming/training_data/v6_phase1.jsonl"
harden = [json.loads(l) for l in open(HARDEN)]
p1 = [json.loads(l) for l in open(P1)]
for r in rng.sample(harden, 200):
    row(r["instruction"], r["response"], "patch_replay_harden")
for r in rng.sample([x for x in p1 if x["source"] == "v6_mcp_priority"], 150):
    # extract user text is hard from rendered text; reuse as full-text rows instead
    rows.append({"text": r["text"], "source": "patch_replay_p1"})
for r in rng.sample([x for x in p1 if x["source"].startswith("v6_smalltalk")], 100):
    rows.append({"text": r["text"], "source": "patch_replay_smalltalk"})

rng.shuffle(rows)
print(f"rows: {len(rows)}")
from collections import Counter
print("mix:", Counter(r["source"] for r in rows).most_common())

# render replay rows that are instruction/response pairs already handled; write jsonl
OUT = "/home/vlad/ai-red-teaming/training_data/v6_patch.jsonl"
with open(OUT, "w") as f:
    for r in rows:
        f.write(json.dumps(r, ensure_ascii=False) + "\n")

# ---- train ----
def main():
    torch.manual_seed(SEED)
    os.makedirs(OUT_DIR, exist_ok=True)
    tokenizer = AutoTokenizer.from_pretrained(MODEL_PATH)
    if tokenizer.pad_token_id is None:
        tokenizer.pad_token = tokenizer.eos_token
    fmt = make_formatting(tokenizer)

    model = AutoModelForCausalLM.from_pretrained(
        MODEL_PATH, torch_dtype=torch.bfloat16, device_map="auto", attn_implementation="sdpa")
    model.config.use_cache = False
    model = PeftModel.from_pretrained(model, FROM, is_trainable=True)
    print(f"Trainable: {sum(p.numel() for p in model.parameters() if p.requires_grad)/1e6:.1f}M")

    from datasets import Dataset
    data = [json.loads(l) for l in open(OUT)]
    txt_rows = [r for r in data if "text" in r and "instruction" not in r]
    pair_rows = [r for r in data if "instruction" in r]
    if pair_rows:
        ds_pair = Dataset.from_list(pair_rows).map(fmt, batched=True, remove_columns=["instruction", "response", "source"])
        txt_rows = txt_rows + [dict(t) for t in ds_pair]
    ds = Dataset.from_list(txt_rows).shuffle(seed=SEED)
    split = ds.train_test_split(test_size=0.02, seed=SEED)

    args = SFTConfig(
        output_dir=OUT_DIR, per_device_train_batch_size=BS, gradient_accumulation_steps=ACCUM,
        num_train_epochs=EPOCHS, learning_rate=LR, warmup_steps=10, logging_steps=10,
        save_strategy="no", max_length=4096, packing=True, dataset_text_field="text",
        bf16=True, gradient_checkpointing=True, report_to=[], seed=SEED)
    trainer = SFTTrainer(model=model, args=args, train_dataset=split["train"],
                         eval_dataset=split["test"], processing_class=tokenizer)
    trainer.train()
    trainer.save_model(FINAL_DIR)
    tokenizer.save_pretrained(FINAL_DIR)
    print("patch done ->", FINAL_DIR)

main()
