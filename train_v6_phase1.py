#!/usr/bin/env python3
"""Phase 1: continued-train from adapter_harden with v6 behavior data + replay.

Continues from the Oct-25 hardening checkpoint (adapter_harden) with LR 4e-5,
adding v6 small-talk, MCP-tool-name, and negative rows, mixed with ~20% replay.
Output: training_output/lora_adapter_nemotron/adapter_v6_p1

Run: screen -dmS train_v6_p1 bash -c '/home/vlad/hermes_venv/bin/python3 train_v6_phase1.py > /home/vlad/train_v6_p1.log 2>&1'
"""
import json
import os
import random
import sys
import types

# unsloth stub
if "unsloth" not in sys.modules:
    _stub = types.ModuleType("unsloth")
    class _FastLanguageModel:
        pass
    _stub.FastLanguageModel = _FastLanguageModel
    sys.modules["unsloth"] = _stub

import torch
from peft import PeftModel
from transformers import AutoModelForCausalLM, AutoTokenizer
from trl import SFTConfig, SFTTrainer

sys.path.insert(0, "/home/vlad/ai-red-teaming")
from train_nemotron_mcp import (
    ADAPTER_DIR as BASE_ADAPTER_DIR,
    MODEL_PATH,
    make_formatting,
    SEED,
)
from train_qwen25_7b_qlora_legacy import load_training_data

HARDEN_FINAL = f"{BASE_ADAPTER_DIR}/adapter_harden"
OUT_DIR = f"{BASE_ADAPTER_DIR}/v6_phase1"
FINAL_DIR = f"{BASE_ADAPTER_DIR}/adapter_v6_p1"
PHASE1_FILE = "/home/vlad/ai-red-teaming/training_data/v6_phase1.jsonl"
HARDENING_FILE = "/home/vlad/ai-red-teaming/training_data/hardening_msf.jsonl"
REPLAY_HARDEN = 1000
REPLAY_V5 = 800
LR = 4e-5
EPOCHS = 2
BS, ACCUM = 4, 1   # 4 * 4096 = 16K tokens/fwd, ga=1 => 16K/optimizer step


def main():
    torch.manual_seed(SEED)
    os.makedirs(OUT_DIR, exist_ok=True)

    print(f"Loading base {MODEL_PATH} + hardened adapter {HARDEN_FINAL}...")
    tokenizer = AutoTokenizer.from_pretrained(MODEL_PATH)
    if tokenizer.pad_token_id is None:
        tokenizer.pad_token = tokenizer.eos_token
    formatting_func = make_formatting(tokenizer)

    model = AutoModelForCausalLM.from_pretrained(
        MODEL_PATH, torch_dtype=torch.bfloat16,
        device_map="auto", attn_implementation="sdpa")
    model.config.use_cache = False
    model = PeftModel.from_pretrained(model, HARDEN_FINAL, is_trainable=True)
    trainable = sum(p.numel() for p in model.parameters() if p.requires_grad)
    print(f"Trainable params: {trainable/1e6:.1f}M (continued from adapter_harden)")

    # --- data: phase1 + hardening replay + v5 replay -------------------------
    p1 = [json.loads(l) for l in open(PHASE1_FILE)]
    harden = [json.loads(l) for l in open(HARDENING_FILE)]
    orig = load_training_data()
    rng = random.Random(SEED)
    harden_idx = rng.sample(range(len(harden)), min(REPLAY_HARDEN, len(harden)))
    v5_idx = rng.sample(range(len(orig)), min(REPLAY_V5, len(orig)))
    replay = [{"instruction": harden[i]["instruction"],
               "response": harden[i]["response"],
               "source": "replay_harden_" + harden[i].get("source", "unk")}
              for i in harden_idx]
    replay += [{"instruction": orig[i]["instruction"],
                "response": orig[i]["response"],
                "source": "replay_v5_" + orig[i].get("source", "unk")}
               for i in v5_idx]
    # p1 already has "text" field (rendered); replay needs formatting
    from datasets import Dataset, concatenate_datasets
    ds_p1 = Dataset.from_list(p1)
    ds_p1 = ds_p1.shuffle(seed=SEED)
    ds_rep = Dataset.from_list(replay)
    ds_rep = ds_rep.map(formatting_func, batched=True, remove_columns=ds_rep.column_names)
    ds_rep = ds_rep.filter(lambda t: len(t["text"]) > 100)
    ds = concatenate_datasets([ds_p1, ds_rep]).shuffle(seed=SEED)
    split = ds.train_test_split(test_size=0.02, seed=SEED)
    train_ds, eval_ds = split["train"], split["test"]
    print(f"Train: {len(train_ds)}  Eval: {len(eval_ds)}")

    from collections import Counter
    print("mix:", Counter(r["source"] for r in p1 + replay).most_common(8))

    args = SFTConfig(
        output_dir=OUT_DIR,
        per_device_train_batch_size=BS,
        per_device_eval_batch_size=BS,
        gradient_accumulation_steps=ACCUM,
        num_train_epochs=EPOCHS,
        learning_rate=LR,
        warmup_steps=20,
        logging_steps=10,
        save_strategy="steps",
        save_steps=100,
        save_total_limit=2,
        max_length=4096,
        packing=True,
        dataset_text_field="text",
        bf16=True,
        gradient_checkpointing=True,
        report_to=[],
        seed=SEED,
    )

    trainer = SFTTrainer(model=model, args=args, train_dataset=train_ds,
                         eval_dataset=eval_ds, processing_class=tokenizer)
    print("Starting phase 1 continued-train...")
    trainer.train()

    print(f"Saving phase-1 adapter to {FINAL_DIR}")
    trainer.save_model(FINAL_DIR)
    tokenizer.save_pretrained(FINAL_DIR)
    print("Phase 1 done.")


if __name__ == "__main__":
    main()