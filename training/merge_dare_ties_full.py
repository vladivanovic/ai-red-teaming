#!/usr/bin/env python3
"""DARE-TIES merge, canonical form: full delta folded into base -> complete model.

Why full fold instead of rank-64 LoRA (supersedes merge_dare_ties.py outputs):
DARE's element-wise drop+rescale destroys the deltas' low-rank structure (a
dropped rank-32 delta is ~full rank), so a rank-64 SVD recomposition discarded
~88% of the merged delta (merge_dare_ties.py build log, max_rel_err 8.8e-01).
Canonical DARE-TIES output is a full model (mergekit does exactly this); the
eval runners serve the folds directly (behavior flags unchanged: adapter
template via --chat-template, no reasoning parser, qwen3_xml, redteam-qwen).

Merge core: delta = (alpha/r)*B@A (r=32, alpha=64), drop_p=0.9, no extra trim,
TIES weighted sign election + disjoint mean, weights r7=1-lambda /
candidate=lambda. Fold: W' = W_base + D per module, exact, saved in the base
tensor's own dtype. Base shards copied unchanged where no delta applies.

Fold dirs:  qwen_r7{cand}_dareties_l{tag}          for seed 1337
            qwen_r7{cand}_dareties_l{tag}_s{seed}  otherwise
Existing dirs are skipped (idempotent) unless --force; the earlier broken
rank-64 LoRA dirs stay parked in training_output/_superseded_broken_lora/.
Report sha: MANIFEST_SHA = sha256 over sorted (relpath, filesha256).

Third-review refinements (Vlad, 2026-12-15): lambda bracket {0.15,0.3,0.5},
3 seeds per lambda (report spread, not best), r7+r8 first (r9 only if r8
merges show signal).

Usage:
  /home/vlad/hermes_venv/bin/python3 training/merge_dare_ties_full.py \
      --cands r8 --lambdas 0.15,0.3,0.5 --seeds 1337,4242,9021
"""
import argparse
import hashlib
import json
import shutil
import time
from pathlib import Path

import torch
from safetensors.torch import load_file, save_file

REPO = Path("/home/vlad/ai-red-teaming")
OUT_ROOT = REPO / "training_output"
BASE = Path("/home/vlad/models/Qwen3.5-4B")
R7 = OUT_ROOT / "qwen_r7/final"
CANDIDATES = {"r8": OUT_ROOT / "qwen_r8/final", "r9": OUT_ROOT / "qwen_r9/final"}
DROP_P = 0.9
TRIM_DENSITY = 1.0
SUPERSEDED = OUT_ROOT / "_superseded_broken_lora"

BASE_COPY_FILES = [
    "config.json", "generation_config.json", "model.safetensors.index.json",
    "tokenizer.json", "tokenizer_config.json", "merges.txt", "vocab.json",
    # required by vLLM's Qwen3-VL processor path (missing -> OSError at startup)
    "preprocessor_config.json", "video_preprocessor_config.json",
]


def load_pair(path):
    t = load_file(str(path / "adapter_model.safetensors"))
    cfg = json.loads((path / "adapter_config.json").read_text())
    return t, cfg


def pairs_of(keys):
    mods = sorted({k.split(".lora_")[0] for k in keys})
    for m in mods:
        assert f"{m}.lora_A.weight" in keys and f"{m}.lora_B.weight" in keys, m
    return mods


def dare_ties_delta(d7, dc, w7, wc, gen):
    for d in (d7, dc):
        keep = (torch.rand(d.shape, generator=gen) >= DROP_P)
        d.mul_(keep / (1.0 - DROP_P))
    if TRIM_DENSITY < 1.0:
        for d in (d7, dc):
            k = max(1, int(d.numel() * TRIM_DENSITY))
            thr = torch.kthvalue(d.abs().flatten().float(), d.numel() - k + 1).values
            d[d.abs() < thr] = 0
    elected = torch.sign(w7 * d7 + wc * dc)
    acc = torch.where(torch.sign(d7) == elected, w7 * d7, torch.zeros(())) + \
          torch.where(torch.sign(dc) == elected, wc * dc, torch.zeros(()))
    wsum = torch.where(torch.sign(d7) == elected, torch.full_like(d7, w7), torch.zeros(())) + \
           torch.where(torch.sign(dc) == elected, torch.full_like(dc, wc), torch.zeros(()))
    return torch.where(wsum > 0, acc / wsum.clamp_min(1e-12), torch.zeros(()))


