import json
import time
import struct
import threading
import serial
import numpy as np
import bettercam

COLOR_ORDERS = {
    "RGB": [0, 1, 2],
    "GRB": [1, 0, 2],
    "BRG": [2, 0, 1],
    "BGR": [2, 1, 0],
    "RBG": [0, 2, 1],
}

DEFAULT_CONFIG = {
    "com_port": "COM10",
    "baud_rate": 921600,
    "target_fps": 60,
    "monitor_idx": 0,          # Hoofdmonitor index in BetterCam
    "brightness": 0.8,
    "smoothing": 0.35,         # 0.0 = instant, 0.85 = heel vloeiend
    "hdr_saturation": 1.35,    # Boost voor HDR-kleuren (1.0 = uit)
    "sample_depth": 0.12,      # 12% van de schermrand uitlezen
    "strips": [
        {
            "name": "Bovenbalk Hoogslaper (Deel 1)",
            "bus_id": 0,
            "start_led": 0,
            "end_led": 19,     # LED 0 t/m 19 (20 secties = 2 meter)
            "color_order": "BRG",
            "reversed": False,
            # Genormaliseerde 2D coördinaten t.o.v. hoofdmonitor (0.0 tot 1.0)
            "x1": 0.0, "y1": 0.05,
            "x2": 1.0, "y2": 0.05
        },
        {
            "name": "Rechterzijde (Deel 2)",
            "bus_id": 0,
            "start_led": 20,
            "end_led": 49,     # LED 20 t/m 49 (30 secties = 3 meter)
            "color_order": "BRG",
            "reversed": False,
            "x1": 0.95, "y1": 0.05,
            "x2": 0.95, "y2": 0.95
        }
    ]
}


def load_config(path="oscap_config.json"):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        save_config(DEFAULT_CONFIG, path)
        return DEFAULT_CONFIG


def save_config(cfg, path="oscap_config.json"):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(cfg, f, indent=2)


def boost_saturation(rgb: np.ndarray, factor: float) -> np.ndarray:
    """Eenvoudige en razendsnelle HDR saturatie-boost in NumPy."""
    if factor == 1.0:
        return rgb
    gray = rgb.mean(axis=-1, keepdims=True)
    boosted = gray + (rgb - gray) * factor
    return np.clip(boosted, 0, 255)


class OscapEngine:
    def __init__(self, config: dict):
        self.config = config
        self.running = False
        self.thread = None
        self.prev_bus_colors = {}
        self.latest_preview = {}  # Voor live feedback in de GUI

    def build_packet(self, bus_id: int, rgb_array: np.ndarray) -> bytes:
        raw_bytes = np.clip(rgb_array, 0, 255).astype(np.uint8).tobytes()
        header = struct.pack(">BBBH", 0xAA, 0x55, bus_id, len(raw_bytes))
        return header + raw_bytes

    def sample_line(self, frame: np.ndarray, strip: dict) -> np.ndarray:
        """Sampelt een lijn (x1,y1)->(x2,y2) op het scherm voor het opgegeven adresbereik."""
        h, w, _ = frame.shape
        count = abs(strip["end_led"] - strip["start_led"]) + 1
        if count <= 0:
            return np.zeros((0, 3))

        # Bereken middelpunt van elk LED-segment langs de 2D-lijn
        t = np.linspace(0.0, 1.0, count)
        if strip.get("reversed", False):
            t = t[::-1]

        xs = np.clip((strip["x1"] + t * (strip["x2"] - strip["x1"])) * (w - 1), 0, w - 1).astype(int)
        ys = np.clip((strip["y1"] + t * (strip["y2"] - strip["y1"])) * (h - 1), 0, h - 1).astype(int)

        # Neem een sample-blokje rond elk punt op basis van sample_depth
        rx = max(1, int(w * self.config.get("sample_depth", 0.12) * 0.5))
        ry = max(1, int(h * self.config.get("sample_depth", 0.12) * 0.5))

        colors = np.zeros((count, 3), dtype=np.float32)
        for i in range(count):
            x0, x1 = max(0, xs[i] - rx), min(w, xs[i] + rx + 1)
            y0, y1 = max(0, ys[i] - ry), min(h, ys[i] + ry + 1)
            colors[i] = frame[y0:y1, x0:x1].mean(axis=(0, 1))

        return colors

    def start(self):
        if self.running:
            return
        self.running = True
        self.thread = threading.Thread(target=self._run_loop, daemon=True)
        self.thread.start()

    def stop(self):
        self.running = False
        if self.thread:
            self.thread.join(timeout=2)

    def _run_loop(self):
        ser = None
        camera = None
        try:
            ser = serial.Serial(self.config["com_port"], self.config["baud_rate"], timeout=1)
            time.sleep(2)
            camera = bettercam.create(output_idx=self.config.get("monitor_idx", 0), output_color="RGB")
            camera.start(target_fps=self.config.get("target_fps", 60))

            while self.running:
                frame = camera.get_latest_frame()
                if frame is None:
                    time.sleep(0.002)
                    continue

                # Bepaal benodigde lengte per bus
                bus_buffers = {}
                bus_orders = {}

                for strip in self.config["strips"]:
                    b_id = strip["bus_id"]
                    max_idx = max(strip["start_led"], strip["end_led"]) + 1
                    if b_id not in bus_buffers or len(bus_buffers[b_id]) < max_idx:
                        old = bus_buffers.get(b_id, np.zeros((0, 3), dtype=np.float32))
                        new_buf = np.zeros((max_idx, 3), dtype=np.float32)
                        new_buf[:len(old)] = old
                        bus_buffers[b_id] = new_buf

                    sampled = self.sample_line(frame, strip)
                    start = min(strip["start_led"], strip["end_led"])
                    bus_buffers[b_id][start:start + len(sampled)] = sampled
                    bus_orders[b_id] = strip.get("color_order", "RGB")

                alpha = 1.0 - np.clip(self.config.get("smoothing", 0.35), 0.0, 0.95)
                sat = self.config.get("hdr_saturation", 1.35)
                bright = self.config.get("brightness", 0.8)

                for b_id, target_rgb in bus_buffers.items():
                    # HDR saturatie & helderheid
                    processed = boost_saturation(target_rgb, sat) * bright

                    # EMA Smoothing
                    prev = self.prev_bus_colors.get(b_id)
                    if prev is not None and prev.shape == processed.shape:
                        processed = prev + alpha * (processed - prev)
                    self.prev_bus_colors[b_id] = processed.copy()
                    self.latest_preview[b_id] = processed.astype(np.uint8)

                    # Kleurvolgorde mappen (bijv. BRG voor jouw Eurodomest strip)
                    order_idx = COLOR_ORDERS.get(bus_orders.get(b_id, "RGB"), [0, 1, 2])
                    ordered_rgb = processed[:, order_idx]

                    ser.write(self.build_packet(b_id, ordered_rgb))

        except Exception as e:
            print(f"[OSCAP Engine Error] {e}")
        finally:
            if ser and ser.is_open:
                for b_id in self.prev_bus_colors:
                    zeros = np.zeros_like(self.prev_bus_colors[b_id])
                    ser.write(self.build_packet(b_id, zeros))
                ser.close()
            if camera:
                camera.stop()