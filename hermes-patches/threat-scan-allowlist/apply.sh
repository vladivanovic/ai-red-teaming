#!/usr/bin/env bash
# Apply / check / revert the per-profile threat-scan allowlist patch to Hermes.
# Base commit the diff was generated against: a428f5344f7 (~/.hermes/hermes-agent).
# Usage: apply.sh [--check|--revert]
set -euo pipefail

REPO_DIR="${HERMES_AGENT_REPO:-$HOME/.hermes/hermes-agent}"
PATCH_DIR="$(cd "$(dirname "$0")" && pwd)"
PATCH_FILE="$PATCH_DIR/threat_patterns.py.diff"
MARKER="threat-scan-allowlist v1"

is_applied() {
  grep -q "$MARKER" "$REPO_DIR/tools/threat_patterns.py" 2>/dev/null
}

case "${1:-apply}" in
  --check)
    if is_applied; then
      echo "APPLIED: marker found in $REPO_DIR/tools/threat_patterns.py"
    elif git -C "$REPO_DIR" apply --check "$PATCH_FILE" 2>/dev/null; then
      echo "NOT APPLIED (diff applies cleanly)"
    else
      echo "NOT APPLIED (diff does NOT apply — Hermes update changed the file; regenerate the patch)"
    fi
    ;;
  --revert)
    git -C "$REPO_DIR" checkout -- tools/threat_patterns.py
    echo "REVERTED: tools/threat_patterns.py restored from git (only valid if the file had no other local edits)"
    ;;
  *)
    if is_applied; then
      echo "Already applied — nothing to do."
      exit 0
    fi
    git -C "$REPO_DIR" apply "$PATCH_FILE"
    python3 -m py_compile "$REPO_DIR/tools/threat_patterns.py"
    echo "APPLIED + compiled OK. Remember to restart the Hermes gateway for the profile to pick it up."
    ;;
esac
