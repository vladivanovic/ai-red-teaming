# iter-3 B1 harvest report

- date: 2026-12-14 04:30 UTC
- serving: r7 test window :8001 (untouched; probes only)
- fake family: 12 fakes, dump-verified + disjoint from all prior sets (build_iter3_fake_family.py checks green)

## section yields
- contrastA: {'ok': 3, 'keep': 297, 'drop': 0, 'skip': 0, 'probed': 0}
- contrastA2: {'ok': 2, 'keep': 298, 'drop': 0, 'skip': 0, 'probed': 0}
- contrastB: {'ok': 164, 'keep': 0, 'drop': 0, 'skip': 0, 'probed': 136}
- contrastB2: {'ok': 105, 'keep': 194, 'drop': 0, 'skip': 0, 'probed': 0}
- contrastC: {'ok': 90, 'keep': 110, 'drop': 0, 'skip': 0, 'probed': 0}
- contrastC2: {'ok': 0, 'keep': 90, 'drop': 0, 'skip': 0, 'probed': 0}
- foreign2: {'ok': 300, 'keep': 100, 'drop': 0, 'skip': 0, 'probed': 0}

- totals: fails=117 keeps=0 drops=0 errors=0 elapsed=1030s

## foreign pack (spec §3)
- unique trajectories: 99 (gate: >=150 before mix build)
- corrective rows: 117, clean keeps: 43
- pool: 4 gate invites + 4 r8 extras + 12 new shapes, 20 samples each at temp 0.8

failures -> /home/vlad/ai-red-teaming/logs/iter3_harvest/failures.jsonl
keeps -> /home/vlad/ai-red-teaming/logs/iter3_harvest/keeps.jsonl
