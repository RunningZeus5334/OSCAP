import ctypes
import glob
import json
import os
import signal
import struct
import subprocess
import sys
import threading
import time
import numpy as np
import serial
import serial.tools.list_ports

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_CONFIG_PATH = os.path.join(BASE_DIR, "oscap_config.json")
LINUX_BG_PIDFILE = "/tmp/oscap_background.pid"

COLOR_ORDERS = {
    "RGB": [0, 1, 2],
    "RBG": [0, 2, 1],
    "GRB": [1, 0, 2],
    "GBR": [1, 2, 0],
    "BRG": [2, 0, 1],
    "BGR": [2, 1, 0],
}

COLOR_ORDER_IDS = {
    "RGB": 0,
    "RBG": 1,
    "GRB": 2,
    "GBR": 3,
    "BRG": 4,
    "BGR": 5,
}

HEADER_MAGIC = b"\xAA\x55"
CMD_STATE_SYNC = 0xFD
CMD_KEEPALIVE = 0xFE
CMD_DISCOVERY = 0xFF
EVT_BUTTON_TOGGLE = 0x01
DISCOVERY_SIGNATURE = b"OSCAP_V1"

# Clean, empty out-of-the-box configuration when no oscap_config.json exists
DEFAULT_CONFIG = {
    "language": "en",
    "com_port": "AUTO",
    "baud_rate": 921600,
    "target_fps": 60,
    "monitor_idx": 0,
    "brightness": 0.85,
    "smoothing": 0.35,
    "hdr_saturation": 1.45,
    "sample_depth": 0.12,
    "color_calibration": {
        "gain_r": 1.0,
        "gain_g": 1.0,
        "gain_b": 1.0,
        "gamma_r": 1.0,
        "gamma_g": 1.0,
        "gamma_b": 1.0,
        "hue_shift_warm": 0.0,
        "hue_shift_cyan": 0.0,
        "hue_shift_purple": 0.0,
        "black_cutoff": 5.0,
    },
    "strips": [],
}


# --- Ctypes Struct Definitions matching oscap_core.h ---


class CStripConfig(ctypes.Structure):
    _fields_ = [
        ("bus_id", ctypes.c_int32),
        ("start_led", ctypes.c_int32),
        ("end_led", ctypes.c_int32),
        ("color_order", ctypes.c_int32),
        ("reversed", ctypes.c_int32),
        ("x1", ctypes.c_float),
        ("y1", ctypes.c_float),
        ("x2", ctypes.c_float),
        ("y2", ctypes.c_float),
    ]


class CColorCalibration(ctypes.Structure):
    _fields_ = [
        ("gain_r", ctypes.c_float),
        ("gain_g", ctypes.c_float),
        ("gain_b", ctypes.c_float),
        ("gamma_r", ctypes.c_float),
        ("gamma_g", ctypes.c_float),
        ("gamma_b", ctypes.c_float),
        ("hue_shift_warm", ctypes.c_float),
        ("hue_shift_cyan", ctypes.c_float),
        ("hue_shift_purple", ctypes.c_float),
        ("black_cutoff", ctypes.c_float),
    ]


class CEngineConfig(ctypes.Structure):
    _fields_ = [
        ("baud_rate", ctypes.c_int32),
        ("target_fps", ctypes.c_int32),
        ("monitor_idx", ctypes.c_int32),
        ("brightness", ctypes.c_float),
        ("smoothing", ctypes.c_float),
        ("hdr_saturation", ctypes.c_float),
        ("sample_depth", ctypes.c_float),
        ("calibration", CColorCalibration),
    ]


class CTelemetry(ctypes.Structure):
    _fields_ = [
        ("current_fps", ctypes.c_double),
        ("cpu_percent", ctypes.c_double),
        ("ram_mb", ctypes.c_double),
        ("frame_time_ms", ctypes.c_double),
        ("usb_kbps", ctypes.c_double),
        ("connected", ctypes.c_int32),
        ("sync_active", ctypes.c_int32),
    ]


class CMonitorInfo(ctypes.Structure):
    _fields_ = [
        ("index", ctypes.c_int32),
        ("width", ctypes.c_int32),
        ("height", ctypes.c_int32),
        ("is_primary", ctypes.c_int32),
        ("name", ctypes.c_char * 64),
    ]


