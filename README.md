# MavLinkDisplay

A customizable, **always-on-top** Python MAVLink telemetry dashboard and live MAVLink Inspector built with **PySide6**, **pyqtgraph**, and **pymavlink**—designed to run alongside **QGroundControl (QGC)** and **Mission Planner (MP)** via MAVLink passthrough/forwarding.

## Features

- **Always-on-Top Companion Window**: Stays visible above QGC / Mission Planner until minimized so you can switch flight modes, arm, or inspect maps without losing sight of your telemetry. Includes a 1-click **Pin On Top** toggle, **Opacity Slider**, and **Compact HUD Mode (`F11`)**.
- **MAVLink Passthrough Ready**: Passive listener by default (does not interfere with QGC/MP stream rates). Supports **UDP Listen**, **UDP Out**, **TCP Client**, **TCP Server**, **Serial COM**, and a **Built-in Drone Simulator** for offline layout customization.
- **Full QGC-Parity MAVLink Inspector**:
  - Live hierarchical tree (`Vehicle SysID:CompID` → `MESSAGE_NAME` with Hz & count → live fields with units & decoded enums/bitmasks).
  - Expands array fields (`BATTERY_STATUS.voltages[0..9]`, `RC_CHANNELS`, `SERVO_OUTPUT_RAW`) and groups `NAMED_VALUE_FLOAT` / `NAMED_VALUE_INT` by custom name.
  - **All Dialect Messages** toggle gives an overview of all 300+ MAVLink messages in `ardupilotmega` / `common` / `all`, with instant search.
  - **Drag & Drop** any field directly from the Inspector onto the dashboard or onto an existing plot/table.
- **7 Customizable Dockable Widgets** (freely split, tab, resize, or float across monitors):
  1. **Time-Series Plot** (`pyqtgraph`, multi-channel, rolling window, auto/manual Y, pause/resume)
  2. **Numeric Value Card** (large monospace readout, min/max footer, inline sparkline, warning/critical color thresholds)
  3. **Multi-Value Telemetry Table** (dense parameter grid with automatic enum decoding & Hz rate)
  4. **Linear Gauge / Progress Bar** (horizontal or vertical, custom range & alert zones)
  5. **Attitude Indicator (Artificial Horizon HUD)** (roll/pitch/heading vector display)
  6. **2D XY Plot** (plot any field X vs Y with rolling trail, e.g. local NED track)
  7. **Flight Status & `STATUSTEXT` Log** (Flight Mode badge, ARMED/DISARMED indicator, color-coded console)
- **Custom Formulas & Scaling**: Per-channel `scale`, `offset`, `rad → deg`, and safe mathematical expressions (e.g. `(SYS_STATUS.voltage_battery / 1000.0) * (SYS_STATUS.current_battery / 100.0)` for live power in Watts).
- **Save / Load Presets**: JSON presets in `presets/` preserving all widgets, channel bindings, and exact dock layouts, with 3 starter presets (*Flight Overview*, *PID & Attitude Tuning*, *Power & GPS Diagnostics*) plus Import/Export.

---

## Quick Start

1. **Install dependencies**:
   ```bash
   pip install -r requirements.txt
   ```

2. **Launch MavLinkDisplay**:
   ```bash
   python run.py
   ```
   Or launch directly with the built-in drone simulator to try customizing layouts immediately:
   ```bash
   python run.py --sim
   ```

---

## Configuring MAVLink Passthrough

### QGroundControl (QGC)
1. Open **QGC** → **Application Settings** → **MAVLink**.
2. Enable **MAVLink Forwarding** and set **Host name** to `127.0.0.1:14551`.
3. In **MavLinkDisplay**, keep **UDP Listen** on `0.0.0.0:14551` (Passive listener checked) and click **Connect**.

### Mission Planner
1. Connect Mission Planner to your drone as usual.
2. Press `Ctrl + F` → click **Mavlink**.
3. Choose **UDP Client** → click **Connect** → enter `127.0.0.1` and port `14551` (uncheck *Write Access* for read-only passthrough).
4. In **MavLinkDisplay**, connect using **UDP Listen** on `0.0.0.0:14551`.

*(You can also view this guide anytime inside the app via the **Setup Guide** toolbar button.)*
