#!/usr/bin/env python3
"""Merge the round-6 ABLATED adapter with sharpen2 for the ablation eval (70/30 ablated-heavy).

Creates ONE blend dir under training_output/:
  qwen_r6ab_sharpen2_blend_70_30/final   (70% r6-ablated / 30% sharpen2 LoRA weights)

Element-wise averaging, same mechanics as training/merge_loras_r6.py.
Both parents are r=32 on the same base (target_modules identical, order differs
in adapter_config.json only — the merged dir copies the ablated parent's config).

Prints the output weights sha256 — the eval launcher and the production restore
verify adapters by this hash, not by directory name.

Usage:
  /home/vlad/hermes_venv/bin/python3 training/merge_loras_r6ab.py
"""
import hashlib
import json
from pathlib import Path

import torch
from safetensors.torch import load_file, save_file

REPO = Path("/home/vlad/ai-red-teaming")
R6AB = REPO / "training_output/qwen_r6_ablated/final"
SH = REPO / "training_output/qwen_v9_sharpen2/final"
OUT_DIR = REPO / "training_output/qwen_r6ab_sharpen2_blend_70_30/final"

R6AB_W = 0.70
SH_W = 0.30


def load_tensors(path):
    return load_file(str(path / "adapter_model.safetensors"))


def sha256_of(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def main():
    ab_t = load_tensors(R6AB)
    sh_t = load_tensors(SH)

    # sanity: identical key sets and shapes
    assert set(ab_t.keys()) == set(sh_t.keys()), "tensor key sets differ!"
    print(f"tensors: {len(ab_t)} | keys match: True")
    for k in ab_t:
        assert ab_t[k].shape == sh_t[k].shape, f"shape mismatch at {k}"
    print("shapes match: True")

    cfg = json.loads((R6AB / "adapter_config.json").read_text())

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    blended = {}
    for k in ab_t:
        blended[k] = R6AB_W * ab_t[k] + SH_W * sh_t[k]
        blended[k] = blended[k].contiguous()

    out_weights = OUT_DIR / "adapter_model.safetensors"
    save_file(blended, str(out_weights))
    (OUT_DIR / "adapter_config.json").write_text(json.dumps(cfg, indent=2))

    sample_k = list(blended.keys())[0]
    print(f"\nqwen_r6ab_sharpen2_blend_70_30:")
    print(f"  r6ab_w={R6AB_W} sharpen2_w={SH_W} -> {OUT_DIR}")
    print(f"  sample {sample_k}: r6ab={float(ab_t[sample_k].flatten()[0]):.4f} "
          f"sh={float(sh_t[sample_k].flatten()[0]):.4f} "
          f"blend={float(blended[sample_k].flatten()[0]):.4f}")
    print(f"  weights sha256: {sha256_of(out_weights)}")
    print("\nBlend written.")


if __name__ == "__main__":
    main()