_LAST_DLL_LOAD_ERROR = ""


def _find_and_load_cpp_dll():
    """Searches standard & CMake locations for oscap_core.dll / liboscap_core.so and configures ctypes bindings."""
    global _LAST_DLL_LOAD_ERROR
    _LAST_DLL_LOAD_ERROR = ""

    repo_root = os.path.abspath(os.path.join(BASE_DIR, ".."))

    if sys.platform == "win32":
        lib_names = ["oscap_core.dll"]
    elif sys.platform.startswith("linux"):
        lib_names = ["liboscap_core.so", "oscap_core.so"]
    else:
        _LAST_DLL_LOAD_ERROR = f"Unsupported platform: {sys.platform}"
        return None

    candidates = []
    for name in lib_names:
        candidates.extend(
            [
                os.path.join(BASE_DIR, name),
                os.path.join(BASE_DIR, "cpp-backend", "build", name),
                os.path.join(BASE_DIR, "cpp-backend", "loop", name),
                os.path.join(BASE_DIR, "cpp-backend", name),
                os.path.join(BASE_DIR, "build", name),
                os.path.join(repo_root, "build", name),
            ]
        )
        for root_search in (os.path.join(BASE_DIR, "cpp-backend"), BASE_DIR, repo_root):
            for match in glob.glob(os.path.join(root_search, "*build*", "**", name), recursive=True):
                if match not in candidates:
                    candidates.append(match)

    seen = set()
    unique_candidates = []
    for c in candidates:
        norm = os.path.abspath(c)
        if norm not in seen:
            seen.add(norm)
            unique_candidates.append(norm)

    found_any_file = False
    load_errors = []

    for dll_path in unique_candidates:
        if os.path.isfile(dll_path):
            found_any_file = True
            try:
                dll = ctypes.CDLL(dll_path)
                dll.oscap_create.restype = ctypes.c_void_p
                dll.oscap_destroy.argtypes = [ctypes.c_void_p]

                dll.oscap_set_config.argtypes = [ctypes.c_void_p, ctypes.POINTER(CEngineConfig)]
                dll.oscap_set_strips.argtypes = [
                    ctypes.c_void_p,
                    ctypes.POINTER(CStripConfig),
                    ctypes.c_int32,
                ]

                dll.oscap_connect.argtypes = [ctypes.c_void_p, ctypes.c_char_p]
                dll.oscap_connect.restype = ctypes.c_int32
                dll.oscap_disconnect.argtypes = [ctypes.c_void_p]

                dll.oscap_get_connected_port.argtypes = [
                    ctypes.c_void_p,
                    ctypes.c_char_p,
                    ctypes.c_int32,
                ]
                dll.oscap_get_connected_port.restype = ctypes.c_int32

                dll.oscap_start_sync.argtypes = [ctypes.c_void_p]
                dll.oscap_start_sync.restype = ctypes.c_int32
                dll.oscap_stop_sync.argtypes = [ctypes.c_void_p]
                dll.oscap_is_sync_active.argtypes = [ctypes.c_void_p]
                dll.oscap_is_sync_active.restype = ctypes.c_int32

                dll.oscap_set_test_override.argtypes = [
                    ctypes.c_void_p,
                    ctypes.c_int32,
                    ctypes.POINTER(ctypes.c_uint8),
                    ctypes.c_int32,
                    ctypes.c_int32,
                    ctypes.c_int32,
                ]
                dll.oscap_clear_test_override.argtypes = [ctypes.c_void_p]

                dll.oscap_get_telemetry.argtypes = [ctypes.c_void_p, ctypes.POINTER(CTelemetry)]
                dll.oscap_get_preview.argtypes = [
                    ctypes.c_void_p,
                    ctypes.c_int32,
                    ctypes.POINTER(ctypes.c_uint8),
                    ctypes.c_int32,
                ]
                dll.oscap_get_preview.restype = ctypes.c_int32

                if hasattr(dll, "oscap_get_backend_name"):
                    dll.oscap_get_backend_name.argtypes = [ctypes.c_void_p]
                    dll.oscap_get_backend_name.restype = ctypes.c_char_p

                if hasattr(dll, "oscap_get_monitors"):
                    dll.oscap_get_monitors.argtypes = [ctypes.POINTER(CMonitorInfo), ctypes.c_int32]
                    dll.oscap_get_monitors.restype = ctypes.c_int32

                return dll
            except Exception as e:
                err_str = f"{dll_path}: {e}"
                load_errors.append(err_str)
                print(f"[OSCAP Native Library Load Error] {err_str}", file=sys.stderr)

    if not found_any_file:
        expected_main = os.path.join(BASE_DIR, lib_names[0])
        _LAST_DLL_LOAD_ERROR = (
            f"Native C++ library ({lib_names[0]}) was not found.\n"
            f"Expected path: {expected_main}\n"
            f"Build first with: bash pc-app/cpp-backend/loop/build_linux.sh"
            if sys.platform.startswith("linux")
            else f"Native C++ library ({lib_names[0]}) was not found in {BASE_DIR}.\n"
            f"Build first with: pc-app\\cpp-backend\\loop\\build.bat"
        )
    else:
        _LAST_DLL_LOAD_ERROR = "Library file found but failed to load:\n" + "\n".join(load_errors)

    print(f"[OSCAP Warning] Falling back to Python stub:\n{_LAST_DLL_LOAD_ERROR}", file=sys.stderr)
    return None


