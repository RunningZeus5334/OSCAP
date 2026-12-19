# OSCAP: Open-Source Customizable Ambilight Project

I had an addressable RGB strip lying around in my room and wanted to sync it to my PC as an ambient backlight. Unfortunately, most off-the-shelf Ambilight kits are either overpriced or rely on an HDMI passthrough box. In almost all cases, those boxes are capped at **HDMI 2.0 (18 Gbit/s)**—which means sacrificing image quality, refresh rate, or HDR on a modern monitor. My own **2K HDR 165Hz** setup requires roughly **20 Gbit/s** of throughput (and 4K high-refresh monitors demand even more), so an HDMI bottleneck simply wasn't an option.

That's why I started **OSCAP**: a modular, zero-bottleneck Ambilight system designed to work with almost any PC setup.

### How It Works
The concept is straightforward: instead of intercepting a video cable, a lightweight native **C++ capture engine** (Direct3D 11 DXGI on Windows; Wayland/PipeWire + X11/XShm on Linux) reads and downscales the screen edges to $160 \times 90$ directly from memory, applies HDR tone-mapping and per-channel color calibration, and streams the data at **921,600 baud** to a microcontroller—either **wired via USB** or (in future versions) **wirelessly over Wi-Fi**. Down the road, I also plan to integrate **Home Assistant** so other smart lights in the room can join the sync.

## Documentation

| Guide | Description |
| --- | --- |
| [Hardware architecture](docs/hardware.md) | Circuit design, specifications, and microcontroller pinout |
| [Hardware assembly & testing](docs/hardware-setup.md) | PCB assembly and electrical safety checks |
| [Bill of materials](docs/bom.md) | Component list, quantities, and datasheets |
| [Software setup](docs/software-how-to-start.md) | Firmware flashing and PC application configuration |
| [Schematics (PDF)](docs/Media/E-design.pdf) | View the electrical schematics |
| [KiCad schematic source](hardware/E-design/OSCAP/OSCAP.kicad_sch) | Open or edit the schematic in KiCad |

### The OSCAP-Box (Hardware Highlights)
* **Flexible Power Input:** Equipped with two different barrel jack sizes alongside a screw terminal input, supporting anything from **5V up to 24V** without forcing you to cut up your power supply cables.
* **Multi Microcontroller Support** The system uses [platformIO](https://platformio.org/) so that it can run on almost any microcontroller. 
* **High Power Handling:** Rated for up to **10A total**—giving you up to **240W of LED power at 24V** (plenty for full-room or large-screen setups).
* **4 Independent Outputs:** Features **4 controllable data buses**, allowing you to easily split and manage multiple LED strips across your desk or room.

### 100% Open-Source & DIY Friendly
OSCAP is built for makers, gamers, and tinkerers. Everything you need to build, modify, or expand your own unit will be made publicly available in this repository:
* **Source Code:** Cross-platform **C++ capture engine** (`oscap_core.dll` / `liboscap_core.so`), Windows system-tray daemon & Linux headless background service, **OSCAP Studio** (2D Spatial Zone Mapper, multi-monitor & portrait support, EN/NL UI, LED Zone Finder, 7-step color calibration), and microcontroller firmware (4 buses).
* **Electronics & PCB Files:** Complete electrical schematics, Bill of Materials (BOM), and production-ready **Gerber files** so you can order the custom PCB yourself.
* **3D Printable Enclosure:** Ready-to-print STL/3D CAD files for the OSCAP-Box housing.

Whether you want to build it on a breadboard or order custom PCBs and 3D-print the case, anyone who wants to make their own OSCAP is free to do so.

*(Reference: [HDMI Bandwidth Specifications](https://en.wikipedia.org/wiki/HDMI))*


## Roadmap

* **v0.1 — Proof of Concept (Completed)**
  Initial hardware setup tested with a lightweight script to capture screen colors and drive addressable LEDs via USB.
* **v0.3 — Full Documentation & Bill of Materials (Completed)**
  Publication of the initial electrical schematics, Bill of Materials (BOM), and hardware documentation for OSCAP.
* **v0.5 — Sampling Engine & HDR Optimization (Completed)** 
  Release of the screen-capture and color-sampling engine, including system requirement benchmarks.
* **v0.55 — New Engine & Engine Optimization (Completed)**
  Release of a new C++ engine that runs on minimal hardware and directly interacts with DXGI
* **v0.6 — Cross-Platform Linux Support & Studio Upgrade (Completed)**
  Ported the native C++ backend to Linux with automatic runtime detection for **Wayland/PipeWire** (incl. HDR 10-bit/FP16) and **X11/XShm**, added headless Linux background service support, **4-bus firmware & UI support**, multi-monitor & portrait rotation handling, EN/NL language toggle, middle-drag zone moving, and the interactive **LED Count & Zone Finder**.
* **v0.8 — Foolproof Hardware & 3D Enclosure (`/hardware`) *(Current Focus)***
  Publication of the complete custom PCB design (Gerber files) and 3D-printable enclosure models.
* **v0.9 — Beta Testing & Plug & Play Installers**
  One-click Windows installer, `.uf2` Pico firmware flash, `%APPDATA%` / `~/.config` storage, rotating debug logs, and hardware/UX testing across different setups before v1.0.
* **v1.0 — Plug & Play Release**
  Final consumer-ready release with crash-only logging, polished installers, and full documentation.
* **v1.1 — Wireless & Smart Home Ecosystem**
  Addition of wireless Wi-Fi streaming mode and Home Assistant integration so external smart lights can sync with the setup.
* **v1.2 — Standalone Firmware & Third-Party Ecosystem Support**
  Alternative firmware option and plugin support to use the OSCAP-Box as a standalone, 4-channel ARGB controller directly compatible with third-party software such as **SignalRGB** (via USB Serial plugin and/or WLED/DDP network discovery).
## License

OSCAP is dual-licensed depending on the type of files:

* **Software (`/pc-app`, `/firmware`):** Licensed under the **GNU General Public License v3.0 (GPLv3)**. You are free to use, modify, and distribute the code, provided that any derivative work is also released under GPLv3 with attribution. See [LICENSE-SOFWARE](LICENSE-SOFTWARE) for details.
* **Hardware, 3D Models & Documentation (`/hardware`, `/docs`):** Licensed under the **Creative Commons Attribution-NonCommercial-ShareAlike 4.0 International (CC BY-NC-SA 4.0)**. You may share and adapt the 3D models and schematics with proper attribution, strictly for non-commercial purposes. See [LICENSE-HARDWARE](LICENSE-HARDWARE) for details.

## AI Disclosure & Code Quality

Parts of the codebase, documentation, and architectural brainstorming for OSCAP were developed with the assistance of AI tools. However, every line of generated code is tested on real hardware before being committed to this repository to ensure reliability, performance, and safety.
