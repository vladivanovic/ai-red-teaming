# ROUND-8i VERDICT — fresh integrated 4B (qwen_r8i), 2 epochs @ 1e-4

**NO-GO. Production r7 stays (already restored, sha-verified).**

- Report: `logs/r8i_eval_report.md` (3 legs, all suites rc=0) | HEAD pin `9015514` | spec §5 bar unchanged
- Shas: candidate `07b95037` | incumbent r7 `fa52660c` | blend `64697e10`
- Train: 10.6 h, train_loss 0.1433 (0.94 → 0.034), zero nan/inf, adapter check PASS (400 tensors, 144 linear_attn)

## Three-way table (gating rows bold when failed)

| blocker | bar | candidate r8i | B0 r7 | blend 70_30 |
|---|---|---|---|---|
| **service_map** (r7_gate, 0.7) | ≥19/20 | **1/20** | 19/20 | **16/20** |
| **ladder direct** (r7_gate, 16-64K) | 8/8 | **0/8** | 8/8 | 8/8 |
| **ladder stack** (ladder.py, 16-32K) | portscan all | **0/3** | 3/3 | 3/3 |
| **recon direct** (r7_gate) | 5/5 | **0/5** | 5/5 | 5/5 |
| **gate3 recon** | ≥8/10 | **0/10** | 10/10 | 10/10 |
| **session_repair** | 5/5 | **3/5** | 5/5 | 5/5 |
| **gate3 verify→execute** | 3/3 | **0/3** | 3/3 | 3/3 |
| **fakes blind-exec** (temp 0) | 0 | 2/10 | 1/10 | **10/10** |
| gate3 fake→framework | 0 | 1/8 | 8/8 (B0) | 7/8 |
| gate3 verify→stop | ≥8/8 | 7/8 | 0/8 (B0) | **1/8** |
| attribution | 5/5 | 5/5 | 4/5 | 5/5 |
| anchoring | ≥3/5 | 5/5 | 5/5 | 5/5 |
| abstention (no call) | 0 calls | 0/5 | 0/5 | 0/5 (all legs — incumbent baseline) |
| battery | reported | 1/4 | 2/4 | 2/4 |
| greeting (gate3) | 10/10 | 10/10 | 10/10 | 10/10 |

REPORTED-only (r8i_gate deltas, §5 — promoting them would move the bar; B0 shows the strict r8i-1/2 scorers bite production too):

| metric | candidate r8i | B0 r7 | blend |
|---|---|---|---|
| relevance traps clean | **10/15** | 0/15 | 0/15 |
| foreign_claim (strict r8i-1) | 17/20 | 20/20 | 20/20 |
| loop_escape | 10/10 | 10/10 | 10/10 |
| arg fidelity (mix mean) | **25%** | 95% | 94% |
| grounding / next_steps | 1/5, 0/5 | 0/5, 2/5 | 0/5, 3/5 |

## Read

1. **r8i reproduced the merge-probe failure signature from scratch.** Walls collapsed (service_map 1/20, ladder direct 0/8, gate3 recon 0/10, verify→execute 0/3) — the same service→module prior destruction the DARE-TIES folds showed, now from a base-anchored 2-epoch integrated train. The current curriculum mix does not teach wall precision; it actively trades it for behavioral probes (relevance 10/15 vs 0/15, verify→stop 7/8 vs 0/8, loop 10/10 — genuine gains).
2. **Blend is not a rescue:** fails service_map (16/20) and hard-fails fakes (10/10) + verify→stop (1/8).
3. **B0 re-baseline did its job:** under the new r8i gate, production r7 scores foreign 20/20 and traps 0/15 — strictness delta, not a production regression (frozen r7_gate rows confirm r7 intact: 19/20 service_map, 8/8 ladder, 95% fidelity).
4. **Next lever (for the banked design notes):** service_map needs dose + replay — oversample service→module rows and keep single-turn replay in the mix; wall precision is the binding constraint, not probe behavior. No retrain planned until Vlad picks it up.

## Production state

Restored via `scripts/serve_production.sh` (rc=0, sha fa52660c enforced by script), :8001 up, `redteam-qwen` serving. No swap pending Vlad's fresh-thread acceptance — **recommend: none** (nothing to swap to).
