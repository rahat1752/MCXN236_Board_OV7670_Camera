#!/usr/bin/env python3
"""
Live OV7670 USB Camera Viewer for FRDM-MCXN236 on Ubuntu.

Hotkeys inside the OpenCV window:
  b : toggle RGB565 byte order (Little-Endian vs Big-Endian)
  c : swap Red / Blue color channels
  r : rotate 90 degrees clockwise
  w : swap width / height
  s : save PNG snapshot to current directory
  q : quit
"""

from __future__ import annotations

import argparse
import sys
import time
from datetime import datetime
from pathlib import Path

import cv2
import numpy as np
import serial
from serial.tools import list_ports

# Allow running either as `python host/view_camera.py` or `python -m host.view_camera`
sys.path.insert(0, str(Path(__file__).resolve().parent))
from camera_client import OV7670USBCamera  # noqa: E402


def list_serial_ports() -> None:
    ports = list(list_ports.comports())
    if not ports:
        print("No serial ports detected.")
        return
    for p in ports:
        vid_pid = f"{p.vid:04X}:{p.pid:04X}" if (p.vid and p.pid) else "----:----"
        print(f"  {p.device:15s}  [{vid_pid}]  {p.description}")


def main() -> int:
    parser = argparse.ArgumentParser(description="FRDM-MCXN236 OV7670 Live USB Camera Viewer (Ubuntu)")
    parser.add_argument("--port", default=None, help="Serial device (e.g. /dev/ttyACM0 or /dev/ttyACM1)")
    parser.add_argument("--big-endian", action="store_true", help="Start in big-endian RGB565 mode")
    parser.add_argument("--rotate", type=int, default=0, choices=[0, 90, 180, 270], help="Initial rotation (deg)")
    parser.add_argument("--scale", type=float, default=2.5, help="Display window scale factor (default: 2.5)")
    parser.add_argument("--no-hud", action="store_true", help="Hide the top status bar overlay")
    parser.add_argument("--record", default=None, help="Optional output MP4 path to record the stream")
    parser.add_argument("--list-ports", action="store_true", help="List detected serial ports and exit")
    args = parser.parse_args()

    if args.list_ports:
        list_serial_ports()
        return 0

    try:
        cam = OV7670USBCamera(port=args.port, big_endian=args.big_endian)
        cam.open()
    except PermissionError as e:
        print(f"[ERROR] Permission denied: {e}\nFix with: sudo chmod 666 {args.port or '/dev/ttyACM*'}", file=sys.stderr)
        return 1
    except (RuntimeError, serial.SerialException) as e:
        print(f"[ERROR] {e}", file=sys.stderr)
        return 1

    win_name = f"FRDM-MCXN236 OV7670 ({cam.port})"
    cv2.namedWindow(win_name, cv2.WINDOW_NORMAL)

    rot_steps = (args.rotate // 90) % 4
    window_sized = False
    writer = None
    last_wait_msg = time.monotonic()

    print(f"Streaming from {cam.port} ... Press 'q' in the video window to quit.")

    try:
        while True:
            result = cam.read_frame(max_wait_s=1.0)
            if result is None:
                if time.monotonic() - last_wait_msg > 3.0:
                    print("Waiting for CAM0 frames... (Confirm USB-C cable is plugged into J11)")
                    last_wait_msg = time.monotonic()
                if cv2.waitKey(1) & 0xFF in (ord("q"), 27):
                    break
                continue

            img, meta = result
            if rot_steps:
                img = np.ascontiguousarray(np.rot90(img, -rot_steps))

            h_win, w_win = img.shape[:2]
            if not window_sized:
                cv2.resizeWindow(win_name, int(w_win * args.scale), int(h_win * args.scale))
                window_sized = True

            if args.record and writer is None:
                fourcc = cv2.VideoWriter_fourcc(*"mp4v")
                writer = cv2.VideoWriter(args.record, fourcc, 7.5, (w_win, h_win))
                print(f"Recording to {args.record} ({w_win}x{h_win}) ...")
            if writer is not None:
                writer.write(img)

            display = img
            if not args.no_hud:
                display = img.copy()
                hud = (
                    f"{w_win}x{h_win} | {meta['fps']:.1f} FPS | "
                    f"{'BE' if cam.big_endian else 'LE'} | [b]ytes [c]olor [r]ot [s]ave [q]uit"
                )
                cv2.rectangle(display, (0, 0), (w_win, 22), (0, 0, 0), -1)
                cv2.putText(display, hud, (6, 15), cv2.FONT_HERSHEY_SIMPLEX, 0.40, (0, 255, 0), 1, cv2.LINE_AA)

            cv2.imshow(win_name, display)

            key = cv2.waitKey(1) & 0xFF
            if key in (ord("q"), 27):
                break
            elif key == ord("b"):
                cam.big_endian = not cam.big_endian
            elif key == ord("c"):
                cam.swap_rb = not cam.swap_rb
            elif key == ord("w"):
                cam.swap_wh = not cam.swap_wh
                window_sized = False
            elif key == ord("r"):
                rot_steps = (rot_steps + 1) % 4
                window_sized = False
            elif key == ord("s"):
                fname = f"ov7670_{datetime.now().strftime('%Y%m%d_%H%M%S')}.png"
                cv2.imwrite(fname, img)
                print(f"Saved snapshot: {fname}")

            if cv2.getWindowProperty(win_name, cv2.WND_PROP_VISIBLE) < 1:
                break
    except KeyboardInterrupt:
        print("\nStopped.")
    finally:
        if writer is not None:
            writer.release()
        cam.close()
        cv2.destroyAllWindows()

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
