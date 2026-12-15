import ctypes
import json
import os
import struct
import sys
import threading
import time
import bettercam
import numpy as np
import serial
import serial.tools.list_ports

# All 6 possible 3-channel byte orders
COLOR_ORDERS = {
    "RGB": [0, 1, 2],
    "RBG": [0, 2, 1],
    "GRB": [1, 0, 2],
    "GBR": [1, 2, 0],
    "BRG": [2, 0, 1],
    "BGR": [2, 1, 0],
}

# Binary Protocol Constants
HEADER_MAGIC = b"\xAA\x55"
CMD_STATE_SYNC = 0xFD
CMD_KEEPALIVE = 0xFE
CMD_DISCOVERY = 0xFF
EVT_BUTTON_TOGGLE = 0x01
DISCOVERY_SIGNATURE = b"OSCAP_V1"

DEFAULT_CONFIG = {
    "com_port": "AUTO",
    "baud_rate": 921600,
    "target_fps": 165,
    "monitor_idx": 0,
    "brightness": 0.85,
    "smoothing": 0.35,          # 0.0 = instant, 1.0 = ultra-smooth (~800ms)
    "hdr_saturation": 1.45,     # Saturation multiplier for HDR content
    "sample_depth": 0.12,       # Edge sampling depth ratio (0.02 - 0.35)
    "color_calibration": {
        "gain_r": 1.0,
        "gain_g": 0.92,
        "gain_b": 0.80,
        "gamma_r": 1.0,
        "gamma_g": 1.12,
        "gamma_b": 1.08,
        "hue_shift_warm": -6.0,   # Shifts greenish-yellow/orange toward warm orange (-25..+25 deg)
        "hue_shift_cyan": 4.0,    # Shifts greenish-cyan toward sky blue (-25..+25 deg)
        "hue_shift_purple": 8.0,  # Shifts blue-heavy violet toward vivid purple (-25..+25 deg)
        "black_cutoff": 5.0,      # Deadzone (0..25) below which near-black clamps to pure off
    },
    "strips": [
        {
            "name": "Top Beam (Section 1)",
            "bus_id": 0,
            "start_led": 15,
            "end_led": 34,
            "color_order": "RBG",
            "reversed": False,
            "x1": 0.0,
            "y1": 0.04,
            "x2": 1.0,
            "y2": 0.04,
        },
        {
            "name": "Right Edge (Section 2)",
            "bus_id": 0,
            "start_led": 35,
            "end_led": 49,
            "color_order": "RBG",
            "reversed": False,
            "x1": 0.97,
            "y1": 0.0,
            "x2": 0.97,
            "y2": 1.0,
        },
        {
            "name": "Left Edge (Section 3)",
            "bus_id": 0,
            "start_led": 0,
            "end_led": 14,
            "color_order": "RBG",
            "reversed": True,
            "x1": 0.03,
            "y1": 0.021,
            "x2": 0.03,
            "y2": 1.0,
        },
    ],
}


def set_windows_high_res_timer(enable: bool) -> None:
    """Enables/disables 1ms OS timer resolution on Windows so sleep() does not cap at 64 FPS."""
    if sys.platform != "win32":
        return
    try:
        winmm = ctypes.WinDLL("winmm")
        if enable:
            winmm.timeBeginPeriod(1)
        else:
            winmm.timeEndPeriod(1)
    except Exception:
        pass


