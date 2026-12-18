# Camera Power Profiler

Measures FRDM-MCXN236 + OV7670 power draw and energy per frame using the main display of the USB-C power monitor.

## How It Works (Automatic vs. Manual Input)

The USB-C power monitor is a standalone inline meter with **no PC/USB data telemetry**, so the script cannot read electrical values directly from the meter:

* **Automatic (script):** Times the workload precisely, counts frames, calculates FPS and USB throughput, computes power/energy metrics, and appends results to `power_profiler/power_log.csv`.
* **Manual (user):** When the timer finishes, the script prompts you to type **Voltage (`V`)**, **Current (`A`)**, and **Energy (`mWh`)** straight from **Page 1** of the USB-C power monitor screen.

## 1. Hardware Setup

1. Plug the USB-C power monitor inline between your Ubuntu PC and **`J11` (`MCU USB`)** using a USB-C data cable.
   - If `/dev/ttyACM*` does not appear, flip the USB-C plug 180° on the meter's output port.
2. Keep the USB-C power monitor on **Page 1** (the default screen showing `V`, `A`, `W`, `mAh`, `mWh`, and `Time`). No page switching is required.

## 2. How to Measure

Run from the repository root (ensure `./run.sh` has been run at least once so `.venv` exists):

```bash
# 1. Active QVGA camera streaming (120 s recommended for accurate mWh)
.venv/bin/python power_profiler/benchmark_power.py --mode stream --duration 120 --label qvga_streaming

# 2. Idle baseline (camera powered/capturing, USB streaming paused)
.venv/bin/python power_profiler/benchmark_power.py --mode idle --duration 120 --label idle_usb_paused

# 3. Optional: unplug J11, remove the OV7670 module, replug J11, and measure board-only baseline
.venv/bin/python power_profiler/benchmark_power.py --mode idle --duration 120 --label board_no_camera
