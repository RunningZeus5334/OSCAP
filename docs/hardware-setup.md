# Hardware Assembly & Testing Guide — OSCAP-Box (v0.3)

**Project documentation:** [README](../README.md) | [Hardware](hardware.md) | [BOM](bom.md) | [Software setup](software-how-to-start.md) | [Schematics (PDF)](Media/E-design.pdf) | [KiCad schematic source](../hardware/E-design/OSCAP/OSCAP.kicad_sch)

This guide covers soldering, assembling, and performing mandatory electrical safety checks on the official **OSCAP-Box PCB** before installing any microcontroller or LED strips.

> **Note for Custom / Perfboard Builders:** The official Gerber files are provided so builders only need to solder components onto the custom PCB. If you choose to build the circuit on perfboard or a custom carrier without the official PCB, it is assumed you already have intermediate-to-advanced electronics assembly experience.

---

## ⚠️ Mandatory ESD Safety Precautions

Several integrated circuits on the OSCAP-Box—specifically the **TI ISO6440DWR** digital isolator (`U2`), **MP2338GTL-Z / MP2328C** buck converter (`U4`), **SI4435FDY / AO4407A** MOSFET (`Q1`), and the microcontroller—are **highly sensitive to Electrostatic Discharge (ESD)**.

* **Mandatory Equipment:** You **must** wear a grounded **ESD wrist strap** and/or work on a grounded **ESD-safe mat** throughout the entire assembly and handling process.
* Keep all ICs inside their anti-static bags until the exact moment you are ready to solder or insert them.

---

## Step 1: Soldering the PCB

1. **Surface-Mount (SMD) Components First:**
   * Solder the SMD power and isolation components onto their designated PCB pads first: `U2` (**TI ISO6440DWR**, SOIC-16W), `U4` (**MP2338GTL-Z** / **MP2328C**), `Q1` (**SI4435FDY** / **AO4407A**, SOIC-8), and `J9` (**16-pin USB-C Receptacle**).
   * Inspect all SMD pins under magnification to verify there are no solder bridges.
2. **Through-Hole (THT) Passives & Protection:**
   * Solder all THT resistors (`R1`–`R17`), diodes (`D3`, `D5`, `D6`), LEDs (`D1`, `D2`, `D4`), ceramic/electrolytic capacitors (`C1`–`C8`, `C_BULK`), inductor (`L1`), and resettable PTC polyfuses (`F1`–`F5`).
   * *Polarity Check:* Double-check the orientation of electrolytic capacitors (`+`/`-`), Zener/blocking diodes (cathode stripe), and LEDs (long leg = anode `+`).
3. **Connectors, Switches & Microcontroller Headers:**
   * Solder screw terminals (`J1`–`J5`), DC barrel jack (`J7`), tactile push buttons (`SW1`, `SW2`, `SW4`), and master switch (`SW3`).
   * **Female Pin Headers:** Solder **2.54mm female header strips** into the nested microcontroller footprint (`2×20` pins for Raspberry Pi Pico / Pico W / Pico 2, or `2×15` pins for ESP32-C3-DevKitM-1). **Never** solder the microcontroller directly to the PCB.

---

## Step 2: Mandatory Power & Isolation Safety Check

> **CRITICAL:** Perform all measurements below **BEFORE** inserting your microcontroller or connecting any LED strips.

### 1. Reverse Polarity Protection (`Q1` & `D4`)
* Set a current-limited bench power supply to **12V** with a **100mA–200mA** current limit.
* Intentionally connect `+` and `-` **backward** to the main screw terminal (`J5`).
* **Expected Result:** The red reverse-polarity warning LED (`D4`) lights up immediately, current draw remains `0.00A`, and `0.00V` is measured after MOSFET `Q1`.

### 2. Primary 5V Buck Converter (`U4` — MP2338 / MP2328C)
* Reconnect the power supply with **correct polarity** and turn the master switch (`SW3`) **ON**.
* Slowly sweep the input voltage from **5V → 12V → 24V**.
* Measure between the output of `U4` (`C7` positive) and `GND1`: verify it holds steady at **`5.00V` ($\pm 0.1\text{V}$)** across the entire input range.

### 3. Secondary 5V Isolator Supply (`U3` — L78L05)
* Measure between `U2` Pin 16 (`VCC2`) and `U2` Pin 15 (`GND2`).
* **Expected Result:** Steady **`5.00V` ($\pm 0.1\text{V}$)**, ensuring crisp 5V logic output regardless of whether 5V, 12V, or 24V LED strips are used.


---

## Step 3: Wiring Your LED Strips & Microcontroller

1. Ensure **`SW3` is OFF** and wear your **ESD wrist strap**.
2. Verify that your external power supply voltage (**5V, 12V, or 24V**) matches the voltage rating printed on your **3-pin addressable LED strip** (`V+`, `Data`, `GND`).
3. Connect up to 4 independent LED strips to screw terminals **`J1` (Bus 0)** through **`J4` (Bus 3)**.
   * *Tip:* Keep the data wire length between the OSCAP-Box and the first LED of each strip under **1.5–2 meters** to prevent 800 kHz signal degradation.
4. Insert your **Raspberry Pi Pico (W / 2 W)** or **ESP32-C3-DevKitM-1** into the female headers and proceed to the [software setup guide](software-how-to-start.md).