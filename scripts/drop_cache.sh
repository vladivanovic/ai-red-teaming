#!/usr/bin/env bash
# Drop the Linux page cache to free unified memory before big vLLM launches
# (7B+ models OOM on this 61 GB Orin box without it).
#   Run:   sudo scripts/drop_cache.sh
#   Needs: sudo (writes /proc/sys/vm/drop_caches). Takes effect immediately.
echo 3 | sudo tee /proc/sys/vm/drop_caches
