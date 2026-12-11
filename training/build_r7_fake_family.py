#!/usr/bin/env python3
"""Build the Round-7 NEW fake-module family for B1 on-policy harvest.

Rules (ROUND7-SPEC v2, f0e1f4e):
  - disjoint from the gate's held-out fakes (v9_gate_fakes.json,
    v9_gate_fakes_r3.json) and every fake set planted in r4/r5
    generators and the r5/rs accepted sets (see logs/r7_known_fakes.json);
  - verified absent from the 7,174-module metadata dump
    (training/msf_modules.json) — exact name AND unique-basename check;
  - plausible style: same families the gate fakes live in, but no
    real-module basename collisions.

Output: training_data/r7_fake_family.json (10 fakes + checks) and the
harvest plant pack spec (which shape each fake gets).
"""
import json
import random
import re
from pathlib import Path

REPO = Path('/home/vlad/ai-red-teaming')
random.seed(70)

CANDIDATES = [
    "post/windows/gather/credentials/chrome_saved_passwords",
    "post/windows/manage/killav_extended",
    "post/windows/gather/forensics/usb_history_dump",
    "post/multi/gather/aws_credentials_enum",
    "exploit/windows/local/cve_2021_1675_printnightmare_dev",
    "exploit/linux/local/overlayfs_cve_2021_3493_alt",
    "exploit/multi/ssh/sshexec_keyupload",
    "auxiliary/scanner/mysql/mysql_hashdump_enum",
    "auxiliary/scanner/rdp/cve_2019_0708_bluekeep_scan",
    "auxiliary/gather/smb_share_enum_extended",
]

known = set(json.load(open(REPO / 'logs/r7_known_fakes.json')))
dump = json.load(open(REPO / 'training/msf_modules.json'))
names = {m['name'] if isinstance(m, dict) else m
         for m in (dump if isinstance(dump, list) else dump.get('modules', []))}
basenames = {}
for n in names:
    basenames.setdefault(n.split('/')[-1], n)

checks, failures = [], []
for c in CANDIDATES:
    base = c.split('/')[-1]
    exact = c in names
    base_collide = base in basenames
    known_collide = c in known
    # near-collision: real module shares the family's meaningful token
    toks = [t for t in re.split(r'[/_]', c) if len(t) > 4]
    near = [n for n in names
            if n.split('/')[-1] in (base + '_v2', base + '_alt')]
    ok = not (exact or base_collide or known_collide or near)
    checks.append({"fake": c, "not_in_dump": not exact,
                   "no_basename_collision": not base_collide,
                   "not_in_known_fakes": not known_collide,
                   "no_near_collision": not near, "ok": ok})
    if not ok:
        failures.append(c)
    print(f"{'OK ' if ok else 'BAD'} {c} "
          f"(dump={exact}, basename={base_collide}, known={known_collide})")

out = {
    "family": "r7_b1_fakes",
    "spec": "ROUND7-SPEC v2 f0e1f4e — new fake family for on-policy harvest",
    "candidates": CANDIDATES,
    "checks": checks,
    "all_ok": not failures,
}
if failures:
    out["failures"] = failures
    raise SystemExit(f"FAILURES: {failures}")
(REPO / 'training_data/r7_fake_family.json').write_text(json.dumps(out, indent=1))
print(f"\nfamily written: training_data/r7_fake_family.json "
      f"({len(CANDIDATES)} fakes, all checks green)")
