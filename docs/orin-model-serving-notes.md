# Orin model-serving notes (external reference)

Source: r/NvidiaJetson, "Qwen4 / Qwen3.6 / Gemma 4 + ComfyUI on
Jetson AGX Orin 64GB at 50W" (u/TideBreaker34, 2026-12-11),
https://www.reddit.com/r/NvidiaJetson/comments/1yi0fwc/qwen4_qwen36_gemma_4_comfyui_on_jetson_agx_orin/
Distilled 2026-12-13 at Vlad's request. Their stack is llama.cpp
GGUF + ComfyUI on JetPack 6.x; ours is vLLM + LoRA on JetPack
7.2 — transfer the principles, not the flags.

## Numbers worth remembering (their board, MODE_50W)

- Qwen4-35B-A3B Q4_K_M (37.3 GB) alone: ~393 tok/s prompt,
  ~25.8 tok/s single-stream generation; 4 parallel slots
  ~45.5 tok/s aggregate (~1.8x) for ~2 W more module power.
- RAM while generating 42.8 GB single / 44.5 GB peak parallel
  of 62.8 GB; 14 GB with no model loaded.
- Cold load to healthy ~42 s; stop ~4.7 s.
- MODE_50W (not MAXN) was enough; tune in software
  (quantisation, KV cache type, parallelism) before clocks.
  Note: a commenter flags 50W caps GPU clocks ~800 MHz.

## Principles that map onto our project

1. **Unified-memory budgeting with a start guard.** Weights +
   KV + everything else share one pool; track MemAvailable and
   refuse to start a model below a per-model free-memory
   threshold (theirs: 34/10/41 GiB by model). Direct analogue
   of our r6 OOM: vLLM's ~37 GiB KV cache was invisible to
   nvidia-smi and killed training at step 42. A guard that
   checks MemAvailable before train/serve starts would have
   caught it. q8_0 KV cache roughly halves KV vs f16 — worth
   remembering if context length ever squeezes us.
2. **Load by direct path, never shared symlinks.** A symlink
   chain can be repointed by another tool and silently change
   which model serves. Same lesson as our blend-never-deployed
   provenance failure: pin the artifact (path + sha), verify at
   start, fail closed. Each unit owns its port; only the guard
   decides starts; no Restart= on model units.
3. **Mutual exclusion, enforced both ways.** Models that don't
   fit together alternate under a guard, not by convention.
   Their motivating incident: two models + a ComfyUI job ran
   simultaneously. Ours: training vs serving on :8001 — same
   shape, currently handled by procedure; a guard would make
   it structural.
4. **Fail-closed co-tenancy checks.** ExecStartPre guard reads
   the competing workload's queue; unreadable queue = refuse.
   A watcher polls and stops agent models when priority work
   appears. Refusals logged to journal + JSON status file.
5. **Reasoning off for batch/structured work.** Thinking
   models can burn the whole token budget on hidden reasoning
   and return empty content; send enable_thinking: false on
   structured batch requests, keep reasoning for interactive
   use only. Same empty-content family as our template/parser
   saga — different layer, same symptom; check this knob first
   when a thinking model returns nothing.
6. **One timetable, non-overlapping windows.** Single
   scheduling file, loader rejects overlaps, no new work in
   the last 30 min of a window, models unload at window end,
   unscheduled time belongs to the owner.
7. **Quality gates with planted known-bad rows.** Their batch
   pipeline: schema-valid JSON → deterministic fact check →
   verification → second-model judge (can reject, never
   overrides earlier gates) → 10 planted known-bad rows blind
   per judging batch → dedup → human spot-check. The planted-
   bad-rows trick is directly reusable for gate scorer audits.
8. **External actions only on human press, hash-chained.**
   Models draft, a person publishes; each record carries
   SHA-256 of the previous line so edits break the chain
   detectably. Matches our swap-decision-is-Vlad's rule; the
   hash chain is a cheap provenance upgrade for logs.
9. **Ops hygiene:** ntfy only for human-needed problems,
   batched email, daily caps with failure reserve, systemd
   OnFailure hooks; nightly git backups that drop
   credential-shaped files, scan for secrets, never force-
   push, verify with ls-remote before promoting.
10. **Build/version pinning matters:** their older llama.cpp
    build could not load Qwen4 (unknown pre-tokenizer).
    Pin serving builds per model family; a load failure after
    a model swap may be the runtime, not the weights.

## Relevance to round-8 specialists

Their setup is a working multi-model Orin: a 35B-A3B agent
model (131k ctx) + a 12B coordinator/judge co-resident, a
second 35B alternating alone with 4 slots. Evidence that
specialist co-residency on one 64GB Orin is practical at much
larger sizes than our 4B adapters — memory is not the binding
constraint for the operator/coder/analyst split; handoff
design is.
