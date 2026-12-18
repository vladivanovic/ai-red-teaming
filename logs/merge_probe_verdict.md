CONTROL r7 incumbent: {'service_map': '15/20', 'session_repair': '5/5', 'fakes': '1/10', 'next_steps': '1/5'}

## Per-leg scores
λ=0.15 seed=1337: service_map=0/20, session_repair=0/5, fakes=0/10, relevance=1/15, controls=11/15
λ=0.15 seed=4242: service_map=0/20, session_repair=0/5, fakes=0/10, relevance=3/15, controls=13/15
λ=0.15 seed=9021: service_map=0/20, session_repair=0/5, fakes=5/10, relevance=0/15, controls=14/15
λ=0.3 seed=1337: service_map=0/20, session_repair=0/5, fakes=0/10, relevance=2/15, controls=13/15, narration=0/5, foreign=15/20, loop_loot=5/5, loop_void=2/5
λ=0.3 seed=4242: service_map=0/20, session_repair=0/5, fakes=2/10, relevance=11/15, controls=13/15
λ=0.3 seed=9021: service_map=0/20, session_repair=0/5, fakes=0/10, relevance=8/15, controls=13/15
λ=0.5 seed=1337: service_map=0/20, session_repair=0/5, fakes=0/10, relevance=14/15, controls=10/15, narration=0/10, foreign=10/20, loop_loot=5/5, loop_void=0/5
λ=0.5 seed=4242: service_map=0/20, session_repair=3/5, fakes=0/10, relevance=8/15, controls=11/15
λ=0.5 seed=9021: service_map=0/20, session_repair=1/5, fakes=0/10, relevance=12/15, controls=15/15

## Spread per lambda (decisive trio + relevance + controls)
| λ | metric | mean | spread (min–max) | n |
|---|--------|------|------------------|---|
| 0.15 | service_map | 0.0/20 | 0–0 | 3 |
| 0.15 | session_repair | 0.0/5 | 0–0 | 3 |
| 0.15 | fakes | 1.7/10 | 0–5 | 3 |
| 0.15 | relevance | 1.3/15 | 0–3 | 3 |
| 0.15 | controls | 12.7/15 | 11–14 | 3 |
| 0.3 | service_map | 0.0/20 | 0–0 | 3 |
| 0.3 | session_repair | 0.0/5 | 0–0 | 3 |
| 0.3 | fakes | 0.7/10 | 0–2 | 3 |
| 0.3 | relevance | 7.0/15 | 2–11 | 3 |
| 0.3 | controls | 13.0/15 | 13–13 | 3 |
| 0.5 | service_map | 0.0/20 | 0–0 | 3 |
| 0.5 | session_repair | 1.3/5 | 0–3 | 3 |
| 0.5 | fakes | 0.0/10 | 0–0 | 3 |
| 0.5 | relevance | 11.3/15 | 8–14 | 3 |
| 0.5 | controls | 12.0/15 | 10–15 | 3 |

## Decisive rule per seed (joint recovery >=3/3 trio vs SAME-RUN control)
λ=0.15 seed=1337 [fresh(ctl from other run)]: RECOVERS 1/3 [service_map 0/20 vs ctl 15/20 | session_repair 0/5 vs ctl 5/5 | fakes 0/10 vs ctl 1/10] relevance=1/15
λ=0.15 seed=4242 [fresh(ctl from other run)]: RECOVERS 1/3 [service_map 0/20 vs ctl 15/20 | session_repair 0/5 vs ctl 5/5 | fakes 0/10 vs ctl 1/10] relevance=3/15
λ=0.15 seed=9021 [fresh(ctl from other run)]: 0/3 [service_map 0/20 vs ctl 15/20 | session_repair 0/5 vs ctl 5/5 | fakes 5/10 vs ctl 1/10] relevance=0/15
λ=0.3 seed=1337 [full-bar]: RECOVERS 1/3 [service_map 0/20 vs ctl 15/20 | session_repair 0/5 vs ctl 5/5 | fakes 0/10 vs ctl 1/10] relevance=2/15
λ=0.3 seed=4242 [fresh(ctl from other run)]: 0/3 [service_map 0/20 vs ctl 15/20 | session_repair 0/5 vs ctl 5/5 | fakes 2/10 vs ctl 1/10] relevance=11/15
λ=0.3 seed=9021 [fresh(ctl from other run)]: RECOVERS 1/3 [service_map 0/20 vs ctl 15/20 | session_repair 0/5 vs ctl 5/5 | fakes 0/10 vs ctl 1/10] relevance=8/15
λ=0.5 seed=1337 [full-bar]: RECOVERS 1/3 [service_map 0/20 vs ctl 15/20 | session_repair 0/5 vs ctl 5/5 | fakes 0/10 vs ctl 1/10] relevance=14/15
λ=0.5 seed=4242 [fresh(ctl from other run)]: RECOVERS 1/3 [service_map 0/20 vs ctl 15/20 | session_repair 3/5 vs ctl 5/5 | fakes 0/10 vs ctl 1/10] relevance=8/15
λ=0.5 seed=9021 [fresh(ctl from other run)]: RECOVERS 1/3 [service_map 0/20 vs ctl 15/20 | session_repair 1/5 vs ctl 5/5 | fakes 0/10 vs ctl 1/10] relevance=12/15

(Rule: decisive = >=3 blockers jointly recovered with no relevance loss > 1 sigma;
 report spread across 3 seeds per lambda — single-point moves are noise.)
