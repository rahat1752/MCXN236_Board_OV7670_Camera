#!/usr/bin/env python3
"""
Runs an exact timed camera streaming or idle window, counts frames and USB
throughput, and combines them with readings from the USB C power monitor to log average power (mW)
and energy per frame (mJ/frame) to CSV.
"""

from __future__ import annotations

import argparse
import csv
import sys
import time
from datetime import datetime
from pathlib import Path

import serial

SCRIPT_DIR = Path(__file__).resolve().parent
REPO_ROOT = SCRIPT_DIR.parent
sys.path.insert(0, str(REPO_ROOT / "host"))

from camera_client import OV7670USBCamera, detect_port  # noqa: E402


def prompt_float(label: str, optional: bool = False) -> float | None:
    while True:
        raw = input(label).strip()
        if not raw and optional:
            return None
        try:
            return float(raw)
        except ValueError:
            print("  Enter a valid number (for example, 5.02).")


def run_stream_phase(
    port: str,
    duration_s: float,
    show: bool = False,
    big_endian: bool = False,
) -> dict:
    if show:
        import cv2

    frames = 0
    total_bytes = 0

    with OV7670USBCamera(port=port, big_endian=big_endian) as cam:
        # Discard one frame so the pipeline is active before timing starts
        cam.read_frame(max_wait_s=3.0)

        t_start = time.monotonic()
        t_end = t_start + duration_s

        print(f"\n[RUNNING] Streaming from {port} for {duration_s:.0f} s...")
        while True:
            remaining = t_end - time.monotonic()
            if remaining <= 0:
                break

            res = cam.read_frame(max_wait_s=min(1.0, remaining + 0.1))
            if res is None:
                continue

            img, meta = res
            frames += 1
            total_bytes += int(meta["width"] * meta["height"] * 2 + 12)

            elapsed = time.monotonic() - t_start
            if frames % 10 == 0:
                print(
                    f"  {elapsed:5.1f}s / {duration_s:.0f}s | "
                    f"frames={frames} | avg_fps={frames / elapsed:.2f}",
                    end="\r",
                    flush=True,
                )

            if show:
                cv2.imshow("Power Profiler Preview (q to stop early)", img)
                if cv2.waitKey(1) & 0xFF == ord("q"):
                    break

        actual_s = time.monotonic() - t_start

    if show:
        cv2.destroyAllWindows()

    print()
    return {
        "actual_duration_s": actual_s,
        "frames": frames,
        "avg_fps": (frames / actual_s) if actual_s > 0 else 0.0,
        "throughput_kbps": ((total_bytes / 1024.0) / actual_s) if actual_s > 0 else 0.0,
    }


def run_idle_phase(port: str | None, duration_s: float) -> dict:
    # De-assert DTR/RTS so the board pauses USB CDC bulk transmission
    if port:
        try:
            with serial.Serial(port, 115200, timeout=0.2) as s:
                s.dtr = False
                s.rts = False
        except serial.SerialException:
            pass

    print(f"\n[RUNNING] Idle baseline (USB streaming paused) for {duration_s:.0f} s...")
    t_start = time.monotonic()
    while True:
        elapsed = time.monotonic() - t_start
        if elapsed >= duration_s:
            break
        print(f"  {elapsed:5.1f}s / {duration_s:.0f}s ...", end="\r", flush=True)
        time.sleep(0.5)

    actual_s = time.monotonic() - t_start
    print()
    return {
        "actual_duration_s": actual_s,
        "frames": 0,
        "avg_fps": 0.0,
        "throughput_kbps": 0.0,
    }