class HardwareTelemetry:
    """Zero-dependency process CPU, RAM, frame time, and USB bandwidth profiler."""

    def __init__(self):
        self.cpu_percent = 0.0
        self.ram_mb = 0.0
        self.frame_time_ms = 0.0
        self.usb_kbps = 0.0

        self._cpu_count = max(1, os.cpu_count() or 1)
        self._last_wall = time.perf_counter()
        self._last_cpu_sec = self._get_process_cpu_seconds()
        self._bytes_sent_accum = 0
        self._last_bw_time = self._last_wall

    def _get_process_cpu_seconds(self) -> float:
        if sys.platform == "win32":
            try:
                class FILETIME(ctypes.Structure):
                    _fields_ = [("dwLowDateTime", ctypes.c_uint32), ("dwHighDateTime", ctypes.c_uint32)]

                creation, exit_t, kernel, user = FILETIME(), FILETIME(), FILETIME(), FILETIME()
                handle = ctypes.windll.kernel32.GetCurrentProcess()
                if ctypes.windll.kernel32.GetProcessTimes(
                    handle,
                    ctypes.byref(creation),
                    ctypes.byref(exit_t),
                    ctypes.byref(kernel),
                    ctypes.byref(user),
                ):
                    k = (kernel.dwHighDateTime << 32) | kernel.dwLowDateTime
                    u = (user.dwHighDateTime << 32) | user.dwLowDateTime
                    return (k + u) * 1e-7
            except Exception:
                pass
        return time.process_time()

    def _get_process_ram_mb(self) -> float:
        if sys.platform == "win32":
            try:
                class PROCESS_MEMORY_COUNTERS(ctypes.Structure):
                    _fields_ = [
                        ("cb", ctypes.c_uint32),
                        ("PageFaultCount", ctypes.c_uint32),
                        ("PeakWorkingSetSize", ctypes.c_size_t),
                        ("WorkingSetSize", ctypes.c_size_t),
                        ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                        ("QuotaPagedPoolUsage", ctypes.c_size_t),
                        ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                        ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                        ("PagefileUsage", ctypes.c_size_t),
                        ("PeakPagefileUsage", ctypes.c_size_t),
                    ]

                pmc = PROCESS_MEMORY_COUNTERS()
                pmc.cb = ctypes.sizeof(PROCESS_MEMORY_COUNTERS)
                handle = ctypes.windll.kernel32.GetCurrentProcess()
                if ctypes.windll.psapi.GetProcessMemoryInfo(
                    handle, ctypes.byref(pmc), pmc.cb
                ):
                    return pmc.WorkingSetSize / (1024.0 * 1024.0)
            except Exception:
                pass
        return 0.0

    def record_bytes_sent(self, num_bytes: int):
        self._bytes_sent_accum += num_bytes

    def record_frame_time(self, elapsed_ms: float):
        self.frame_time_ms = (
            elapsed_ms if self.frame_time_ms == 0.0 else (0.85 * self.frame_time_ms + 0.15 * elapsed_ms)
        )

    def sample_system_metrics(self):
        now = time.perf_counter()
        wall_dt = now - self._last_wall
        if wall_dt >= 0.5:
            cpu_sec = self._get_process_cpu_seconds()
            cpu_dt = max(0.0, cpu_sec - self._last_cpu_sec)
            # Normalized to total system CPU capacity (matches Windows Task Manager)
            self.cpu_percent = (cpu_dt / (wall_dt * self._cpu_count)) * 100.0
            self.ram_mb = self._get_process_ram_mb()
            self._last_wall = now
            self._last_cpu_sec = cpu_sec

        bw_dt = now - self._last_bw_time
        if bw_dt >= 0.5:
            self.usb_kbps = (self._bytes_sent_accum / 1024.0) / bw_dt
            self._bytes_sent_accum = 0
            self._last_bw_time = now


def load_config(path: str = "oscap_config.json") -> dict:
    try:
        with open(path, "r", encoding="utf-8") as f:
            cfg = json.load(f)
        for k, v in DEFAULT_CONFIG.items():
            if k not in cfg:
                cfg[k] = v
        if "color_calibration" not in cfg:
            cfg["color_calibration"] = DEFAULT_CONFIG["color_calibration"].copy()
        else:
            for ck, cv in DEFAULT_CONFIG["color_calibration"].items():
                if ck not in cfg["color_calibration"]:
                    cfg["color_calibration"][ck] = cv
        return cfg
    except FileNotFoundError:
        save_config(DEFAULT_CONFIG, path)
        return json.loads(json.dumps(DEFAULT_CONFIG))


def save_config(cfg: dict, path: str = "oscap_config.json") -> None:
    with open(path, "w", encoding="utf-8") as f:
        json.dump(cfg, f, indent=2)


