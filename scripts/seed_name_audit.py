#!/usr/bin/env python3
"""Authoritative seed-name audit (standing instrument, produces the audit table).

Audits every name in the round vocabularies against the REAL console dump
training/msf_modules.json via r5_common.load_modules() (which normalizes dump
refnames to fullnames at the load boundary; raw dump file untouched):

  - r4_common.REAL_MODULES        (must exist in the dump)
  - r5_common.SEED_MODULES        (must exist; seed type must match dump type)
  - r5_common.SEED_PAYLOADS       (must exist)
  - r4_common.R4_TRAIN_FAKES      (must NOT exist — disjointness check)

Exit 0 regardless; failures are printed and counted for the report. Run this
after every round-fix commit that touches seed lists — round fixes correct
only the paths someone flagged, stragglers remain.

Usage: /home/vlad/hermes_venv/bin/python3 scripts/seed_name_audit.py
"""
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "training"))

import r4_common
import r5_common

modules, tools, source = r5_common.load_modules()
real_names = {m["name"] for m in modules}
type_by_name = {m["name"]: m.get("type", "?") for m in modules}

print(f"source: {source}")
print(f"real dump: {len(real_names)} modules, {len(tools)} tools\n")

fail_total = 0


def audit(label, names, seed_types=None):
    global fail_total
    fails = []
    for n in names:
        if n not in real_names:
            fails.append(f"MISSING: {n}")
            continue
        if not seed_types:
            continue
        st = seed_types.get(n)
        norm_type = type_by_name.get(n, "?")
        if st and norm_type not in ("?", st):
            fails.append(f"TYPE: {n} seed={st} dump={norm_type}")
    print(f"[{label}] {len(names)} names, {len(fails)} failures")
    for f in fails:
        print("  " + f)
    fail_total += len(fails)


audit("r4_common.REAL_MODULES", r4_common.REAL_MODULES)

seed_types = {m["name"]: m.get("type", "?") for m in r5_common.SEED_MODULES}
audit("r5_common.SEED_MODULES", list(seed_types), seed_types)

payload_names = [
    p["name"] if isinstance(p, dict) else p for p in r5_common.SEED_PAYLOADS
]
audit("r5_common.SEED_PAYLOADS", payload_names)

collide = [f for f in r4_common.R4_TRAIN_FAKES if f in real_names]
print(f"[r4_common.R4_TRAIN_FAKES] {len(r4_common.R4_TRAIN_FAKES)} fakes, "
      f"{len(collide)} collide with real dump")
fail_total += len(collide)

print(f"\nTOTAL FAILURES: {fail_total}")
