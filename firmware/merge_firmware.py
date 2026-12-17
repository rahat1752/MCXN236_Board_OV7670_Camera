#!/usr/bin/env python3
"""
Assembles a standalone MCUXpresso IDE project (`frdmmcxn236_ov7670_usb_camera`)
from two NXP SDK examples in the local MCUXpresso workspace:
  - frdmmcxn236_dev_cdc_vcom_bm
  - frdmmcxn236_smartdma_camera_flexio_mculcd
"""

import argparse
import glob
import os
import re
import shutil
import sys
from pathlib import Path


def detect_default_workspace() -> Path:
    env_ws = os.environ.get("MCUX_WORKSPACE")
    if env_ws:
        return Path(env_ws)
    matches = sorted(glob.glob(str(Path.home() / "Documents" / "MCUXpresso_*" / "workspace")))
    if matches:
        return Path(matches[-1])
    return Path.home() / "Documents" / "MCUXpresso_25.6.136" / "workspace"


def find_single_file(root: Path, filename: str) -> Path:
    matches = [p for p in root.rglob(filename) if "Debug" not in p.parts and "Release" not in p.parts]
    if not matches:
        raise FileNotFoundError(f"Could not find {filename} inside {root}")
    for pref in ("source", "board"):
        for m in matches:
            if pref in m.parts:
                return m
    return matches[0]


def extract_c_function(text: str, func_name: str) -> str:
    pattern = re.compile(r"(?:^|\n)([^\n;]*\b" + re.escape(func_name) + r"\s*\([^)]*\)\s*\{)", re.MULTILINE)
    m = pattern.search(text)
    if not m:
        raise RuntimeError(f"Function {func_name} not found")
    start = m.start(1)
    brace_start = text.find("{", m.start(1))
    depth = 0
    i = brace_start
    while i < len(text):
        ch = text[i]
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return text[start : i + 1]
        i += 1
    raise RuntimeError(f"Unmatched braces while parsing {func_name}")


def find_matching_brace(text: str, open_brace_idx: int) -> int:
    depth = 0
    i = open_brace_idx
    while i < len(text):
        if text[i] == "{":
            depth += 1
        elif text[i] == "}":
            depth -= 1
            if depth == 0:
                return i
        i += 1
    raise RuntimeError("Unmatched '{' in C source")


def generate_ov7670_config(cam_dir: Path, out_source: Path) -> None:
    app_h = find_single_file(cam_dir, "app.h")
    app_text = app_h.read_text(encoding="utf-8", errors="ignore")

    wanted_prefixes = (
        "DEMO_CAMERA_WIDTH",
        "DEMO_CAMERA_HEIGHT",
        "DEMO_BUFFER_WIDTH",
        "DEMO_BUFFER_HEIGHT",
        "DEMO_CAMERA_RESOLUTION",
        "DEMO_SMARTDMA_API",
        "SMARTDMA_CAMERA_MEM_ADDR",
    )

    extracted_lines = []
    for line in app_text.splitlines():
        stripped = line.strip()
        if stripped.startswith("#define"):
            parts = stripped.split()
            if len(parts) >= 2 and parts[1].split("(")[0] in wanted_prefixes:
                extracted_lines.append(stripped)

    cfg = [
        "/* Auto-generated from smartdma_camera_flexio_mculcd/board/app.h */",
        "#ifndef OV7670_USB_CONFIG_H_",
        "#define OV7670_USB_CONFIG_H_",
        "",
        '#include "fsl_video_common.h"',
        '#include "fsl_smartdma.h"',
        "",
        "/* Required because NXP SDK app.h defines DEMO_BUFFER_* relative to DEMO_PANEL_* */",
        "#ifndef DEMO_PANEL_WIDTH",
        "#define DEMO_PANEL_WIDTH 480U",
        "#endif",
        "#ifndef DEMO_PANEL_HEIGHT",
        "#define DEMO_PANEL_HEIGHT 320U",
        "#endif",
        "",
    ]
    cfg.extend(extracted_lines)
    cfg.extend([
        "",
        "#ifndef DEMO_BUFFER_WIDTH",
        "#define DEMO_BUFFER_WIDTH 320U",
        "#endif",
        "#ifndef DEMO_BUFFER_HEIGHT",
        "#define DEMO_BUFFER_HEIGHT 240U",
        "#endif",
        "#ifndef DEMO_CAMERA_RESOLUTION",
        "#define DEMO_CAMERA_RESOLUTION kVIDEO_ResolutionQVGA",
        "#endif",
        "#ifndef DEMO_SMARTDMA_API",
        "#define DEMO_SMARTDMA_API kSMARTDMA_CameraWholeFrameQVGA",
        "#endif",
        "#ifndef SMARTDMA_CAMERA_MEM_ADDR",
        "#define SMARTDMA_CAMERA_MEM_ADDR 0x04000000U",
        "#endif",
        "",
        "#endif /* OV7670_USB_CONFIG_H_ */",
        "",
    ])
    (out_source / "ov7670_usb_config.h").write_text("\n".join(cfg), encoding="utf-8")
    print(f"  [OK] Generated ov7670_usb_config.h from {app_h.name} ({len(extracted_lines)} defines)")


