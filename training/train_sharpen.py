#!/usr/bin/env python3
"""v9 selection-sharpening CONTINUATION: resume from qwen_v9/final as a trainable
adapter, train on the contrastive sharpen mix at LR 5e-5, save to a NEW dir
(qwen_v9_sharpen) so qwen_v9/final stays untouched for A/B + rollback (Vlad spec).

Same safety rails as the main trainer: marker-bearing template + abort guard.
RUN:
  sudo scripts/drop_cache.sh
  env -u PYTHONPATH /home/vlad/hermes_venv/bin/python3 training/train_sharpen.py
FLAGS: --base REPO --adapter PATH (resume point) --data PATH --output-dir PATH
  (defaults -> training_output/qwen_v9_sharpen). Same rails as the main
  trainer.
NEEDS: the sharpen mix built by training/gen_sharpen_data.py.
"""
import argparse
import json
import os
import sys

DEFAULT_BASE = "/home/vlad/models/Qwen3.5-4B"
DEFAULT_ADAPTER = "/home/vlad/ai-red-teaming/training_output/qwen_v9/final"
DEFAULT_DATA = "/home/vlad/ai-red-teaming/training_data/v9_sharpen_train.jsonl"
DEFAULT_OUTPUT = "/home/vlad/ai-red-teaming/training_output/qwen_v9_sharpen"
TPL = "/home/vlad/hermes_venv/lib/python3.12/site-packages/trl/chat_templates/qwen3_5_nothink_training.jinja"

p = argparse.ArgumentParser()
p.add_argument("--base", default=DEFAULT_BASE)
p.add_argument("--adapter", default=DEFAULT_ADAPTER)
p.add_argument("--data", default=DEFAULT_DATA)
p.add_argument("--output-dir", default=DEFAULT_OUTPUT)
p.add_argument("--epochs", type=float, default=1.0)
p.add_argument("--lr", type=float, default=5e-5)  # Vlad spec: lower than main run's 1e-4
p.add_argument("--warmup-steps", type=int, default=10)
p.add_argument("--save-steps", type=int, default=40)
args = p.parse_args()

import torch  # noqa: E402
from datasets import Dataset  # noqa: E402
from peft import PeftModel  # noqa: E402
from transformers import AutoTokenizer  # noqa: E402
from trl import SFTConfig, SFTTrainer  # noqa: E402
try:
    from transformers import Qwen3_5ForConditionalGeneration as ModelCls
except ImportError:
    from transformers import AutoModelForImageTextToText as ModelCls

tokenizer = AutoTokenizer.from_pretrained(args.base)
with open(TPL) as f:
    tokenizer.chat_template = f.read()
if "{% generation %}" not in (tokenizer.chat_template or ""):
    print("[sharpen] ABORT: marker-less template")
    sys.exit(4)
print("[sharpen] marker-bearing template applied")

model = ModelCls.from_pretrained(args.base, dtype=torch.bfloat16,
                                 attn_implementation="sdpa")
model.config.use_cache = False
for name, param in model.named_parameters():
    if "visual" in name or "vision_tower" in name:
        param.requires_grad_(False)

# CONTINUATION: attach the existing adapter as TRAINABLE (final/ untouched)
model = PeftModel.from_pretrained(model, args.adapter, is_trainable=True)
model.print_trainable_parameters()

train_ds = Dataset.from_list([json.loads(l) for l in open(args.data)])
print(f"[sharpen] rows: {len(train_ds)}")

cfg = SFTConfig(
    output_dir=args.output_dir,
    per_device_train_batch_size=1,
    gradient_accumulation_steps=8,
    num_train_epochs=args.epochs,
    learning_rate=args.lr,
    lr_scheduler_type="cosine",
    warmup_steps=args.warmup_steps,
    logging_steps=10,
    save_strategy="steps",
    save_steps=args.save_steps,
    save_total_limit=2,
    eval_strategy="no",
    bf16=True,
    gradient_checkpointing=True,
    gradient_checkpointing_kwargs={"use_reentrant": False},
    optim="adamw_torch_fused",
    use_liger_kernel=True,
    assistant_only_loss=True,
    packing=False,
    max_length=32768,
    report_to=[],
    seed=42,
)
trainer = SFTTrainer(model=model, args=cfg, train_dataset=train_ds,
                     processing_class=tokenizer)
trainer.train()

final_dir = os.path.join(args.output_dir, "final")
trainer.save_model(final_dir)
tokenizer.save_pretrained(final_dir)
print(f"[sharpen] done -> {final_dir}")

# GDN guard: saved adapter must contain linear_attn keys
path = os.path.join(final_dir, "adapter_model.safetensors")
with open(path, "rb") as f:
    hlen = int.from_bytes(f.read(8), "little")
    keys = json.loads(f.read(hlen))
gdn = [k for k in keys if "linear_attn" in k]
print(f"[check] adapter: {len([k for k in keys if k != '__metadata__'])} tensors, "
      f"{len(gdn)} linear_attn ({'PASS' if gdn else '*** FAIL ***'})")
