#!/usr/bin/env bash
set -euo pipefail

PROJ_NAME="frdmmcxn236_ov7670_usb_camera"
WORKSPACE="${1:-${MCUX_WORKSPACE:-$(find "$HOME/Documents" -maxdepth 2 -type d -name "workspace" -path "*MCUXpresso*" 2>/dev/null | sort | tail -n 1 || true)}}"

if [[ -z "$WORKSPACE" || ! -d "$WORKSPACE/$PROJ_NAME" ]]; then
    echo "[ERROR] Project '$PROJ_NAME' not found in workspace: ${WORKSPACE:-<unset>}"
    echo "        Run ./scripts/setup_firmware.sh [WORKSPACE_PATH] first."
    exit 1
fi

MCUX_BIN="$(find /usr/local -maxdepth 3 -path "*/mcuxpressoide*/ide/mcuxpressoide" -type f 2>/dev/null | sort | tail -n 1 || true)"
if [[ -z "$MCUX_BIN" ]]; then
    echo "[ERROR] MCUXpresso IDE binary not found under /usr/local."
    echo "        Build '$WORKSPACE/$PROJ_NAME' inside MCUXpresso IDE GUI instead."
    exit 1
fi

echo "Building $PROJ_NAME with $MCUX_BIN ..."
echo "Note: Close MCUXpresso IDE GUI first so the workspace is not locked."
"$MCUX_BIN" -nosplash \
    --launcher.suppressErrors \
    -application org.eclipse.cdt.managedbuilder.core.headlessbuild \
    -data "$WORKSPACE" \
    -import "$WORKSPACE/$PROJ_NAME" \
    -cleanBuild "$PROJ_NAME/Debug"

ls -lh "$WORKSPACE/$PROJ_NAME/Debug/$PROJ_NAME.axf"
