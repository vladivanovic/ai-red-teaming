#!/usr/bin/env python3
"""Build the r6 ablation mix: byte-identical to r6_train.jsonl minus the
Hermes-surface long-context replay family.

Dropped (single variable, per eval/R6-POSTMORTEM.md section 5):
  - shp2_longctx, shp_longctx
  - v9d_core_* (all sources starting with 'v9d_core_')

Everything else is preserved byte-for-byte, in original order — including
gate-continuation at x5 (cleared by the transcript correlation).
"""
import json
import sys
from pathlib import Path

SRC = Path("/home/vlad/ai-red-teaming/training_data/r6_train.jsonl")
OUT = Path("/home/vlad/ai-red-teaming/training_data/r6_train_ablated.jsonl")

DROP_PREFIXES = ("shp2_longctx", "shp_longctx", "v9d_core_")

def dropped(source: str) -> bool:
    return source in ("shp2_longctx", "shp_longctx") or source.startswith("v9d_core_")

def main() -> None:
    kept_lines: list[bytes] = []
    dropped_rows: dict[str, int] = {}
    kept_sources: dict[str, int] = {}
    with SRC.open("rb") as f:
        for line in f:
            src = json.loads(line).get("source", "")
            if dropped(src):
                dropped_rows[src] = dropped_rows.get(src, 0) + 1
            else:
                kept_lines.append(line.rstrip(b"\n"))
                kept_sources[src] = kept_sources.get(src, 0) + 1

    OUT.write_bytes(b"\n".join(kept_lines) + b"\n")

    total_tokens = 0
    with OUT.open() as f:
        for line in f:
            total_tokens += len(json.dumps(json.loads(line))) / 4

    print(f"kept rows: {len(kept_lines)}")
    print(f"dropped rows: {sum(dropped_rows.values())} -> {dropped_rows}")
    print(f"kept est. tokens: {total_tokens/1e6:.1f}M")
    # sanity: original count must equal kept + dropped
    assert len(kept_lines) + sum(dropped_rows.values()) == 12850, "row-count mismatch"
    print("OK: kept + dropped == 12850 (original row count)")

if __name__ == "__main__":
    sys.exit(main())
