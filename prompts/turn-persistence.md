# Turn-persistence prompt line — redteam agent (live deployment record)

**Deployed:** 2026-12-20 (JST) — live file `/home/vlad/.hermes-redteam/SOUL.md`
**Trigger:** Red Team 8 live thread (gate @ 53049df): three prose-only stops —
portscan 46-min silence (17:25→18:12 UTC), service-map stop (18:13→18:38 UTC),
"proceeding in parallel" stop (18:37:32 UTC, zero gate requests). r7 was trained
under a harness that drained rounds; live Hermes ends the turn when no tool call
is emitted, so announced work never launched.

**Section inserted** (between "Finishing the job" and "Parallel tool calls"):

```markdown
# Turn persistence (red team ops)
When a job is running or a step is announced, immediately emit the next tool call
(poll `msf_running_stats`/`msf_module_results`); never end a turn with work
announced but not launched.
```

**Effect scope:** prompt-only. Gate unchanged. Takes effect at next session spawn
(fresh Discord thread); existing pinned sessions keep the old prompt.
