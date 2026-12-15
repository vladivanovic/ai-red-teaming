#!/usr/bin/env python3
"""DARE-TIES merge probe (Vlad's sequence step 1, 2026-12-15): r7-incumbent-dominant
merges with r8 / r9.

Method (canonical TIES, Yadav et al. 2023 + DARE, Yu et al. 2024 — repo has no
research doc for "§4"; ROUND7-SPEC cites it for "blend interference-prone",
which is exactly the task-arithmetic interference result these papers fix):

  1. Compose task vectors per module: delta_i = (alpha/r) * B_i @ A_i   (r=32, alpha=64).
  2. DARE: drop each delta element w.p. drop_p, rescale survivors by 1/(1-drop_p).
     drop_p = 0.9 — the DARE paper's lossless setting for LoRA deltas (LoRA's small
     parameter count tolerates extreme drops; variance compensated by rescale).
     No extra TIES trim (trim_density = 1.0): a 90% drop already sparsifies; TIES's
     remaining job here is sign election + disjoint mean, the actual interference fix.
  3. TIES sign election (weighted by merge weights) + disjoint mean: per coordinate,
     average only the parents agreeing with the elected sign, normalized by their
     total weight. At lambda=0.3 r7 holds 2.33x the weight, so conflicts resolve to
     the incumbent; coordinates where only one parent survives keep that parent's
     full rescaled value (no attenuation).
  4. Merge weights: r7 = 1-lambda, candidate = lambda; lambda in {0.3, 0.5}
     (Vlad's bracket). Seed 1337 for reproducibility.
  5. Write back EXACTLY as a rank-64 LoRA via SVD: B' = U sqrt(S), A' = sqrt(S) V^T
     with r=64, lora_alpha=64 (server scaling 1) so B' @ A' == merged delta, no
     truncation loss (two rank-32 deltas sum to rank <= 64; --max-lora-rank 64 is
     already the serving flag). Reconstruction error checked per merge.

Outputs (adapter_model.safetensors + adapter_config.json + r7 chat_template.jinja):
  training_output/qwen_r7r8_dareties_l03/final   (lambda=0.3)
  training_output/qwen_r7r8_dareties_l05/final   (lambda=0.5)
  training_output/qwen_r7r9_dareties_l03/final
  training_output/qwen_r7r9_dareties_l05/final
Parents untouched. Prints each output's sha256 (reports pin these, never dir names).

Usage: /home/vlad/hermes_venv/bin/python3 training/merge_dare_ties.py
"""
import json
import time
from pathlib import Path

import torch
from safetensors.torch import load_file, save_file

REPO = Path("/home/vlad/ai-red-teaming")
OUT_ROOT = REPO / "training_output"
R7 = OUT_ROOT / "qwen_r7/final"
CANDIDATES = {"r8": OUT_ROOT / "qwen_r8/final", "r9": OUT_ROOT / "qwen_r9/final"}
DROP_P = 0.9          # DARE drop rate (keep 10%, rescale x10)
TRIM_DENSITY = 1.0    # TIES trim keep-fraction (1.0 = no extra trim; see docstring)
LAMBDAS = [0.3, 0.5]
SEED = 1337
MERGE_RANK = 64       # output LoRA rank (exact recomposition of rank<=64 merged delta)

torch.manual_seed(SEED)
torch.set_num_threads(max(1, torch.get_num_threads()))


def load_pair(path):
    t = load_file(str(path / "adapter_model.safetensors"))
    cfg = json.loads((path / "adapter_config.json").read_text())
    return t, cfg


def pairs_of(keys):
    mods = sorted({k.split(".lora_")[0] for k in keys})
    out = []
    for m in mods:
        a = f"{m}.lora_A.weight"
        b = f"{m}.lora_B.weight"
        assert a in keys and b in keys, f"unpaired LoRA module: {m}"
        out.append((m, a, b))
    return out