def merge_pin_mux(cam_dir: Path, out_dir: Path) -> None:
    cam_pin_c = find_single_file(cam_dir, "pin_mux.c")
    cam_pin_h = find_single_file(cam_dir, "pin_mux.h")
    out_pin_c = find_single_file(out_dir, "pin_mux.c")
    out_pin_h = find_single_file(out_dir, "pin_mux.h")

    cam_c_text = cam_pin_c.read_text(encoding="utf-8", errors="ignore")
    cam_h_text = cam_pin_h.read_text(encoding="utf-8", errors="ignore")
    out_c_text = out_pin_c.read_text(encoding="utf-8", errors="ignore")
    out_h_text = out_pin_h.read_text(encoding="utf-8", errors="ignore")

    cam_func = extract_c_function(cam_c_text, "BOARD_InitCameraPins")

    missing_macros = []
    for m in re.finditer(r"^\s*#define\s+(PCR_\w+)\s+(.+)$", cam_h_text, re.MULTILINE):
        macro_name, macro_val = m.group(1), m.group(2).strip()
        if macro_name not in out_h_text and macro_name in cam_func:
            missing_macros.append(f"#ifndef {macro_name}\n#define {macro_name} {macro_val}\n#endif")

    if "BOARD_InitCameraPins" not in out_h_text:
        decl_block = "\n" + "\n".join(missing_macros) + "\n\nvoid BOARD_InitCameraPins(void);\n"
        anchor = re.search(r"void\s+BOARD_InitPins\s*\(\s*void\s*\)\s*;", out_h_text)
        if anchor:
            out_h_text = out_h_text[: anchor.end()] + decl_block + out_h_text[anchor.end() :]
        else:
            out_h_text = out_h_text.replace("#endif", decl_block + "#endif", 1)
        out_pin_h.write_text(out_h_text, encoding="utf-8")

    if "BOARD_InitCameraPins" not in out_c_text:
        header_adds = []
        for inc in ('#include "fsl_port.h"', '#include "fsl_gpio.h"'):
            if inc not in out_c_text:
                header_adds.append(inc)
        if header_adds:
            out_c_text = out_c_text.replace('#include "pin_mux.h"', '#include "pin_mux.h"\n' + "\n".join(header_adds), 1)
        out_c_text = out_c_text.rstrip() + "\n\n" + cam_func + "\n"
        out_pin_c.write_text(out_c_text, encoding="utf-8")

    print(f"  [OK] Merged BOARD_InitCameraPins() into {out_pin_c.relative_to(out_dir)}")


def patch_hardware_init(out_dir: Path) -> None:
    hw_c = find_single_file(out_dir, "hardware_init.c")
    text = hw_c.read_text(encoding="utf-8", errors="ignore")

    if "OV7670_CAMERA_HW_INIT_DONE" in text:
        print(f"  [OK] {hw_c.relative_to(out_dir)} already patched")
        return

    if '#include "fsl_inputmux.h"' not in text:
        text = text.replace('#include "pin_mux.h"', '#include "pin_mux.h"\n#include "fsl_inputmux.h"', 1)

    m = re.search(r"void\s+BOARD_InitHardware\s*\(\s*void\s*\)\s*\{", text)
    if not m:
        raise RuntimeError(f"BOARD_InitHardware() not found in {hw_c}")

    close_idx = find_matching_brace(text, m.end() - 1)
    camera_hw_block = """
    /* OV7670_CAMERA_HW_INIT_DONE: Camera pins, ~6 MHz XCLK, LPI2C2, SmartDMA INPUTMUX */
    BOARD_InitCameraPins();

    /* Provide ~6 MHz XCLK to OV7670 via CLKOUT regardless of core clock */
    CLOCK_AttachClk(kMAIN_CLK_to_CLKOUT);
    {
        uint32_t clkOutDiv = CLOCK_GetCoreSysClkFreq() / 6000000U;
        if (clkOutDiv < 1U)
        {
            clkOutDiv = 1U;
        }
        CLOCK_SetClkDiv(kCLOCK_DivClkOut, clkOutDiv);
    }

    /* Enable GPIO0 clock for camera VSYNC/HSYNC/PCLK pins */
    CLOCK_EnableClock(kCLOCK_Gpio0);

    /* Enable FLEXCOMM2 / LPI2C2 at 12 MHz FRO for OV7670 SCCB */
    CLOCK_AttachClk(kFRO12M_to_FLEXCOMM2);
    CLOCK_EnableClock(kCLOCK_LPFlexComm2);
    CLOCK_EnableClock(kCLOCK_LPI2c2);
    CLOCK_SetClkDiv(kCLOCK_DivFlexcom2Clk, 1U);

    /* Attach P0_4 (VSYNC), P0_5 (HSYNC), P0_7 (PCLK) to SmartDMA */
    INPUTMUX_Init(INPUTMUX0);
    INPUTMUX_AttachSignal(INPUTMUX0, 0, kINPUTMUX_GpioPort0Pin4ToSmartDma);
    INPUTMUX_AttachSignal(INPUTMUX0, 1, kINPUTMUX_GpioPort0Pin5ToSmartDma);
    INPUTMUX_AttachSignal(INPUTMUX0, 2, kINPUTMUX_GpioPort0Pin7ToSmartDma);
    INPUTMUX_Deinit(INPUTMUX0);
"""
    text = text[:close_idx] + camera_hw_block + text[close_idx:]
    hw_c.write_text(text, encoding="utf-8")
    print(f"  [OK] Patched {hw_c.relative_to(out_dir)} with camera clocks & INPUTMUX")


