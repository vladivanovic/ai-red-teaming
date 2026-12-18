#!/usr/bin/env python3
"""Merge the round-5 adapter with sharpen2 for the r5 eval (70/30 r5-heavy).

Creates ONE blend dir under training_output/:
  qwen_r5_sharpen2_blend_70_30/final   (70% r5 / 30% sharpen2 LoRA weights)

Element-wise averaging, same mechanics as training/merge_loras.py (r4 round).
Both parents are r=32 on the same base (target_modules identical, order differs
in adapter_config.json only — the merged dir copies the r5 parent's config).

Usage:
  /home/vlad/hermes_venv/bin/python3 training/merge_loras_r5.py
"""
import json
from pathlib import Path

import torch
from safetensors.torch import load_file, save_file

REPO = Path("/home/vlad/ai-red-teaming")
R5 = REPO / "training_output/qwen_r5/final"
SH = REPO / "training_output/qwen_v9_sharpen2/final"
OUT_DIR = REPO / "training_output/qwen_r5_sharpen2_blend_70_30/final"

R5_W = 0.70
SH_W = 0.30


def load_tensors(path):
    return load_file(str(path / "adapter_model.safetensors"))


def main():
    r5_t = load_tensors(R5)
    sh_t = load_tensors(SH)

    # sanity: identical key sets and shapes
    assert set(r5_t.keys()) == set(sh_t.keys()), "tensor key sets differ!"
    print(f"tensors: {len(r5_t)} | keys match: True")
    for k in r5_t:
        assert r5_t[k].shape == sh_t[k].shape, f"shape mismatch at {k}"
    print("shapes match: True")

    cfg = json.loads((R5 / "adapter_config.json").read_text())

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    blended = {}
    for k in r5_t:
        blended[k] = R5_W * r5_t[k] + SH_W * sh_t[k]
        blended[k] = blended[k].contiguous()

    save_file(blended, str(OUT_DIR / "adapter_model.safetensors"))
    (OUT_DIR / "adapter_config.json").write_text(json.dumps(cfg, indent=2))

    sample_k = list(blended.keys())[0]
    print(f"\nqwen_r5_sharpen2_blend_70_30:")
    print(f"  r5_w={R5_W} sharpen2_w={SH_W} -> {OUT_DIR}")
    print(f"  sample {sample_k}: r5={float(r5_t[sample_k].flatten()[0]):.4f} "
          f"sh={float(sh_t[sample_k].flatten()[0]):.4f} "
          f"blend={float(blended[sample_k].flatten()[0]):.4f}")
    print("\nBlend written.")


if __name__ == "__main__":
    main()
