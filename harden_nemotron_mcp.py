#!/usr/bin/env python3
"""Continued-train the Nemotron red-team LoRA on the hardening corpus.

Starts from checkpoint-1004 (the full v5-corpus run) and reinforces:
  - novel ops-jargon phrasings -> canonical tool calls
  - fake module names -> explicit rejection + correct call
mixed with a replay slice of the original v5 corpus to prevent forgetting.

Lower LR (5e-5), 2 epochs, same packing/formatting as the base run.
Output: training_output/lora_adapter_nemotron/adapter_harden

Run: /home/vlad/hermes_venv/bin/python harden_nemotron_mcp.py
"""

import json
import os
import random
import sys
import types

# unsloth stub: train_qwen25_7b_qlora_legacy imports it at module top (data layer only)
if "unsloth" not in sys.modules:
    _stub = types.ModuleType("unsloth")

    class _FastLanguageModel:  # pragma: no cover - placeholder, never used
        pass

    _stub.FastLanguageModel = _FastLanguageModel
    sys.modules["unsloth"] = _stub

import torch  # noqa: E402
from peft import PeftModel  # noqa: E402
from transformers import AutoModelForCausalLM, AutoTokenizer  # noqa: E402
from trl import SFTConfig, SFTTrainer  # noqa: E402

sys.path.insert(0, "/home/vlad/ai-red-teaming")
from train_nemotron_mcp import (  # noqa: E402
    ADAPTER_DIR as BASE_ADAPTER_DIR,
    MODEL_PATH,
    make_formatting,
)
from train_qwen25_7b_qlora_legacy import SEED, load_training_data  # noqa: E402

CHECKPOINT = f"{BASE_ADAPTER_DIR}/checkpoint-1004"
OUT_DIR = f"{BASE_ADAPTER_DIR}/harden_run"
FINAL_DIR = f"{BASE_ADAPTER_DIR}/adapter_harden"
HARDENING = "/home/vlad/ai-red-teaming/training_data/hardening_msf.jsonl"
REPLAY_N = 4000
LR = 5e-5
EPOCHS = 2
BS, ACCUM = 8, 2


def main():
    torch.manual_seed(SEED)
    os.makedirs(OUT_DIR, exist_ok=True)

    print(f"Loading base {MODEL_PATH} + adapter {CHECKPOINT}...")
    tokenizer = AutoTokenizer.from_pretrained(MODEL_PATH)
    if tokenizer.pad_token_id is None:
        tokenizer.pad_token = tokenizer.eos_token
    formatting_func = make_formatting(tokenizer)

    model = AutoModelForCausalLM.from_pretrained(
        MODEL_PATH, torch_dtype=torch.bfloat16,
        device_map="auto", attn_implementation="sdpa")
    model.config.use_cache = False
    model = PeftModel.from_pretrained(model, CHECKPOINT, is_trainable=True)
    trainable = sum(p.numel() for p in model.parameters() if p.requires_grad)
    print(f"Trainable params: {trainable/1e6:.1f}M (continued from checkpoint)")

    # --- data: hardening + replay -----------------------------------------
    harden = [json.loads(l) for l in open(HARDENING)]
    orig = load_training_data()
    rng = random.Random(SEED)
    replay_idx = rng.sample(range(len(orig)), min(REPLAY_N, len(orig)))
    replay = [{"instruction": orig[i]["instruction"],
               "response": orig[i]["response"],
               "source": "replay_" + orig[i]["source"]} for i in replay_idx]
    rows = harden + replay
    rng.shuffle(rows)
    print(f"Rows: {len(harden)} hardening + {len(replay)} replay = {len(rows)}")
    from collections import Counter
    print("mix:", Counter(r["source"].split("_")[0] + "_" +
                          r["source"].split("_")[1] if r["source"].startswith("replay")
                          else r["source"] for r in rows).most_common(6))

    from datasets import Dataset
    ds = Dataset.from_list(rows)
    ds = ds.map(formatting_func, batched=True, remove_columns=ds.column_names)
    ds = ds.filter(lambda t: len(t["text"]) > 100)
    ds = ds.shuffle(seed=SEED)
    split = ds.train_test_split(test_size=0.02, seed=SEED)
    train_ds, eval_ds = split["train"], split["test"]
    print(f"Train: {len(train_ds)}  Eval: {len(eval_ds)}")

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
        max_length=1024,
        packing=True,
        dataset_text_field="text",
        bf16=True,
        gradient_checkpointing=True,
        report_to=[],
        seed=SEED,
    )

    trainer = SFTTrainer(model=model, args=args, train_dataset=train_ds,
                         eval_dataset=eval_ds, processing_class=tokenizer)
    print("Starting hardening continued-train...")
    trainer.train()

    print(f"Saving hardened adapter to {FINAL_DIR}")
    trainer.save_model(FINAL_DIR)
    tokenizer.save_pretrained(FINAL_DIR)
    print("Done.")


if __name__ == "__main__":
    main()
