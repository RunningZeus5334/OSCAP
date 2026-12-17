import argparse
import math
import os
import sys


def _sanitize_linux_snap_env():
    """
    When launched inside Ubuntu's VS Code Snap terminal, Snap injects /snap/... into
    LD_LIBRARY_PATH / GTK_PATH / GIO_MODULE_DIR, causing ctypes.CDLL('liboscap_core.so')
    to fail against Snap's older bundled glibc/libstdc++/libglib and drop to Python Fallback.
    Re-exec once with cleaned system paths before loading Tk or ctypes.
    """
    if not sys.platform.startswith("linux") or os.environ.get("OSCAP_SNAP_CLEANED") == "1":
        return

    snap_polluted = False
    snap_vars = (
        "GTK_PATH",
        "GIO_MODULE_DIR",
        "GIO_EXTRA_MODULES",
        "GTK_EXE_PREFIX",
        "GDK_PIXBUF_MODULE_FILE",
        "GDK_PIXBUF_MODULEDIR",
        "LOCPATH",
    )
    for var in snap_vars:
        if "/snap/" in os.environ.get(var, ""):
            os.environ.pop(var, None)
            snap_polluted = True

    ld_path = os.environ.get("LD_LIBRARY_PATH", "")
    if "/snap/" in ld_path:
        clean_parts = [p for p in ld_path.split(":") if p and "/snap/" not in p]
        if clean_parts:
            os.environ["LD_LIBRARY_PATH"] = ":".join(clean_parts)
        else:
            os.environ.pop("LD_LIBRARY_PATH", None)
        snap_polluted = True

    if snap_polluted:
        os.environ["OSCAP_SNAP_CLEANED"] = "1"
        os.execv(sys.executable, [sys.executable] + sys.argv)


_sanitize_linux_snap_env()

import tkinter as tk
from tkinter import messagebox, ttk
import numpy as np
from engine import (
    COLOR_ORDERS,
    DEFAULT_CONFIG,
    OscapEngine,
    list_candidate_ports,
    load_config,
    save_config,
    start_background_daemon,
    stop_background_daemon,
)

# --- OSCAP Obsidian Studio Palette ---
BG_ROOT = "#0B0F17"
BG_CARD = "#111827"
BG_ELEVATED = "#1E293B"
BG_INPUT = "#0F172A"
BORDER_SUBTLE = "#1E293B"
BORDER_ACTIVE = "#38BDF8"

ACCENT_CYAN = "#38BDF8"
ACCENT_INDIGO = "#6366F1"
ACCENT_PURPLE = "#8B5CF6"
ACCENT_GREEN = "#10B981"
ACCENT_AMBER = "#F59E0B"
ACCENT_RED = "#EF4444"

TEXT_PRIMARY = "#F8FAFC"
TEXT_SECONDARY = "#94A3B8"
TEXT_MUTED = "#64748B"


class FlatButton(tk.Button):
    """Modern flat button with smooth hover transitions."""

    def __init__(self, parent, bg="#1E293B", hover_bg="#334155", fg=TEXT_PRIMARY, **kwargs):
        self._bg = bg
        self._hover_bg = hover_bg
        super().__init__(
            parent,
            bg=bg,
            fg=fg,
            activebackground=hover_bg,
            activeforeground=fg,
            relief=tk.FLAT,
            bd=0,
            cursor="hand2",
            **kwargs,
        )
        self.bind("<Enter>", lambda _e: self.config(bg=self._hover_bg) if self["state"] != tk.DISABLED else None)
        self.bind("<Leave>", lambda _e: self.config(bg=self._bg) if self["state"] != tk.DISABLED else None)

    def set_colors(self, bg: str, hover_bg: str):
        self._bg = bg
        self._hover_bg = hover_bg
        self.config(bg=bg, activebackground=hover_bg)


class ModernSlider(tk.Frame):
    """Sleek custom canvas slider with live formatted value badge."""

    def __init__(
        self,
        parent,
        label: str,
        from_: float,
        to: float,
        resolution: float,
        initial: float,
        fmt_func=None,
        on_change=None,
        accent: str = ACCENT_CYAN,
        bg: str = BG_CARD,
    ):
        super().__init__(parent, bg=bg)
        self.from_ = float(from_)
        self.to = float(to)
        self.resolution = float(resolution)
        self.value = float(initial)
        self.fmt_func = fmt_func or (lambda v: f"{v:.2f}")
        self.on_change = on_change
        self.accent = accent
        self.bg = bg

        top_row = tk.Frame(self, bg=bg)
        top_row.pack(fill=tk.X)

        tk.Label(
            top_row, text=label, fg=TEXT_SECONDARY, bg=bg, font=("Segoe UI", 9, "bold")
        ).pack(side=tk.LEFT)

        self.val_lbl = tk.Label(
            top_row,
            text=self.fmt_func(self.value),
            fg=accent,
            bg=BG_INPUT,
            padx=6,
            pady=1,
            font=("Consolas", 8, "bold"),
        )
        self.val_lbl.pack(side=tk.RIGHT)

        self.track = tk.Canvas(
            self, height=22, bg=bg, highlightthickness=0, cursor="hand2"
        )
        self.track.pack(fill=tk.X, pady=(2, 0))
        self.track.bind("<Configure>", lambda _e: self._draw())
        self.track.bind("<Button-1>", self._on_pointer)
        self.track.bind("<B1-Motion>", self._on_pointer)

    def set(self, val: float):
        self.value = max(self.from_, min(self.to, float(val)))
        self.val_lbl.config(text=self.fmt_func(self.value))
        self._draw()

    def _on_pointer(self, event):
        w = max(1, self.track.winfo_width())
        pad = 9
        usable = max(1, w - 2 * pad)
        ratio = max(0.0, min(1.0, (event.x - pad) / usable))
        raw = self.from_ + ratio * (self.to - self.from_)
        steps = round((raw - self.from_) / self.resolution)
        snapped = round(self.from_ + steps * self.resolution, 4)
        snapped = max(self.from_, min(self.to, snapped))
        if abs(snapped - self.value) > 1e-6:
            self.value = snapped
            self.val_lbl.config(text=self.fmt_func(self.value))
            self._draw()
            if self.on_change:
                self.on_change(self.value)

    def _draw(self):
        self.track.delete("all")
        w = self.track.winfo_width()
        if w <= 10:
            return
        cy = 11
        pad = 9
        usable = w - 2 * pad
        ratio = (self.value - self.from_) / max(1e-6, (self.to - self.from_))
        kx = pad + ratio * usable

        # Inactive rail
        self.track.create_line(pad, cy, w - pad, cy, fill="#1E293B", width=4, capstyle=tk.ROUND)
        # Active rail
        self.track.create_line(pad, cy, kx, cy, fill=self.accent, width=4, capstyle=tk.ROUND)
        # Thumb halo & core
        self.track.create_oval(kx - 7, cy - 7, kx + 7, cy + 7, fill="#0F172A", outline=self.accent, width=2)
        self.track.create_oval(kx - 3, cy - 3, kx + 3, cy + 3, fill=TEXT_PRIMARY, outline="")


