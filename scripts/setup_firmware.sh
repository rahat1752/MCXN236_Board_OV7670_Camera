#!/usr/bin/env bash
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
WORKSPACE="${1:-${MCUX_WORKSPACE:-}}"

if [[ -n "$WORKSPACE" ]]; then
    python3 "$REPO_ROOT/firmware/merge_firmware.py" --workspace "$WORKSPACE" --force
else
    python3 "$REPO_ROOT/firmware/merge_firmware.py" --force
fi
