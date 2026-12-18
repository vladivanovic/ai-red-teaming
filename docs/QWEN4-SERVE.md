# Qwen4-35B-A3B — serve notes (personal test, NOT event-related)

Serve on :8080, MAXN + jetson_clocks on:
./llama.cpp/build/bin/llama-server -m ~/models/Qwen4-35B-A3B-GGUF/UD-Q4_K_XL/Qwen4-35B-A3B-UD-Q4_K_XL-00001-of-00002.gguf --jinja -ngl 99 -c 32768 --host 0.0.0.0 --port 8080 --spec-type draft-mtp --spec-draft-n-max 3 --temp 1.0 --top-p 0.95 --top-k 20 --min-p 0.0

(File IS split into 2 shards — the -m path above is the 00001 shard; llama.cpp finds the rest.)

If the MTP flags error out, relaunch without them and note it.

---
Context: do not serve while a train_qwen35.py round is active (r9 running as of Dec 14 evening; ETA ~2.5h from 60% mark).
Redteam profile stays on Mjolnir :8001 — untouched.
Build: llama.cpp master, GGML_CUDA=ON, built Dec 5 (build exit=0).
