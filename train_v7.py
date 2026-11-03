#!/usr/bin/env python3
"""v7: close the real-prompt distribution gap (continued from adapter_v6b).

Trains on rows built from the REAL Hermes system prompt (verbatim skills index,
+ Discord session block, + full realistic tool wall) so the model sees the exact
serving condition, plus SystemChat / System-Prompt-Library diversity rows and
replay of the v6 wins.

Output: training_output/lora_adapter_nemotron/adapter_v6c
Run: screen -dmS train_v7 bash -c '/home/vlad/hermes_venv/bin/python3 train_v7.py > /home/vlad/train_v7.log 2>&1'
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
from train_nemotron_mcp import ADAPTER_DIR as BASE_ADAPTER_DIR, MODEL_PATH, SEED  # noqa: E402

FROM = f"{BASE_ADAPTER_DIR}/adapter_v6b"
OUT_DIR = f"{BASE_ADAPTER_DIR}/v7_run"
FINAL_DIR = f"{BASE_ADAPTER_DIR}/adapter_v6c"
TRAIN_FILE = "/home/vlad/ai-red-teaming/training_data/v7_train.jsonl"
LR = 2.5e-5
EPOCHS = 2
BS, ACCUM = 2, 2          # 2 x 16384 max; rows <= ~9.2K so real fwd ~18K tokens
MAXLEN = 16384


def try_liger():
    try:
        from liger_kernel.transformers import apply_liger_kernel_to_llama
        apply_liger_kernel_to_llama(fused_linear_cross_entropy=True)
        print("Liger fused CE applied.")
        return True
    except Exception as e:
        print(f"Liger unavailable ({type(e).__name__}) - native CE")
        return False


def main():
    torch.manual_seed(SEED)
    os.makedirs(OUT_DIR, exist_ok=True)
    try_liger()

    tokenizer = AutoTokenizer.from_pretrained(MODEL_PATH)
    if tokenizer.pad_token_id is None:
        tokenizer.pad_token = tokenizer.eos_token

    model = AutoModelForCausalLM.from_pretrained(
        MODEL_PATH, torch_dtype=torch.bfloat16, device_map="auto", attn_implementation="sdpa")
    model.config.use_cache = False
    model = PeftModel.from_pretrained(model, FROM, is_trainable=True)
    print(f"Trainable: {sum(p.numel() for p in model.parameters() if p.requires_grad)/1e6:.1f}M")

    rows = [json.loads(l) for l in open(TRAIN_FILE)]
    before = len(rows)
    rows = [r for r in rows if len(tokenizer(r["text"])["input_ids"]) <= MAXLEN]
    print(f"rows: {before} -> {len(rows)} (<= {MAXLEN} tok)")
    from collections import Counter
    print("mix:", Counter(r["source"] for r in rows).most_common())

    from datasets import Dataset
    ds = Dataset.from_list(rows).shuffle(seed=SEED)
    split = ds.train_test_split(test_size=0.02, seed=SEED)

    args = SFTConfig(
        output_dir=OUT_DIR, per_device_train_batch_size=BS, per_device_eval_batch_size=1,
        gradient_accumulation_steps=ACCUM, num_train_epochs=EPOCHS, learning_rate=LR,
        warmup_steps=15, logging_steps=10, save_strategy="steps", save_steps=80,
        save_total_limit=2, max_length=MAXLEN, packing=True, dataset_text_field="text",
        bf16=True, gradient_checkpointing=True, report_to=[], seed=SEED)
    trainer = SFTTrainer(model=model, args=args, train_dataset=split["train"],
                         eval_dataset=split["test"], processing_class=tokenizer)
    print("Starting v7 training (real-prompt distribution)...")
    trainer.train()
    trainer.save_model(FINAL_DIR)
    tokenizer.save_pretrained(FINAL_DIR)
    print("v7 done ->", FINAL_DIR)


if __name__ == "__main__":
    main()
