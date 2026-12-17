#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"

if ! command -v python3 >/dev/null 2>&1; then
    echo "[ERROR] python3 is not installed."
    echo "        Run: sudo apt update && sudo apt install -y python3 python3-venv python3-pip"
    exit 1
fi

if [[ ! -x ".venv/bin/python" ]]; then
    echo "Creating local Python virtual environment (.venv) and installing dependencies..."
    if ! python3 -m venv .venv 2>/dev/null; then
        echo "[ERROR] python3-venv is not installed."
        echo "        Run: sudo apt update && sudo apt install -y python3-venv"
        exit 1
    fi
    .venv/bin/pip install --upgrade pip
    .venv/bin/pip install -r requirements.txt
fi

# Grant temporary read/write access if user is not yet in the dialout group
for dev in /dev/ttyACM*; do
    if [[ -e "$dev" && ( ! -r "$dev" || ! -w "$dev" ) ]]; then
        echo "[INFO] Granting serial access to $dev (sudo required)..."
        sudo chmod 666 "$dev"
    fi
done

exec .venv/bin/python host/view_camera.py "$@"