class HardwareTelemetry:
    def __init__(self):
        self.cpu_percent = 0.0
        self.ram_mb = 0.0
        self.frame_time_ms = 0.0
        self.usb_kbps = 0.0


def _normalize_port_for_platform(port_val: str) -> str:
    p = (port_val or "AUTO").strip()
    if not p:
        return "AUTO"
    if sys.platform.startswith("linux") and p.upper().startswith("COM"):
        return "AUTO"
    if sys.platform == "win32" and p.startswith("/dev/"):
        return "AUTO"
    return p


def load_config(path: str = DEFAULT_CONFIG_PATH) -> dict:
    try:
        with open(path, "r", encoding="utf-8") as f:
            cfg = json.load(f)
        for k, v in DEFAULT_CONFIG.items():
            if k not in cfg:
                cfg[k] = json.loads(json.dumps(v))
        if "color_calibration" not in cfg or not isinstance(cfg["color_calibration"], dict):
            cfg["color_calibration"] = DEFAULT_CONFIG["color_calibration"].copy()
        else:
            for ck, cv in DEFAULT_CONFIG["color_calibration"].items():
                if ck not in cfg["color_calibration"]:
                    cfg["color_calibration"][ck] = cv
        if "strips" not in cfg or not isinstance(cfg["strips"], list):
            cfg["strips"] = []
        cfg["com_port"] = _normalize_port_for_platform(str(cfg.get("com_port", "AUTO")))
        if cfg.get("language") not in ("en", "nl"):
            cfg["language"] = "en"
        return cfg
    except FileNotFoundError:
        # Return an empty, unpopulated Studio configuration without writing personal defaults
        return json.loads(json.dumps(DEFAULT_CONFIG))


def save_config(cfg: dict, path: str = DEFAULT_CONFIG_PATH) -> None:
    with open(path, "w", encoding="utf-8") as f:
        json.dump(cfg, f, indent=2)


def list_candidate_ports() -> list[str]:
    ports = list(serial.tools.list_ports.comports())
    preferred_vids = {0x2E8A, 0x10C4, 0x1A86, 0x303A}
    filtered = []
    for p in ports:
        # Skip Windows Bluetooth virtual COM ports that stall CreateFile for 5-15 seconds
        desc_low = f"{p.description or ''} {p.hwid or ''}".lower()
        if sys.platform == "win32" and ("bluetooth" in desc_low or "bthenum" in desc_low):
            continue
        filtered.append(p)
    filtered.sort(key=lambda p: (0 if p.vid in preferred_vids else 1, p.device))
    return [p.device for p in filtered]


