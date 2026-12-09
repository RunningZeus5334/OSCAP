# OSCAP Hardware Architecture & Circuit Design (v0.3)

**Project documentation:** [README](../README.md) | [Assembly & testing](hardware-setup.md) | [BOM](bom.md) | [Software setup](software-how-to-start.md) | [Schematics (PDF)](Media/E-design.pdf) | [KiCad schematic source](../hardware/E-design/OSCAP/OSCAP.kicad_sch)

The **OSCAP-Box** is designed as a universal, foolproof controller for addressable RGB (ARGB) LED strips. It acts as a high-speed, galvanically isolated bridge between your PC and up to **4 independent LED data buses**, supporting input voltages from **5V up to 24V** without risking damage to your PC's USB port.

---

## Design files

* [Electrical schematics (PDF)](Media/E-design.pdf)
* [Editable KiCad schematic](../hardware/E-design/OSCAP/OSCAP.kicad_sch)
* [Bill of materials](bom.md)

---

## 1. Key Electrical Specifications

| Parameter | Specification / Limit | Notes |
| :--- | :--- | :--- |
| **Input Voltage ($V_{IN}$)** | **5V – 24V DC** | Pass-through architecture (output voltage equals input voltage) |
| **Max Total Current** | **10A** | Limited by master PPTC fuse (`F5`) & DC Barrel Jack rating (max 5A on jack) |
| **Max Current per Bus** | **4A per channel** | Protected individually by 4A resettable PTC polyfuses (`F1`–`F4`) |
| **Supported Power** | Up to **240W @ 24V** | 50W @ 5V \| 120W @ 12V \| 240W @ 24V |
| **Data Channels** | **4 Independent Buses** | 5V logic level output, 800 kHz timing (WS2812B, SK6812, 24V COB, etc.) |
| **Isolation** | **Galvanic Isolation** | **TI ISO6440DWR** separates PC/MCU (`GND1`) from LED Power (`GND2`) |
| **Supported MCUs** | **Pico (W / 2 / 2 W)** or **ESP32-C3** | Nested THT header footprint (also compatible with ESP32-S3-Pico) |

---

## 2. Circuit Breakdown

### A. Power Input & Protection Stage
* **Dual Parallel Input (`J7` & `J5`):** Features both a standard **5.5×2.1mm DC Barrel Jack** (`J7`, max 5A) for plug-and-play wall adapters and a **2-pin Screw Terminal** (`J5`, rated up to 12A+) for high-wattage MeanWell power supplies—eliminating the need to cut power cables.
* **Reverse Polarity Protection (`Q1`, `D3`, `D4`, `D5`):** A high-current P-Channel MOSFET (**SI4435FDY** / **AO4407A**) blocks current flow if positive and negative wires are accidentally swapped. If reversed, the red warning LED (`D4`, protected by `1N4148` diode `D5`) lights up immediately.
* **Master Switch & Overcurrent Protection (`SW3`, `F5`):** A 10A+ toggle switch (`SW3`) cuts power to the board, followed by a master resettable PTC polyfuse (`F5`) and bulk decoupling capacitor (`C_BULK`, 1000µF / 35V) to absorb inrush voltage spikes.
* **Per-Bus Polyfuses (`F1`–`F4`):** Each of the 4 LED strip outputs (`J1`–`J4`) has its own **4A resettable PTC polyfuse** to protect against short circuits in cut or damaged LED strips.

### B. Dual Voltage Regulation
* **MCU Power Supply (`U4` — MP2338 / MP2328C):** A high-efficiency synchronous step-down (buck) converter regulates the 5V–24V input down to a clean **5.0V** rail for the microcontroller. An external 5.1V Zener diode (`D6`) clamps the `EN` pin safely across the full 24V input range.
* **Isolator Secondary Supply (`U3` — L78L05):** A dedicated 5V linear regulator powers `VCC2` of the digital isolator on the ELD power side (`GND2`), ensuring crisp **5.0V data signals** regardless of whether 5V, 12V, or 24V LED strips are connected.

### C. Galvanic Isolation & Level Shifting (`U2`)
* Standard optocouplers (like the PC817) are too slow for the **800 kHz** ($1.25\,\mu\text{s}$ bit period) signal required by addressable LEDs.
* OSCAP uses the **Texas Instruments ISO6440DWR** (4-channel digital isolator, up to 150 Mbps):
  * **Side 1 (`GND1`):** Powered by the microcontroller's **3.3V** rail (`VCC1`).
  * **Side 2 (`GND2`):** Powered by the isolated **5.0V** rail (`VCC2`).
  * **Result:** 100% positive electrical isolation between your PC and high-power LED rails, combined with built-in **3.3V-to-5V logic level shifting** and `330Ω` series damping resistors on all 4 data lines.

### D. USB-C Interface & Back-Power Prevention (`J9`)
* The onboard **USB-C receptacle (`J9`)** carries **data lines (`D+`, `D-`) and `GND1` only**, with `5.1kΩ` CC pulldown resistors (`R6`, `R7`) for USB-C host compatibility.
* **Important:** USB `VBUS` (+5V) is **intentionally disconnected**. This prevents back-feeding current into your PC's motherboard USB port. Consequently, **external 5V–24V power must be connected and switched ON whenever using or flashing the controller.**

---

## 3. Microcontroller Pinout Mapping

The PCB uses a **nested 2.54mm female header footprint**, allowing you to plug in either a **Raspberry Pi Pico (1 / W / 2 / 2 W)** (inner rows) or an **ESP32-C3-DevKitM-1** (outer rows).

| Function | Isolator / I/O | Raspberry Pi Pico (W / 2) | ESP32-C3-DevKitM-1 | Notes |
| :--- | :--- | :--- | :--- | :--- |
| **LED Bus 0 (Data)** | `U2` Pin 3 (`INA`) | `GP2` (Pin 4) | `IO0` | Output via `330Ω` to `J1` |
| **LED Bus 1 (Data)** | `U2` Pin 4 (`INB`) | `GP3` (Pin 5) | `IO1` | Output via `330Ω` to `J2` |
| **LED Bus 2 (Data)** | `U2` Pin 5 (`INC`) | `GP4` (Pin 6) | `IO2` | Output via `330Ω` to `J3` |
| **LED Bus 3 (Data)** | `U2` Pin 6 (`IND`) | `GP5` (Pin 7) | `IO3` | Output via `330Ω` to `J4` |
| **USB Data -** | `J9` (`D-`) | *Use Pico onboard USB* | `IO18` (Pin 18) | Native USB D- on ESP32-C3 |
| **USB Data +** | `J9` (`D+`) | *Use Pico onboard USB* | `IO19` (Pin 17) | Native USB D+ on ESP32-C3 |
| **BOOT / Flash** | `SW1` → `GND1` | *Use Pico BOOTSEL* | `IO9` | Hold during reset to enter flash mode |
| **RESET** | `SW2` → `GND1` | `RUN` (Pin 30) | `EN / RST` | External hardware reset button |
| **MODE (Optional)** | `SW4` → `GND1` | `GP15` (Pin 20) | `IO10` | Reserved for v1.1/v1.2 standalone mode |
| **Logic Power** | `U2` Pin 1 (`VCC1`) | `3V3(OUT)` (Pin 36) | `3V3` | Powers isolated Side 1 of `ISO6440DWR` |
| **Logic Ground** | `U2` Pins 2, 8 (`GND1`) | `GND` (Pin 38) | `GND` | Ground is shared on the whole board |