def main() -> int:
    parser = argparse.ArgumentParser(
        description="FRDM-MCXN236 + OV7670 Power Profiler (KWS-2303C Page 1)"
    )
    parser.add_argument(
        "--mode",
        choices=["stream", "idle"],
        default="stream",
        help="Workload mode: 'stream' (active USB video) or 'idle' (port closed baseline)",
    )
    parser.add_argument(
        "--duration",
        type=float,
        default=120.0,
        help="Test duration in seconds (default: 120s for finer mWh accuracy)",
    )
    parser.add_argument("--port", default=None, help="Serial device (default: auto-detect J11)")
    parser.add_argument("--label", default=None, help="Run label stored in CSV")
    parser.add_argument("--show", action="store_true", help="Show live OpenCV preview during run")
    parser.add_argument("--big-endian", action="store_true", help="Decode RGB565 as big-endian")
    parser.add_argument(
        "--csv",
        type=Path,
        default=SCRIPT_DIR / "power_log.csv",
        help="Output CSV path (default: power_profiler/power_log.csv)",
    )
    args = parser.parse_args()

    label = args.label or f"{args.mode}_{int(args.duration)}s"
    port = args.port
    if args.mode == "stream" and port is None:
        try:
            port = detect_port()
        except RuntimeError as e:
            print(f"[ERROR] {e}", file=sys.stderr)
            return 1
    elif args.mode == "idle" and port is None:
        try:
            port = detect_port()
        except RuntimeError:
            port = None

    print("=== KWS-2303C Power Profiler (Page 1 Only) ===")
    print(f"Mode     : {args.mode}")
    print(f"Label    : {label}")
    print(f"Duration : {args.duration:.0f} s")
    print(f"Port     : {port or '(none / board-only)'}")
    print("\nBefore starting:")
    print("  1. Unplug J10 (MCU-Link) so 100% of board power flows through KWS-2303C -> J11.")
    print("  2. Stay on Page 1 of the KWS-2303C and HOLD the button for 3s to zero mWh.")
    input("\nPress ENTER right after zeroing the meter to begin... ")

    try:
        if args.mode == "stream":
            metrics = run_stream_phase(
                port, args.duration, show=args.show, big_endian=args.big_endian
            )
        else:
            metrics = run_idle_phase(port, args.duration)
    except PermissionError as e:
        print(
            f"[ERROR] Permission denied: {e}\nFix with: sudo chmod 666 {port or '/dev/ttyACM*'}",
            file=sys.stderr,
        )
        return 1

    print("\n[DONE] Enter the readings from Page 1 of the KWS-2303C:")
    v_volts = prompt_float("  Voltage (V)                    : ")
    i_amps = prompt_float("  Current (A, e.g. 0.145)        : ")
    e_mwh = prompt_float("  Accumulated Energy (mWh) [opt] : ", optional=True)

    duration_s = metrics["actual_duration_s"]
    inst_mw = v_volts * i_amps * 1000.0
    # 1 mWh = 3.6 J = 3600 mJ -> P_avg (mW) = mWh * 3600 / seconds
    avg_mw = (e_mwh * 3600.0 / duration_s) if (e_mwh is not None and e_mwh > 0) else inst_mw
    total_mj = (e_mwh * 3600.0) if (e_mwh is not None and e_mwh > 0) else (inst_mw * duration_s)
    mj_per_frame = (total_mj / metrics["frames"]) if metrics["frames"] > 0 else 0.0

    print("\n--- Power Summary ---")
    print(f"  Instantaneous Power (V*I) : {inst_mw:.1f} mW ({inst_mw / 1000.0:.3f} W)")
    if e_mwh is not None and e_mwh > 0:
        print(f"  Energy-Avg Power (mWh/t)  : {avg_mw:.1f} mW ({avg_mw / 1000.0:.3f} W)")
    if metrics["frames"] > 0:
        print(f"  Captured Frames           : {metrics['frames']} ({metrics['avg_fps']:.2f} FPS)")
        print(f"  USB Throughput            : {metrics['throughput_kbps']:.1f} kB/s")
        print(f"  Energy per Frame          : {mj_per_frame:.2f} mJ/frame")

    row = {
        "timestamp": datetime.now().isoformat(timespec="seconds"),
        "label": label,
        "mode": args.mode,
        "duration_s": round(duration_s, 2),
        "frames": metrics["frames"],
        "avg_fps": round(metrics["avg_fps"], 3),
        "throughput_kbps": round(metrics["throughput_kbps"], 2),
        "voltage_v": v_volts,
        "current_a": i_amps,
        "inst_power_mw": round(inst_mw, 2),
        "energy_mwh": e_mwh if e_mwh is not None else "",
        "avg_power_mw": round(avg_mw, 2),
        "energy_per_frame_mj": round(mj_per_frame, 3) if metrics["frames"] > 0 else "",
    }

    args.csv.parent.mkdir(parents=True, exist_ok=True)
    write_header = not args.csv.exists()
    with args.csv.open("a", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(row.keys()))
        if write_header:
            writer.writeheader()
        writer.writerow(row)

    print(f"\nLogged to {args.csv}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

