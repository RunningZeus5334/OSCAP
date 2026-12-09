# Software Setup, Flashing & Configuration Guide — OSCAP (v0.3)

**Project documentation:** [README](../README.md) | [Hardware](hardware.md) | [Assembly & testing](hardware-setup.md) | [BOM](bom.md) | [Schematics (PDF)](Media/E-design.pdf) | [KiCad schematic source](../hardware/E-design/OSCAP/OSCAP.kicad_sch)

This guide covers flashing the microcontroller firmware for the first time, configuring your monitor edges, LED counts, and color order, and starting the live screen-capture sync.

---

## Step 1: First-Time Firmware Flashing

> **Important Power Requirement:** Because USB `VBUS` (+5V) is intentionally disconnected on the OSCAP-Box USB-C port (`J9`) to prevent back-feeding current into your PC, **your external 5V–24V power supply must be connected and turned ON (`SW3`) whenever flashing or running the controller.**

1. Install **Visual Studio Code** with the **PlatformIO IDE** extension.
2. Clone or download the OSCAP repository and open the `/firmware` folder in VS Code.
3. Connect the OSCAP-Box to your PC using a **USB data cable** (not a power-only charging cable):
   * **ESP32-C3-DevKitM-1:** Plug into the onboard USB-C port (`J9`). To enter bootloader mode for the first flash, hold the **`BOOT` (`SW1`)** button, press and release **`RESET` (`SW2`)**, then release **`BOOT`**.
   * **Raspberry Pi Pico (W / 2 / 2 W):** Plug directly into the Pico's own Micro-USB port. For the first flash, hold the Pico's **`BOOTSEL`** button while switching `SW3` ON.
4. In the PlatformIO bottom toolbar, select your target environment (`[env:esp32]` or `[env:pico]`) and click **Upload** (`→`).
5. Once uploaded, note the assigned **COM port** in Windows Device Manager (e.g., `COM3` or `COM10`).

---

## Step 2: Installing the PC Capture Application

1. Open a terminal in the `/pc-app` directory of the repository.
2. Create and activate a Python virtual environment, then install the required dependencies:

```bash
cd pc-app
python -m venv .venv
.venv\Scripts\activate
pip install bettercam numpy pyserial
```

---

## Step 3: Configuring Screen, Edges, LED Count & Color Order

Open the capture configuration/script in `/pc-app` (e.g., `poc_ambilight.py` or your config file) and set the parameters matching your physical setup:

### 1. Connection & Display Selection
* **`COM_PORT`:** Set to the serial port of your OSCAP controller (e.g., `"COM10"`).
* **`TARGET_FPS`:** Match your desired update rate (default `60` FPS; supports `120+` FPS via Windows DXGI).
* **Target Monitor (`display_idx`):** If you have a multi-monitor setup, specify which screen `bettercam.create(output_color="RGB", output_idx=0)` should capture (`0` = primary monitor, `1` = secondary monitor, etc.).

### 2. Screen Edge & Sampling Depth
* **Edge Selection:** Define which screen edge(s) each LED strip follows:
  * **Top Edge:** `frame[0:int(height * SAMPLE_DEPTH), :, :]`
  * **Bottom Edge:** `frame[int(height * (1 - SAMPLE_DEPTH)):height, :, :]`
  * **Left Edge:** `frame[:, 0:int(width * SAMPLE_DEPTH), :]`
  * **Right Edge:** `frame[:, int(width * (1 - SAMPLE_DEPTH)):width, :]`
* **`SAMPLE_DEPTH`:** Percentage of the screen border sampled for color averaging (recommended: `0.10` = 10% of screen width/height).
* **Direction (`reversed`):** Flip the array (`led_colors[::-1]`) if your LED strip starts from the opposite corner of the screen edge.

### 3. LED Count & Brightness
* **`NUM_LEDS`:** Set the exact number of addressable LEDs (or IC pixels) connected to the active bus (e.g., `50` or `60`).
* **`BRIGHTNESS`:** Value between `0.0` and `1.0` (e.g., `0.8` or `1.0` when powered via your external 5V–24V power supply).

### 4. LED Strip Color Order (RGB / GRB / BRG)
Different LED strip chipsets expect color channels in different byte orders. If red, green, or blue appear swapped on your strip, reorder the NumPy columns right before building the packet:
* **Standard RGB:** `led_colors = led_colors[:, [0, 1, 2]]`
* **GRB (WS2812B / SK6812):** `led_colors = led_colors[:, [1, 0, 2]]`
* **BRG (12V WS2811 / Eurodomest):** `led_colors = led_colors[:, [2, 0, 1]]`

---

## Step 4: USB Serial Protocol Reference (v0.1 / v0.3)

The PC application streams raw LED frames at **921,600 baud** using a compact binary packet format designed for multi-bus control:

| Byte Offset | Field | Value / Description |
| :--- | :--- | :--- |
| `0` | **Header Byte 1** | `0xAA` (Start-of-frame sync byte 1) |
| `1` | **Header Byte 2** | `0x55` (Start-of-frame sync byte 2) |
| `2` | **Bus ID** | `0`, `1`, `2`, or `3` (Routes data to output terminal `J1`–`J4`) |
| `3 – 4` | **Payload Length** | 16-bit big-endian unsigned integer (`NUM_LEDS × 3` bytes) |
| `5 ... N` | **Color Data** | Raw 8-bit channel bytes (`[C0_0, C1_0, C2_0, C0_1, C1_1, C2_1, ...]`) |

> **Automatic Fail-Safe:** If the microcontroller receives no valid packets for **3 seconds** (e.g., when closing the app or putting the PC to sleep), all 4 LED buses automatically clear to black.

---

## Step 5: Starting the Live Sync

1. Ensure the OSCAP-Box external power supply is connected and **`SW3` is ON**.
2. Run the capture script from your activated virtual environment:

```bash
python visualizer_gui.py    
```

3. Your LED strip will immediately mirror the colors along your configured screen edge. Press **`Ctrl + C`** in the terminal to cleanly shut down the sync and turn off all LEDs.