class ColorOrderWizard(tk.Toplevel):
    """Modern 3-step interactive color order auto-detection wizard."""

    STEPS = [
        ("Channel 1 of 3", np.array([255.0, 0.0, 0.0])),
        ("Channel 2 of 3", np.array([0.0, 255.0, 0.0])),
        ("Channel 3 of 3", np.array([0.0, 0.0, 255.0])),
    ]

    def __init__(self, parent, engine: OscapEngine, strip: dict, on_detected):
        super().__init__(parent)
        self.title("OSCAP — Color Order Auto-Detection")
        self.geometry("450x270")
        self.configure(bg=BG_ROOT)
        self.resizable(False, False)
        self.transient(parent)
        self.grab_set()

        self.engine = engine
        self.strip = strip
        self.on_detected = on_detected
        self.step_idx = 0
        self.observed_channels = []

        self.bus_id = strip["bus_id"]
        self.total_leds = max(strip["start_led"], strip["end_led"]) + 1

        card = tk.Frame(self, bg=BG_CARD, highlightbackground=BORDER_SUBTLE, highlightthickness=1, padx=20, pady=18)
        card.pack(fill=tk.BOTH, expand=True, padx=14, pady=14)

        self.step_label = tk.Label(
            card, text="", fg=ACCENT_CYAN, bg=BG_CARD, font=("Consolas", 9, "bold")
        )
        self.step_label.pack(pady=(0, 6))

        tk.Label(
            card,
            text="Look at your physical LED strip.\nWhich color is glowing right now?",
            fg=TEXT_PRIMARY,
            bg=BG_CARD,
            font=("Segoe UI", 12, "bold"),
            justify="center",
        ).pack(pady=(4, 18))

        btn_frame = tk.Frame(card, bg=BG_CARD)
        btn_frame.pack(pady=4)

        FlatButton(
            btn_frame,
            text="RED",
            bg="#DC2626",
            hover_bg="#EF4444",
            width=10,
            height=2,
            font=("Segoe UI", 10, "bold"),
            command=lambda: self._record_answer("R"),
        ).pack(side=tk.LEFT, padx=8)

        FlatButton(
            btn_frame,
            text="GREEN",
            bg="#059669",
            hover_bg="#10B981",
            width=10,
            height=2,
            font=("Segoe UI", 10, "bold"),
            command=lambda: self._record_answer("G"),
        ).pack(side=tk.LEFT, padx=8)

        FlatButton(
            btn_frame,
            text="BLUE",
            bg="#2563EB",
            hover_bg="#3B82F6",
            width=10,
            height=2,
            font=("Segoe UI", 10, "bold"),
            command=lambda: self._record_answer("B"),
        ).pack(side=tk.LEFT, padx=8)

        FlatButton(
            card,
            text="Cancel",
            bg=BG_ELEVATED,
            hover_bg="#334155",
            fg=TEXT_SECONDARY,
            padx=14,
            pady=4,
            font=("Segoe UI", 9),
            command=self._close,
        ).pack(pady=(18, 0))

        self.protocol("WM_DELETE_WINDOW", self._close)
        self._apply_step()

    def _apply_step(self):
        title, raw_rgb = self.STEPS[self.step_idx]
        self.step_label.config(text=f"STEP {self.step_idx + 1} / 3  •  {title.upper()}")
        frame = np.tile(raw_rgb, (self.total_leds, 1))
        self.engine.set_test_override(self.bus_id, frame, raw=True, color_order="RGB")

    def _record_answer(self, color_char: str):
        self.observed_channels.append(color_char)
        self.step_idx += 1

        if self.step_idx < 3:
            self._apply_step()
            return

        detected_order = "".join(self.observed_channels)
        if detected_order not in COLOR_ORDERS:
            messagebox.showwarning(
                "Invalid Selection",
                f"You selected '{detected_order}'. Each primary color (Red, Green, Blue) "
                "must appear once. Restarting test.",
                parent=self,
            )
            self.step_idx = 0
            self.observed_channels.clear()
            self._apply_step()
            return

        self.on_detected(detected_order)
        self._close()

    def _close(self):
        self.engine.clear_test_override()
        self.destroy()


class ColorCalibrationWizard(tk.Toplevel):
    """7-step decoupled color calibration studio."""

    SWATCHES = [
        {
            "name": "1. Pure White Reference (White Balance)",
            "desc": "Match RGB gains until the strip produces crisp, neutral pure white.",
            "rgb": (255, 255, 255),
            "hex": "#ffffff",
            "controls": [
                ("Red Gain", "gain_r", 0.30, 1.00, 0.02, lambda v: f"{v:.2f}"),
                ("Green Gain", "gain_g", 0.30, 1.00, 0.02, lambda v: f"{v:.2f}"),
                ("Blue Gain", "gain_b", 0.30, 1.00, 0.02, lambda v: f"{v:.2f}"),
            ],
        },
        {
            "name": "2. 50% Neutral Gray (Midtone Gamma)",
            "desc": "Balance midtone gamma so neutral gray shows zero green or magenta cast.",
            "rgb": (128, 128, 128),
            "hex": "#808080",
            "controls": [
                ("Red Gamma", "gamma_r", 0.60, 2.20, 0.02, lambda v: f"{v:.2f}"),
                ("Green Gamma", "gamma_g", 0.60, 2.20, 0.02, lambda v: f"{v:.2f}"),
                ("Blue Gamma", "gamma_b", 0.60, 2.20, 0.02, lambda v: f"{v:.2f}"),
            ],
        },
        {
            "name": "3. Pure Yellow Reference (Selective Hue)",
            "desc": "Shift warm hues if yellow leans lime-green (White & Gray remain locked).",
            "rgb": (255, 255, 0),
            "hex": "#ffff00",
            "controls": [
                ("Warm Hue Shift", "hue_shift_warm", -25.0, 25.0, 0.5, lambda v: f"{v:+.1f}°"),
            ],
        },
        {
            "name": "4. Warm Orange Reference (Selective Hue)",
            "desc": "Fine-tune warm hue shift so orange looks rich without turning yellow.",
            "rgb": (255, 110, 0),
            "hex": "#ff6e00",
            "controls": [
                ("Warm Hue Shift", "hue_shift_warm", -25.0, 25.0, 0.5, lambda v: f"{v:+.1f}°"),
            ],
        },
        {
            "name": "5. Sky Cyan Reference (Selective Hue)",
            "desc": "Shift cyan toward sky blue if water/sky tones look overly green.",
            "rgb": (0, 210, 255),
            "hex": "#00d2ff",
            "controls": [
                ("Cyan Hue Shift", "hue_shift_cyan", -25.0, 25.0, 0.5, lambda v: f"{v:+.1f}°"),
            ],
        },
        {
            "name": "6. Vivid Purple Reference (Selective Hue)",
            "desc": "Shift violet toward magenta if blue overpowers red in purple tones.",
            "rgb": (165, 0, 255),
            "hex": "#a500ff",
            "controls": [
                ("Purple Hue Shift", "hue_shift_purple", -25.0, 25.0, 0.5, lambda v: f"{v:+.1f}°"),
            ],
        },
        {
            "name": "7. Dark Shadow Cutoff (Black Deadzone)",
            "desc": "Raise cutoff so near-black scenes turn cleanly off with zero dim glow.",
            "rgb": (10, 10, 10),
            "hex": "#0a0a0a",
            "controls": [
                ("Black Cutoff", "black_cutoff", 0.0, 25.0, 0.5, lambda v: f"{v:.1f}"),
            ],
        },
    ]

    def __init__(self, parent, engine: OscapEngine, config: dict, strip: dict, on_saved):
        super().__init__(parent)
        self.title("OSCAP — 7-Step Color Calibration Studio")
        self.geometry("540x480")
        self.configure(bg=BG_ROOT)
        self.resizable(False, False)
        self.transient(parent)
        self.grab_set()

        self.engine = engine
        self.config = config
        self.strip = strip
        self.on_saved = on_saved
        self.swatch_idx = 0

        self.bus_id = strip["bus_id"]
        self.total_leds = max(strip["start_led"], strip["end_led"]) + 1
        self.color_order = strip.get("color_order", "RGB")

        card = tk.Frame(self, bg=BG_CARD, highlightbackground=BORDER_SUBTLE, highlightthickness=1, padx=22, pady=18)
        card.pack(fill=tk.BOTH, expand=True, padx=14, pady=14)

        self.step_pill = tk.Label(
            card, text="", fg=ACCENT_PURPLE, bg=BG_INPUT, padx=10, pady=2, font=("Consolas", 8, "bold")
        )
        self.step_pill.pack()

        self.title_lbl = tk.Label(
            card, text="", fg=TEXT_PRIMARY, bg=BG_CARD, font=("Segoe UI", 12, "bold")
        )
        self.title_lbl.pack(pady=(8, 2))

        self.desc_lbl = tk.Label(
            card, text="", fg=TEXT_SECONDARY, bg=BG_CARD, font=("Segoe UI", 9), wraplength=460
        )
        self.desc_lbl.pack(pady=(0, 12))

        self.swatch_box = tk.Frame(
            card, width=300, height=84, bg="#ffffff", highlightbackground="#475569", highlightthickness=2
        )
        self.swatch_box.pack(pady=4)
        self.swatch_box.pack_propagate(False)

        self.swatch_hex_lbl = tk.Label(
            self.swatch_box, text="", font=("Consolas", 9, "bold")
        )
        self.swatch_hex_lbl.pack(side=tk.BOTTOM, anchor="e", padx=6, pady=4)

        self.sliders_container = tk.Frame(card, bg=BG_CARD, pady=10)
        self.sliders_container.pack(fill=tk.X)

        nav_frame = tk.Frame(card, bg=BG_CARD)
        nav_frame.pack(side=tk.BOTTOM, fill=tk.X, pady=(8, 0))

        self.prev_btn = FlatButton(
            nav_frame, text="◀ Previous", width=11, pady=5, bg=BG_ELEVATED, hover_bg="#334155",
            font=("Segoe UI", 9, "bold"), command=self._prev_swatch
        )
        self.prev_btn.pack(side=tk.LEFT)

        FlatButton(
            nav_frame, text="Reset Defaults", width=13, pady=5, bg=BG_ELEVATED, hover_bg="#334155",
            fg=TEXT_SECONDARY, font=("Segoe UI", 9), command=self._reset_defaults
        ).pack(side=tk.LEFT, padx=8)

        self.next_btn = FlatButton(
            nav_frame,
            text="Next ▶",
            width=14,
            pady=5,
            bg=ACCENT_INDIGO,
            hover_bg="#818CF8",
            font=("Segoe UI", 9, "bold"),
            command=self._next_swatch,
        )
        self.next_btn.pack(side=tk.RIGHT)

        self.protocol("WM_DELETE_WINDOW", self._close)
        self._render_swatch()

    def _render_swatch(self):
        swatch = self.SWATCHES[self.swatch_idx]
        r, g, b = swatch["rgb"]
        self.step_pill.config(text=f"CALIBRATION STEP {self.swatch_idx + 1} OF {len(self.SWATCHES)}")
        self.title_lbl.config(text=swatch["name"])
        self.desc_lbl.config(text=swatch["desc"])
        self.swatch_box.config(bg=swatch["hex"])

        lum = 0.299 * r + 0.587 * g + 0.114 * b
        self.swatch_hex_lbl.config(
            text=f"RGB({r}, {g}, {b})",
            bg=swatch["hex"],
            fg="#0F172A" if lum > 140 else "#F8FAFC",
        )

        self.prev_btn.config(state=tk.NORMAL if self.swatch_idx > 0 else tk.DISABLED)
        if self.swatch_idx == len(self.SWATCHES) - 1:
            self.next_btn.config(text="✔ Save & Finish")
            self.next_btn.set_colors("#059669", ACCENT_GREEN)
        else:
            self.next_btn.config(text="Next ▶")
            self.next_btn.set_colors(ACCENT_INDIGO, "#818CF8")

        for w in self.sliders_container.winfo_children():
            w.destroy()

        cal = self.config["color_calibration"]
        for label, key, frm, to, res, fmt in swatch["controls"]:
            slider = ModernSlider(
                self.sliders_container,
                label=label,
                from_=frm,
                to=to,
                resolution=res,
                initial=cal.get(key, 1.0),
                fmt_func=fmt,
                accent=ACCENT_PURPLE,
                bg=BG_CARD,
                on_change=lambda val, k=key: self._on_slider_change(k, val),
            )
            slider.pack(fill=tk.X, pady=4)

        self._push_live_test_color()

    def _on_slider_change(self, key: str, value: float):
        self.config["color_calibration"][key] = round(value, 3)
        self._push_live_test_color()

    def _push_live_test_color(self):
        rgb = np.array(self.SWATCHES[self.swatch_idx]["rgb"], dtype=np.float32)
        frame = np.tile(rgb, (self.total_leds, 1))
        self.engine.set_test_override(
            self.bus_id, frame, raw=False, color_order=self.color_order
        )

    def _reset_defaults(self):
        self.config["color_calibration"] = DEFAULT_CONFIG["color_calibration"].copy()
        self._render_swatch()

    def _prev_swatch(self):
        if self.swatch_idx > 0:
            self.swatch_idx -= 1
            self._render_swatch()

    def _next_swatch(self):
        if self.swatch_idx < len(self.SWATCHES) - 1:
            self.swatch_idx += 1
            self._render_swatch()
        else:
            self.on_saved()
            self._close()

    def _close(self):
        self.engine.clear_test_override()
        self.destroy()


