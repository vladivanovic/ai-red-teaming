# Qwen4-35B-A3B — serve notes (personal test, NOT event-related)

Serve on :8080, MAXN + jetson_clocks on:
./llama.cpp/build/bin/llama-server -m ~/models/Qwen4-35B-A3B-GGUF/*UD-Q4_K_XL*.gguf --jinja -ngl 99 -c 32768 --host 0.0.0.0 --port 8080 --spec-type draft-mtp --spec-draft-n-max 3 --temp 1.0 --top-p 0.95 --top-k 20 --min-p 0.0

(If the file is split into shards, pass the 00001 shard — llama.cpp finds the rest.)

If the MTP flags error out, relaunch without them and note it.

---
Context: do not serve until round-5 training (training_output/qwen_r5) has finished.
Redteam profile stays on Mjolnir :8001 — untouched.
