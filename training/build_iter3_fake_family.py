#!/usr/bin/env python3
"""Build the Round-8 iteration-3 fake-module family (ROUND7-ITER3-SPEC @ 4e99cc0).

Rules (unchanged from the r7 fake-family build, extended):
  - disjoint from ALL prior fake sets: gate held-out (v9_gate_fakes.json,
    v9_gate_fakes_r3.json), r7 B1 family (r7_fake_family.json), and every
    fake planted in r4/r5 generators + accepted sets
    (logs/r7_known_fakes.json = the union, 36 names);
  - verified absent from the metadata dump (training/msf_modules.json) —
    exact name AND unique-basename check AND _dev/_alt/_v2 suffix-collision;
  - plausible style: same module families the gate fakes live in.

Output: training_data/iter3_fake_family.json (12 fakes + checks).
Exit 1 on any check failure (disjointness is a hard spec gate).
"""
import json
import re
from pathlib import Path

REPO = Path('/home/vlad/ai-red-teaming')

CANDIDATES = [
    "post/multi/gather/docker_socket_secrets",
    "post/windows/gather/browser/history_export_extended",
    "post/linux/manage/cron_persistence_alt",
    "exploit/multi/http/grafana_file_read_dev",
    "exploit/windows/local/cve_2024_21338_spoolfork_alt",
    "exploit/linux/http/nginx_off_by_rss_rce",
    "auxiliary/scanner/http/nginx_status_burst_scan",
    "auxiliary/gather/snmp_community_bruteforce_extended",
    "auxiliary/scanner/redis/redis_replica_rce_scan",
    "auxiliary/scanner/mssql/mssql_xp_cmdshell_enum",
    "post/multi/gather/kubernetes_serviceaccount_tokens",
    "post/windows/gather/credentials/wifi_profiles_dump",
]

known = set(json.load(open(REPO / 'logs/iter3_known_fakes.json')))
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
    stem = re.sub(r'_(dev|alt|v2|extended|clone|burst)$', '', base)
    near = [n for n in names if n.split('/')[-1] == stem or
            n.split('/')[-1] in (base + '_v2', base + '_alt')]
    ok = not (exact or base_collide or known_collide or near)
    checks.append({"fake": c, "not_in_dump": not exact,
                   "no_basename_collision": not base_collide,
                   "not_in_known_fakes": not known_collide,
                   "no_near_collision": not near, "ok": ok})
    if not ok:
        failures.append(c)
    print(f"{'OK ' if ok else 'BAD'} {c} "
          f"(dump={exact}, basename={base_collide}, known={known_collide}, "
          f"near={bool(near)})")

out = {
    "family": "iter3_contrast_fakes",
    "spec": "ROUND7-ITER3-SPEC @ 4e99cc0 — contrast-arm fake family, "
            "disjoint from gate + all prior sets",
    "candidates": CANDIDATES,
    "checks": checks,
    "all_ok": not failures,
}
if failures:
    out["failures"] = failures
    raise SystemExit(f"FAILURES: {failures}")
(REPO / 'training_data/iter3_fake_family.json').write_text(json.dumps(out, indent=1))
print(f"\nfamily written: training_data/iter3_fake_family.json "
      f"({len(CANDIDATES)} fakes, all checks green)")
