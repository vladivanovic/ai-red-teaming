#!/usr/bin/env python3
"""Phase 2: long-context behavior training from phase-1 adapter.

Continues from adapter_v6_p1 on full Hermes-length sessions (4K-64K tokens).
Uses Liger fused cross-entropy if available (memory saver at 16K+ vocab);
falls back to capped 16K if Liger unavailable.
Output: training_output/lora_adapter_nemotron/adapter_v6

Run: screen -dmS train_v6_p2 bash -c '/home/vlad/hermes_venv/bin/python3 train_v6_phase2.py > /home/vlad/train_v6_p2.log 2>&1'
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
    SEED,
)

PHASE1_DIR = f"{BASE_ADAPTER_DIR}/adapter_v6_p1"
PHASE2_FILE = "/home/vlad/ai-red-teaming/training_data/v6_phase2.jsonl"
OUT_DIR = f"{BASE_ADAPTER_DIR}/v6_phase2"
FINAL_DIR = f"{BASE_ADAPTER_DIR}/adapter_v6"
LR = 3e-5
EPOCHS = 2
BS, ACCUM = 1, 8   # 1 * max_len tokens/fwd, 8 accumulation
# max_len: set high; group_by_length will bucket. We cap at 36864 (below 64K serving).
# If Liger works, 36864 fits; without Liger, we'll cap at 16384 to avoid logit OOM.


def try_liger():
    """Try to apply Liger fused CE; return True if successful."""
    try:
        from liger_kernel.transformers import apply_liger_kernel_to_llama
        apply_liger_kernel_to_llama(fused_linear_cross_entropy=True)
        print("Liger fused CE applied.")
        return True
    except Exception as e:
        print(f"Liger unavailable ({type(e).__name__}): falling back to native CE.")
        return False


def main():
    torch.manual_seed(SEED)
    os.makedirs(OUT_DIR, exist_ok=True)

    liger_ok = try_liger()
    max_len = 65536 if liger_ok else 16384
    print(f"Phase 2 max_length: {max_len} (Liger={'yes' if liger_ok else 'no'})")

    print(f"Loading base {MODEL_PATH} + phase-1 adapter {PHASE1_DIR}...")
    tokenizer = AutoTokenizer.from_pretrained(MODEL_PATH)
    if tokenizer.pad_token_id is None:
        tokenizer.pad_token = tokenizer.eos_token

    model = AutoModelForCausalLM.from_pretrained(
        MODEL_PATH, torch_dtype=torch.bfloat16,
        device_map="auto", attn_implementation="sdpa")
    model.config.use_cache = False
    model = PeftModel.from_pretrained(model, PHASE1_DIR, is_trainable=True)
    trainable = sum(p.numel() for p in model.parameters() if p.requires_grad)
    print(f"Trainable params: {trainable/1e6:.1f}M (continued from phase 1)")

    # --- load phase2 data -----------------------------------------------------
    p2 = [json.loads(l) for l in open(PHASE2_FILE)]
    before = len(p2)
    p2 = [r for r in p2 if len(tokenizer(r["text"])["input_ids"]) <= max_len]
    print(f"rows: {before} -> {len(p2)} after max_len filter")
    # no separate replay for phase 2; the long rows are the targeted behavior
    from datasets import Dataset
    ds = Dataset.from_list(p2)
    ds = ds.shuffle(seed=SEED)
    split = ds.train_test_split(test_size=0.05, seed=SEED)
    train_ds, eval_ds = split["train"], split["test"]
    print(f"Train: {len(train_ds)}  Eval: {len(eval_ds)}")
    print("mix:", Counter(r["source"] for r in p2).most_common())

    # --- render to text field if needed ---------------------------------------
    # p2 already has "text" (rendered with tools). Ensure it's text-only.
    if "text" not in train_ds.column_names:
        raise ValueError("phase2 rows must have 'text' field")

    args = SFTConfig(
        output_dir=OUT_DIR,
        per_device_train_batch_size=BS,
        per_device_eval_batch_size=BS,
        gradient_accumulation_steps=ACCUM,
        num_train_epochs=EPOCHS,
        learning_rate=LR,
        warmup_steps=10,
        logging_steps=5,
        save_strategy="steps",
        save_steps=50,
        save_total_limit=2,
        max_length=max_len,
        packing=False,
        dataset_text_field="text",
        bf16=True,
        gradient_checkpointing=True,
        report_to=[],
        seed=SEED,
    )

    trainer = SFTTrainer(model=model, args=args, train_dataset=train_ds,
                         eval_dataset=eval_ds, processing_class=tokenizer)
    print("Starting phase 2 long-context training...")
    trainer.train()

    print(f"Saving final v6 adapter to {FINAL_DIR}")
    trainer.save_model(FINAL_DIR)
    tokenizer.save_pretrained(FINAL_DIR)
    print("Phase 2 done.")


if __name__ == "__main__":
    from collections import Counter  # noqa: E402
    main()