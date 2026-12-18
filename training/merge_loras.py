#!/usr/bin/env python3
"""Merge two r=32 LoRA adapters on the same base by element-wise averaging.

Creates blend output dirs under training_output/:
  qwen_r4_sharpen2_blend_50_50/final
  qwen_r4_sharpen2_blend_70_30/final   (r4-heavy)
  qwen_r4_sharpen2_blend_30_70/final   (sharpen2-heavy)

Each dir gets adapter_model.safetensors (averaged tensors) + adapter_config.json
(copied from r4 parent; both parents share identical config/keys/rank/alpha).

Usage:
  /home/vlad/hermes_venv/bin/python3 training/merge_loras.py
"""
import json
import shutil
from pathlib import Path

import torch
from safetensors.torch import load_file, save_file

REPO = Path("/home/vlad/ai-red-teaming")
R4 = REPO / "training_output/qwen_r4/final"
SH = REPO / "training_output/qwen_v9_sharpen2/final"
OUT_ROOT = REPO / "training_output"

BLENDS = [
    ("qwen_r4_sharpen2_blend_50_50", 0.50, 0.50),
    ("qwen_r4_sharpen2_blend_70_30", 0.70, 0.30),   # r4-heavy
    ("qwen_r4_sharpen2_blend_30_70", 0.30, 0.70),   # sharpen2-heavy
]


def load_tensors(path):
    return load_file(str(path / "adapter_model.safetensors"))


def main():
    r4_t = load_tensors(R4)
    sh_t = load_tensors(SH)

    # sanity: identical key sets
    assert set(r4_t.keys()) == set(sh_t.keys()), "tensor key sets differ!"
    print(f"tensors: {len(r4_t)} | keys match: True")

    # sanity: identical shapes
    for k in r4_t:
        assert r4_t[k].shape == sh_t[k].shape, f"shape mismatch at {k}"
    print("shapes match: True")

    # load adapter config from r4 parent (parents are structurally identical)
    cfg = json.loads((R4 / "adapter_config.json").read_text())

    for name, r_w, s_w in BLENDS:
        out_dir = OUT_ROOT / name / "final"
        out_dir.mkdir(parents=True, exist_ok=True)

        blended = {}
        for k in r4_t:
            blended[k] = r_w * r4_t[k] + s_w * sh_t[k]
            blended[k] = blended[k].contiguous()

        save_file(blended, str(out_dir / "adapter_model.safetensors"))
        (out_dir / "adapter_config.json").write_text(json.dumps(cfg, indent=2))

        # spot check a couple of tensors
        sample_k = list(blended.keys())[0]
        print(f"\n{name}:")
        print(f"  r4_w={r_w} sharpen2_w={s_w} -> {out_dir}")
        print(f"  sample {sample_k}: r4={float(r4_t[sample_k].flatten()[0]):.4f} "
              f"sh={float(sh_t[sample_k].flatten()[0]):.4f} "
              f"blend={float(blended[sample_k].flatten()[0]):.4f}")

    print("\nAll blends written.")


if __name__ == "__main__":
    main()