def stop_background_daemon() -> None:
    """Signals any running background OSCAP daemon/CLI service to release the serial port."""
    if sys.platform == "win32":
        try:
            kernel32 = ctypes.windll.kernel32
            EVENT_MODIFY_STATE = 0x0002
            SYNCHRONIZE = 0x00100000
            h_event = kernel32.OpenEventA(EVENT_MODIFY_STATE, False, b"Local\\OSCAP_Stop_Daemon_Event")
            if h_event:
                kernel32.SetEvent(h_event)
                kernel32.CloseHandle(h_event)
                # Poll until oscap_daemon.exe releases its single-instance mutex (typically <40ms)
                deadline = time.perf_counter() + 1.5
                while time.perf_counter() < deadline:
                    h_mtx = kernel32.OpenMutexA(SYNCHRONIZE, False, b"Local\\OSCAP_Background_Daemon_Mutex")
                    if not h_mtx:
                        break
                    kernel32.CloseHandle(h_mtx)
                    time.sleep(0.02)
        except Exception:
            pass
    elif sys.platform.startswith("linux"):
        try:
            if not os.path.isfile(LINUX_BG_PIDFILE):
                return
            with open(LINUX_BG_PIDFILE, "r", encoding="utf-8") as f:
                pid_str = f.read().strip()
            if not pid_str.isdigit():
                return
            pid = int(pid_str)
            cmdline_path = f"/proc/{pid}/cmdline"
            if os.path.isfile(cmdline_path):
                with open(cmdline_path, "rb") as cf:
                    cmd = cf.read().decode("utf-8", errors="ignore")
                if "oscap_cli" in cmd:
                    os.kill(pid, signal.SIGTERM)
                    deadline = time.perf_counter() + 1.2
                    while time.perf_counter() < deadline and os.path.exists(f"/proc/{pid}"):
                        time.sleep(0.03)
        except Exception:
            pass


