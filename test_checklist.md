# OSCAP Software QA & Foolproof Test Checklist

> **Scope:** Pure software verification for **OSCAP v0.6+** (Studio GUI, Native C++ Capture & Serial Engine, Background Daemons, and Microcontroller Protocol/Firmware interaction) across **Windows 10/11** and **Linux (Ubuntu Wayland & X11)**.

---

## 1. Clean Start & Configuration Foolproofing
- [ ] **Fresh start without `oscap_config.json`:** Delete/rename `pc-app/oscap_config.json` and launch `visualizer_gui.py`.
  - **Expected:** Studio opens completely empty (`strips: []`), neutral calibration (`1.0`), port `"AUTO"`, and shows the empty-canvas hint without personal defaults.
- [ ] **Start Live Sync with 0 zones:** Click **Start Live Sync** when no zones are configured.
  - **Expected:** Friendly info popup prompting the user to add a zone or use **LED Count & Zone Finder** (no crash).
- [ ] **Cross-OS config portability:** Copy a Windows `oscap_config.json` (with `"com_port": "COM10"`) to Linux (and vice-versa with `"/dev/ttyACM0"`).
  - **Expected:** `load_config()` / `oscap_connect()` automatically normalizes the foreign port to `"AUTO"` and discovers the local controller.
- [ ] **Corrupt / invalid JSON or extreme values:** Test manually entering out-of-range FPS (`0`, `999`, `"abc"`) or LED addresses (`-5`, `9999`).
  - **Expected:** Values clamp safely (`FPS 1..360`, `LED 0..299`, `Bus 0..3`) without unhandled Python exceptions.

---

## 2. Native C++ Backend Loading & Diagnostics
- [ ] **Normal native load:** Launch Studio on Windows and Ubuntu.
  - **Expected:** Top-left badge is **green** (`⚡ C++ D3D11 GPU (160×90)` on Windows; `⚡ C++ Wayland/PipeWire (160×90)` or `⚡ C++ X11/XShm (160×90)` on Linux).
- [ ] **Missing library fallback:** Temporarily rename `oscap_core.dll` / `liboscap_core.so` and launch Studio.
  - **Expected:** Badge turns **amber** (`⚡ Python Fallback`), startup warning explains the exact missing path and build command, and clicking **Start Live Sync** shows a clear error instead of silently failing.
- [ ] **Ubuntu VS Code Snap environment:** Launch `python3 visualizer_gui.py` directly from an Ubuntu Snap-installed VS Code terminal.
  - **Expected:** `_sanitize_linux_snap_env()` cleans `/snap/...` paths automatically and loads system `liboscap_core.so` in green C++ mode (no `GLIBCXX` / `libglib` fallback).

---

## 3. USB Serial, Discovery, Permissions & Fault Recovery
- [ ] **Fast Scan & Bluetooth COM immunity (Windows):** With paired/disconnected Bluetooth serial devices (`BthModem*`) in Device Manager, click **Scan** and startup auto-connect.
  - **Expected:** Scan completes in **< 1 second** without freezing the UI ("Not Responding" / white window).
- [ ] **Serial permissions (Linux):** Test without `dialout`/udev rules vs with `99-oscap.rules`.
  - **Expected:** Clear permission hint in terminal if `/dev/ttyACM*` is denied; instant auto-discovery once udev rules are active.
- [ ] **Hot-unplug during Live Sync:** Unplug the USB cable while **Live Sync** is active.
  - **Expected:**
    - Physical LEDs turn off and controller status LED turns **Red** within **3000 ms** (failsafe timeout).
    - PC application stays responsive without crashing or spiking CPU.
- [ ] **Hot-replug & Scan:** Plug the USB cable back in and click **Scan** → **Start Live Sync**.
  - **Expected:** Reconnects cleanly and resumes streaming.
- [ ] **Physical toggle button (`GP22`):** Press the physical button on the Pico while connected (both in Studio and Background Service).
  - **Expected:** Sync toggles between **Active** (controller LED White) and **Ready** (controller LED Green), and Studio UI button/status pill updates automatically.

---

## 4. Multi-Monitor, Rotation, HDR & Protected Content
- [ ] **Multi-monitor switching:** Switch between Primary (`2560×1440`), Secondary (`1920×1080`), and Tertiary monitors in the **Display** dropdown.
  - **Expected:** Canvas title updates to the real physical resolution, and live capture switches immediately to the selected monitor.
- [ ] **Portrait / Rotated monitor (`1080×1920` — 90° / 180° / 270°):** Select a rotated monitor and test a top-bar strip (`y = 0.04`) and right-edge strip (`x = 0.97`).
  - **Expected:**
    - Studio 2D canvas reshapes to a vertical portrait frame (`9:16`).
    - Moving a bright window across the **top** of the portrait screen lights up the **top** strip (not the right/left side) on both Windows DXGI and Linux.
- [ ] **Windows UAC / Lock Screen (`Win+L`) / Display Sleep:** Trigger a UAC prompt or lock/unlock the PC while sync is active.
  - **Expected:** Engine catches `E_ACCESSDENIED` / `DXGI_ERROR_ACCESS_LOST`, backs off cleanly, and automatically resumes capture after unlocking.
