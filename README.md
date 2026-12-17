# FRDM-MCXN236 + OV7670 Live USB Camera Streamer (Ubuntu)

Stream live **320×240 (QVGA) RGB565** video from an **OV7670** camera module on an **NXP FRDM-MCXN236** board to **Ubuntu** over USB, with zero external USB-to-TTL adapters.

On the FRDM-MCXN236, camera data pins `D4`/`D5` (`PIO1_8`/`PIO1_9`) conflict with the onboard MCU-Link debug UART (`LPUART4` on `J10`). This project bypasses that conflict by capturing frames with **SmartDMA** and streaming them over the board's **Target USB-C port (`J11`)** as a standard USB CDC Virtual COM device (`/dev/ttyACM*`).

---

## Repository Structure

```text
MCXN236_Board_OV7670_Camera/
├── run.sh                      # One-command Ubuntu launcher (venv + permissions + viewer)
├── requirements.txt            # Host Python dependencies (pyserial, numpy, opencv-python)
├── host/
│   ├── camera_client.py        # Reusable Python API yielding OpenCV BGR NumPy frames
│   └── view_camera.py          # Live OpenCV viewer CLI (HUD, hotkeys, MP4 recording)
├── firmware/
│   ├── ov7670_usb_streamer.c   # OV7670 LPI2C2 SCCB + SmartDMA + non-blocking USB CDC TX
│   ├── ov7670_usb_streamer.h   # Public hooks for virtual_com.c
│   └── merge_firmware.py       # Assembles standalone MCUXpresso project from NXP SDK
└── scripts/
    ├── setup_firmware.sh       # Generates MCUXpresso project in your workspace
    ├── build_headless.sh       # Builds .axf from terminal via MCUXpresso headless CLI
    └── flash.sh                # Auto-detects MCU-Link probe and flashes via LinkServer
```

---

## Hardware Setup

1. Seat the **OV7670** camera module firmly into the FRDM-MCXN236 camera header (`J9`).
2. Connect a **USB-C data cable** (not charge-only) from Ubuntu to **`J11` (`MCU USB`)**.
   - **Viewing only (already-flashed board):** Connect **`J11` only**. It powers the board and streams video over a single cable. No NXP IDE or drivers are required.
   - **Flashing firmware:** Also connect **`J10` (`MCU-Link`)** for SWD programming via LinkServer.

---

## Quick Start: View the Camera on Ubuntu (Already-Flashed Board)

Tested on **Ubuntu 22.04 / 24.04**.

```bash
# 1. Install Python venv support (only needed once)
sudo apt update && sudo apt install -y python3 python3-venv python3-pip

# 2. Clone the repository and launch the viewer
git clone https://github.com/rahat1752/MCXN236_Board_OV7670_Camera.git
cd MCXN236_Board_OV7670_Camera
chmod +x run.sh
./run.sh
```

`run.sh` creates an isolated `.venv`, installs `pyserial`, `numpy`, and `opencv-python`, sets `/dev/ttyACM*` permissions if needed, auto-detects the `J11` USB CDC port, and opens the live video window (~7.5 FPS).

> **Optional (avoid `sudo` prompts for serial ports):** Add your user to the `dialout` group once and log out/in:
> ```bash
> sudo usermod -aG dialout "$USER"
> ```

### Viewer Options & Hotkeys

| CLI Flag / Hotkey | Action |
| :--- | :--- |
| `./run.sh --port /dev/ttyACM1` | Select a specific serial port manually |
| `./run.sh --record demo.mp4` | Record incoming frames to an MP4 file |
| `./run.sh --scale 2.0 --no-hud` | Set window scale and hide the top status bar |
| **`b`** / **`c`** | Toggle RGB565 byte order (LE/BE) / swap Red & Blue channels |
| **`r`** / **`w`** | Rotate 90° clockwise / swap width & height |
| **`s`** / **`q`** | Save PNG snapshot / quit |

---

## Building & Flashing Firmware from Scratch (Ubuntu)

Only needed if you are setting up a **new/unflashed FRDM-MCXN236** or modifying the C firmware.

1. **Prerequisites:** Install **MCUXpresso IDE** (includes `LinkServer`) and the **FRDM-MCXN236 SDK**.
2. **Import base SDK examples once:** In MCUXpresso IDE, click *Import SDK example(s)...* for **FRDM-MCXN236** and import both:
   - `frdmmcxn236_dev_cdc_vcom_bm`
   - `frdmmcxn236_smartdma_camera_flexio_mculcd`
3. **Close MCUXpresso IDE** (to unlock the workspace), connect **`J10`** (MCU-Link) and **`J11`** (MCU USB), then assemble, build, and flash:
   ```bash
   chmod +x scripts/*.sh
   ./scripts/setup_firmware.sh          # or pass /path/to/mcuxpresso/workspace
   ./scripts/build_headless.sh
   ./scripts/flash.sh
   ./run.sh
   ```

---

## Using the Camera Frames for Other Purposes

You can consume the live camera stream directly in computer vision, machine learning, data collection, or robotics pipelines without modifying the firmware.

### 1. Python API (OpenCV, PyTorch/ONNX, ROS 2, Data Logging)

Import `OV7670USBCamera` from `host/camera_client.py` to receive standard `(240, 320, 3)` `uint8` **BGR NumPy arrays**:

```python
import cv2
from host.camera_client import OV7670USBCamera

with OV7670USBCamera() as cam:          # auto-detects J11; or pass port="/dev/ttyACM0"
    for frame, meta in cam.frames():    # frame: np.ndarray (240, 320, 3) BGR uint8
        # Example A: OpenCV edge detection / preprocessing
        edges = cv2.Canny(cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY), 80, 160)

        # Example B: Convert to RGB for PyTorch / TensorFlow / ONNX inference
        rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)

        # Example C: Publish `frame` via ROS 2 cv_bridge or save datasets
        # cv2.imwrite(f"frame_{meta['frame_id']:05d}.png", frame)
        cv2.imshow("Edges", edges)
        if cv2.waitKey(1) & 0xFF == ord("q"):
            break
```

### 2. Raw Binary Wire Protocol (C / C++ / Rust / MATLAB)

Any language that can open `/dev/ttyACM*` (with **DTR and RTS asserted**) can parse the raw stream directly. Each frame consists of a **12-byte little-endian header** immediately followed by raw RGB565 pixels:

| Offset | Size | Type | Value |
| :--- | :--- | :--- | :--- |
| `0` | 4 B | `char[4]` | Sync magic `'C' 'A' 'M' '0'` (`0x43 0x41 0x4D 0x30`) |
| `4` | 2 B | `uint16` | Frame width in pixels (`320`) |
| `6` | 2 B | `uint16` | Frame height in pixels (`240`) |
| `8` | 4 B | `uint32` | Pixel payload length in bytes (`width * height * 2 = 153600`) |
| `12` | `byte_len` | `uint16[]` | Row-major RGB565 pixel buffer (`R:5 G:6 B:5`) |

---

## Troubleshooting

| Symptom | Fix |
| :--- | :--- |
| `No /dev/ttyACM* devices found` | Confirm the USB-C cable carries data and is plugged into **`J11`** (not `J10`). |
| `Permission denied: '/dev/ttyACM0'` | Run `sudo chmod 666 /dev/ttyACM0` (or add user to `dialout` group). |
| `LinkServer probes` returns empty | Reload udev rules (`sudo udevadm control --reload-rules && sudo udevadm trigger`) and replug `J10`. |
| Colors look inverted or washed out | Press **`b`** in the viewer (or pass `--big-endian` / `big_endian=True`). |