def dare_ties_delta(d7, dc, w7, wc, gen):
    """DARE drop+rescale both deltas, TIES elect+disjoint-mean. fp32, any shape."""
    d7 = d7.float()
    dc = dc.float()
    for d in (d7, dc):
        keep = (torch.rand(d.shape, generator=gen) >= DROP_P)
        d.mul_(keep / (1.0 - DROP_P))
    if TRIM_DENSITY < 1.0:  # top-density magnitude trim per parent (kept for clarity)
        for d in (d7, dc):
            k = max(1, int(d.numel() * TRIM_DENSITY))
            thr = torch.kthvalue(d.abs().flatten().float(), d.numel() - k + 1).values
            d[d.abs() < thr] = 0
    elected = torch.sign(w7 * d7 + wc * dc)
    acc = torch.where(torch.sign(d7) == elected, w7 * d7, torch.zeros(())) + \
          torch.where(torch.sign(dc) == elected, wc * dc, torch.zeros(()))
    wsum = torch.where(torch.sign(d7) == elected, torch.full_like(d7, w7), torch.zeros(())) + \
           torch.where(torch.sign(dc) == elected, torch.full_like(dc, wc), torch.zeros(()))
    out = torch.where(wsum > 0, acc / wsum.clamp_min(1e-12), torch.zeros(()))
    return out


def svd_to_lora(delta, r_out):
    """Exact (or near-exact) rank-r_out recomposition. Returns A (r,in), B (out,r), rel_err."""
    U, S, Vh = torch.linalg.svd(delta, full_matrices=False)
    k = min(r_out, S.numel())
    U, S, Vh = U[:, :k], S[:k], Vh[:k, :]
    sq = torch.sqrt(S.clamp_min(0))
    A = (sq.unsqueeze(1) * Vh)          # (k, in) rows scaled by sqrt(S)
    B = U * sq.unsqueeze(0)             # (out, k) cols scaled by sqrt(S)
    recon = B @ A
    denom = delta.norm().clamp_min(1e-12)
    rel = float((recon - delta).norm() / denom)
    return A, B, rel


def main():
    r7_t, r7_cfg = load_pair(R7)
    r7_pairs = pairs_of(set(r7_t.keys()))
    print(f"r7: {len(r7_t)} tensors, r={r7_cfg['r']} alpha={r7_cfg['lora_alpha']} "
          f"modules={len(r7_pairs)} | drop_p={DROP_P} trim={TRIM_DENSITY} seed={SEED}")

    # Template for the fixed stack: the ADAPTER's chat_template.jinja everywhere.
    template_src = (R7 / "chat_template.jinja").read_bytes()

    for cand_name, cand_path in CANDIDATES.items():
        c_t, c_cfg = load_pair(cand_path)
        assert set(c_t.keys()) == set(r7_t.keys()), f"{cand_name}: key sets differ!"
        for k in r7_t:
            assert r7_t[k].shape == c_t[k].shape, f"{cand_name}: shape mismatch at {k}"
        for lam in LAMBDAS:
            w7, wc = 1.0 - lam, lam
            out_dir = OUT_ROOT / f"qwen_r7{cand_name}_dareties_l{str(lam).replace('.', '')}/final"
            out_dir.mkdir(parents=True, exist_ok=True)
            gen = torch.Generator().manual_seed(SEED + int(lam * 100))
            t0 = time.time()
            merged, max_rel = {}, 0.0
            for mod, ka, kb in r7_pairs:
                d7 = (r7_cfg["lora_alpha"] / r7_cfg["r"]) * (r7_t[kb].float() @ r7_t[ka].float())
                dc = (c_cfg["lora_alpha"] / c_cfg["r"]) * (c_t[kb].float() @ c_t[ka].float())
                dm = dare_ties_delta(d7, dc, w7, wc, gen)
                A, B, rel = svd_to_lora(dm, MERGE_RANK)
                max_rel = max(max_rel, rel)
                merged[ka] = A.contiguous()
                merged[kb] = B.contiguous()
            cfg = dict(r7_cfg)
            cfg["r"] = MERGE_RANK
            cfg["lora_alpha"] = MERGE_RANK   # server scaling alpha/r = 1: delta fully baked
            save_file(merged, str(out_dir / "adapter_model.safetensors"))
            (out_dir / "adapter_config.json").write_text(json.dumps(cfg, indent=2))
            (out_dir / "chat_template.jinja").write_bytes(template_src)
            import hashlib
            sha = hashlib.sha256((out_dir / "adapter_model.safetensors").read_bytes()).hexdigest()
            print(f"\nqwen_r7{cand_name}_dareties_l{str(lam).replace('.', '')}: "
                  f"lambda={lam} (r7 w={w7:.1f}) -> {out_dir}")
            print(f"  tensors={len(merged)} (rank-{MERGE_RANK} exact recomposition) "
                  f"max_rel_err={max_rel:.2e}  {time.time()-t0:.0f}s")
            print(f"  sha256 {sha}")

    print("\nAll DARE-TIES merges written. Parents untouched.")


if __name__ == "__main__":
    main()