- [ ] **DRM-protected video (Netflix/Disney+/Prime):** Play DRM video while sync is active.
  - **Expected:** Capture gracefully receives black frames without crashing or leaking memory (*Known Limitation*).
- [ ] **Linux Wayland Portal flow:**
  - First run: Ubuntu Screen Share dialog appears; controller stays **Green/White** (keepalive continues during prompt) and approves cleanly.
  - Second run: `restore_token` in `~/.config/oscap/` reconnects **without** showing the prompt again.
  - Revoked token: Deleting/revoking permission falls back cleanly to showing the prompt once.
- [ ] **Linux X11/XShm session:** Log into *Ubuntu on Xorg* (or force `OSCAP_CAPTURE_BACKEND=x11` in X11) and verify multi-monitor capture.
- [ ] **HDR content (Windows & Wayland):** Play HDR content / enable Windows HDR.
  - **Expected:** Colors remain vibrant without washed-out gray highlights or integer overflow/flicker.

---

## 5. Studio UI, Localization & Interactive Tools
- [ ] **Language toggle (`EN` ↔ `NL`):** Switch language mid-session.
  - **Expected:** Every card, button, tooltip, wizard, and confirmation/error popup switches cleanly to the selected language.
- [ ] **2D Spatial Zone Mapper interactions:**
  - Drag **Green (Start)** and **Red (End)** handles to resize/angle a strip.
  - Drag the **middle diamond** to move the entire strip while preserving its exact length and angle.
  - Test **Snap To** (`Top`, `Bottom`, `Left`, `Right`) and **Reverse LED Direction**.
  - Test overlapping corner handles (selected strip should have grab priority).
- [ ] **4-Bus Address Routing (`Bus 0–3`):** Create zones on **Bus 0, 1, 2, and 3** simultaneously and verify each physical output (`GP2–GP5` / `IO0–IO3`) updates independently.
- [ ] **`🔍 LED Count & Zone Finder`:**
  - Step **Start LED** and **End LED** with `-10`, `-1`, `+1`, `+10` and manual entry.
  - Verify Start = Green, Middle = White, End = Red on the physical strip.
  - Verify decrementing **End LED** immediately turns off higher LEDs (no stuck pixels).
  - Switch between **Bus 0–3** inside the dialog and verify the previous bus turns off.
  - Verify closing the dialog (via **Close** or `X`) turns off all test LEDs.
- [ ] **Color Order & 7-Step Calibration Wizards:**
  - Complete **Auto-Detect Order** and verify `Color Order Saved` popup appears **in front** of Studio on both Windows and Linux.
  - Complete **7-Step Color Calibration Studio** and verify `Calibration Saved` popup appears **in front** (not hidden behind the wizard).
  - Cancel/close (`X`) mid-wizard and verify test override clears immediately.
- [ ] **Different DPI / Screen Scales:** Test Studio at **100%**, **125%**, and **150%** Windows/Ubuntu display scaling.
  - **Expected:** All cards, sliders, buttons, and canvas labels remain readable and unclipped.

---

## 6. Background Service & Handoff
- [ ] **Windows Studio → System Tray (`oscap_daemon.exe`):** Click **⬇ Background Service**, verify Studio closes and tray icon appears, right-click menu works (*Start/Stop Sync*, *Reload Config*, *Start with Windows*, *Exit*).
- [ ] **Windows System Tray → Studio:** Click **Open OSCAP Studio Editor** from tray menu (or launch Studio while daemon is running).
  - **Expected:** Daemon releases COM port immediately (< 1s) and Studio opens & connects smoothly **without** a 10–20s white freeze.
- [ ] **Windows Single-Instance Guard:** Try launching `oscap_daemon.exe` twice.
  - **Expected:** Second instance exits immediately without fighting over the COM port.
- [ ] **Linux Studio → Headless Background (`run_background_linux.sh`):** Set Target FPS to e.g. `45`, click **⬇ Background Service**.
  - **Expected:** Studio closes, `oscap_cli` runs detached in the background at `45 FPS` using `oscap_config.json`, and `/tmp/oscap_background.pid` + `/tmp/oscap_background.log` exist.
- [ ] **Linux Background → Studio:** Re-open `visualizer_gui.py` while `oscap_cli` is running.
  - **Expected:** Studio terminates the background `oscap_cli` cleanly via PID file and takes over the serial port immediately.

---

## 7. Performance, FPS Pacing & Stability Soak Test
- [ ] **FPS Lock Accuracy:** Test presets `30`, `60`, `120`, `144`, `165`, `240` on Windows and Linux.
  - **Expected:** Measured FPS tracks the target lock accurately (Windows is not capped at ~64–70 FPS anymore).
- [ ] **Idle vs Active CPU/RAM:**
  - Idle (Sync stopped): CPU near `0%`, controller LED stays **Green** (keepalive every 500 ms).
  - Active @ 30 FPS: Low CPU (< 2–3%) and stable RAM.
- [ ] **30–60 Minute Soak Test:** Run Live Sync continuously (e.g. fullscreen video/game + window switching) for 30–60 minutes.
  - **Expected:** No memory growth/leak in RAM telemetry, no USB packet drops, no frame-time spikes, and clean shutdown (`Ctrl+C` or window close turns all LEDs off).
