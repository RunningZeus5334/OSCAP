import argparse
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
)


class ColorOrderWizard(tk.Toplevel):
    """3-Step interactive wizard that cycles 3 raw channels and asks which color is visible."""

    STEPS = [
        ("Channel 1 of 3", np.array([255.0, 0.0, 0.0])),
        ("Channel 2 of 3", np.array([0.0, 255.0, 0.0])),
        ("Channel 3 of 3", np.array([0.0, 0.0, 255.0])),
    ]

    def __init__(self, parent, engine: OscapEngine, strip: dict, on_detected):
        super().__init__(parent)
        self.title("OSCAP — Color Order Auto-Detection Test")
        self.geometry("420x250")
        self.configure(bg="#18181b")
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

        self.step_label = tk.Label(
            self, text="", fg="#a1a1aa", bg="#18181b", font=("Segoe UI", 9, "bold")
        )
        self.step_label.pack(pady=(16, 4))

        tk.Label(
            self,
            text="Look at your LED strip.\nWhich color do you see right now?",
            fg="#f4f4f5",
            bg="#18181b",
            font=("Segoe UI", 12, "bold"),
            justify="center",
        ).pack(pady=(4, 18))

        btn_frame = tk.Frame(self, bg="#18181b")
        btn_frame.pack(pady=6)

        tk.Button(
            btn_frame,
            text="RED",
            bg="#dc2626",
            fg="white",
            width=10,
            height=2,
            font=("Segoe UI", 10, "bold"),
            command=lambda: self._record_answer("R"),
        ).pack(side=tk.LEFT, padx=8)

        tk.Button(
            btn_frame,
            text="GREEN",
            bg="#16a34a",
            fg="white",
            width=10,
            height=2,
            font=("Segoe UI", 10, "bold"),
            command=lambda: self._record_answer("G"),
        ).pack(side=tk.LEFT, padx=8)

        tk.Button(
            btn_frame,
            text="BLUE",
            bg="#2563eb",
            fg="white",
            width=10,
            height=2,
            font=("Segoe UI", 10, "bold"),
            command=lambda: self._record_answer("B"),
        ).pack(side=tk.LEFT, padx=8)

        tk.Button(
            self,
            text="Cancel",
            bg="#3f3f46",
            fg="white",
            command=self._close,
        ).pack(pady=(18, 0))

        self.protocol("WM_DELETE_WINDOW", self._close)
        self._apply_step()

    def _apply_step(self):
        title, raw_rgb = self.STEPS[self.step_idx]
        self.step_label.config(text=f"Step {self.step_idx + 1} / 3 — Testing {title}")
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
    """
    Decoupled 7-step calibration wizard:
    - Step 1 locks RGB Gains on Pure White
    - Step 2 balances per-channel Gamma on 50% Neutral Gray
    - Steps 3-6 apply saturation-weighted HSV hue shifts (leaving White & Gray untouched)
    - Step 7 sets the Black-Level Cutoff deadzone for dark scenes
    """

    SWATCHES = [
        {
            "name": "1. Pure White Reference (White Balance)",
            "desc": "Adjust RGB Gains so the strip matches pure neutral white. Locked in later steps.",
            "rgb": (255, 255, 255),
            "hex": "#ffffff",
            "controls": [
                ("Red Gain", "gain_r", 0.30, 1.00, 0.02),
                ("Green Gain", "gain_g", 0.30, 1.00, 0.02),
                ("Blue Gain", "gain_b", 0.30, 1.00, 0.02),
            ],
        },
        {
            "name": "2. 50% Neutral Gray (Midtone Gamma)",
            "desc": "Balance midtone gamma so 50% gray has no green or magenta tint.",
            "rgb": (128, 128, 128),
            "hex": "#808080",
            "controls": [
                ("Red Gamma", "gamma_r", 0.60, 2.20, 0.02),
                ("Green Gamma", "gamma_g", 0.60, 2.20, 0.02),
                ("Blue Gamma", "gamma_b", 0.60, 2.20, 0.02),
            ],
        },
        {
            "name": "3. Pure Yellow Reference (Selective Hue)",
            "desc": "Shift warm hues toward red if yellow looks lime-green (White stays locked).",
            "rgb": (255, 255, 0),
            "hex": "#ffff00",
            "controls": [
                ("Warm Hue Shift (deg)", "hue_shift_warm", -25.0, 25.0, 0.5),
            ],
        },
        {
            "name": "4. Warm Orange Reference (Selective Hue)",
            "desc": "Fine-tune warm hue shift so orange matches the monitor without turning yellow.",
            "rgb": (255, 110, 0),
            "hex": "#ff6e00",
            "controls": [
                ("Warm Hue Shift (deg)", "hue_shift_warm", -25.0, 25.0, 0.5),
            ],
        },
        {
            "name": "5. Sky Cyan Reference (Selective Hue)",
            "desc": "Shift cyan toward sky blue if water/sky tones appear too green.",
            "rgb": (0, 210, 255),
            "hex": "#00d2ff",
            "controls": [
                ("Cyan Hue Shift (deg)", "hue_shift_cyan", -25.0, 25.0, 0.5),
            ],
        },
        {
            "name": "6. Vivid Purple Reference (Selective Hue)",
            "desc": "Shift violet/purple toward magenta so blue does not overpower red.",
            "rgb": (165, 0, 255),
            "hex": "#a500ff",
            "controls": [
                ("Purple Hue Shift (deg)", "hue_shift_purple", -25.0, 25.0, 0.5),
            ],
        },
        {
            "name": "7. Dark Shadow Cutoff (Black Deadzone)",
            "desc": "Raise cutoff until near-black scenes turn cleanly off with zero dim glow.",
            "rgb": (10, 10, 10),
            "hex": "#0a0a0a",
            "controls": [
                ("Black Cutoff (0-25)", "black_cutoff", 0.0, 25.0, 0.5),
            ],
        },
    ]

    def __init__(self, parent, engine: OscapEngine, config: dict, strip: dict, on_saved):
        super().__init__(parent)
        self.title("OSCAP — Decoupled Color Calibration Wizard")
        self.geometry("520x440")
        self.configure(bg="#18181b")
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

        self.title_lbl = tk.Label(
            self, text="", fg="#f4f4f5", bg="#18181b", font=("Segoe UI", 12, "bold")
        )
        self.title_lbl.pack(pady=(14, 2))

        self.desc_lbl = tk.Label(
            self, text="", fg="#a1a1aa", bg="#18181b", font=("Segoe UI", 9), wraplength=470
        )
        self.desc_lbl.pack(pady=(0, 10))

        self.swatch_box = tk.Frame(
            self, width=280, height=95, bg="#ffffff", highlightthickness=2, highlightbackground="#52525b"
        )
        self.swatch_box.pack(pady=6)
        self.swatch_box.pack_propagate(False)

        self.sliders_container = tk.Frame(self, bg="#18181b", padx=20, pady=8)
        self.sliders_container.pack(fill=tk.X)

        nav_frame = tk.Frame(self, bg="#18181b")
        nav_frame.pack(side=tk.BOTTOM, fill=tk.X, padx=20, pady=16)

        self.prev_btn = tk.Button(nav_frame, text="◀ Previous", width=11, command=self._prev_swatch)
        self.prev_btn.pack(side=tk.LEFT)

        tk.Button(
            nav_frame, text="Reset Defaults", width=13, command=self._reset_defaults
        ).pack(side=tk.LEFT, padx=8)

        self.next_btn = tk.Button(
            nav_frame,
            text="Next ▶",
            width=13,
            bg="#2563eb",
            fg="white",
            font=("Segoe UI", 9, "bold"),
            command=self._next_swatch,
        )
        self.next_btn.pack(side=tk.RIGHT)

        self.protocol("WM_DELETE_WINDOW", self._close)
        self._render_swatch()

    def _render_swatch(self):
        swatch = self.SWATCHES[self.swatch_idx]
        self.title_lbl.config(text=swatch["name"])
        self.desc_lbl.config(text=swatch["desc"])
        self.swatch_box.config(bg=swatch["hex"])

        self.prev_btn.config(state=tk.NORMAL if self.swatch_idx > 0 else tk.DISABLED)
        if self.swatch_idx == len(self.SWATCHES) - 1:
            self.next_btn.config(text="✔ Save & Finish", bg="#16a34a")
        else:
            self.next_btn.config(text="Next ▶", bg="#2563eb")

        for w in self.sliders_container.winfo_children():
            w.destroy()

        cal = self.config["color_calibration"]
        for row, (label, key, frm, to, res) in enumerate(swatch["controls"]):
            tk.Label(
                self.sliders_container, text=label, fg="#e4e4e7", bg="#18181b", width=24, anchor="w"
            ).grid(row=row, column=0, pady=4)
            var = tk.DoubleVar(value=cal.get(key, 1.0))
            scale = tk.Scale(
                self.sliders_container,
                from_=frm,
                to=to,
                resolution=res,
                orient=tk.HORIZONTAL,
                variable=var,
                length=220,
                bg="#18181b",
                fg="white",
                highlightthickness=0,
                command=lambda val, k=key: self._on_slider_change(k, float(val)),
            )
            scale.grid(row=row, column=1, padx=6)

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
        self.root.title("OSCAP — 2D Room Visualizer & Sampling Engine (v0.5)")
        self.root.geometry("1160x765" if debug else "1160x735")
        self.root.configure(bg="#18181b")

        self.config = load_config()
        self.engine = OscapEngine(self.config, debug=debug)
        self.engine.on_sync_state_changed = self._handle_engine_sync_changed
        self.engine.on_connection_changed = self._handle_engine_conn_changed

        self.selected_idx = 0
        self.dragging = None  # (strip_idx, "p1" | "p2")

        # 2D Canvas geometry for Primary Monitor
        self.canvas_w = 700
        self.canvas_h = 445
        self.mon_x0, self.mon_y0 = 110, 75
        self.mon_x1, self.mon_y1 = 590, 355

        self._build_ui()
        self._refresh_strip_list()
        self._load_strip_to_form()
        self._redraw_canvas()
        self._update_preview_loop()

        # Automatically discover and connect to the Pico on startup
        self.root.after(200, self._auto_connect_startup)

    def _build_ui(self):
        style = ttk.Style()
        style.theme_use("clam")

        # Left Panel: 2D Canvas + Live Engine Sliders
        left_frame = tk.Frame(self.root, bg="#18181b")
        left_frame.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=12, pady=12)

        # Header Row with Title and Live FPS Counter Badge
        header_row = tk.Frame(left_frame, bg="#18181b")
        header_row.pack(fill=tk.X, pady=(0, 6))

        tk.Label(
            header_row,
            text="2D Monitor & LED-Strip Mapper (Drag green start / red end handles)",
            fg="#f4f4f5",
            bg="#18181b",
            font=("Segoe UI", 10, "bold"),
        ).pack(side=tk.LEFT)

        target_fps = self.config.get("target_fps", 165)
        self.fps_lbl = tk.Label(
            header_row,
            text=f"FPS: 0.0 / {target_fps} (Idle)",
            fg="#a1a1aa",
            bg="#27272a",
            padx=8,
            pady=2,
            font=("Consolas", 9, "bold"),
        )
        self.fps_lbl.pack(side=tk.RIGHT)

        self.canvas = tk.Canvas(
            left_frame,
            width=self.canvas_w,
            height=self.canvas_h,
            bg="#09090b",
            highlightthickness=1,
            highlightbackground="#3f3f46",
        )
        self.canvas.pack()
        self.canvas.bind("<Button-1>", self._on_canvas_click)
        self.canvas.bind("<B1-Motion>", self._on_canvas_drag)
        self.canvas.bind("<ButtonRelease-1>", self._on_canvas_release)

        # Optional -debug Hardware Telemetry HUD Bar
        if self.debug:
            self.debug_lbl = tk.Label(
                left_frame,
                text="[DEBUG TELEMETRY] CPU: 0.00% | RAM: 0.0 MB | Frame Time: 0.00 ms | USB: 0.0 KB/s",
                fg="#38bdf8",
                bg="#09090b",
                anchor="w",
                padx=8,
                pady=4,
                font=("Consolas", 9, "bold"),
                highlightthickness=1,
                highlightbackground="#0284c7",
            )
            self.debug_lbl.pack(fill=tk.X, pady=(6, 0))
        else:
            self.debug_lbl = None

        # Live Sampling, Smoothing & Performance Sliders below canvas
        sliders_frame = tk.LabelFrame(
            left_frame,
            text="Live Sampling, Smoothing & Performance Settings",
            fg="#a1a1aa",
            bg="#18181b",
            padx=10,
            pady=8,
        )
        sliders_frame.pack(fill=tk.X, pady=(8, 0))

        self._add_slider(sliders_frame, "Brightness", "brightness", 0.05, 1.0, 0.05, 0)
        self._add_slider(sliders_frame, "Smoothing (EMA)", "smoothing", 0.0, 1.0, 0.05, 1)
        self._add_slider(sliders_frame, "HDR Saturation", "hdr_saturation", 1.0, 2.2, 0.05, 2)
        self._add_slider(
            sliders_frame,
            "Edge Sample Depth",
            "sample_depth",
            0.02,
            0.35,
            0.01,
            3,
            on_change=self._redraw_canvas,
        )

        # Custom Numeric FPS Lock Input Row
        tk.Label(
            sliders_frame, text="FPS Lock (Target)", fg="#e4e4e7", bg="#18181b", width=18, anchor="w"
        ).grid(row=4, column=0, pady=(6, 2))

        fps_ctrl_frame = tk.Frame(sliders_frame, bg="#18181b")
        fps_ctrl_frame.grid(row=4, column=1, sticky="w", padx=6, pady=(6, 2))

        self.fps_var = tk.StringVar(value=str(self.config.get("target_fps", 165)))
        self.fps_entry = tk.Spinbox(
            fps_ctrl_frame,
            from_=1,
            to=360,
            textvariable=self.fps_var,
            width=7,
            bg="#27272a",
            fg="white",
            insertbackground="white",
            buttonbackground="#3f3f46",
            font=("Segoe UI", 9, "bold"),
            command=self._apply_fps_lock,
        )
        self.fps_entry.pack(side=tk.LEFT)
        self.fps_entry.bind("<Return>", lambda _e: self._apply_fps_lock())
        self.fps_entry.bind("<FocusOut>", lambda _e: self._apply_fps_lock())

        tk.Button(
            fps_ctrl_frame,
            text="Apply Lock",
            bg="#3f3f46",
            fg="white",
            font=("Segoe UI", 8, "bold"),
            command=self._apply_fps_lock,
        ).pack(side=tk.LEFT, padx=(6, 10))

        tk.Label(
            fps_ctrl_frame,
            text="(Enter custom FPS cap, 1–360)",
            fg="#71717a",
            bg="#18181b",
            font=("Segoe UI", 8),
        ).pack(side=tk.LEFT)

        # Right Panel: Connection, Zones & Calibration
        right_frame = tk.Frame(self.root, bg="#27272a", width=400, padx=12, pady=12)
        right_frame.pack(side=tk.RIGHT, fill=tk.Y, padx=(0, 12), pady=12)
        right_frame.pack_propagate(False)

        # Connection & Auto-Discovery Bar
        conn_frame = tk.LabelFrame(
            right_frame, text="Controller Connection", fg="#a1a1aa", bg="#27272a", padx=8, pady=6
        )
        conn_frame.pack(fill=tk.X, pady=(0, 8))

        top_conn = tk.Frame(conn_frame, bg="#27272a")
        top_conn.pack(fill=tk.X)

        tk.Label(top_conn, text="Port:", fg="white", bg="#27272a").pack(side=tk.LEFT)
        self.com_var = tk.StringVar(value=self.config.get("com_port", "AUTO"))
        self.port_combo = ttk.Combobox(
            top_conn, textvariable=self.com_var, values=["AUTO"] + list_candidate_ports(), width=9
        )
        self.port_combo.pack(side=tk.LEFT, padx=4)

        tk.Button(
            top_conn,
            text="Auto-Detect",
            bg="#3f3f46",
            fg="white",
            font=("Segoe UI", 8, "bold"),
            command=self._auto_detect_port,
        ).pack(side=tk.LEFT, padx=2)

        self.start_btn = tk.Button(
            top_conn,
            text="▶ Start Live Sync",
            bg="#16a34a",
            fg="white",
            font=("Segoe UI", 9, "bold"),
            command=self._toggle_engine,
        )
        self.start_btn.pack(side=tk.RIGHT)

        self.status_lbl = tk.Label(
            conn_frame,
            text="● Status: Searching for controller...",
            fg="#ef4444",
            bg="#27272a",
            font=("Segoe UI", 8, "bold"),
        )
        self.status_lbl.pack(anchor="w", pady=(4, 0))

        # LED-Strip Zones List
        tk.Label(
            right_frame,
            text="LED-Strip Zones & Address Ranges:",
            fg="#f4f4f5",
            bg="#27272a",
            font=("Segoe UI", 10, "bold"),
        ).pack(anchor="w")

        self.strip_listbox = tk.Listbox(right_frame, height=5, bg="#18181b", fg="#f4f4f5")
        self.strip_listbox.pack(fill=tk.X, pady=4)
        self.strip_listbox.bind("<<ListboxSelect>>", self._on_select_strip)

        btn_row = tk.Frame(right_frame, bg="#27272a")
        btn_row.pack(fill=tk.X, pady=(0, 8))
        tk.Button(btn_row, text="+ Add Zone", command=self._add_strip).pack(side=tk.LEFT)
        tk.Button(btn_row, text="Delete", command=self._delete_strip).pack(side=tk.RIGHT)

        # Selected Zone Configuration Form
        form = tk.LabelFrame(
            right_frame,
            text="Selected Zone Configuration",
            fg="#a1a1aa",
            bg="#27272a",
            padx=8,
            pady=6,
        )
        form.pack(fill=tk.X)

        self.name_var = tk.StringVar()
        self.bus_var = tk.IntVar()
        self.start_led_var = tk.IntVar()
        self.end_led_var = tk.IntVar()
        self.order_var = tk.StringVar()
        self.rev_var = tk.BooleanVar()

        self._form_row(form, "Name:", tk.Entry(form, textvariable=self.name_var), 0)
        self._form_row(
            form, "Bus ID (0-2):", tk.Spinbox(form, from_=0, to=2, textvariable=self.bus_var, width=6), 1
        )
        self._form_row(
            form,
            "Start LED Address:",
            tk.Spinbox(form, from_=0, to=299, textvariable=self.start_led_var, width=8),
            2,
        )
        self._form_row(
            form,
            "End LED Address:",
            tk.Spinbox(form, from_=0, to=299, textvariable=self.end_led_var, width=8),
            3,
        )

        # Color Order row with 3-Step Auto-Detection Wizard button
        order_cell = tk.Frame(form, bg="#27272a")
        order_cell.grid(row=4, column=1, sticky="ew", pady=2, padx=(6, 0))
        self.order_badge = tk.Label(
            order_cell,
            textvariable=self.order_var,
            fg="#38bdf8",
            bg="#18181b",
            width=5,
            font=("Segoe UI", 9, "bold"),
        )
        self.order_badge.pack(side=tk.LEFT)
        tk.Button(
            order_cell,
            text="Detect Color Order",
            bg="#0284c7",
            fg="white",
            font=("Segoe UI", 8, "bold"),
            command=self._open_color_order_wizard,
        ).pack(side=tk.LEFT, padx=(6, 0))
        tk.Label(form, text="Color Order:", fg="#e4e4e7", bg="#27272a").grid(
            row=4, column=0, sticky="w", pady=2
        )

        tk.Checkbutton(
            form,
            text="Reverse Direction",
            variable=self.rev_var,
            fg="white",
            bg="#27272a",
            selectcolor="#18181b",
        ).grid(row=5, column=0, columnspan=2, sticky="w", pady=4)

        # Decoupled 7-Step Color Remapping & Calibration Button
        tk.Button(
            right_frame,
            text="🎨 Calibrate Colors (White, Gray, Yellow, Orange, Cyan, Purple)",
            bg="#7c3aed",
            fg="white",
            font=("Segoe UI", 8, "bold"),
            command=self._open_calibration_wizard,
        ).pack(fill=tk.X, pady=(8, 0))

        # Quick Snap to Monitor Edge
        snap_frame = tk.LabelFrame(
            right_frame,
            text="Quick Snap to Screen Edge",
            fg="#a1a1aa",
            bg="#27272a",
            padx=8,
            pady=6,
        )
        snap_frame.pack(fill=tk.X, pady=(8, 0))

        tk.Button(
            snap_frame, text="⬆ Top", width=10, command=lambda: self._snap_edge("top")
        ).grid(row=0, column=1, pady=2)
        tk.Button(
            snap_frame, text="⬅ Left", width=10, command=lambda: self._snap_edge("left")
        ).grid(row=1, column=0, padx=2)
        tk.Button(
            snap_frame, text="➡ Right", width=10, command=lambda: self._snap_edge("right")
        ).grid(row=1, column=2, padx=2)
        tk.Button(
            snap_frame, text="⬇ Bottom", width=10, command=lambda: self._snap_edge("bottom")
        ).grid(row=2, column=1, pady=2)

        # Save Button
        tk.Button(
            right_frame,
            text="💾 Apply & Save (oscap_config.json)",
            bg="#2563eb",
            fg="white",
            font=("Segoe UI", 9, "bold"),
            command=self._apply_and_save,
        ).pack(fill=tk.X, pady=(10, 0))

    def _add_slider(self, parent, label, key, frm, to, res, row, on_change=None):
        tk.Label(parent, text=label, fg="#e4e4e7", bg="#18181b", width=18, anchor="w").grid(
            row=row, column=0
        )
        var = tk.DoubleVar(value=self.config[key])

        def _callback(val):
            self.config[key] = float(val)
            if on_change:
                on_change()

        scale = tk.Scale(
            parent,
            from_=frm,
            to=to,
            resolution=res,
            orient=tk.HORIZONTAL,
            variable=var,
            length=400,
            bg="#18181b",
            fg="white",
            highlightthickness=0,
            command=_callback,
        )
        scale.grid(row=row, column=1, padx=6)

    def _form_row(self, parent, label, widget, row):
        tk.Label(parent, text=label, fg="#e4e4e7", bg="#27272a").grid(
            row=row, column=0, sticky="w", pady=2
        )
        widget.grid(row=row, column=1, sticky="ew", pady=2, padx=(6, 0))

    def _apply_fps_lock(self):
        """Validates custom FPS input and updates engine target_fps live."""
        raw = self.fps_var.get().strip()
        try:
            val = int(float(raw))
        except ValueError:
            val = self.config.get("target_fps", 165)
        val = max(1, min(360, val))
        self.fps_var.set(str(val))
        self.config["target_fps"] = val
        save_config(self.config)

    def _norm_to_canvas(self, nx: float, ny: float):
        cx = self.mon_x0 + nx * (self.mon_x1 - self.mon_x0)
        cy = self.mon_y0 + ny * (self.mon_y1 - self.mon_y0)
        return cx, cy

    def _canvas_to_norm(self, cx: float, cy: float):
        nx = (cx - self.mon_x0) / (self.mon_x1 - self.mon_x0)
        ny = (cy - self.mon_y0) / (self.mon_y1 - self.mon_y0)
        return round(max(-0.15, min(1.15, nx)), 3), round(max(-0.15, min(1.15, ny)), 3)

    def _redraw_canvas(self):
        self.canvas.delete("all")

        # Draw Primary Monitor frame
        self.canvas.create_rectangle(
            self.mon_x0,
            self.mon_y0,
            self.mon_x1,
            self.mon_y1,
            fill="#1e1b4b",
            outline="#6366f1",
            width=2,
        )
        self.canvas.create_text(
            (self.mon_x0 + self.mon_x1) / 2,
            (self.mon_y0 + self.mon_y1) / 2,
            text="PRIMARY MONITOR\n(2K HDR)",
            fill="#818cf8",
            font=("Segoe UI", 12, "bold"),
            justify="center",
        )

        depth = self.config.get("sample_depth", 0.12)
        half_depth = depth * 0.5

        # Draw Edge Sample Depth regions first (behind LED strips)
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
                    fill="#facc15" if is_sel else "#38bdf8",
                    stipple="gray25" if is_sel else "gray12",
                    outline="#facc15" if is_sel else "#38bdf8",
                    dash=(4, 3),
                    width=1,
                )

        # Draw LED Strips and Individual LED Nodes
        for idx, strip in enumerate(self.config["strips"]):
            x1, y1 = self._norm_to_canvas(strip["x1"], strip["y1"])
            x2, y2 = self._norm_to_canvas(strip["x2"], strip["y2"])
            is_sel = idx == self.selected_idx

            self.canvas.create_line(
                x1,
                y1,
                x2,
                y2,
                fill="#facc15" if is_sel else "#52525b",
                width=5 if is_sel else 3,
            )

            count = abs(strip["end_led"] - strip["start_led"]) + 1
            bus_colors = self.engine.latest_preview.get(strip["bus_id"])
            for i in range(count):
                t = i / max(1, count - 1)
                if strip.get("reversed", False):
                    t = 1.0 - t
                lx = x1 + t * (x2 - x1)
                ly = y1 + t * (y2 - y1)
                led_addr = min(strip["start_led"], strip["end_led"]) + i
                fill_hex = "#38bdf8"
                if bus_colors is not None and led_addr < len(bus_colors):
                    r, g, b = bus_colors[led_addr]
                    fill_hex = f"#{r:02x}{g:02x}{b:02x}"
                self.canvas.create_oval(lx - 4, ly - 4, lx + 4, ly + 4, fill=fill_hex, outline="")

            # Drag Handles (Start = Green, End = Red)
            self.canvas.create_oval(x1 - 7, y1 - 7, x1 + 7, y1 + 7, fill="#22c55e", outline="white")
            self.canvas.create_oval(x2 - 7, y2 - 7, x2 + 7, y2 + 7, fill="#ef4444", outline="white")
            self.canvas.create_text(
                (x1 + x2) / 2,
                (y1 + y2) / 2 - 14,
                text=f"{strip['name']} [Bus {strip['bus_id']}: {strip['start_led']}..{strip['end_led']}]",
                fill="white",
                font=("Segoe UI", 8, "bold"),
            )

    def _on_canvas_click(self, event):
        for idx, strip in enumerate(self.config["strips"]):
            x1, y1 = self._norm_to_canvas(strip["x1"], strip["y1"])
            x2, y2 = self._norm_to_canvas(strip["x2"], strip["y2"])
            if abs(event.x - x1) < 12 and abs(event.y - y1) < 12:
                self.selected_idx = idx
                self.dragging = (idx, "p1")
                self._load_strip_to_form()
                self._redraw_canvas()
                return
            if abs(event.x - x2) < 12 and abs(event.y - y2) < 12:
                self.selected_idx = idx
                self.dragging = (idx, "p2")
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
        self._redraw_canvas()

    def _on_canvas_release(self, _event):
        if self.dragging:
            self.dragging = None
            save_config(self.config)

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
        self._redraw_canvas()
        save_config(self.config)

    def _refresh_strip_list(self):
        self.strip_listbox.delete(0, tk.END)
        for s in self.config["strips"]:
            self.strip_listbox.insert(
                tk.END,
                f"{s['name']} (Bus {s['bus_id']} | LED {s['start_led']}-{s['end_led']} | {s.get('color_order', 'RGB')})",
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
        save_config(self.config)
        self._refresh_strip_list()
        self._redraw_canvas()

    def _add_strip(self):
        self.config["strips"].append(
            {
                "name": f"New Zone {len(self.config['strips']) + 1}",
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
        self._refresh_strip_list()
        self._load_strip_to_form()
        self._redraw_canvas()
        save_config(self.config)

    # --- Auto-Discovery & Hardware Sync Callbacks ---

    def _auto_connect_startup(self):
        if not self.engine.connect(self.com_var.get()):
            self.engine.connect("AUTO")

    def _auto_detect_port(self):
        self.status_lbl.config(text="● Status: Scanning COM ports...", fg="#facc15")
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
        self._apply_and_save()
        if not self.engine.sync_active:
            if not self.engine.connected:
                if not self.engine.connect(self.com_var.get()):
                    messagebox.showerror(
                        "Connection Failed",
                        "Could not connect to OSCAP controller. Try Auto-Detect.",
                    )
                    return
            self.engine.start_sync()
        else:
            self.engine.stop_sync()

    def _handle_engine_sync_changed(self, active: bool):
        def _update_ui():
            if active:
                self.start_btn.config(text="⏹ Stop Live Sync", bg="#dc2626")
                self.status_lbl.config(
                    text=f"● Connected ({self.config['com_port']}) — Live Sync Active",
                    fg="#f4f4f5",
                )
            else:
                self.start_btn.config(text="▶ Start Live Sync", bg="#16a34a")
                if self.engine.connected:
                    self.status_lbl.config(
                        text=f"● Connected ({self.config['com_port']}) — Ready to Begin",
                        fg="#22c55e",
                    )

        self.root.after(0, _update_ui)

    def _handle_engine_conn_changed(self, connected: bool, port: str):
        def _update_ui():
            if connected:
                self.com_var.set(port)
                self.status_lbl.config(
                    text=f"● Connected ({port}) — Ready to Begin", fg="#22c55e"
                )
            else:
                self.start_btn.config(text="▶ Start Live Sync", bg="#16a34a")
                self.status_lbl.config(text="● Status: No Connection", fg="#ef4444")

        self.root.after(0, _update_ui)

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
            messagebox.showinfo(
                "Color Order Updated", f"Detected and saved color order: {order_str}"
            )

        ColorOrderWizard(self.root, self.engine, strip, _on_detected)

    def _open_calibration_wizard(self):
        if not self.config["strips"] or not self._ensure_connected_for_wizard():
            return
        strip = self.config["strips"][self.selected_idx]

        def _on_saved():
            save_config(self.config)
            messagebox.showinfo(
                "Calibration Saved", "Decoupled color profile saved to oscap_config.json."
            )

        ColorCalibrationWizard(self.root, self.engine, self.config, strip, _on_saved)

    def _update_preview_loop(self):
        target = self.config.get("target_fps", 165)
        if self.engine.sync_active:
            actual = self.engine.current_fps
            color = "#22c55e" if actual >= (target * 0.85) else "#facc15"
            self.fps_lbl.config(text=f"FPS: {actual:.1f} / {target}", fg=color)
        else:
            self.fps_lbl.config(text=f"FPS: 0.0 / {target} (Idle)", fg="#a1a1aa")

        if self.debug_lbl is not None:
            t = self.engine.telemetry
            self.debug_lbl.config(
                text=(
                    f"[DEBUG TELEMETRY] CPU: {t.cpu_percent:.2f}% | "
                    f"RAM: {t.ram_mb:.1f} MB | "
                    f"Frame Time: {t.frame_time_ms:.2f} ms | "
                    f"USB: {t.usb_kbps:.1f} KB/s"
                )
            )

        if self.engine.sync_active or self.engine.test_override is not None:
            self._redraw_canvas()
        self.root.after(50, self._update_preview_loop)


def parse_args():
    parser = argparse.ArgumentParser(description="OSCAP — 2D Room Visualizer & Sampling Engine")
    parser.add_argument(
        "-debug",
        "--debug",
        action="store_true",
        help="Enable live hardware resource telemetry (CPU, RAM, Frame Time, USB Bandwidth).",
    )
    return parser.parse_args()


if __name__ == "__main__":
    args = parse_args()
    if args.debug:
        print("[OSCAP DEBUG] Hardware telemetry mode enabled.")
    root = tk.Tk()
    app = OscapVisualizerApp(root, debug=args.debug)
    root.protocol("WM_DELETE_WINDOW", lambda: (app.engine.disconnect(), root.destroy()))
    root.mainloop()