def boost_saturation(rgb: np.ndarray, factor: float) -> np.ndarray:
    """Fast NumPy saturation boost for HDR screen content."""
    if abs(factor - 1.0) < 1e-3:
        return rgb
    gray = rgb.mean(axis=-1, keepdims=True)
    boosted = gray + (rgb - gray) * factor
    return np.clip(boosted, 0.0, 255.0)


def apply_color_calibration(rgb: np.ndarray, cal: dict) -> np.ndarray:
    """
    Applies decoupled color calibration:
    1. Black-level cutoff (eliminates dim green/red tint on near-black scenes)
    2. Per-channel gamma (50% neutral gray midtone balance)
    3. Selective HSV hue shifts (Yellow/Orange, Cyan, Purple without affecting White/Gray)
    4. Locked RGB white-point gains
    """
    if rgb.size == 0:
        return rgb

    # 1. Black-level cutoff (deadzone)
    cutoff = float(cal.get("black_cutoff", 5.0))
    if cutoff > 0.0:
        max_ch = rgb.max(axis=-1, keepdims=True)
        rgb = np.where(max_ch <= cutoff, 0.0, rgb)

    norm = np.clip(rgb / 255.0, 0.0, 1.0)

    # 2. Per-channel gamma (midtones)
    gammas = np.array(
        [cal.get("gamma_r", 1.0), cal.get("gamma_g", 1.0), cal.get("gamma_b", 1.0)],
        dtype=np.float32,
    )
    norm = np.power(norm, gammas)

    # 3. Selective HSV Hue Shifts (saturation-weighted so White & Gray remain 100% locked)
    shift_warm = float(cal.get("hue_shift_warm", 0.0))
    shift_cyan = float(cal.get("hue_shift_cyan", 0.0))
    shift_purple = float(cal.get("hue_shift_purple", 0.0))

    if abs(shift_warm) > 0.1 or abs(shift_cyan) > 0.1 or abs(shift_purple) > 0.1:
        r, g, b = norm[:, 0], norm[:, 1], norm[:, 2]
        cmax = np.maximum(np.maximum(r, g), b)
        cmin = np.minimum(np.minimum(r, g), b)
        delta = cmax - cmin

        hue = np.zeros_like(cmax)
        mask = delta > 1e-5
        r_m = mask & (cmax == r)
        g_m = mask & (cmax == g)
        b_m = mask & (cmax == b)

        hue[r_m] = 60.0 * (((g[r_m] - b[r_m]) / delta[r_m]) % 6.0)
        hue[g_m] = 60.0 * (((b[g_m] - r[g_m]) / delta[g_m]) + 2.0)
        hue[b_m] = 60.0 * (((r[b_m] - g[b_m]) / delta[b_m]) + 4.0)

        sat = np.where(cmax > 1e-5, delta / np.maximum(cmax, 1e-5), 0.0)
        val = cmax

        # Smooth Gaussian hue bands centered on Yellow/Orange (42°), Cyan (190°), Purple (275°)
        w_warm = np.exp(-0.5 * ((hue - 42.0) / 22.0) ** 2)
        w_cyan = np.exp(-0.5 * ((hue - 190.0) / 22.0) ** 2)
        w_purple = np.exp(-0.5 * ((hue - 275.0) / 25.0) ** 2)

        hue = (hue + sat * (w_warm * shift_warm + w_cyan * shift_cyan + w_purple * shift_purple)) % 360.0

        c = val * sat
        x = c * (1.0 - np.abs(((hue / 60.0) % 2.0) - 1.0))
        m = val - c

        hi = (hue // 60.0).astype(int)
        r1 = np.select([hi == 0, hi == 1, hi == 2, hi == 3, hi == 4, hi == 5], [c, x, 0.0, 0.0, x, c])
        g1 = np.select([hi == 0, hi == 1, hi == 2, hi == 3, hi == 4, hi == 5], [x, c, c, x, 0.0, 0.0])
        b1 = np.select([hi == 0, hi == 1, hi == 2, hi == 3, hi == 4, hi == 5], [0.0, 0.0, x, c, c, x])

        norm = np.stack([r1 + m, g1 + m, b1 + m], axis=-1)

    # 4. Locked RGB White-Point Gains
    gains = np.array(
        [cal.get("gain_r", 1.0), cal.get("gain_g", 1.0), cal.get("gain_b", 1.0)],
        dtype=np.float32,
    )
    corrected = norm * gains
    return np.clip(corrected * 255.0, 0.0, 255.0)


def list_candidate_ports() -> list[str]:
    """Returns available serial ports, prioritizing RP2040/Pico and ESP32 USB VIDs."""
    ports = list(serial.tools.list_ports.comports())
    preferred_vids = {0x2E8A, 0x10C4, 0x1A86, 0x303A}
    ports.sort(key=lambda p: (0 if p.vid in preferred_vids else 1, p.device))
    return [p.device for p in ports]


def probe_oscap_port(port: str, baud_rate: int = 921600) -> bool:
    """Sends a discovery ping to a COM port and verifies the OSCAP_V1 response."""
    try:
        with serial.Serial(port, baud_rate, timeout=0.25, write_timeout=0.25) as ser:
            time.sleep(0.08)
            ser.reset_input_buffer()
            ping = struct.pack(">BBBH", 0xAA, 0x55, CMD_DISCOVERY, 0)
            ser.write(ping)
            ser.flush()
            deadline = time.time() + 0.35
            rx = bytearray()
            while time.time() < deadline:
                if ser.in_waiting:
                    rx.extend(ser.read(ser.in_waiting))
                    if DISCOVERY_SIGNATURE in rx:
                        return True
                time.sleep(0.01)
    except Exception:
        return False
    return False


def auto_discover_pico(baud_rate: int = 921600) -> str | None:
    """Scans all available COM ports and returns the first OSCAP controller found."""
    for port in list_candidate_ports():
        if probe_oscap_port(port, baud_rate):
            return port
    return None


class OscapEngine:
    def __init__(self, config: dict, debug: bool = False):
        self.config = config
        self.debug = debug
        self.telemetry = HardwareTelemetry()

        self.connected = False
        self.sync_active = False
        self.worker_running = False
        self.worker_thread = None

        self.ser = None
        self.serial_lock = threading.Lock()
        self.prev_bus_colors = {}
        self.latest_preview = {}
        self.current_fps = 0.0

        # Optional test override for Color Order & Calibration Wizards
        self.test_override = None

        # Callbacks into GUI (invoked from background thread)
        self.on_sync_state_changed = None
        self.on_connection_changed = None

    @staticmethod
    def build_packet(cmd_or_bus: int, payload: bytes = b"") -> bytes:
        header = struct.pack(">BBBH", 0xAA, 0x55, cmd_or_bus, len(payload))
        return header + payload

    def _notify_sync_state(self, active: bool):
        self.sync_active = active
        if not active:
            self.current_fps = 0.0
            self.telemetry.frame_time_ms = 0.0
        if self.on_sync_state_changed:
            self.on_sync_state_changed(active)

    def _notify_connection_state(self, connected: bool, port: str = ""):
        self.connected = connected
        if not connected:
            self.current_fps = 0.0
        if self.on_connection_changed:
            self.on_connection_changed(connected, port)

    def connect(self, port: str | None = None) -> bool:
        """Connects to the OSCAP microcontroller (with auto-discovery support)."""
        self.disconnect()
        target_port = (port or self.config.get("com_port", "AUTO")).strip()
        baud = self.config.get("baud_rate", 921600)

        if target_port.upper() == "AUTO" or not target_port:
            found = auto_discover_pico(baud)
            if not found:
                self._notify_connection_state(False, "")
                return False
            target_port = found
            self.config["com_port"] = found

        try:
            ser = serial.Serial(target_port, baud, timeout=0.05, write_timeout=0.2)
            time.sleep(0.15)
            ser.reset_input_buffer()
            with self.serial_lock:
                self.ser = ser
            self._send_raw(self.build_packet(CMD_DISCOVERY))
            self._send_raw(self.build_packet(CMD_STATE_SYNC, b"\x00"))
            self._notify_connection_state(True, target_port)
            self._start_worker()
            return True
        except Exception as e:
            print(f"[OSCAP Connection Error] {e}")
            self._notify_connection_state(False, "")
            return False

    def disconnect(self):
        """Stops streaming, clears LEDs, and closes the serial connection."""
        self.sync_active = False
        self.current_fps = 0.0
        self.worker_running = False
        if self.worker_thread and self.worker_thread.is_alive():
            self.worker_thread.join(timeout=1.5)
        with self.serial_lock:
            if self.ser and self.ser.is_open:
                try:
                    self.ser.write(self.build_packet(CMD_STATE_SYNC, b"\x00"))
                    self.ser.close()
                except Exception:
                    pass
            self.ser = None
        self._notify_connection_state(False, "")

    def start_sync(self) -> bool:
        """Starts live screen capture synchronization (Status LED -> White 0.5)."""
        if not self.connected:
            if not self.connect():
                return False
        self.prev_bus_colors.clear()
        self._send_raw(self.build_packet(CMD_STATE_SYNC, b"\x01"))
        self._notify_sync_state(True)
        return True

    def stop_sync(self):
        """Stops live screen capture synchronization (Status LED -> Green Ready)."""
        self.test_override = None
        if self.connected:
            self._send_raw(self.build_packet(CMD_STATE_SYNC, b"\x00"))
        self._notify_sync_state(False)

    def toggle_sync(self):
        if self.sync_active:
            self.stop_sync()
        else:
            self.start_sync()

    def set_test_override(
        self,
        bus_id: int,
        rgb_colors: np.ndarray,
        raw: bool = False,
        color_order: str | None = None,
    ):
        """Overrides strip output with a solid or pattern test color for calibration wizards."""
        self.test_override = {
            "bus_id": bus_id,
            "colors": np.array(rgb_colors, dtype=np.float32),
            "raw": raw,
            "order": color_order,
        }

    def clear_test_override(self):
        self.test_override = None
        if not self.sync_active and self.connected:
            self._send_raw(self.build_packet(CMD_STATE_SYNC, b"\x00"))

    def _send_raw(self, data: bytes) -> bool:
        with self.serial_lock:
            if not self.ser or not self.ser.is_open:
                return False
            try:
                self.ser.write(data)
                self.telemetry.record_bytes_sent(len(data))
                return True
            except Exception as e:
                print(f"[OSCAP Serial Write Error] {e}")
                return False

    def _poll_incoming_events(self, rx_buf: bytearray):
        """Reads incoming binary packets from the Pico (e.g., GP22 button press)."""
        with self.serial_lock:
            if not self.ser or not self.ser.is_open:
                return
            try:
                waiting = self.ser.in_waiting
                if waiting > 0:
                    rx_buf.extend(self.ser.read(waiting))
            except Exception:
                return

        while len(rx_buf) >= 5:
            if rx_buf[0] != 0xAA:
                del rx_buf[0]
                continue
            if rx_buf[1] != 0x55:
                del rx_buf[0]
                continue

            pkt_id = rx_buf[2]
            payload_len = (rx_buf[3] << 8) | rx_buf[4]
            total_len = 5 + payload_len
            if len(rx_buf) < total_len:
                break

            del rx_buf[:total_len]
            if pkt_id == EVT_BUTTON_TOGGLE:
                self.toggle_sync()

    def sample_line(self, frame: np.ndarray, strip: dict) -> np.ndarray:
        """Samples a 2D line segment (x1,y1)->(x2,y2) using strided NumPy slices for 165+ FPS."""
        h, w, _ = frame.shape
        count = abs(strip["end_led"] - strip["start_led"]) + 1
        if count <= 0:
            return np.zeros((0, 3), dtype=np.float32)

        t = np.linspace(0.0, 1.0, count)
        if strip.get("reversed", False):
            t = t[::-1]

        xs = np.clip((strip["x1"] + t * (strip["x2"] - strip["x1"])) * (w - 1), 0, w - 1).astype(int)
        ys = np.clip((strip["y1"] + t * (strip["y2"] - strip["y1"])) * (h - 1), 0, h - 1).astype(int)

        depth = self.config.get("sample_depth", 0.12)
        rx = max(1, int(w * depth * 0.5))
        ry = max(1, int(h * depth * 0.5))

        # Adaptive stride reduces pixel reads by ~16x on 2K/4K screens with identical averages
        stride = max(1, min(rx, ry) // 8)

        colors = np.zeros((count, 3), dtype=np.float32)
        for i in range(count):
            x0, x1 = max(0, xs[i] - rx), min(w, xs[i] + rx + 1)
            y0, y1 = max(0, ys[i] - ry), min(h, ys[i] + ry + 1)
            colors[i] = frame[y0:y1:stride, x0:x1:stride].mean(axis=(0, 1))

        return colors

    def _start_worker(self):
        if self.worker_running:
            return
        self.worker_running = True
        self.worker_thread = threading.Thread(target=self._worker_loop, daemon=True)
        self.worker_thread.start()

    def _worker_loop(self):
        set_windows_high_res_timer(True)
        camera = None
        active_monitor_idx = None
        active_target_fps = None
        last_frame = None
        last_tick = time.perf_counter()
        last_keepalive = 0.0
        last_debug_log = 0.0
        rx_buf = bytearray()

        try:
            while self.worker_running:
                loop_start = time.perf_counter()
                dt = max(0.0005, min(0.25, loop_start - last_tick))
                last_tick = loop_start

                # Update hardware telemetry (CPU %, RAM MB, USB KB/s)
                self.telemetry.sample_system_metrics()
                if self.debug and (loop_start - last_debug_log >= 2.0):
                    last_debug_log = loop_start
                    state_str = "ACTIVE" if self.sync_active else "IDLE"
                    print(
                        f"[OSCAP DEBUG | {state_str}] "
                        f"FPS: {self.current_fps:.1f}/{self.config.get('target_fps', 60)} | "
                        f"CPU: {self.telemetry.cpu_percent:.2f}% | "
                        f"RAM: {self.telemetry.ram_mb:.1f} MB | "
                        f"Frame: {self.telemetry.frame_time_ms:.2f} ms | "
                        f"USB: {self.telemetry.usb_kbps:.1f} KB/s"
                    )

                # 1. Always poll hardware button events from Pico
                self._poll_incoming_events(rx_buf)

                # 2. Handle active Wizard Test Override (Color Order or Calibration)
                if self.test_override is not None:
                    override = self.test_override
                    b_id = override["bus_id"]
                    colors = override["colors"].copy()

                    if not override.get("raw", False):
                        colors = apply_color_calibration(
                            colors, self.config.get("color_calibration", {})
                        )
                        colors = colors * self.config.get("brightness", 0.85)

                    self.latest_preview[b_id] = np.clip(colors, 0, 255).astype(np.uint8)
                    order_name = override.get("order") or "RGB"
                    order_idx = COLOR_ORDERS.get(order_name, [0, 1, 2])
                    ordered = np.clip(colors[:, order_idx], 0, 255).astype(np.uint8)
                    self._send_raw(self.build_packet(b_id, ordered.tobytes()))
                    last_keepalive = loop_start
                    time.sleep(0.025)
                    continue

                # 3. If Live Sync is paused/idle, send periodic Keepalive heartbeat
                if not self.sync_active:
                    self.current_fps = 0.0
                    if camera is not None:
                        camera.stop()
                        camera = None
                        active_monitor_idx = None
                        active_target_fps = None
                        last_frame = None
                    if loop_start - last_keepalive >= 0.5:
                        self._send_raw(self.build_packet(CMD_KEEPALIVE))
                        last_keepalive = loop_start
                    time.sleep(0.02)
                    continue

                # 4. Initialize or reconfigure BetterCam DXGI capture if monitor or FPS lock changed
                desired_mon = self.config.get("monitor_idx", 0)
                target_fps = max(1, min(360, int(self.config.get("target_fps", 165))))
                if (
                    camera is None
                    or active_monitor_idx != desired_mon
                    or active_target_fps != target_fps
                ):
                    if camera is not None:
                        camera.stop()
                    camera = bettercam.create(output_idx=desired_mon, output_color="RGB")
                    camera.start(target_fps=target_fps)
                    active_monitor_idx = desired_mon
                    active_target_fps = target_fps

                work_start = time.perf_counter()

                # Grab latest frame; reuse last_frame if desktop is static so keepalive & EMA continue
                frame = camera.get_latest_frame()
                if frame is not None:
                    last_frame = frame
                elif last_frame is None:
                    if loop_start - last_keepalive >= 0.5:
                        self._send_raw(self.build_packet(CMD_KEEPALIVE))
                        last_keepalive = loop_start
                    time.sleep(0.002)
                    continue

                # Sample all configured strip zones
                bus_buffers = {}
                bus_orders = {}
                for strip in self.config["strips"]:
                    b_id = strip["bus_id"]
                    max_idx = max(strip["start_led"], strip["end_led"]) + 1
                    if b_id not in bus_buffers or len(bus_buffers[b_id]) < max_idx:
                        old = bus_buffers.get(b_id, np.zeros((0, 3), dtype=np.float32))
                        new_buf = np.zeros((max_idx, 3), dtype=np.float32)
                        new_buf[: len(old)] = old
                        bus_buffers[b_id] = new_buf

                    sampled = self.sample_line(last_frame, strip)
                    start = min(strip["start_led"], strip["end_led"])
                    bus_buffers[b_id][start : start + len(sampled)] = sampled
                    bus_orders[b_id] = strip.get("color_order", "RGB")

                # Frame-rate independent EMA smoothing time constant (0.0 -> 0s, 1.0 -> 0.8s)
                smooth_val = np.clip(self.config.get("smoothing", 0.35), 0.0, 1.0)
                if smooth_val <= 0.005:
                    alpha = 1.0
                else:
                    tau = (smooth_val ** 2) * 0.80
                    alpha = 1.0 - np.exp(-dt / max(1e-4, tau))

                sat = self.config.get("hdr_saturation", 1.45)
                bright = self.config.get("brightness", 0.85)
                cal = self.config.get("color_calibration", {})

                for b_id, target_rgb in bus_buffers.items():
                    processed = boost_saturation(target_rgb, sat)
                    processed = apply_color_calibration(processed, cal) * bright

                    prev = self.prev_bus_colors.get(b_id)
                    if prev is not None and prev.shape == processed.shape:
                        processed = prev + alpha * (processed - prev)

                    self.prev_bus_colors[b_id] = processed.copy()
                    self.latest_preview[b_id] = np.clip(processed, 0, 255).astype(np.uint8)

                    order_idx = COLOR_ORDERS.get(bus_orders.get(b_id, "RGB"), [0, 1, 2])
                    ordered_rgb = np.clip(processed[:, order_idx], 0, 255).astype(np.uint8)
                    self._send_raw(self.build_packet(b_id, ordered_rgb.tobytes()))

                work_elapsed_ms = (time.perf_counter() - work_start) * 1000.0
                self.telemetry.record_frame_time(work_elapsed_ms)
                last_keepalive = loop_start

                # High-precision FPS Lock pacing (hybrid sleep + micro spin-wait for 120-360 FPS)
                frame_interval = 1.0 / target_fps
                target_end = loop_start + frame_interval
                remaining = target_end - time.perf_counter()
                if remaining > 0.002:
                    time.sleep(remaining - 0.0015)
                while time.perf_counter() < target_end:
                    pass

                total_iter_dt = time.perf_counter() - loop_start
                if total_iter_dt > 0.0:
                    inst_fps = 1.0 / total_iter_dt
                    self.current_fps = (
                        inst_fps
                        if self.current_fps <= 0.0
                        else (0.85 * self.current_fps + 0.15 * inst_fps)
                    )

        except Exception as e:
            print(f"[OSCAP Engine Worker Error] {e}")
        finally:
            self.current_fps = 0.0
            if camera is not None:
                camera.stop()
            set_windows_high_res_timer(False)