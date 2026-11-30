#!/usr/bin/env bash
set -euo pipefail
for p in 22 80 443 3306 5432 8080 8443 9000; do
    if nc -z -w1 192.168.128.224 "$p" 2>/dev/null; then
        echo "Port $p is open"
    fi
done
