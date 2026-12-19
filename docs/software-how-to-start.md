# Software Setup, Flashing & Configuration Guide — OSCAP (v0.6)

**Project documentation:** [README](../README.md) | [Hardware](hardware.md) | [Assembly & testing](hardware-setup.md) | [BOM](bom.md) | [Schematics (PDF)](Media/E-design.pdf) | [KiCad schematic source](../hardware/E-design/OSCAP/OSCAP.kicad_sch)

This guide covers flashing the microcontroller firmware, compiling or running the native C++ backend on **Windows** and **Linux (Ubuntu)**, and configuring your LED zones in **OSCAP Studio**.

---

## Step 1: First-Time Firmware Flashing

> **Important Power Requirement:** On the official OSCAP-Box PCB (`J9`), USB `VBUS` (+5V) is intentionally disconnected to prevent back-feeding current into your PC. **Your external 5V–24V power supply must be connected and turned ON (`SW3`) whenever flashing or running on the PCB.**

1. Install **Visual Studio Code** with the **PlatformIO IDE** extension.
2. Clone or download the OSCAP repository and open `/firmware/PlatformIO` in VS Code.
3. Connect your microcontroller via a **USB data cable**:
   * **Raspberry Pi Pico (1 / W / 2 / 2 W):** Hold **`BOOTSEL`** while plugging in USB (or switching `SW3` ON), then upload via PlatformIO (`[env:pico]`).
   * **ESP32-C3-DevKitM-1:** Hold **`BOOT` (`SW1`)**, press and release **`RESET` (`SW2`)**, then release **`BOOT`**.
4. Once uploaded, the status LED turns **Red** (*No Connection / Waiting for PC*). All **4 LED buses** (`Bus 0`–`Bus 3`) are active out of the box:
   * **Pico:** `GP2` (Bus 0), `GP3` (Bus 1), `GP4` (Bus 2), `GP5` (Bus 3)
   * **ESP32-C3:** `IO0` (Bus 0), `IO1` (Bus 1), `IO2` (Bus 2), `IO3` (Bus 3)

---

## Step 2: Building & Installing the PC Application

### Option A — Windows 10 / 11

Pre-compiled binaries (`oscap_core.dll`, `oscap_daemon.exe`) are loaded automatically if present in `pc-app/`. To compile them yourself:
1. Install **WinLibs (MinGW-w64 GCC)** (e.g. `winget install BrechtSanders.WinLibs.POSIX.UCRT`).
2. Run the static build script:
   ```bat
   pc-app\cpp-backend\loop\build.bat
   ```
3. Set up the Python environment for **OSCAP Studio**:
   ```powershell
   cd pc-app
   python -m venv .venv
   .venv\Scripts\activate
   pip install numpy pyserial
   python visualizer_gui.py
   ```

### Option B — Linux (Ubuntu 22.04 / 24.04 — Wayland & X11)

1. Install build tools, PipeWire/Wayland + X11 development headers, and Python Tkinter:
   ```bash
   sudo apt update
   sudo apt install -y \
     git build-essential cmake pkg-config \
     libpipewire-0.3-dev libglib2.0-dev \
     libx11-dev libxext-dev libxrandr-dev \
     python3 python3-venv python3-pip python3-tk
   ```
2. Grant serial port access & prevent `ModemManager` from interfering with your Pico/ESP32:
   ```bash
   sudo usermod -aG dialout $USER
   sudo tee /etc/udev/rules.d/99-oscap.rules > /dev/null << 'EOF'
   SUBSYSTEM=="tty", ATTRS{idVendor}=="2e8a", MODE="0666", ENV{ID_MM_DEVICE_IGNORE}="1"
   SUBSYSTEM=="tty", ATTRS{idVendor}=="303a", MODE="0666", ENV{ID_MM_DEVICE_IGNORE}="1"
   SUBSYSTEM=="tty", ATTRS{idVendor}=="10c4", MODE="0666", ENV{ID_MM_DEVICE_IGNORE}="1"
   SUBSYSTEM=="tty", ATTRS{idVendor}=="1a86", MODE="0666", ENV{ID_MM_DEVICE_IGNORE}="1"
   EOF
   sudo udevadm control --reload-rules && sudo udevadm trigger
   ```
   *(Unplug and re-plug your controller after running this.)*
3. Build `liboscap_core.so` & `oscap_cli` (and verify Python loading):
   ```bash
   bash pc-app/cpp-backend/loop/build_linux.sh
   ```
4. Start **OSCAP Studio**:
   ```bash
   cd pc-app
   python3 -m venv .venv
   source .venv/bin/activate
   pip install numpy pyserial
   python3 visualizer_gui.py
   ```

---

## Step 3: Configuring Your Setup in OSCAP Studio

OSCAP Studio starts completely clean when no `oscap_config.json` exists yet:

1. **Language (`EN` / `NL`):** Switch between English and Nederlands in the top bar.
2. **Display Selection:** Choose your target monitor (supports landscape, ultrawide, and rotated **portrait** screens automatically).
3. **Find Your LEDs (`🔍 LED Count & Zone Finder`):**
   * Select **Bus 0–3** and use `-10`, `-1`, `+1`, `+10` on **Start LED** and **End LED** to light up your physical strip (Start = Green, Middle = White, End = Red) and verify exact LED addresses.
   * Click **Create New Zone** or **Apply to Selected Zone**.
4. **2D Spatial Mapping:**
   * Drag the **Green (Start)** or **Red (End)** handles to resize a strip, or drag the **middle diamond** to move the entire strip at once.
   * Use **Snap To** buttons (`Top`, `Bottom`, `Left`, `Right`) for instant alignment.
5. **Color Order & 7-Step Calibration:**
   * Click **Auto-Detect Order** (`RGB`, `RBG`, `GRB`, `GBR`, `BRG`, `BGR`).
   * Use **Open 7-Step Color Calibration Studio** to fine-tune white balance, gamma, selective hues, and black shadow cutoff.
6. **Background Mode (`⬇ Background Service`):**
   * **Windows:** Closes Studio and launches `oscap_daemon.exe` in your system tray (< 15 MB RAM).
   * **Linux:** Closes Studio and launches `oscap_cli` headless with your configured Studio FPS cap and `oscap_config.json`.

---

## Step 4: USB Serial Protocol Reference (`OSCAP_V1`)

The C++ engine streams binary frames at **921,600 baud** using a 5-byte header:

| Byte Offset | Field | Value / Description |
| :--- | :--- | :--- |
| `0` | **Header Byte 1** | `0xAA` |
| `1` | **Header Byte 2** | `0x55` |
| `2` | **Command / Bus ID** | `0x00`–`0x03`: LED Bus 0–3 \| `0xFD`: State Sync \| `0xFE`: Keepalive \| `0xFF`: Discovery \| `0x01` (MCU→PC): Button Toggle |
| `3 – 4` | **Payload Length** | 16-bit big-endian unsigned integer (`NUM_LEDS × 3` bytes) |
| `5 ... N` | **Payload** | Raw channel bytes (`[C0_0, C1_0, C2_0, ...]`) |

> **Automatic Fail-Safe:** If the microcontroller receives no packets or keepalives for **3000 ms**, all 4 LED buses automatically clear to black and the status LED returns to **Red**.