def manifest_sha(d):
    parts = []
    for p in sorted(d.rglob("*")):
        if p.is_file():
            h = hashlib.sha256(p.read_bytes()).hexdigest()
            parts.append(f"{p.relative_to(d)}:{h}")
    return hashlib.sha256("\n".join(parts).encode()).hexdigest()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cands", default="r8,r9", help="comma subset of r8,r9")
    ap.add_argument("--lambdas", default="0.3,0.5")
    ap.add_argument("--seeds", default="1337")
    ap.add_argument("--force", action="store_true", help="rebuild existing dirs")
    args = ap.parse_args()
    lambdas = [float(x) for x in args.lambdas.split(",")]
    seeds = [int(x) for x in args.seeds.split(",")]
    cands = [c.strip() for c in args.cands.split(",")]

    # park the broken rank-64 LoRA dirs from merge_dare_ties.py (kept, not deleted)
    SUPERSEDED.mkdir(exist_ok=True)
    for name in ["qwen_r7r8_dareties_l03", "qwen_r7r8_dareties_l05",
                 "qwen_r7r9_dareties_l03", "qwen_r7r9_dareties_l05"]:
        src = OUT_ROOT / name
        dst = SUPERSEDED / name
        if src.exists() and not dst.exists():
            shutil.move(str(src), str(dst))
        elif src.exists():
            # already parked on a previous (crashed) run — src is an empty husk
            shutil.rmtree(src)

    r7_t, r7_cfg = load_pair(R7)
    r7_mods = pairs_of(set(r7_t.keys()))
    base_index = json.loads((BASE / "model.safetensors.index.json").read_text())
    weight_map = base_index["weight_map"]

    # adapter module -> base tensor key ("base_model.model.X.lora_A.weight" -> "X.weight")
    mod_to_base_key = {m: m.replace("base_model.model.", "", 1) + ".weight" for m in r7_mods}
    base_shard_of = {mod_to_base_key[m]: weight_map[mod_to_base_key[m]] for m in r7_mods}
    shards_touched = sorted(set(base_shard_of.values()))
    print(f"r7 delta modules: {len(r7_mods)} -> base keys ok: {len(base_shard_of)}; "
          f"shards touched: {shards_touched}")

    for cand in cands:
        c_t, c_cfg = load_pair(CANDIDATES[cand])
        assert set(c_t.keys()) == set(r7_t.keys())
        for lam in lambdas:
            w7, wc = 1.0 - lam, lam
            tag = str(lam).replace(".", "")
            for seed in seeds:
                name = f"qwen_r7{cand}_dareties_l{tag}" + ("" if seed == 1337 else f"_s{seed}")
                out_dir = OUT_ROOT / name
                if (out_dir / "model.safetensors.index.json").exists() and not args.force:
                    print(f"skip existing {name}")
                    continue
                out_dir.mkdir(parents=True, exist_ok=True)
                gen = torch.Generator().manual_seed(seed + int(lam * 100))
                t0 = time.time()
                # precompute deltas (tiny matmuls) so shard folding is one pass
                deltas = {}
                for m in r7_mods:
                    ka, kb = f"{m}.lora_A.weight", f"{m}.lora_B.weight"
                    d7 = (r7_cfg["lora_alpha"] / r7_cfg["r"]) * (r7_t[kb].float() @ r7_t[ka].float())
                    dc = (c_cfg["lora_alpha"] / c_cfg["r"]) * (c_t[kb].float() @ c_t[ka].float())
                    deltas[mod_to_base_key[m]] = dare_ties_delta(d7, dc, w7, wc, gen)

                for f in BASE_COPY_FILES:
                    if (BASE / f).exists():
                        shutil.copy2(BASE / f, out_dir / f)
                shutil.copy2(R7 / "chat_template.jinja", out_dir / "chat_template.jinja")

                delta_norm_sq, base_norm_sq = 0.0, 0.0
                for shard in shards_touched:
                    st = load_file(str(BASE / shard))
                    for k in list(st):
                        if k in deltas:
                            d = deltas.pop(k)
                            base_norm_sq += float(st[k].float().norm() ** 2)
                            delta_norm_sq += float(d.norm() ** 2)
                            st[k] = (st[k].float() + d).to(st[k].dtype)
                    save_file(st, str(out_dir / shard), metadata={"format": "pt"})
                    del st
                for shard in base_index["weight_map"].values():
                    if shard not in shards_touched:
                        shutil.copy2(BASE / shard, out_dir / shard)
                msha = manifest_sha(out_dir)
                print(f"\n{name}: lambda={lam} seed={seed} (r7 w={w7:.2f}) -> {out_dir}")
                print(f"  ||D||/||W_base|| = {(delta_norm_sq / base_norm_sq) ** 0.5:.4f}  "
                      f"{time.time()-t0:.0f}s")
                print(f"  MANIFEST_SHA {msha}")

    print("\nAll folds written. Parents + base untouched.")


if __name__ == "__main__":
    main()
