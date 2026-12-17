#!/usr/bin/env bash
set -euo pipefail

PROJ_NAME="frdmmcxn236_ov7670_usb_camera"
WORKSPACE="${1:-${MCUX_WORKSPACE:-$(find "$HOME/Documents" -maxdepth 2 -type d -name "workspace" -path "*MCUXpresso*" 2>/dev/null | sort | tail -n 1 || true)}}"
AXF="$WORKSPACE/$PROJ_NAME/Debug/$PROJ_NAME.axf"

if [[ ! -f "$AXF" ]]; then
    echo "[ERROR] Firmware binary not found: $AXF"
    echo "        Run ./scripts/build_headless.sh first (or build inside MCUXpresso IDE)."
    exit 1
fi

LINKSERVER="${LINKSERVER:-$(find /usr/local -maxdepth 2 -path "*/LinkServer*/LinkServer" -type f -executable 2>/dev/null | sort | tail -n 1 || command -v LinkServer || true)}"
if [[ -z "$LINKSERVER" || ! -x "$LINKSERVER" ]]; then
    echo "[ERROR] LinkServer executable not found. Set LINKSERVER=/path/to/LinkServer."
    exit 1
fi

PROBE_SERIAL="$("$LINKSERVER" probes | awk '/MCXN236|MCU-LINK/ {for(i=1;i<=NF;i++) if($i ~ /^[A-Z0-9]{10,}$/) {print $i; exit}}')"

if [[ -n "$PROBE_SERIAL" ]]; then
    echo "Flashing $AXF to probe $PROBE_SERIAL..."
    "$LINKSERVER" flash --probe "$PROBE_SERIAL" MCXN236 load "$AXF"
else
    echo "Flashing $AXF to default probe..."
    "$LINKSERVER" flash MCXN236 load "$AXF"
fi

echo ""
echo "Detected USB serial devices:"
ls -l /dev/ttyACM* 2>/dev/null || echo "None yet — connect a USB-C data cable to J11 (MCU USB)."
