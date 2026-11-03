#!/usr/bin/env python3
"""Train Nemotron-Nano-4B-v1.1 on the v5 red-team MCP corpus.

Minimal-diff sibling of train_qwen25_7b_qlora_legacy.py (Qwen2.5-7B + Unsloth QLoRA).
Data layer is REUSED VERBATIM from train_qwen25_7b_qlora_legacy.load_training_data()
(caps, synthetic generators, priority paraphrase explosion, adversarial
negatives) so the corpus cannot drift between the two models.

Changed for Nemotron (LlamaForCausalLM, text-only):
  - formatting: model's OWN chat template via apply_chat_template
    (train_qwen25_7b_qlora_legacy hard-codes Qwen <|im_start|> ChatML - wrong tokens here)
  - model layer: AutoModelForCausalLM + peft bf16 LoRA (no unsloth, no 4-bit;
    4B fits comfortably in bf16 on the 64GB Orin)
  - output: training_output/lora_adapter_nemotron (never touches the 7B dirs)

Run with the vllm_env python (has unsloth for the imported data module):
  /home/vlad/vllm_env/bin/python train_nemotron_mcp.py
"""

import os
import sys
import types

# Stub unsloth BEFORE importing train_qwen25_7b_qlora_legacy: its module header does
# `from unsloth import FastLanguageModel`, but we never call it (we use plain
# transformers). This lets the v5 data pipeline import under hermes_venv,
# whose torch build does not hit the Tegra NVML fabric-info crash that the
# vllm_env torch hits at trainer init.
if "unsloth" not in sys.modules:
    _stub = types.ModuleType("unsloth")

    class _FastLanguageModel:  # pragma: no cover - placeholder, never used
        pass

    _stub.FastLanguageModel = _FastLanguageModel
    sys.modules["unsloth"] = _stub

import torch
from datasets import load_dataset  # noqa: F401  (used inside load_training_data)
from peft import LoraConfig, get_peft_model
from transformers import AutoModelForCausalLM, AutoTokenizer
from trl import SFTConfig, SFTTrainer

sys.path.insert(0, "/home/vlad/ai-red-teaming")
from train_qwen25_7b_qlora_legacy import (  # noqa: E402
    BATCH_SIZE,
    GRAD_ACCUM,
    LEARNING_RATE,
    LORA_ALPHA,
    LORA_DROPOUT,
    LORA_RANK,
    MAX_SEQ_LENGTH,
    NUM_EPOCHS,
    SEED,
    SYSTEM_PROMPT,
    load_training_data,
)

MODEL_PATH = "/home/vlad/models/nvidia-Llama-3.1-Nemotron-Nano-4B-v1.1"
OUTPUT_BASE = "/home/vlad/ai-red-teaming/training_output"
ADAPTER_DIR = f"{OUTPUT_BASE}/lora_adapter_nemotron"


def make_formatting(tokenizer):
    """Nemotron chat format via its own tokenizer template.

    Mirrors the v5 row semantics: per-row system prompt when present, else
    SYSTEM_PROMPT. Per-token masking is handled by SFTTrainer's
    assistant_only_loss=False default (full-sequence packing, as in v5).
    """
    def fmt(examples):
        out = []
        systems = examples.get("system")
        for i, (inst, resp) in enumerate(zip(examples["instruction"], examples["response"])):
            sys_p = SYSTEM_PROMPT
            if systems is not None:
                cand = systems[i]
                if cand:
                    sys_p = cand
            text = tokenizer.apply_chat_template(
                [
                    {"role": "system", "content": sys_p},
                    {"role": "user", "content": inst},
                    {"role": "assistant", "content": resp},
                ],
                tokenize=False,
            )
            out.append(text)
        return {"text": out}
    return fmt


def main():
    torch.manual_seed(SEED)
    os.makedirs(ADAPTER_DIR, exist_ok=True)

    print(f"Loading {MODEL_PATH} (bf16 LoRA)...")
    tokenizer = AutoTokenizer.from_pretrained(MODEL_PATH)
    if tokenizer.pad_token_id is None:
        tokenizer.pad_token = tokenizer.eos_token
    formatting_func = make_formatting(tokenizer)

    model = AutoModelForCausalLM.from_pretrained(
        MODEL_PATH,
        torch_dtype=torch.bfloat16,
        device_map="auto",
        attn_implementation="sdpa",
    )
    model.config.use_cache = False

    peft_config = LoraConfig(
        r=LORA_RANK,
        lora_alpha=LORA_ALPHA,
        lora_dropout=LORA_DROPOUT,
        target_modules=["q_proj", "k_proj", "v_proj", "o_proj",
                        "gate_proj", "up_proj", "down_proj"],
        bias="none",
        task_type="CAUSAL_LM",
        use_rslora=True,
    )
    model = get_peft_model(model, peft_config)
    trainable = sum(p.numel() for p in model.parameters() if p.requires_grad)
    print(f"Trainable params: {trainable/1e6:.1f}M")

    # --- DATA: identical corpus to the v5 Qwen run ------------------------
    dataset = load_training_data()
    dataset = dataset.map(formatting_func, batched=True,
                          remove_columns=dataset.column_names)
    dataset = dataset.filter(lambda t: len(t["text"]) > 200)
    dataset = dataset.shuffle(seed=SEED)
    split = dataset.train_test_split(test_size=0.02, seed=SEED)
    train_ds, eval_ds = split["train"], split["test"]
    print(f"Train: {len(train_ds)}  Eval: {len(eval_ds)}")

    steps_per_epoch = max(1, len(train_ds) // (BATCH_SIZE * GRAD_ACCUM))
    total_steps = steps_per_epoch * NUM_EPOCHS
    warmup_steps = max(1, int(0.03 * total_steps))
    print(f"Steps/epoch: {steps_per_epoch}  total: {total_steps}  warmup: {warmup_steps}")

    training_args = SFTConfig(
        output_dir=ADAPTER_DIR,
        per_device_train_batch_size=BATCH_SIZE,
        per_device_eval_batch_size=BATCH_SIZE,
        gradient_accumulation_steps=GRAD_ACCUM,
        num_train_epochs=NUM_EPOCHS,
        learning_rate=LEARNING_RATE,
        warmup_steps=warmup_steps,
        logging_steps=10,
        save_strategy="steps",
        save_steps=200,
        save_total_limit=3,
        max_length=MAX_SEQ_LENGTH,
        packing=True,
        dataset_text_field="text",
        bf16=True,
        gradient_checkpointing=True,
        report_to=[],
        seed=SEED,
    )

    trainer = SFTTrainer(
        model=model,
        args=training_args,
        train_dataset=train_ds,
        eval_dataset=eval_ds,
        processing_class=tokenizer,
    )

    print("Starting Nemotron MCP training (v5 corpus)...")
    trainer.train()

    print(f"Saving LoRA adapter to {ADAPTER_DIR}/adapter")
    trainer.save_model(f"{ADAPTER_DIR}/adapter")
    tokenizer.save_pretrained(f"{ADAPTER_DIR}/adapter")
    print("Done.")


if __name__ == "__main__":
    main()
