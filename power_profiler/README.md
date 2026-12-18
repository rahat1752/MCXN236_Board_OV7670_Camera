# Camera Power Profiler

Measures FRDM-MCXN236 + OV7670 power draw and energy per frame using the USB-C power monitor.

## 1. Hardware Setup

1. Plug the power monitor inline between your PC and **`J11` (`MCU USB`)** using a USB-C data cable.
   - If `/dev/ttyACM*` does not appear, flip the USB-C cable 180° on the tester's output port.
2. Keep the power monitor on **Page 1** (the default screen showing `V`, `A`, `W`, `mAh`, `mWh`, and `Time`). No page switching is needed.

## 2. How to Measure

Run from the repository root (make sure you ran `./run.sh` once first so `.venv` exists):

```bash
# 1. Active QVGA camera streaming (120 s recommended for accurate mWh)
.venv/bin/python power_profiler/benchmark_power.py --mode stream --duration 120 --label qvga_streaming

# 2. Idle baseline (camera still powered/capturing, USB streaming paused)
.venv/bin/python power_profiler/benchmark_power.py --mode idle --duration 120 --label idle_usb_paused

# 3. Optional: unplug J11, remove the OV7670 module, replug J11, and measure board-only baseline
.venv/bin/python power_profiler/benchmark_power.py --mode idle --duration 120 --label board_no_camera