def patch_virtual_com(out_dir: Path) -> None:
    vcom_c = find_single_file(out_dir, "virtual_com.c")
    text = vcom_c.read_text(encoding="utf-8", errors="ignore")

    if "OV7670_USB_StreamTask" in text:
        print(f"  [OK] {vcom_c.relative_to(out_dir)} already patched")
        return

    if '#include "virtual_com.h"' in text:
        text = text.replace('#include "virtual_com.h"', '#include "virtual_com.h"\n#include "ov7670_usb_streamer.h"', 1)
    else:
        text = '#include "ov7670_usb_streamer.h"\n' + text

    send_done_pat = re.compile(
        r"(if\s*\(\s*\(epCbParam->buffer\s*!=\s*NULL\)\s*\|\|\s*\(\(epCbParam->buffer\s*==\s*NULL\)\s*&&\s*\(epCbParam->length\s*==\s*0\)\)\s*\)\s*\{)"
    )
    if not send_done_pat.search(text):
        raise RuntimeError("Could not find send-complete block in virtual_com.c")
    text = send_done_pat.sub(r"\1\n                    OV7670_USB_OnSendComplete();", text, count=1)

    bus_reset_pat = re.compile(r"(case\s+kUSB_DeviceEventBusReset\s*:)")
    if bus_reset_pat.search(text):
        text = bus_reset_pat.sub(r"\1\n            OV7670_USB_OnBusReset();", text, count=1)

    app_init_pat = re.compile(r"(\bAPPInit\s*\(\s*\)\s*;)")
    if not app_init_pat.search(text):
        raise RuntimeError("Could not find APPInit() call in virtual_com.c")
    text = app_init_pat.sub(r"\1\n    OV7670_USB_Init();", text, count=1)

    apptask_m = re.search(r"void\s+APPTask\s*\(\s*void\s*\)\s*\{", text)
    if not apptask_m:
        raise RuntimeError("Could not find APPTask() in virtual_com.c")
    apptask_close = find_matching_brace(text, apptask_m.end() - 1)
    apptask_body = text[apptask_m.start() : apptask_close + 1]

    cond_m = re.search(
        r"if\s*\(\s*\(1U\s*==\s*s_cdcVcom\.attach\)\s*&&\s*\(1U\s*==\s*s_cdcVcom\.startTransactions\)\s*\)\s*\{",
        apptask_body,
    )
    if not cond_m:
        raise RuntimeError("Could not find attach/startTransactions block in APPTask()")
    cond_close = find_matching_brace(apptask_body, cond_m.end() - 1)

    replacement = """if ((1U == s_cdcVcom.attach) && (1U == s_cdcVcom.startTransactions))
    {
        OV7670_USB_StreamTask(s_cdcVcom.cdcAcmHandle,
                              USB_CDC_VCOM_BULK_IN_ENDPOINT,
                              s_currSendBuf,
                              sizeof(s_currSendBuf));
    }
    else
    {
        OV7670_USB_OnBusReset();
    }"""

    new_apptask = apptask_body[: cond_m.start()] + replacement + apptask_body[cond_close + 1 :]
    text = text[: apptask_m.start()] + new_apptask + text[apptask_close + 1 :]

    vcom_c.write_text(text, encoding="utf-8")
    print(f"  [OK] Patched {vcom_c.relative_to(out_dir)} with non-blocking USB camera streamer")


