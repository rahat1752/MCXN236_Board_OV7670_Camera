"""
Reusable Python client for reading live OV7670 RGB565 frames from an
FRDM-MCXN236 over USB CDC VCOM (/dev/ttyACM*).

Example:
    from host.camera_client import OV7670USBCamera

    with OV7670USBCamera() as cam:
        for bgr_frame, meta in cam.frames():
            print(bgr_frame.shape, meta["fps"])
            break
"""

from __future__ import annotations

import struct
import time
from typing import Dict, Iterator, Optional, Tuple

import numpy as np
import serial
from serial.tools import list_ports

MAGIC = b"CAM0"
HDR_FMT = "<4sHHI"
HDR_SIZE = struct.calcsize(HDR_FMT)

NXP_VID = 0x1FC9
MCULINK_PID = 0x0143


def detect_port() -> str:
    """Auto-detect the FRDM-MCXN236 Target USB CDC port (J11) on Ubuntu."""
    ports = list(list_ports.comports())
    if not ports:
        raise RuntimeError(
            "No /dev/ttyACM* devices found. Connect a USB-C data cable to J11 (MCU USB) on the FRDM-MCXN236."
        )

    # Priority 1: NXP Target USB CDC (VID 0x1FC9, excluding MCU-Link debugger PID 0x0143)
    for p in ports:
        if p.vid == NXP_VID and p.pid != MCULINK_PID:
            return p.device

    # Priority 2: Any non-MCU-Link /dev/ttyACM* port
    acm_candidates = []
    for p in ports:
        desc = f"{p.description or ''} {p.manufacturer or ''} {p.hwid or ''}".upper()
        if "MCU-LINK" in desc or "CMSIS-DAP" in desc:
            continue
        if (p.device or "").startswith("/dev/ttyACM"):
            acm_candidates.append(p.device)

    if acm_candidates:
        return sorted(acm_candidates)[-1]

    avail = ", ".join(f"{p.device} ({p.description})" for p in ports)
    raise RuntimeError(
        f"Could not auto-detect the J11 camera port. Available ports: {avail}. "
        f"Specify it explicitly with --port /dev/ttyACM<N>."
    )


def decode_rgb565(
    raw: bytes,
    width: int,
    height: int,
    big_endian: bool = False,
    swap_rb: bool = False,
) -> np.ndarray:
    """Decode raw RGB565 bytes into an OpenCV-ready (H, W, 3) uint8 BGR image."""
    dtype = ">u2" if big_endian else "<u2"
    pixels = np.frombuffer(raw, dtype=dtype).reshape((height, width))

    r = ((pixels >> 11) & 0x1F).astype(np.uint8)
    g = ((pixels >> 5) & 0x3F).astype(np.uint8)
    b = (pixels & 0x1F).astype(np.uint8)

    r = (r << 3) | (r >> 2)
    g = (g << 2) | (g >> 4)
    b = (b << 3) | (b >> 2)

    return np.dstack((r, g, b)) if swap_rb else np.dstack((b, g, r))


class OV7670USBCamera:
    """Context-managed USB CDC camera reader yielding BGR NumPy frames."""

    def __init__(
        self,
        port: Optional[str] = None,
        baud: int = 115200,
        timeout: float = 0.5,
        big_endian: bool = False,
        swap_rb: bool = False,
        swap_wh: bool = False,
    ) -> None:
        self.port = port or detect_port()
        self.baud = baud
        self.timeout = timeout
        self.big_endian = big_endian
        self.swap_rb = swap_rb
        self.swap_wh = swap_wh

        self._ser: Optional[serial.Serial] = None
        self._buf = bytearray()
        self._frame_counter = 0
        self._fps_frames = 0
        self._fps_t0 = time.monotonic()
        self._fps = 0.0

    def open(self) -> "OV7670USBCamera":
        self._ser = serial.Serial(self.port, self.baud, timeout=self.timeout)
        # Assert DTR/RTS so NXP USB CDC firmware sets startTransactions = 1
        self._ser.dtr = True
        self._ser.rts = True
        self._ser.reset_input_buffer()
        self._buf.clear()
        self._fps_t0 = time.monotonic()
        return self

    def close(self) -> None:
        if self._ser is not None and self._ser.is_open:
            self._ser.close()
        self._ser = None

    def __enter__(self) -> "OV7670USBCamera":
        return self.open()

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        self.close()

    def read_frame(self, max_wait_s: float = 2.0) -> Optional[Tuple[np.ndarray, Dict[str, float]]]:
        """Read and decode the next complete CAM0 frame. Returns (bgr_img, meta) or None on timeout."""
        if self._ser is None or not self._ser.is_open:
            raise RuntimeError("Camera port is not open. Call open() or use a 'with' block.")

        deadline = time.monotonic() + max_wait_s
        while time.monotonic() < deadline:
            chunk = self._ser.read(8192)
            if chunk:
                self._buf.extend(chunk)

            if len(self._buf) > 512 * 1024:
                idx = self._buf.rfind(MAGIC)
                self._buf = self._buf[idx:] if idx >= 0 else bytearray()

            idx = self._buf.find(MAGIC)
            if idx < 0:
                if len(self._buf) > 3:
                    del self._buf[:-3]
                continue

            if idx > 0:
                del self._buf[:idx]

            if len(self._buf) < HDR_SIZE:
                continue

            _, width, height, byte_len = struct.unpack_from(HDR_FMT, self._buf, 0)
            if not (16 <= width <= 1024 and 16 <= height <= 1024 and byte_len == width * height * 2):
                del self._buf[:4]
                continue

            total_needed = HDR_SIZE + byte_len
            if len(self._buf) < total_needed:
                continue

            raw_pixels = bytes(self._buf[HDR_SIZE:total_needed])
            del self._buf[:total_needed]

            # Normalize legacy 240x320 headers to landscape QVGA (320x240)
            disp_w, disp_h = (320, 240) if (width == 240 and height == 320) else (width, height)
            if self.swap_wh:
                disp_w, disp_h = disp_h, disp_w

            self._frame_counter += 1
            self._fps_frames += 1
            now = time.monotonic()
            if now - self._fps_t0 >= 1.0:
                self._fps = self._fps_frames / (now - self._fps_t0)
                self._fps_frames = 0
                self._fps_t0 = now

            bgr = decode_rgb565(
                raw_pixels,
                disp_w,
                disp_h,
                big_endian=self.big_endian,
                swap_rb=self.swap_rb,
            )
            meta = {
                "width": disp_w,
                "height": disp_h,
                "fps": self._fps,
                "frame_id": self._frame_counter,
                "timestamp": time.time(),
            }
            return bgr, meta

        return None

    def frames(self) -> Iterator[Tuple[np.ndarray, Dict[str, float]]]:
        """Continuously yield (bgr_img, meta) pairs as frames arrive."""
        while True:
            result = self.read_frame(max_wait_s=4.0)
            if result is not None:
                yield result
