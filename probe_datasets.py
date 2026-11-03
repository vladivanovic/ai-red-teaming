#!/usr/bin/env python3
"""Probe candidate datasets: schema, size, sample. No full downloads."""
from datasets import load_dataset, get_dataset_config_names
import json, sys

CANDIDATES = [
    ("hotdogs/uka-cyber-dataset", None),
    ("darkknight25/RED_team_tactics_dataset", None),
    ("AYI-NEDJIMI/bug-bounty-pentest-en", None),
    ("alucent/mirror-pentesting-explanations", None),
]

for repo, cfg in CANDIDATES:
    print(f"\n{'='*70}\n{repo}\n{'-'*70}")
    try:
        if cfg is None:
            try:
                cfgs = get_dataset_config_names(repo)
                if cfgs and cfgs != ["default"]:
                    print(f"  configs: {cfgs[:10]}")
                    cfg = cfgs[0]
            except Exception:
                pass
        ds = load_dataset(repo, cfg, split="train[:3]") if cfg else load_dataset(repo, split="train[:3]")
        print(f"  columns: {ds.column_names}")
        for k, v in ds[0].items():
            s = str(v).replace("\n", " ")[:150]
            print(f"    {k}: {s}")
    except Exception as e:
        print(f"  FAILED: {str(e)[:200]}")