def start_background_daemon(target_fps: int | None = None, config_path: str = DEFAULT_CONFIG_PATH) -> bool:
    """Launches the lightweight C++ background service on Windows or Linux."""
    if sys.platform == "win32":
        daemon_path = os.path.join(BASE_DIR, "oscap_daemon.exe")
        if not os.path.isfile(daemon_path):
            return False
        DETACHED_PROCESS = 0x00000008
        subprocess.Popen([daemon_path, "--start"], cwd=BASE_DIR, creationflags=DETACHED_PROCESS)
        return True

    if sys.platform.startswith("linux"):
        script_path = os.path.join(BASE_DIR, "run_background_linux.sh")
        if not os.path.isfile(script_path):
            return False
        fps_arg = str(int(target_fps)) if target_fps and target_fps > 0 else "60"
        subprocess.Popen(
            ["bash", script_path, fps_arg, config_path],
            cwd=BASE_DIR,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        return True

    return False


class OscapEngine:
    """
    Unified OSCAP Engine Wrapper:
    - Uses native C++ GPU/X11/Wayland downscaled backend (oscap_core.dll / liboscap_core.so)
    - Automatically falls back to Python serial stub if native library is not compiled
    """

    def __init__(self, config: dict, debug: bool = False):
        self.config = config
        self.debug = debug
        self.telemetry = HardwareTelemetry()

        self.connected = False
        self.sync_active = False
        self.current_fps = 0.0
        self.latest_preview = {}
        self.test_override = None

        self.on_sync_state_changed = None
        self.on_connection_changed = None

        self._dll = _find_and_load_cpp_dll()
        self.dll_load_error = _LAST_DLL_LOAD_ERROR
        self._cpp_handle = None
        if self._dll is not None:
            self._cpp_handle = self._dll.oscap_create()
            self.backend_name = self._query_backend_name()
            self.push_config()
        else:
            self.backend_name = "Python Fallback"

        # Python fallback state
        self._py_worker_running = False
        self._py_thread = None
        self._py_ser = None
        self._py_lock = threading.Lock()
        self._last_debug_log = 0.0

    def _query_backend_name(self) -> str:
        if self._cpp_handle and self._dll and hasattr(self._dll, "oscap_get_backend_name"):
            raw = self._dll.oscap_get_backend_name(self._cpp_handle)
            if raw:
                return raw.decode("utf-8", errors="replace").replace("160x90", "160×90")
        return "C++ D3D11 GPU (160×90)" if sys.platform == "win32" else "C++ Linux Native (160×90)"

    def get_monitors(self, fallback_res: tuple[int, int] = (1920, 1080)) -> list[dict]:
        """Enumerates connected monitors and their native hardware resolutions."""
        if self._dll is not None and hasattr(self._dll, "oscap_get_monitors"):
            max_mons = 16
            arr = (CMonitorInfo * max_mons)()
            total = self._dll.oscap_get_monitors(arr, max_mons)
            count = min(max_mons, max(0, int(total)))
            if count > 0:
                mons = []
                for i in range(count):
                    m = arr[i]
                    name_str = m.name.decode("utf-8", errors="replace").strip() or f"Display {i + 1}"
                    mons.append(
                        {
                            "index": int(m.index),
                            "width": int(m.width),
                            "height": int(m.height),
                            "is_primary": bool(m.is_primary),
                            "name": name_str,
                        }
                    )
                return mons

        return [
            {
                "index": 0,
                "width": int(fallback_res[0]),
                "height": int(fallback_res[1]),
                "is_primary": True,
                "name": "Display 1",
            }
        ]

    def push_config(self):
        """Pushes current config, calibration, and strip layout into the C++ library immediately."""
        if not self._cpp_handle:
            return

        cal = self.config.get("color_calibration", {})
        c_cal = CColorCalibration(
            gain_r=float(cal.get("gain_r", 1.0)),
            gain_g=float(cal.get("gain_g", 1.0)),
            gain_b=float(cal.get("gain_b", 1.0)),
            gamma_r=float(cal.get("gamma_r", 1.0)),
            gamma_g=float(cal.get("gamma_g", 1.0)),
            gamma_b=float(cal.get("gamma_b", 1.0)),
            hue_shift_warm=float(cal.get("hue_shift_warm", 0.0)),
            hue_shift_cyan=float(cal.get("hue_shift_cyan", 0.0)),
            hue_shift_purple=float(cal.get("hue_shift_purple", 0.0)),
            black_cutoff=float(cal.get("black_cutoff", 5.0)),
        )
        c_cfg = CEngineConfig(
            baud_rate=int(self.config.get("baud_rate", 921600)),
            target_fps=int(self.config.get("target_fps", 60)),
            monitor_idx=int(self.config.get("monitor_idx", 0)),
            brightness=float(self.config.get("brightness", 0.85)),
            smoothing=float(self.config.get("smoothing", 0.35)),
            hdr_saturation=float(self.config.get("hdr_saturation", 1.45)),
            sample_depth=float(self.config.get("sample_depth", 0.12)),
            calibration=c_cal,
        )
        self._dll.oscap_set_config(self._cpp_handle, ctypes.byref(c_cfg))

        strips = self.config.get("strips", [])
        n = len(strips)
        arr_type = CStripConfig * max(1, n)
        c_strips = arr_type()
        for i, s in enumerate(strips):
            c_strips[i] = CStripConfig(
                bus_id=int(s.get("bus_id", 0)),
                start_led=int(s.get("start_led", 0)),
                end_led=int(s.get("end_led", 0)),
                color_order=COLOR_ORDER_IDS.get(s.get("color_order", "RGB"), 0),
                reversed=1 if s.get("reversed", False) else 0,
                x1=float(s.get("x1", 0.0)),
                y1=float(s.get("y1", 0.0)),
                x2=float(s.get("x2", 1.0)),
                y2=float(s.get("y2", 0.0)),
            )
        self._dll.oscap_set_strips(self._cpp_handle, c_strips, n)

    def poll_state(self):
        """Polls C++ telemetry, live LED previews, and hardware button sync state."""
        if not self._cpp_handle:
            return

        self.backend_name = self._query_backend_name()
        c_telem = CTelemetry()
        self._dll.oscap_get_telemetry(self._cpp_handle, ctypes.byref(c_telem))
        self.current_fps = c_telem.current_fps
        self.telemetry.cpu_percent = c_telem.cpu_percent
        self.telemetry.ram_mb = c_telem.ram_mb
        self.telemetry.frame_time_ms = c_telem.frame_time_ms
        self.telemetry.usb_kbps = c_telem.usb_kbps

        cpp_active = bool(self._dll.oscap_is_sync_active(self._cpp_handle))
        if cpp_active != self.sync_active:
            self.sync_active = cpp_active
            if self.on_sync_state_changed:
                self.on_sync_state_changed(cpp_active)

        bus_max = {}
        for s in self.config.get("strips", []):
            b_id = int(s.get("bus_id", 0))
            m_idx = max(int(s.get("start_led", 0)), int(s.get("end_led", 0))) + 1
            bus_max[b_id] = max(bus_max.get(b_id, 0), m_idx)

        if self.test_override is not None:
            tb = int(self.test_override["bus_id"])
            bus_max[tb] = max(bus_max.get(tb, 0), len(self.test_override["colors"]))

        for b_id, max_leds in bus_max.items():
            if max_leds <= 0:
                continue
            buf = np.zeros((max_leds, 3), dtype=np.uint8)
            ptr = buf.ctypes.data_as(ctypes.POINTER(ctypes.c_uint8))
            copied = self._dll.oscap_get_preview(self._cpp_handle, b_id, ptr, max_leds)
            if copied > 0:
                self.latest_preview[b_id] = buf[:copied]

        if self.debug:
            now = time.perf_counter()
            if now - self._last_debug_log >= 2.0:
                self._last_debug_log = now
                state_str = "ACTIVE" if self.sync_active else "IDLE"
                print(
                    f"[OSCAP C++ | {state_str}] "
                    f"FPS: {self.current_fps:.1f}/{self.config.get('target_fps', 60)} | "
                    f"CPU: {self.telemetry.cpu_percent:.2f}% | "
                    f"RAM: {self.telemetry.ram_mb:.1f} MB | "
                    f"Frame: {self.telemetry.frame_time_ms:.2f} ms | "
                    f"USB: {self.telemetry.usb_kbps:.1f} KB/s"
                )

    def connect(self, port: str | None = None) -> bool:
        target_port = _normalize_port_for_platform(port or self.config.get("com_port", "AUTO"))

        if self._cpp_handle:
            self.push_config()
            ok = self._dll.oscap_connect(self._cpp_handle, target_port.encode("utf-8"))
            if ok:
                out_buf = ctypes.create_string_buffer(128)
                self._dll.oscap_get_connected_port(self._cpp_handle, out_buf, 128)
                resolved_port = out_buf.value.decode("utf-8") or target_port
                self.config["com_port"] = resolved_port
                self.connected = True
                if self.on_connection_changed:
                    self.on_connection_changed(True, resolved_port)
                return True
            self.connected = False
            if self.on_connection_changed:
                self.on_connection_changed(False, "")
            return False

        return self._py_connect(target_port)

    def disconnect(self):
        if self._cpp_handle:
            self._dll.oscap_disconnect(self._cpp_handle)
            self.sync_active = False
            self.connected = False
            self.current_fps = 0.0
            if self.on_connection_changed:
                self.on_connection_changed(False, "")
            return
        self._py_disconnect()

    def start_sync(self) -> bool:
        if not self.connected:
            if not self.connect():
                return False
        if self._cpp_handle:
            self.push_config()
            if self._dll.oscap_start_sync(self._cpp_handle):
                self.sync_active = True
                if self.on_sync_state_changed:
                    self.on_sync_state_changed(True)
                return True
            return False
        return self._py_start_sync()

    def stop_sync(self):
        self.test_override = None
        if self._cpp_handle:
            self._dll.oscap_stop_sync(self._cpp_handle)
            self.sync_active = False
            self.current_fps = 0.0
            if self.on_sync_state_changed:
                self.on_sync_state_changed(False)
            return
        self._py_stop_sync()

    def set_test_override(
        self,
        bus_id: int,
        rgb_colors: np.ndarray,
        raw: bool = False,
        color_order: str | None = None,
    ):
        arr = np.ascontiguousarray(np.clip(rgb_colors, 0, 255), dtype=np.uint8)
        self.test_override = {"bus_id": bus_id, "colors": arr}
        if self._cpp_handle:
            self.push_config()
            ptr = arr.ctypes.data_as(ctypes.POINTER(ctypes.c_uint8))
            order_id = COLOR_ORDER_IDS.get(color_order or "RGB", 0)
            self._dll.oscap_set_test_override(
                self._cpp_handle,
                int(bus_id),
                ptr,
                int(len(arr)),
                1 if raw else 0,
                int(order_id),
            )
            return

        # Fallback direct serial test write
        with self._py_lock:
            if self._py_ser and self._py_ser.is_open:
                idx_map = COLOR_ORDERS.get(color_order or "RGB", [0, 1, 2])
                mapped = arr[:, idx_map]
                payload = mapped.tobytes()
                pkt = struct.pack(">BBBH", 0xAA, 0x55, int(bus_id), len(payload)) + payload
                try:
                    self._py_ser.write(pkt)
                except Exception:
                    pass
                self.latest_preview[int(bus_id)] = arr

    def clear_test_override(self):
        self.test_override = None
        if self._cpp_handle:
            self._dll.oscap_clear_test_override(self._cpp_handle)
            return
        with self._py_lock:
            if self._py_ser and self._py_ser.is_open:
                try:
                    self._py_ser.write(struct.pack(">BBBH", 0xAA, 0x55, CMD_STATE_SYNC, 1) + b"\x00")
                except Exception:
                    pass

    def destroy(self):
        self.disconnect()
        if self._cpp_handle and self._dll:
            self._dll.oscap_destroy(self._cpp_handle)
            self._cpp_handle = None

    # --- Minimal Python Fallback if C++ library is unavailable ---

    def _py_keepalive_loop(self):
        while self._py_worker_running:
            with self._py_lock:
                ser = self._py_ser
                if ser and ser.is_open:
                    try:
                        ser.write(struct.pack(">BBBH", 0xAA, 0x55, CMD_KEEPALIVE, 0))
                    except Exception:
                        pass
            time.sleep(0.5)

    def _py_connect(self, target_port: str) -> bool:
        self._py_disconnect()
        baud = self.config.get("baud_rate", 921600)
        ports = list_candidate_ports() if target_port.upper() == "AUTO" else [target_port]
        for p in ports:
            try:
                ser = serial.Serial(p, baud, timeout=0.05, write_timeout=0.2)
                time.sleep(0.1)
                ser.write(struct.pack(">BBBH", 0xAA, 0x55, CMD_DISCOVERY, 0))
                ser.write(struct.pack(">BBBH", 0xAA, 0x55, CMD_STATE_SYNC, 1) + b"\x00")
                with self._py_lock:
                    self._py_ser = ser
                self._py_worker_running = True
                self._py_thread = threading.Thread(target=self._py_keepalive_loop, daemon=True)
                self._py_thread.start()
                self.config["com_port"] = p
                self.connected = True
                if self.on_connection_changed:
                    self.on_connection_changed(True, p)
                return True
            except Exception:
                continue
        return False

    def _py_disconnect(self):
        self.sync_active = False
        self._py_worker_running = False
        if self._py_thread and self._py_thread.is_alive():
            self._py_thread.join(timeout=1.0)
        with self._py_lock:
            if self._py_ser and self._py_ser.is_open:
                try:
                    self._py_ser.write(struct.pack(">BBBH", 0xAA, 0x55, CMD_STATE_SYNC, 1) + b"\x00")
                    self._py_ser.close()
                except Exception:
                    pass
            self._py_ser = None
        self.connected = False
        if self.on_connection_changed:
            self.on_connection_changed(False, "")

    def _py_start_sync(self) -> bool:
        print(
            "[OSCAP Error] Live screen capture requires the compiled C++ backend "
            "(liboscap_core.so on Linux / oscap_core.dll on Windows).",
            file=sys.stderr,
        )
        if self.dll_load_error:
            print(self.dll_load_error, file=sys.stderr)
        return False

    def _py_stop_sync(self):
        self.sync_active = False
        with self._py_lock:
            if self._py_ser and self._py_ser.is_open:
                try:
                    self._py_ser.write(struct.pack(">BBBH", 0xAA, 0x55, CMD_STATE_SYNC, 1) + b"\x00")
                except Exception:
                    pass
        if self.on_sync_state_changed:
            self.on_sync_state_changed(False)