def copy_sdk_camera_files(cam_dir: Path, out_dir: Path, pkg_firmware_dir: Path) -> None:
    cam_drivers = cam_dir / "drivers"
    out_drivers = out_dir / "drivers"
    out_source = out_dir / "source"

    # Recursively copy SmartDMA (including drivers/mcxn/fsl_smartdma_fw.*), LPI2C, and INPUTMUX
    copied_drv = []
    for pattern in ("fsl_smartdma*", "fsl_lpi2c*", "fsl_inputmux*"):
        for src in cam_drivers.rglob(pattern):
            if not src.is_file():
                continue
            name_lower = src.name.lower()
            if any(skip in name_lower for skip in ("_edma", "_freertos", "_cmsis")):
                continue
            dst = out_drivers / src.name
            shutil.copy2(src, dst)
            copied_drv.append(src.name)
    print(f"  [OK] Copied {len(copied_drv)} driver files into drivers/: {', '.join(sorted(copied_drv))}")

    cam_video = cam_dir / "video"
    copied_vid = []
    if cam_video.exists():
        for src in list(cam_video.rglob("*.c")) + list(cam_video.rglob("*.h")):
            if any(skip in src.name.lower() for skip in ("st7796", "lcd", "dbi")):
                continue
            shutil.copy2(src, out_source / src.name)
            copied_vid.append(src.name)
    print(f"  [OK] Copied {len(copied_vid)} video files into source/: {', '.join(sorted(copied_vid))}")

    for fname in ("ov7670_usb_streamer.h", "ov7670_usb_streamer.c"):
        shutil.copy2(pkg_firmware_dir / fname, out_source / fname)
    print("  [OK] Installed ov7670_usb_streamer.c and ov7670_usb_streamer.h into source/")


def rename_eclipse_metadata(out_dir: Path, old_name: str, new_name: str) -> None:
    for meta_name in (".project", ".cproject"):
        meta_path = out_dir / meta_name
        if meta_path.exists():
            content = meta_path.read_text(encoding="utf-8", errors="ignore")
            content = content.replace(old_name, new_name)
            meta_path.write_text(content, encoding="utf-8")
    print(f"  [OK] Updated Eclipse metadata (.project / .cproject) -> {new_name}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Build standalone FRDM-MCXN236 OV7670 USB Camera MCUXpresso project")
    parser.add_argument(
        "--workspace",
        type=Path,
        default=detect_default_workspace(),
        help="Path to MCUXpresso workspace containing dev_cdc_vcom_bm and smartdma_camera_flexio_mculcd",
    )
    parser.add_argument("--vcom-name", default="frdmmcxn236_dev_cdc_vcom_bm")
    parser.add_argument("--cam-name", default="frdmmcxn236_smartdma_camera_flexio_mculcd")
    parser.add_argument("--out-name", default="frdmmcxn236_ov7670_usb_camera")
    parser.add_argument("--force", action="store_true", help="Overwrite output project if it already exists")
    args = parser.parse_args()

    vcom_dir = args.workspace / args.vcom_name
    cam_dir = args.workspace / args.cam_name
    out_dir = args.workspace / args.out_name
    pkg_firmware_dir = Path(__file__).resolve().parent

    for req_dir, label in ((vcom_dir, "USB VCOM base project"), (cam_dir, "SmartDMA camera project")):
        if not req_dir.is_dir():
            print(f"[ERROR] {label} not found at: {req_dir}", file=sys.stderr)
            print("        Import both SDK examples in MCUXpresso IDE first, or pass --workspace <PATH>.", file=sys.stderr)
            return 1

    if out_dir.exists():
        if args.force:
            shutil.rmtree(out_dir)
        else:
            print(f"[ERROR] Output project already exists: {out_dir}\n        Re-run with --force to recreate it.", file=sys.stderr)
            return 1

    print(f"Creating project: {out_dir}")
    shutil.copytree(
        vcom_dir,
        out_dir,
        ignore=shutil.ignore_patterns("Debug", "Release", "*.axf", "*.o", "*.d"),
    )

    rename_eclipse_metadata(out_dir, args.vcom_name, args.out_name)
    copy_sdk_camera_files(cam_dir, out_dir, pkg_firmware_dir)
    generate_ov7670_config(cam_dir, out_dir / "source")
    merge_pin_mux(cam_dir, out_dir)
    patch_hardware_init(out_dir)
    patch_virtual_com(out_dir)

    print(f"\nProject created successfully: {out_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
