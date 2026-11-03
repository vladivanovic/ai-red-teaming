#!/usr/bin/env python3
"""Standalone v4 LoRA merge.

Avoids the meta-device bug by loading the base model in bf16 with
low_cpu_mem_usage=True and NO device_map (so accelerate never dispatches
hooks onto meta tensors). Peak RAM ~16 GB.
"""
import os
import shutil
import torch
from transformers import AutoModelForCausalLM, AutoTokenizer
from peft import PeftModel

BASE = "/home/vlad/models/Qwen2.5-7B-Instruct"
ADAPTER = "/home/vlad/ai-red-teaming/training_output/lora_adapter"
OUT = "/home/vlad/ai-red-teaming/training_output/merged_hf_v5"
TMP = OUT + "_tmp"

print(f"torch={torch.__version__} cuda={torch.cuda.is_available()}", flush=True)
print("Loading base model in bf16 on CPU (no device_map)...", flush=True)
model = AutoModelForCausalLM.from_pretrained(
    BASE,
    torch_dtype=torch.bfloat16,
    low_cpu_mem_usage=True,
    local_files_only=True,
)
tok = AutoTokenizer.from_pretrained(BASE, local_files_only=True)

print("Loading LoRA adapter...", flush=True)
model = PeftModel.from_pretrained(model, ADAPTER)
print("Merging (merge_and_unload)...", flush=True)
model = model.merge_and_unload()

print(f"Saving merged model to {TMP} ...", flush=True)
if os.path.exists(TMP):
    shutil.rmtree(TMP)
model.save_pretrained(TMP, safe_serialization=True, max_shard_size="5GB")
tok.save_pretrained(TMP)
print("MERGE COMPLETE:", TMP, flush=True)
