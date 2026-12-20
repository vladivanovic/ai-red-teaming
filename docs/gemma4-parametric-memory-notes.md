# Gemma 4 parametric-memory experiment — external evidence notes

Filed 2026-12-20 at Vlad's request, for revisiting as the industry evolves.

Source: Jose López, "I retrained Gemma 4 31B into a 'cybersecurity expert' in
under five hours" — https://joselopez.pro/en/blog/memoria-parametrica-gemma4/
(QLoRA on Gemma 4 31B, 3× RTX 4090, nine months of his agent's cybersecurity
conversations; read in full 2026-12-20.)

## What he did

- **Experiment 1 (failed):** off-policy distillation — DeepSeek V4.1 Flash
  extracted 13,913 Q&A samples from logs; r=64, α=128, 2 epochs, 3,306 steps.
  Eval loss 3.125 → 0.410, but the model stopped reasoning (teacher generated
  with reasoning off), lost its voice, broke JSON tool calls (`[TOOL_USE]`
  markers from raw dialogues overwrote the native format), and mixed up
  memories confidently.
- **Experiment 2 (worked):** on-policy context distillation — Gemma 4 itself,
  memory in context, generated its own examples with full reasoning traces
  (56.9% of output tokens were reasoning); training prompt then had the data
  removed. Small balanced set: 1,251 samples (731 distilled memory, 400 clean
  voice, 30 abstention, 90 self-replay). Gentler LoRA: r=32, **α=32 (scaling
  1.0)**, lr 4e-5, **1 epoch**, 298 steps. Eval loss 1.573 → 1.277. Total
  compute 4h41m vs 20h42m.
- Serving traps: vLLM hot-loading LoRA on 4-bit AWQ base gave garbage
  (activation-scaling mismatch); FP8 base fixed it. Gemma 4's
  `num_global_key_value_heads=4` limits tensor parallelism; PP=3 across the
  three 4090s fit 320K context in FP8.
- Eval: subjective self-scored A/B vs base, same server/tools/files. Author
  admits evaluation is an open problem; automatic judge is his next step.
- His conclusion: **"The voice, in the weights. The facts, in the tools."**
  Weights carry voice, domain depth, calibrated refusal; exact dates/live
  state/rare data stay in files and are looked up. As a database, parametric
  memory is bad — it fills gaps with believable details.

## Why it matters here (parallels with the Qwen/Metasploit line)

- Exp 1 ≈ our r8/r9 failure mode: off-policy/heavy training, beautiful loss,
  broken behaviours (tool format, reasoning, wall precision). Loss measures
  memorisation, not capability — same lesson as our gate-vs-loss history.
- Exp 2 ≈ the r7 recipe: on-policy corrective data with the model's own
  traces, small curated set, abstention + self-replay slices, gentler dose.
- His weights/tools split is the same architecture we converged on
  2026-12-19: deterministic proxy owns checkable facts (module existence,
  service→module mapping, session reality, scope); training budget goes to
  judgement (relevance, interpretation, closing discipline).
- Our evaluation is stronger: pre-registered gates with bars vs his
  subjective A/B. His abstention slice (30 rows) is thinner than our evidence
  says that behaviour needs.

## Levers worth trying if/when a judgement-focused train is specced

1. **α=32 (scaling 1.0) instead of α=64** — every round we ran used scaling
   2.0. His Exp 2 and our r9 (1 epoch, lower LR = best-behaved iteration)
   point the same way: gentler dose, 1 epoch, small on-policy set.
2. Keep explicit abstention + self-replay slices in any mix (he credits them
   for intact tool calls and check-the-disk behaviour).
3. Verify serving quantization before blaming an adapter (his AWQ trap is
   the same class as our template/parser artifacts).
4. Long-term loop he proposes — project conversations → curated dataset →
   retrain → blind eval → repeat — matches Vlad's 2026-12-19 question about
   training less on MCP mechanics and more on pentest judgement. Undecided;
   stop rule (no more from-base retrains) stands until Vlad rules otherwise.

## Caveats

- Single author, single workstation, subjective eval, illustrative examples
  in the post are synthetic. Treat as corroborating evidence for direction,
  not as measured proof.
- 31B dense on 3×4090 does not transfer directly to the AGX Orin; the
  transferable part is method (on-policy, dose, data shape), not scale.
