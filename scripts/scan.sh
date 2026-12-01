#!/usr/bin/env bash
# Quick TCP reachability check of the lab host on common service ports.
#   Run:   scripts/scan.sh
#   Needs: nc (netcat). Edit TARGET below to scan a different host.
#   Note: for full-range enumeration use the Metasploit portscan module
#         (the agent's trained path), not this quick check.
set -euo pipefail
TARGET=192.168.128.224
for p in 22 80 443 3306 5432 8080 8443 9000; do
    if nc -z -w1 "$TARGET" "$p" 2>/dev/null; then
        echo "Port $p is open"
    fi
done