class OscapVisualizerApp:
    def __init__(self, root: tk.Tk, debug: bool = False):
        self.root = root
        self.debug = debug
        self.root.title("OSCAP Studio — 2D Spatial Mapper & Native Capture Engine (v0.55)")
        self.root.geometry("1220x805")
        self.root.minsize(1160, 760)
        self.root.configure(bg=BG_ROOT)

        self.config = load_config()
        self.engine = OscapEngine(self.config, debug=debug)
        self.engine.on_sync_state_changed = self._handle_engine_sync_changed
        self.engine.on_connection_changed = self._handle_engine_conn_changed

        self.selected_idx = 0
        self.dragging = None  # (strip_idx, "p1" | "p2")

        # 2D Spatial Canvas Geometry
        self.canvas_w = 740
        self.canvas_h = 435
        self.mon_x0, self.mon_y0 = 125, 68
        self.mon_x1, self.mon_y1 = 615, 344

        self._configure_ttk_theme()
        self._build_ui()
        self._refresh_strip_list()
        self._load_strip_to_form()
        self._redraw_canvas()

        self._update_preview_loop()
        self.root.after(180, self._auto_connect_startup)

    def _configure_ttk_theme(self):
        style = ttk.Style()
        style.theme_use("clam")
        style.configure(
            "Dark.TCombobox",
            fieldbackground=BG_INPUT,
            background=BG_ELEVATED,
            foreground=TEXT_PRIMARY,
            arrowcolor=ACCENT_CYAN,
            bordercolor=BORDER_SUBTLE,
            lightcolor=BG_INPUT,
            darkcolor=BG_INPUT,
        )
        style.map(
            "Dark.TCombobox",
            fieldbackground=[("readonly", BG_INPUT)],
            selectbackground=[("readonly", BG_INPUT)],
            selectforeground=[("readonly", TEXT_PRIMARY)],
        )

    def _make_card(self, parent, title: str = "", subtitle: str = "", **pack_kwargs):
        outer = tk.Frame(
            parent,
            bg=BG_CARD,
            highlightbackground=BORDER_SUBTLE,
            highlightthickness=1,
            padx=14,
            pady=12,
        )
        outer.pack(**pack_kwargs)

        if title:
            hdr = tk.Frame(outer, bg=BG_CARD)
            hdr.pack(fill=tk.X, pady=(0, 8))
            tk.Label(
                hdr, text=title, fg=TEXT_PRIMARY, bg=BG_CARD, font=("Segoe UI", 10, "bold")
            ).pack(side=tk.LEFT)
            if subtitle:
                tk.Label(
                    hdr, text=subtitle, fg=TEXT_MUTED, bg=BG_CARD, font=("Segoe UI", 8)
                ).pack(side=tk.RIGHT)
        return outer

    def _build_ui(self):
        # ================= TOP STUDIO HEADER BAR =================
        topbar = tk.Frame(
            self.root,
            bg=BG_CARD,
            height=58,
            highlightbackground=BORDER_SUBTLE,
            highlightthickness=1,
            padx=16,
        )
        topbar.pack(fill=tk.X, side=tk.TOP)
        topbar.pack_propagate(False)

        # Brand Badge + Title
        brand_frame = tk.Frame(topbar, bg=BG_CARD)
        brand_frame.pack(side=tk.LEFT, pady=10)

        logo_cv = tk.Canvas(brand_frame, width=30, height=30, bg=BG_CARD, highlightthickness=0)
        logo_cv.pack(side=tk.LEFT, padx=(0, 10))
        logo_cv.create_rectangle(3, 6, 27, 22, outline=ACCENT_CYAN, width=2, fill="#0F172A")
        logo_cv.create_line(6, 3, 24, 3, fill=ACCENT_INDIGO, width=2)
        logo_cv.create_line(11, 25, 19, 25, fill=TEXT_MUTED, width=2)

        tk.Label(
            brand_frame, text="OSCAP", fg=TEXT_PRIMARY, bg=BG_CARD, font=("Segoe UI", 13, "bold")
        ).pack(side=tk.LEFT)
        tk.Label(
            brand_frame, text=" STUDIO", fg=ACCENT_CYAN, bg=BG_CARD, font=("Segoe UI", 13, "bold")
        ).pack(side=tk.LEFT)

        is_cpp = "C++" in self.engine.backend_name
        self.engine_pill = tk.Label(
            brand_frame,
            text=f"  ⚡ {self.engine.backend_name}  ",
            fg=ACCENT_GREEN if is_cpp else ACCENT_AMBER,
            bg=BG_INPUT,
            font=("Consolas", 8, "bold"),
            pady=3,
        )
        self.engine_pill.pack(side=tk.LEFT, padx=(12, 0))

        # Right Header Controls: Connection + Port + Start/Stop
        ctrl_bar = tk.Frame(topbar, bg=BG_CARD)
        ctrl_bar.pack(side=tk.RIGHT, pady=10)

        self.status_pill = tk.Label(
            ctrl_bar,
            text="  ● Searching Controller...  ",
            fg=ACCENT_AMBER,
            bg=BG_INPUT,
            font=("Segoe UI", 9, "bold"),
            pady=4,
        )
        self.status_pill.pack(side=tk.LEFT, padx=(0, 12))

        tk.Label(ctrl_bar, text="Port:", fg=TEXT_SECONDARY, bg=BG_CARD, font=("Segoe UI", 9)).pack(
            side=tk.LEFT, padx=(0, 4)
        )
        self.com_var = tk.StringVar(value=self.config.get("com_port", "AUTO"))
        self.port_combo = ttk.Combobox(
            ctrl_bar,
            textvariable=self.com_var,
            values=["AUTO"] + list_candidate_ports(),
            width=8,
            style="Dark.TCombobox",
        )
        self.port_combo.pack(side=tk.LEFT, padx=(0, 6))

        FlatButton(
            ctrl_bar,
            text="Scan",
            bg=BG_ELEVATED,
            hover_bg="#334155",
            padx=10,
            pady=4,
            font=("Segoe UI", 8, "bold"),
            command=self._auto_detect_port,
        ).pack(side=tk.LEFT, padx=(0, 10))

        self.start_btn = FlatButton(
            ctrl_bar,
            text="▶  Start Live Sync",
            bg="#059669",
            hover_bg=ACCENT_GREEN,
            padx=16,
            pady=5,
            font=("Segoe UI", 9, "bold"),
            command=self._toggle_engine,
        )
        self.start_btn.pack(side=tk.LEFT)

        FlatButton(
            ctrl_bar,
            text="⬇  Background Tray",
            bg=BG_ELEVATED,
            hover_bg="#334155",
            fg=ACCENT_CYAN,
            padx=12,
            pady=5,
            font=("Segoe UI", 8, "bold"),
            command=self._switch_to_background_service,
        ).pack(side=tk.LEFT, padx=(8, 0))


        # ================= MAIN BODY CONTAINER =================
        body = tk.Frame(self.root, bg=BG_ROOT)
        body.pack(fill=tk.BOTH, expand=True, padx=14, pady=12)

        # LEFT COLUMN: 2D Spatial Mapper + Telemetry + Sliders
        left_col = tk.Frame(body, bg=BG_ROOT)
        left_col.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=(0, 12))

        mapper_card = self._make_card(
            left_col,
            title="2D Spatial Zone Mapper",
            subtitle="Drag Green (Start) or Red (End) nodes • Click strip to inspect",
            fill=tk.X,
        )

        self.canvas = tk.Canvas(
            mapper_card,
            width=self.canvas_w,
            height=self.canvas_h,
            bg="#080C14",
            highlightthickness=1,
            highlightbackground="#1E293B",
        )
        self.canvas.pack(fill=tk.X)
        self.canvas.bind("<Button-1>", self._on_canvas_click)
        self.canvas.bind("<B1-Motion>", self._on_canvas_drag)
        self.canvas.bind("<ButtonRelease-1>", self._on_canvas_release)

        # Sleek Telemetry Strip below Canvas
        telem_bar = tk.Frame(mapper_card, bg=BG_INPUT, pady=6, padx=10)
        telem_bar.pack(fill=tk.X, pady=(8, 0))

        self.fps_lbl = tk.Label(
            telem_bar,
            text=f"FPS: 0.0 / {self.config.get('target_fps', 165)} (Idle)",
            fg=TEXT_SECONDARY,
            bg=BG_INPUT,
            font=("Consolas", 9, "bold"),
        )
        self.fps_lbl.pack(side=tk.LEFT)

        self.hw_lbl = tk.Label(
            telem_bar,
            text="CPU: 0.00%  |  RAM: 0.0 MB  |  Frame: 0.00 ms  |  USB: 0.0 KB/s",
            fg=ACCENT_CYAN,
            bg=BG_INPUT,
            font=("Consolas", 9),
        )
        self.hw_lbl.pack(side=tk.RIGHT)

        # Engine Tuning Card (2x2 Sliders + FPS Presets)
        tuning_card = self._make_card(
            left_col,
            title="Live Sampling & Tone-Mapping",
            subtitle="Real-time zero-latency updates",
            fill=tk.BOTH,
            expand=True,
            pady=(10, 0),
        )

        sliders_grid = tk.Frame(tuning_card, bg=BG_CARD)
        sliders_grid.pack(fill=tk.X)
        sliders_grid.columnconfigure(0, weight=1)
        sliders_grid.columnconfigure(1, weight=1)

        s_bright = ModernSlider(
            sliders_grid,
            "Master Brightness",
            0.05,
            1.0,
            0.05,
            self.config["brightness"],
            fmt_func=lambda v: f"{int(round(v * 100))}%",
            accent=ACCENT_CYAN,
            on_change=lambda v: self._on_tuning_change("brightness", v),
        )
        s_bright.grid(row=0, column=0, sticky="ew", padx=(0, 14), pady=(0, 8))

        s_smooth = ModernSlider(
            sliders_grid,
            "EMA Smoothing",
            0.0,
            1.0,
            0.05,
            self.config["smoothing"],
            fmt_func=lambda v: "Instant" if v <= 0.01 else f"{int(round(v * 100))}%",
            accent=ACCENT_INDIGO,
            on_change=lambda v: self._on_tuning_change("smoothing", v),
        )
        s_smooth.grid(row=0, column=1, sticky="ew", padx=(14, 0), pady=(0, 8))

        s_sat = ModernSlider(
            sliders_grid,
            "HDR Saturation Boost",
            1.0,
            2.2,
            0.05,
            self.config["hdr_saturation"],
            fmt_func=lambda v: f"{v:.2f}×",
            accent=ACCENT_PURPLE,
            on_change=lambda v: self._on_tuning_change("hdr_saturation", v),
        )
        s_sat.grid(row=1, column=0, sticky="ew", padx=(0, 14))

        s_depth = ModernSlider(
            sliders_grid,
            "Edge Sample Depth",
            0.02,
            0.35,
            0.01,
            self.config["sample_depth"],
            fmt_func=lambda v: f"{int(round(v * 100))}%",
            accent=ACCENT_AMBER,
            on_change=lambda v: self._on_tuning_change("sample_depth", v, redraw=True),
        )
        s_depth.grid(row=1, column=1, sticky="ew", padx=(14, 0))

        # FPS Lock Bar with Quick Presets
        fps_row = tk.Frame(tuning_card, bg=BG_CARD)
        fps_row.pack(fill=tk.X, pady=(12, 0))

        tk.Label(
            fps_row, text="Target FPS Lock:", fg=TEXT_SECONDARY, bg=BG_CARD, font=("Segoe UI", 9, "bold")
        ).pack(side=tk.LEFT, padx=(0, 8))

        self.fps_var = tk.StringVar(value=str(self.config.get("target_fps", 165)))
        fps_spin = tk.Spinbox(
            fps_row,
            from_=1,
            to=360,
            textvariable=self.fps_var,
            width=6,
            bg=BG_INPUT,
            fg=TEXT_PRIMARY,
            insertbackground=TEXT_PRIMARY,
            buttonbackground=BG_ELEVATED,
            relief=tk.FLAT,
            font=("Consolas", 9, "bold"),
            command=self._apply_fps_lock,
        )
        fps_spin.pack(side=tk.LEFT)
        fps_spin.bind("<Return>", lambda _e: self._apply_fps_lock())
        fps_spin.bind("<FocusOut>", lambda _e: self._apply_fps_lock())

        FlatButton(
            fps_row,
            text="Set",
            bg=BG_ELEVATED,
            hover_bg="#334155",
            padx=8,
            pady=2,
            font=("Segoe UI", 8, "bold"),
            command=self._apply_fps_lock,
        ).pack(side=tk.LEFT, padx=(4, 14))

        tk.Label(fps_row, text="Presets:", fg=TEXT_MUTED, bg=BG_CARD, font=("Segoe UI", 8)).pack(
            side=tk.LEFT, padx=(0, 6)
        )
        for preset in (30, 60, 120, 144, 165, 240):
            FlatButton(
                fps_row,
                text=f"{preset}",
                bg=BG_INPUT,
                hover_bg=BG_ELEVATED,
                fg=ACCENT_CYAN,
                padx=8,
                pady=2,
                font=("Consolas", 8, "bold"),
                command=lambda p=preset: self._set_fps_preset(p),
            ).pack(side=tk.LEFT, padx=2)

        # ================= RIGHT SIDEBAR: ZONES & INSPECTOR =================
        right_col = tk.Frame(body, bg=BG_ROOT, width=410)
        right_col.pack(side=tk.RIGHT, fill=tk.Y)
        right_col.pack_propagate(False)

        # Card 1: LED Strip Zones
        zones_card = self._make_card(right_col, title="LED Strip Zones", subtitle="Bus & Address Map", fill=tk.X)

        self.strip_listbox = tk.Listbox(
            zones_card,
            height=5,
            bg=BG_INPUT,
            fg=TEXT_PRIMARY,
            selectbackground=ACCENT_INDIGO,
            selectforeground=TEXT_PRIMARY,
            highlightthickness=1,
            highlightbackground=BORDER_SUBTLE,
            relief=tk.FLAT,
            font=("Segoe UI", 9),
        )
        self.strip_listbox.pack(fill=tk.X)
        self.strip_listbox.bind("<<ListboxSelect>>", self._on_select_strip)

        zone_btns = tk.Frame(zones_card, bg=BG_CARD)
        zone_btns.pack(fill=tk.X, pady=(8, 0))
        FlatButton(
            zone_btns,
            text="+ Add Zone",
            bg=BG_ELEVATED,
            hover_bg="#334155",
            padx=10,
            pady=4,
            font=("Segoe UI", 8, "bold"),
            command=self._add_strip,
        ).pack(side=tk.LEFT)
        FlatButton(
            zone_btns,
            text="Duplicate",
            bg=BG_ELEVATED,
            hover_bg="#334155",
            padx=10,
            pady=4,
            font=("Segoe UI", 8),
            command=self._duplicate_strip,
        ).pack(side=tk.LEFT, padx=6)
        FlatButton(
            zone_btns,
            text="Delete",
            bg="#450A0A",
            hover_bg="#7F1D1D",
            fg="#FCA5A5",
            padx=10,
            pady=4,
            font=("Segoe UI", 8),
            command=self._delete_strip,
        ).pack(side=tk.RIGHT)

        # Card 2: Zone Properties Inspector
        insp_card = self._make_card(right_col, title="Zone Inspector", fill=tk.X, pady=(10, 0))

        self.name_var = tk.StringVar()
        self.bus_var = tk.IntVar()
        self.start_led_var = tk.IntVar()
        self.end_led_var = tk.IntVar()
        self.order_var = tk.StringVar()
        self.rev_var = tk.BooleanVar()

        form = tk.Frame(insp_card, bg=BG_CARD)
        form.pack(fill=tk.X)
        form.columnconfigure(1, weight=1)

        self._form_row(
            form,
            "Zone Name:",
            tk.Entry(
                form,
                textvariable=self.name_var,
                bg=BG_INPUT,
                fg=TEXT_PRIMARY,
                insertbackground=TEXT_PRIMARY,
                relief=tk.FLAT,
                font=("Segoe UI", 9),
            ),
            0,
        )
        self._form_row(
            form,
            "Bus Channel (0–2):",
            tk.Spinbox(
                form,
                from_=0,
                to=2,
                textvariable=self.bus_var,
                width=6,
                bg=BG_INPUT,
                fg=TEXT_PRIMARY,
                buttonbackground=BG_ELEVATED,
                relief=tk.FLAT,
                font=("Consolas", 9, "bold"),
            ),
            1,
        )
        self._form_row(
            form,
            "Start LED Address:",
            tk.Spinbox(
                form,
                from_=0,
                to=299,
                textvariable=self.start_led_var,
                width=8,
                bg=BG_INPUT,
                fg=TEXT_PRIMARY,
                buttonbackground=BG_ELEVATED,
                relief=tk.FLAT,
                font=("Consolas", 9),
            ),
            2,
        )
        self._form_row(
            form,
            "End LED Address:",
            tk.Spinbox(
                form,
                from_=0,
                to=299,
                textvariable=self.end_led_var,
                width=8,
                bg=BG_INPUT,
                fg=TEXT_PRIMARY,
                buttonbackground=BG_ELEVATED,
                relief=tk.FLAT,
                font=("Consolas", 9),
            ),
            3,
        )

        # Color Order Row
        tk.Label(form, text="Color Order:", fg=TEXT_SECONDARY, bg=BG_CARD, font=("Segoe UI", 9)).grid(
            row=4, column=0, sticky="w", pady=4
        )
        order_cell = tk.Frame(form, bg=BG_CARD)
        order_cell.grid(row=4, column=1, sticky="ew", pady=4, padx=(8, 0))

        tk.Label(
            order_cell,
            textvariable=self.order_var,
            fg=ACCENT_CYAN,
            bg=BG_INPUT,
            width=5,
            pady=2,
            font=("Consolas", 9, "bold"),
        ).pack(side=tk.LEFT)

        FlatButton(
            order_cell,
            text="Auto-Detect Order",
            bg="#0369A1",
            hover_bg="#0284C7",
            padx=10,
            pady=2,
            font=("Segoe UI", 8, "bold"),
            command=self._open_color_order_wizard,
        ).pack(side=tk.LEFT, padx=(8, 0))

        tk.Checkbutton(
            form,
            text="Reverse LED Direction (Flip Start ↔ End)",
            variable=self.rev_var,
            fg=TEXT_PRIMARY,
            bg=BG_CARD,
            activebackground=BG_CARD,
            activeforeground=TEXT_PRIMARY,
            selectcolor=BG_INPUT,
            font=("Segoe UI", 9),
            command=self._on_reverse_toggled,
        ).grid(row=5, column=0, columnspan=2, sticky="w", pady=(6, 0))

        # Card 3: Quick Snap & Calibration Tools
        tools_card = self._make_card(right_col, title="Alignment & Color Studio", fill=tk.BOTH, expand=True, pady=(10, 0))

        snap_grid = tk.Frame(tools_card, bg=BG_CARD)
        snap_grid.pack(fill=tk.X)
        snap_grid.columnconfigure(0, weight=1)
        snap_grid.columnconfigure(1, weight=1)
        snap_grid.columnconfigure(2, weight=1)

        FlatButton(
            snap_grid, text="⬆ Top Edge", bg=BG_ELEVATED, hover_bg="#334155", pady=4,
            font=("Segoe UI", 8, "bold"), command=lambda: self._snap_edge("top")
        ).grid(row=0, column=1, sticky="ew", pady=2)
        FlatButton(
            snap_grid, text="⬅ Left Edge", bg=BG_ELEVATED, hover_bg="#334155", pady=4,
            font=("Segoe UI", 8, "bold"), command=lambda: self._snap_edge("left")
        ).grid(row=1, column=0, sticky="ew", padx=(0, 3), pady=2)
        tk.Label(
            snap_grid, text="SNAP TO", fg=TEXT_MUTED, bg=BG_INPUT, font=("Consolas", 8, "bold"), pady=4
        ).grid(row=1, column=1, sticky="ew", padx=2, pady=2)
        FlatButton(
            snap_grid, text="➡ Right Edge", bg=BG_ELEVATED, hover_bg="#334155", pady=4,
            font=("Segoe UI", 8, "bold"), command=lambda: self._snap_edge("right")
        ).grid(row=1, column=2, sticky="ew", padx=(3, 0), pady=2)
        FlatButton(
            snap_grid, text="⬇ Bottom Edge", bg=BG_ELEVATED, hover_bg="#334155", pady=4,
            font=("Segoe UI", 8, "bold"), command=lambda: self._snap_edge("bottom")
        ).grid(row=2, column=1, sticky="ew", pady=2)

        FlatButton(
            tools_card,
            text="🎨  Open 7-Step Color Calibration Studio",
            bg="#6D28D9",
            hover_bg=ACCENT_PURPLE,
            pady=7,
            font=("Segoe UI", 9, "bold"),
            command=self._open_calibration_wizard,
        ).pack(fill=tk.X, pady=(12, 6))

        self.save_btn = FlatButton(
            tools_card,
            text="💾  Apply & Save Configuration",
            bg="#1D4ED8",
            hover_bg="#2563EB",
            pady=7,
            font=("Segoe UI", 9, "bold"),
            command=self._apply_and_save,
        )
        self.save_btn.pack(fill=tk.X)

    def _form_row(self, parent, label, widget, row):
        tk.Label(parent, text=label, fg=TEXT_SECONDARY, bg=BG_CARD, font=("Segoe UI", 9)).grid(
            row=row, column=0, sticky="w", pady=4
        )
        widget.grid(row=row, column=1, sticky="ew", pady=4, padx=(8, 0))

    # --- Tuning & Preset Callbacks ---

    def _on_tuning_change(self, key: str, val: float, redraw: bool = False):
        self.config[key] = float(val)
        self.engine.push_config()
        if redraw:
            self._redraw_canvas()

    def _set_fps_preset(self, fps: int):
        self.fps_var.set(str(fps))
        self._apply_fps_lock()

    def _apply_fps_lock(self):
        raw = self.fps_var.get().strip()
        try:
            val = int(float(raw))
        except ValueError:
            val = self.config.get("target_fps", 165)
        val = max(1, min(360, val))
        self.fps_var.set(str(val))
        self.config["target_fps"] = val
        self.engine.push_config()
        save_config(self.config)

    def _on_reverse_toggled(self):
        if self.config["strips"]:
            self.config["strips"][self.selected_idx]["reversed"] = bool(self.rev_var.get())
            self.engine.push_config()
            self._redraw_canvas()

    # --- 2D Canvas Coordinate & Drawing Logic ---

    def _norm_to_canvas(self, nx: float, ny: float):
        cx = self.mon_x0 + nx * (self.mon_x1 - self.mon_x0)
        cy = self.mon_y0 + ny * (self.mon_y1 - self.mon_y0)
        return cx, cy

    def _canvas_to_norm(self, cx: float, cy: float):
        nx = (cx - self.mon_x0) / (self.mon_x1 - self.mon_x0)
        ny = (cy - self.mon_y0) / (self.mon_y1 - self.mon_y0)
        return round(max(-0.15, min(1.15, nx)), 3), round(max(-0.15, min(1.15, ny)), 3)

    def _compute_ambient_edge_hex(self) -> str:
        """Blends active preview LED colors into a subtle ambient aura behind the monitor."""
        all_cols = [arr for arr in self.engine.latest_preview.values() if arr is not None and len(arr) > 0]
        if not all_cols or not (self.engine.sync_active or self.engine.test_override is not None):
            return "#1E1B4B"
        stacked = np.vstack(all_cols).astype(np.float32)
        mean_rgb = np.clip(stacked.mean(axis=0) * 0.45 + 15.0, 15, 220).astype(np.uint8)
        return f"#{mean_rgb[0]:02x}{mean_rgb[1]:02x}{mean_rgb[2]:02x}"

    def _redraw_canvas(self):
        self.canvas.delete("all")

        # 1. Architectural dot-grid background
        for gx in range(20, self.canvas_w, 28):
            for gy in range(20, self.canvas_h, 28):
                self.canvas.create_oval(gx - 1, gy - 1, gx + 1, gy + 1, fill="#172033", outline="")

        # 2. Dynamic ambient backlight glow behind the monitor
        aura_hex = self._compute_ambient_edge_hex()
        self.canvas.create_rectangle(
            self.mon_x0 - 18,
            self.mon_y0 - 18,
            self.mon_x1 + 18,
            self.mon_y1 + 18,
            fill=aura_hex,
            outline="",
        )

        # 3. Monitor Stand & Base
        mid_x = (self.mon_x0 + self.mon_x1) / 2
        self.canvas.create_rectangle(
            mid_x - 22, self.mon_y1, mid_x + 22, self.mon_y1 + 36, fill="#1E293B", outline="#334155"
        )
        self.canvas.create_polygon(
            mid_x - 75, self.mon_y1 + 42,
            mid_x + 75, self.mon_y1 + 42,
            mid_x + 58, self.mon_y1 + 34,
            mid_x - 58, self.mon_y1 + 34,
            fill="#334155",
            outline="#475569",
        )

        # 4. Primary Monitor Frame & Screen
        self.canvas.create_rectangle(
            self.mon_x0 - 4,
            self.mon_y0 - 4,
            self.mon_x1 + 4,
            self.mon_y1 + 4,
            fill="#0F172A",
            outline="#475569",
            width=2,
        )
        self.canvas.create_rectangle(
            self.mon_x0,
            self.mon_y0,
            self.mon_x1,
            self.mon_y1,
            fill="#0B1120",
            outline="#1E293B",
            width=1,
        )
        self.canvas.create_text(
            mid_x,
            (self.mon_y0 + self.mon_y1) / 2 - 8,
            text="PRIMARY DISPLAY",
            fill="#475569",
            font=("Segoe UI", 12, "bold"),
        )
        self.canvas.create_text(
            mid_x,
            (self.mon_y0 + self.mon_y1) / 2 + 12,
            text=f"DXGI GPU Capture • {self.config.get('target_fps', 165)} Hz Target",
            fill="#334155",
            font=("Consolas", 9),
        )

        # 5. Edge Sample Depth Capture Zones
        depth = self.config.get("sample_depth", 0.12)
        half_depth = depth * 0.5
        for idx, strip in enumerate(self.config["strips"]):
            is_sel = idx == self.selected_idx
            sx0 = max(0.0, min(strip["x1"], strip["x2"]) - half_depth)
            sy0 = max(0.0, min(strip["y1"], strip["y2"]) - half_depth)
            sx1 = min(1.0, max(strip["x1"], strip["x2"]) + half_depth)
            sy1 = min(1.0, max(strip["y1"], strip["y2"]) + half_depth)

            if sx1 > sx0 and sy1 > sy0:
                cx0, cy0 = self._norm_to_canvas(sx0, sy0)
                cx1, cy1 = self._norm_to_canvas(sx1, sy1)
                self.canvas.create_rectangle(
                    cx0,
                    cy0,
                    cx1,
                    cy1,
                    fill=ACCENT_AMBER if is_sel else ACCENT_CYAN,
                    stipple="gray12",
                    outline=ACCENT_AMBER if is_sel else "#0284C7",
                    dash=(4, 3),
                    width=1,
                )

        # 6. LED Strips, Flow Arrows & Individual LED Nodes
        for idx, strip in enumerate(self.config["strips"]):
            x1, y1 = self._norm_to_canvas(strip["x1"], strip["y1"])
            x2, y2 = self._norm_to_canvas(strip["x2"], strip["y2"])
            is_sel = idx == self.selected_idx

            # Strip rail
            self.canvas.create_line(
                x1,
                y1,
                x2,
                y2,
                fill=ACCENT_AMBER if is_sel else "#475569",
                width=6 if is_sel else 4,
                capstyle=tk.ROUND,
            )

            # Directional flow arrow (shows physical LED indexing order)
            rev = strip.get("reversed", False)
            ax0, ay0 = (x2, y2) if rev else (x1, y1)
            ax1, ay1 = (x1, y1) if rev else (x2, y2)
            dx, dy = ax1 - ax0, ay1 - ay0
            length = math.hypot(dx, dy)
            if length > 30:
                ux, uy = dx / length, dy / length
                mx, my = (x1 + x2) * 0.5, (y1 + y2) * 0.5
                self.canvas.create_line(
                    mx - ux * 12,
                    my - uy * 12,
                    mx + ux * 12,
                    my + uy * 12,
                    arrow=tk.LAST,
                    arrowshape=(7, 9, 4),
                    fill=TEXT_PRIMARY if is_sel else TEXT_SECONDARY,
                    width=2,
                )

            # Individual LED nodes
            count = abs(strip["end_led"] - strip["start_led"]) + 1
            bus_colors = self.engine.latest_preview.get(strip["bus_id"])
            for i in range(count):
                t = i / max(1, count - 1)
                if rev:
                    t = 1.0 - t
                lx = x1 + t * (x2 - x1)
                ly = y1 + t * (y2 - y1)
                led_addr = min(strip["start_led"], strip["end_led"]) + i
                fill_hex = ACCENT_CYAN
                if bus_colors is not None and led_addr < len(bus_colors):
                    r, g, b = bus_colors[led_addr]
                    fill_hex = f"#{r:02x}{g:02x}{b:02x}"
                self.canvas.create_oval(
                    lx - 4.2, ly - 4.2, lx + 4.2, ly + 4.2, fill=fill_hex, outline="#090D14", width=1
                )

            # Start (Green) & End (Red) Anchor Handles
            self.canvas.create_oval(x1 - 7, y1 - 7, x1 + 7, y1 + 7, fill=ACCENT_GREEN, outline=TEXT_PRIMARY, width=1.5)
            self.canvas.create_oval(x2 - 7, y2 - 7, x2 + 7, y2 + 7, fill=ACCENT_RED, outline=TEXT_PRIMARY, width=1.5)

            # Strip Badge Label
            lbl_x, lbl_y = (x1 + x2) / 2, (y1 + y2) / 2 - 16
            self.canvas.create_text(
                lbl_x,
                lbl_y,
                text=f"{strip['name']}  [Bus {strip['bus_id']} • {strip['start_led']}..{strip['end_led']}]",
                fill=ACCENT_AMBER if is_sel else TEXT_PRIMARY,
                font=("Segoe UI", 8, "bold"),
            )

        # 7. Floating Coordinate HUD while dragging a handle
        if self.dragging:
            idx, pt = self.dragging
            s = self.config["strips"][idx]
            nx, ny = (s["x1"], s["y1"]) if pt == "p1" else (s["x2"], s["y2"])
            cx, cy = self._norm_to_canvas(nx, ny)
            self.canvas.create_rectangle(
                cx + 12, cy - 22, cx + 114, cy - 4, fill=BG_CARD, outline=ACCENT_CYAN
            )
            self.canvas.create_text(
                cx + 63,
                cy - 13,
                text=f"({nx:.2f}, {ny:.2f})",
                fill=ACCENT_CYAN,
                font=("Consolas", 8, "bold"),
            )

    def _on_canvas_click(self, event):
        for idx, strip in enumerate(self.config["strips"]):
            x1, y1 = self._norm_to_canvas(strip["x1"], strip["y1"])
            x2, y2 = self._norm_to_canvas(strip["x2"], strip["y2"])
            if abs(event.x - x1) < 13 and abs(event.y - y1) < 13:
                self.selected_idx = idx
                self.dragging = (idx, "p1")
                self.strip_listbox.selection_clear(0, tk.END)
                self.strip_listbox.select_set(idx)
                self._load_strip_to_form()
                self._redraw_canvas()
                return
            if abs(event.x - x2) < 13 and abs(event.y - y2) < 13:
                self.selected_idx = idx
                self.dragging = (idx, "p2")
                self.strip_listbox.selection_clear(0, tk.END)
                self.strip_listbox.select_set(idx)
                self._load_strip_to_form()
                self._redraw_canvas()
                return

    def _on_canvas_drag(self, event):
        if not self.dragging:
            return
        idx, pt = self.dragging
        nx, ny = self._canvas_to_norm(event.x, event.y)
        if pt == "p1":
            self.config["strips"][idx]["x1"] = nx
            self.config["strips"][idx]["y1"] = ny
        else:
            self.config["strips"][idx]["x2"] = nx
            self.config["strips"][idx]["y2"] = ny
        self.engine.push_config()
        self._redraw_canvas()

    def _on_canvas_release(self, _event):
        if self.dragging:
            self.dragging = None
            self.engine.push_config()
            save_config(self.config)
            self._redraw_canvas()

    def _snap_edge(self, edge: str):
        if not self.config["strips"]:
            return
        s = self.config["strips"][self.selected_idx]
        if edge == "top":
            s["x1"], s["y1"], s["x2"], s["y2"] = 0.0, 0.04, 1.0, 0.04
        elif edge == "bottom":
            s["x1"], s["y1"], s["x2"], s["y2"] = 0.0, 0.96, 1.0, 0.96
        elif edge == "left":
            s["x1"], s["y1"], s["x2"], s["y2"] = 0.03, 0.0, 0.03, 1.0
        elif edge == "right":
            s["x1"], s["y1"], s["x2"], s["y2"] = 0.97, 0.0, 0.97, 1.0
        self.engine.push_config()
        self._redraw_canvas()
        save_config(self.config)

    # --- Zone Management ---

    def _refresh_strip_list(self):
        self.strip_listbox.delete(0, tk.END)
        for s in self.config["strips"]:
            count = abs(s["end_led"] - s["start_led"]) + 1
            self.strip_listbox.insert(
                tk.END,
                f"  {s['name']}   |   Bus {s['bus_id']} • LED {s['start_led']}–{s['end_led']} ({count}) • {s.get('color_order', 'RGB')}",
            )
        if self.config["strips"]:
            self.strip_listbox.select_set(self.selected_idx)

    def _on_select_strip(self, _event):
        sel = self.strip_listbox.curselection()
        if sel:
            self.selected_idx = sel[0]
            self._load_strip_to_form()
            self._redraw_canvas()

    def _load_strip_to_form(self):
        if not self.config["strips"]:
            return
        s = self.config["strips"][self.selected_idx]
        self.name_var.set(s["name"])
        self.bus_var.set(s["bus_id"])
        self.start_led_var.set(s["start_led"])
        self.end_led_var.set(s["end_led"])
        self.order_var.set(s.get("color_order", "RGB"))
        self.rev_var.set(s.get("reversed", False))

    def _apply_and_save(self):
        self._apply_fps_lock()
        self.config["com_port"] = self.com_var.get().strip()
        if self.config["strips"]:
            s = self.config["strips"][self.selected_idx]
            s["name"] = self.name_var.get()
            s["bus_id"] = int(self.bus_var.get())
            s["start_led"] = int(self.start_led_var.get())
            s["end_led"] = int(self.end_led_var.get())
            s["color_order"] = self.order_var.get()
            s["reversed"] = bool(self.rev_var.get())
        self.engine.push_config()
        save_config(self.config)
        self._refresh_strip_list()
        self._redraw_canvas()

        # Visual confirmation on Save button
        self.save_btn.config(text="✔  Configuration Saved")
        self.save_btn.set_colors("#059669", ACCENT_GREEN)
        self.root.after(1400, self._reset_save_btn)

    def _reset_save_btn(self):
        self.save_btn.config(text="💾  Apply & Save Configuration")
        self.save_btn.set_colors("#1D4ED8", "#2563EB")

    def _add_strip(self):
        self.config["strips"].append(
            {
                "name": f"Zone {len(self.config['strips']) + 1}",
                "bus_id": 0,
                "start_led": 0,
                "end_led": 9,
                "color_order": "RGB",
                "reversed": False,
                "x1": 0.2,
                "y1": 0.5,
                "x2": 0.8,
                "y2": 0.5,
            }
        )
        self.selected_idx = len(self.config["strips"]) - 1
        self.engine.push_config()
        self._refresh_strip_list()
        self._load_strip_to_form()
        self._redraw_canvas()
        save_config(self.config)

    def _duplicate_strip(self):
        if not self.config["strips"]:
            return
        src = self.config["strips"][self.selected_idx].copy()
        src["name"] = f"{src['name']} (Copy)"
        src["y1"] = min(1.0, round(src["y1"] + 0.08, 3))
        src["y2"] = min(1.0, round(src["y2"] + 0.08, 3))
        self.config["strips"].append(src)
        self.selected_idx = len(self.config["strips"]) - 1
        self.engine.push_config()
        self._refresh_strip_list()
        self._load_strip_to_form()
        self._redraw_canvas()
        save_config(self.config)

    def _delete_strip(self):
        if len(self.config["strips"]) <= 1:
            messagebox.showinfo("OSCAP", "At least one LED zone must remain active.")
            return
        self.config["strips"].pop(self.selected_idx)
        self.selected_idx = max(0, self.selected_idx - 1)
        self.engine.push_config()
        self._refresh_strip_list()
        self._load_strip_to_form()
        self._redraw_canvas()
        save_config(self.config)

    # --- Connection & Sync Controls ---

    def _auto_connect_startup(self):
        stop_background_daemon()
        if self.engine._dll is None and self.engine.dll_load_error:
            messagebox.showwarning(
                "OSCAP C++ Backend Niet Geladen",
                "OSCAP draait nu in Python Fallback modus (geen live screen capture).\n\n"
                f"{self.engine.dll_load_error}",
            )
        if not self.engine.connect(self.com_var.get()):
            self.engine.connect("AUTO")

    def _switch_to_background_service(self):
        self._apply_and_save()
        if sys.platform != "win32":
            messagebox.showinfo(
                "OSCAP Background Mode (Linux)",
                "De Windows System-Tray service (oscap_daemon.exe) is alleen voor Windows.\n\n"
                "Op Linux kun je de standalone C++ CLI runner headless draaien via:\n"
                "./cpp-backend/build/oscap_cli AUTO 165",
            )
            return
        self.engine.destroy()
        if start_background_daemon():
            self.root.destroy()
        else:
            messagebox.showwarning(
                "OSCAP Background Service",
                "oscap_daemon.exe niet gevonden. Draai eerst cpp-backend\\loop\\build.bat.",
            )

    def _auto_detect_port(self):
        self.status_pill.config(text="  ● Scanning Ports...  ", fg=ACCENT_AMBER)
        self.root.update_idletasks()
        self.port_combo["values"] = ["AUTO"] + list_candidate_ports()
        if self.engine.connect("AUTO"):
            self.com_var.set(self.config["com_port"])
            save_config(self.config)
        else:
            messagebox.showwarning(
                "OSCAP Auto-Discovery",
                "No OSCAP controller detected. Check USB cable and firmware.",
            )

    def _toggle_engine(self):
        if self.engine._dll is None:
            messagebox.showerror(
                "C++ Capture Backend Vereist",
                "De native C++ library (liboscap_core.so / oscap_core.dll) is niet geladen.\n\n"
                f"{self.engine.dll_load_error}",
            )
            return
        self._apply_and_save()
        if not self.engine.sync_active:
            if not self.engine.connected:
                if not self.engine.connect(self.com_var.get()):
                    if not self.engine.connect("AUTO"):
                        messagebox.showerror(
                            "Connection Failed",
                            "Could not connect to OSCAP controller. Try Scan.",
                        )
                        return
            self.engine.start_sync()
        else:
            self.engine.stop_sync()

    def _handle_engine_sync_changed(self, active: bool):
        def _update():
            if active:
                self.start_btn.config(text="⏹  Stop Live Sync")
                self.start_btn.set_colors("#DC2626", ACCENT_RED)
                self.status_pill.config(
                    text=f"  ● {self.config['com_port']} • Live Sync Active  ",
                    fg=ACCENT_CYAN,
                )
            else:
                self.start_btn.config(text="▶  Start Live Sync")
                self.start_btn.set_colors("#059669", ACCENT_GREEN)
                if self.engine.connected:
                    self.status_pill.config(
                        text=f"  ● {self.config['com_port']} • Ready  ",
                        fg=ACCENT_GREEN,
                    )

        self.root.after(0, _update)

    def _handle_engine_conn_changed(self, connected: bool, port: str):
        def _update():
            if connected:
                self.com_var.set(port)
                self.status_pill.config(text=f"  ● {port} • Ready  ", fg=ACCENT_GREEN)
            else:
                self.start_btn.config(text="▶  Start Live Sync")
                self.start_btn.set_colors("#059669", ACCENT_GREEN)
                self.status_pill.config(text="  ● Disconnected  ", fg=ACCENT_RED)

        self.root.after(0, _update)

    # --- Wizards ---

    def _ensure_connected_for_wizard(self) -> bool:
        self._apply_and_save()
        if not self.engine.connected:
            if not self.engine.connect(self.com_var.get()):
                messagebox.showerror(
                    "Controller Required",
                    "Connect to the OSCAP controller first before running a test.",
                )
                return False
        return True

    def _open_color_order_wizard(self):
        if not self.config["strips"] or not self._ensure_connected_for_wizard():
            return
        strip = self.config["strips"][self.selected_idx]

        def _on_detected(order_str: str):
            self.order_var.set(order_str)
            self._apply_and_save()
            messagebox.showinfo("Color Order Saved", f"Detected color order: {order_str}")

        ColorOrderWizard(self.root, self.engine, strip, _on_detected)

    def _open_calibration_wizard(self):
        if not self.config["strips"] or not self._ensure_connected_for_wizard():
            return
        strip = self.config["strips"][self.selected_idx]

        def _on_saved():
            self.engine.push_config()
            save_config(self.config)
            messagebox.showinfo(
                "Calibration Saved", "Color profile saved to oscap_config.json."
            )

        ColorCalibrationWizard(self.root, self.engine, self.config, strip, _on_saved)

    # --- UI Telemetry & Preview Loop (~30 FPS) ---

    def _update_preview_loop(self):
        self.engine.poll_state()
        pill_txt = f"  ⚡ {self.engine.backend_name}  "
        if self.engine_pill.cget("text") != pill_txt:
            self.engine_pill.config(
                text=pill_txt,
                fg=ACCENT_GREEN if "C++" in self.engine.backend_name else ACCENT_AMBER,
            )

        target = self.config.get("target_fps", 165)
        if self.engine.sync_active:
            actual = self.engine.current_fps
            color = ACCENT_GREEN if actual >= (target * 0.85) else ACCENT_AMBER
            self.fps_lbl.config(text=f"FPS: {actual:5.1f} / {target}", fg=color)
        else:
            self.fps_lbl.config(text=f"FPS:   0.0 / {target} (Idle)", fg=TEXT_MUTED)

        t = self.engine.telemetry
        self.hw_lbl.config(
            text=(
                f"CPU: {t.cpu_percent:4.2f}%  |  "
                f"RAM: {t.ram_mb:4.1f} MB  |  "
                f"Frame: {t.frame_time_ms:4.2f} ms  |  "
                f"USB: {t.usb_kbps:5.1f} KB/s"
            )
        )

        if self.engine.sync_active or self.engine.test_override is not None:
            self._redraw_canvas()

        self.root.after(33, self._update_preview_loop)


def parse_args():
    parser = argparse.ArgumentParser(description="OSCAP Studio — 2D Spatial Mapper & Capture Engine")
    parser.add_argument(
        "-debug",
        "--debug",
        action="store_true",
        help="Print periodic hardware telemetry logs to console.",
    )
    return parser.parse_args()


if __name__ == "__main__":
    args = parse_args()
    root = tk.Tk()
    app = OscapVisualizerApp(root, debug=args.debug)
    root.protocol("WM_DELETE_WINDOW", lambda: (app.engine.destroy(), root.destroy()))
    root.mainloop()