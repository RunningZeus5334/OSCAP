import argparse
import math
import os
import sys
import threading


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

MAX_LEDS_PER_BUS = 300


# --- Bilingual Localization Dictionary (English & Nederlands) ---
I18N = {
    "en": {
        "window_title": "OSCAP Studio — 2D Spatial Mapper & Native Capture Engine (v0.6)",
        "status_searching": "  ● Searching Controller...  ",
        "status_scanning": "  ● Scanning Ports...  ",
        "status_disconnected": "  ● Disconnected  ",
        "status_ready": "  ● {port} • Ready  ",
        "status_active": "  ● {port} • Live Sync Active  ",
        "port_lbl": "Port:",
        "scan_btn": "Scan",
        "start_sync": "▶  Start Live Sync",
        "stop_sync": "⏹  Stop Live Sync",
        "bg_btn": "⬇  Background Service",
        "mapper_title": "2D Spatial Zone Mapper",
        "mapper_sub": "Drag Green/Red ends to resize • Drag middle of strip to move",
        "display_lbl": "Display:",
        "primary_tag": "Primary",
        "primary_display": "PRIMARY DISPLAY",
        "display_n": "DISPLAY {n}",
        "fps_target_fmt": "{w} × {h}  •  {fps} FPS Target",
        "empty_canvas_hint": "No LED zones configured — Click '+ Add Zone' or 'LED Finder' to begin",
        "fps_idle": "FPS:   0.0 / {target} (Idle)",
        "tuning_title": "Live Sampling & Tone-Mapping",
        "tuning_sub": "Real-time zero-latency updates",
        "s_brightness": "Master Brightness",
        "s_smoothing": "EMA Smoothing",
        "instant": "Instant",
        "s_saturation": "HDR Saturation Boost",
        "s_depth": "Edge Sample Depth",
        "fps_lock_lbl": "Target FPS Lock:",
        "set_btn": "Set",
        "presets_lbl": "Presets:",
        "zones_title": "LED Strip Zones",
        "zones_sub": "4 Buses (0–3)",
        "add_zone": "+ Add Zone",
        "dup_zone": "Duplicate",
        "del_zone": "Delete",
        "led_finder_btn": "🔍  LED Count & Zone Finder",
        "insp_title": "Zone Inspector",
        "zone_name": "Zone Name:",
        "bus_channel": "Bus Channel (0–3):",
        "start_led": "Start LED Address:",
        "end_led": "End LED Address:",
        "color_order": "Color Order:",
        "auto_detect_order": "Auto-Detect Order",
        "reverse_dir": "Reverse LED Direction (Flip Start ↔ End)",
        "tools_title": "Alignment & Color Studio",
        "snap_top": "⬆ Top Edge",
        "snap_left": "⬅ Left Edge",
        "snap_right": "➡ Right Edge",
        "snap_bottom": "⬇ Bottom Edge",
        "snap_center": "SNAP TO",
        "open_cal_btn": "🎨  Open 7-Step Color Calibration Studio",
        "save_btn": "💾  Apply & Save Configuration",
        "saved_btn": "✔  Configuration Saved",
        "copy_suffix": "(Copy)",
        "zone_default_name": "Zone {n}",
        # Dialogs & Popups
        "cpp_not_loaded_title": "OSCAP C++ Backend Not Loaded",
        "cpp_not_loaded_msg": "OSCAP is running in Python Fallback mode (no live screen capture).\n\n{err}",
        "cpp_req_title": "C++ Capture Backend Required",
        "cpp_req_msg": "The native C++ library (liboscap_core.so / oscap_core.dll) is not loaded.\n\n{err}",
        "conn_failed_title": "Connection Failed",
        "conn_failed_msg": "Could not connect to OSCAP controller. Check USB cable and click Scan.",
        "auto_disc_title": "OSCAP Auto-Discovery",
        "auto_disc_fail": "No OSCAP controller detected. Check USB cable and firmware.",
        "bg_err_title": "OSCAP Background Service",
        "bg_err_win": "oscap_daemon.exe not found. Please run cpp-backend\\loop\\build.bat first.",
        "bg_err_linux": "Could not start run_background_linux.sh. Build cpp-backend first.",
        "no_zones_title": "No LED Zones Configured",
        "no_zones_msg": "Add at least one LED zone first (or use LED Count & Zone Finder).",
        "ctrl_req_title": "Controller Required",
        "ctrl_req_msg": "Connect to the OSCAP controller first before running a live LED test.",
        "order_saved_title": "Color Order Saved",
        "order_saved_msg": "Detected color order: {order}",
        "cal_saved_title": "Calibration Saved",
        "cal_saved_msg": "Color calibration profile saved to oscap_config.json.",
        # Color Order Wizard
        "cow_title": "OSCAP — Color Order Auto-Detection",
        "cow_step": "STEP {cur} / 3  •  CHANNEL {cur} OF 3",
        "cow_prompt": "Look at your physical LED strip.\nWhich color is glowing right now?",
        "red": "RED",
        "green": "GREEN",
        "blue": "BLUE",
        "cancel": "Cancel",
        "close": "Close",
        "cow_invalid_title": "Invalid Selection",
        "cow_invalid_msg": "You selected '{order}'. Each primary color (Red, Green, Blue) must appear once. Restarting test.",
        # Color Calibration Wizard
        "ccw_title": "OSCAP — 7-Step Color Calibration Studio",
        "ccw_step": "CALIBRATION STEP {cur} OF {total}",
        "prev_btn": "◀ Previous",
        "reset_defaults": "Reset Defaults",
        "next_btn": "Next ▶",
        "save_finish": "✔ Save & Finish",
        # LED Count & Zone Finder Dialog
        "lf_title": "OSCAP — Interactive LED Count & Zone Finder",
        "lf_header": "Find Total Strip Length & Exact Zone Addresses",
        "lf_desc": "Step Start & End LEDs live on your physical strip (-10 / -1 / +1 / +10). Start glows Green, middle glows White, End glows Red.",
        "lf_bus": "Select LED Bus:",
        "lf_start": "Start LED:",
        "lf_end": "End LED:",
        "lf_mode_markers": "Markers (Green → White → Red)",
        "lf_mode_solid": "Solid White",
        "lf_summary": "Bus {bus}  •  LED {start} → {end}  ({count} LEDs lit)",
        "lf_apply_sel": "✔ Apply to Selected Zone",
        "lf_create_new": "➕ Create New Zone",
    },
    "nl": {
        "window_title": "OSCAP Studio — 2D Ruimtelijke Mapper & Native Capture Engine (v0.6)",
        "status_searching": "  ● Controller zoeken...  ",
        "status_scanning": "  ● Poorten scannen...  ",
        "status_disconnected": "  ● Niet verbonden  ",
        "status_ready": "  ● {port} • Gereed  ",
        "status_active": "  ● {port} • Live Sync Actief  ",
        "port_lbl": "Poort:",
        "scan_btn": "Scan",
        "start_sync": "▶  Start Live Sync",
        "stop_sync": "⏹  Stop Live Sync",
        "bg_btn": "⬇  Achtergrondservice",
        "mapper_title": "2D Ruimtelijke Zone Mapper",
        "mapper_sub": "Sleep Groen/Rood uiteinde voor lengte • Sleep midden om strip te verplaatsen",
        "display_lbl": "Scherm:",
        "primary_tag": "Primair",
        "primary_display": "PRIMAIR SCHERM",
        "display_n": "SCHERM {n}",
        "fps_target_fmt": "{w} × {h}  •  {fps} FPS Doel",
        "empty_canvas_hint": "Geen LED-zones ingesteld — Klik op '+ Zone toevoegen' of 'LED-zoeker'",
        "fps_idle": "FPS:   0.0 / {target} (Inactief)",
        "tuning_title": "Live Sampling & Kleurweergave",
        "tuning_sub": "Real-time updates zonder vertraging",
        "s_brightness": "Totale Helderheid",
        "s_smoothing": "EMA Vloeiendheid",
        "instant": "Direct",
        "s_saturation": "HDR Verzadiging Boost",
        "s_depth": "Rand Sample-diepte",
        "fps_lock_lbl": "Doel FPS Limiet:",
        "set_btn": "Zet",
        "presets_lbl": "Presets:",
        "zones_title": "LED-strip Zones",
        "zones_sub": "4 Bussen (0–3)",
        "add_zone": "+ Zone toevoegen",
        "dup_zone": "Dupliceer",
        "del_zone": "Verwijder",
        "led_finder_btn": "🔍  LED-teller & Zonezoeker",
        "insp_title": "Zone Eigenschappen",
        "zone_name": "Zonenaam:",
        "bus_channel": "Buskanaal (0–3):",
        "start_led": "Start LED-adres:",
        "end_led": "Eind LED-adres:",
        "color_order": "Kleurvolgorde:",
        "auto_detect_order": "Detecteer Volgorde",
        "reverse_dir": "Draai LED-richting om (Start ↔ Eind)",
        "tools_title": "Uitlijning & Kleurstudio",
        "snap_top": "⬆ Bovenrand",
        "snap_left": "⬅ Linkerrand",
        "snap_right": "➡ Rechterrand",
        "snap_bottom": "⬇ Onderrand",
        "snap_center": "UITLIJNEN",
        "open_cal_btn": "🎨  Open 7-Staps Kleurkalibratie Studio",
        "save_btn": "💾  Toepassen & Opslaan",
        "saved_btn": "✔  Configuratie Opgeslagen",
        "copy_suffix": "(Kopie)",
        "zone_default_name": "Zone {n}",
        # Dialogs & Popups
        "cpp_not_loaded_title": "OSCAP C++ Backend Niet Geladen",
        "cpp_not_loaded_msg": "OSCAP draait in Python Fallback-modus (geen live schermopname).\n\n{err}",
        "cpp_req_title": "C++ Capture Backend Vereist",
        "cpp_req_msg": "De native C++ library (liboscap_core.so / oscap_core.dll) is niet geladen.\n\n{err}",
        "conn_failed_title": "Verbinding Mislukt",
        "conn_failed_msg": "Kon niet verbinden met de OSCAP-controller. Controleer de USB-kabel en klik op Scan.",
        "auto_disc_title": "OSCAP Auto-Detectie",
        "auto_disc_fail": "Geen OSCAP-controller gevonden. Controleer USB-kabel en firmware.",
        "bg_err_title": "OSCAP Achtergrondservice",
        "bg_err_win": "oscap_daemon.exe niet gevonden. Draai eerst cpp-backend\\loop\\build.bat.",
        "bg_err_linux": "Kon run_background_linux.sh niet starten. Compileer eerst cpp-backend.",
        "no_zones_title": "Geen LED-zones Ingesteld",
        "no_zones_msg": "Voeg eerst minimaal één LED-zone toe (of gebruik de LED-teller & Zonezoeker).",
        "ctrl_req_title": "Controller Vereist",
        "ctrl_req_msg": "Verbind eerst met de OSCAP-controller voordat je een live LED-test uitvoert.",
        "order_saved_title": "Kleurvolgorde Opgeslagen",
        "order_saved_msg": "Gedetecteerde kleurvolgorde: {order}",
        "cal_saved_title": "Kalibratie Opgeslagen",
        "cal_saved_msg": "Kleurkalibratieprofiel opgeslagen in oscap_config.json.",
        # Color Order Wizard
        "cow_title": "OSCAP — Kleurvolgorde Auto-Detectie",
        "cow_step": "STAP {cur} / 3  •  KANAAL {cur} VAN 3",
        "cow_prompt": "Kijk naar je fysieke LED-strip.\nWelke kleur brandt er op dit moment?",
        "red": "ROOD",
        "green": "GROEN",
        "blue": "BLAUW",
        "cancel": "Annuleren",
        "close": "Sluiten",
        "cow_invalid_title": "Ongeldige Selectie",
        "cow_invalid_msg": "Je koos '{order}'. Elke primaire kleur (Rood, Groen, Blauw) moet één keer voorkomen. Test start opnieuw.",
        # Color Calibration Wizard
        "ccw_title": "OSCAP — 7-Staps Kleurkalibratie Studio",
        "ccw_step": "KALIBRATIESTAP {cur} VAN {total}",
        "prev_btn": "◀ Vorige",
        "reset_defaults": "Standaardwaarden",
        "next_btn": "Volgende ▶",
        "save_finish": "✔ Opslaan & Sluiten",
        # LED Count & Zone Finder Dialog
        "lf_title": "OSCAP — Interactieve LED-teller & Zonezoeker",
        "lf_header": "Vind Totale Striplengte & Exacte Zone-adressen",
        "lf_desc": "Verstel Start & Eind LED live op je strip (-10 / -1 / +1 / +10). Start brandt Groen, midden Wit, Eind Rood.",
        "lf_bus": "Kies LED-bus:",
        "lf_start": "Start LED:",
        "lf_end": "Eind LED:",
        "lf_mode_markers": "Markeringen (Groen → Wit → Rood)",
        "lf_mode_solid": "Volledig Wit",
        "lf_summary": "Bus {bus}  •  LED {start} → {end}  ({count} LEDs aan)",
        "lf_apply_sel": "✔ Toepassen op Geselecteerde Zone",
        "lf_create_new": "➕ Nieuwe Zone Aanmaken",
    },
}


def tr_lang(lang: str, key: str, **kwargs) -> str:
    table = I18N.get(lang, I18N["en"])
    template = table.get(key, I18N["en"].get(key, key))
    return template.format(**kwargs) if kwargs else template


def point_to_segment_dist(px: float, py: float, x1: float, y1: float, x2: float, y2: float) -> float:
    dx = x2 - x1
    dy = y2 - y1
    len_sq = dx * dx + dy * dy
    if len_sq <= 1e-6:
        return math.hypot(px - x1, py - y1)
    t = max(0.0, min(1.0, ((px - x1) * dx + (py - y1) * dy) / len_sq))
    proj_x = x1 + t * dx
    proj_y = y1 + t * dy
    return math.hypot(px - proj_x, py - proj_y)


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
            disabledforeground=TEXT_MUTED,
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

        self.track.create_line(pad, cy, w - pad, cy, fill="#1E293B", width=4, capstyle=tk.ROUND)
        self.track.create_line(pad, cy, kx, cy, fill=self.accent, width=4, capstyle=tk.ROUND)
        self.track.create_oval(kx - 7, cy - 7, kx + 7, cy + 7, fill="#0F172A", outline=self.accent, width=2)
        self.track.create_oval(kx - 3, cy - 3, kx + 3, cy + 3, fill=TEXT_PRIMARY, outline="")


class LedZoneFinderDialog(tk.Toplevel):
    """Interactive live LED counter & zone boundary finder with -10/-1/+1/+10 stepping."""

    def __init__(
        self,
        parent: tk.Tk,
        engine: OscapEngine,
        lang: str,
        initial_bus: int = 0,
        initial_start: int = 0,
        initial_end: int = 29,
        color_order: str = "RGB",
        has_selected_zone: bool = False,
        on_apply_selected=None,
        on_create_zone=None,
    ):
        super().__init__(parent)
        self.parent_win = parent
        self.engine = engine
        self.lang = lang
        self.color_order = color_order
        self.has_selected_zone = has_selected_zone
        self.on_apply_selected = on_apply_selected
        self.on_create_zone = on_create_zone

        self.title(tr_lang(lang, "lf_title"))
        self.geometry("540x430")
        self.configure(bg=BG_ROOT)
        self.resizable(False, False)
        self.transient(parent)
        self.grab_set()

        self.bus_var = tk.IntVar(value=max(0, min(3, int(initial_bus))))
        self.start_var = tk.IntVar(value=max(0, min(MAX_LEDS_PER_BUS - 1, int(initial_start))))
        self.end_var = tk.IntVar(value=max(0, min(MAX_LEDS_PER_BUS - 1, int(initial_end))))
        self.marker_mode_var = tk.BooleanVar(value=True)

        card = tk.Frame(self, bg=BG_CARD, highlightbackground=BORDER_SUBTLE, highlightthickness=1, padx=22, pady=18)
        card.pack(fill=tk.BOTH, expand=True, padx=14, pady=14)

        tk.Label(
            card, text=tr_lang(lang, "lf_header"), fg=TEXT_PRIMARY, bg=BG_CARD, font=("Segoe UI", 12, "bold")
        ).pack(anchor="w")
        tk.Label(
            card,
            text=tr_lang(lang, "lf_desc"),
            fg=TEXT_SECONDARY,
            bg=BG_CARD,
            font=("Segoe UI", 9),
            wraplength=475,
            justify="left",
        ).pack(anchor="w", pady=(4, 14))

        # Bus Selector (0..3)
        bus_row = tk.Frame(card, bg=BG_CARD)
        bus_row.pack(fill=tk.X, pady=(0, 12))
        tk.Label(
            bus_row, text=tr_lang(lang, "lf_bus"), fg=TEXT_SECONDARY, bg=BG_CARD, font=("Segoe UI", 9, "bold"), width=14, anchor="w"
        ).pack(side=tk.LEFT)

        self.bus_btns = []
        for b_idx in range(4):
            btn = FlatButton(
                bus_row,
                text=f"Bus {b_idx}",
                width=8,
                pady=4,
                font=("Consolas", 9, "bold"),
                command=lambda b=b_idx: self._select_bus(b),
            )
            btn.pack(side=tk.LEFT, padx=3)
            self.bus_btns.append(btn)

        # Start LED Row (-10, -1, Entry, +1, +10)
        self._build_stepper_row(card, tr_lang(lang, "lf_start"), self.start_var, is_start=True)

        # End LED Row (-10, -1, Entry, +1, +10)
        self._build_stepper_row(card, tr_lang(lang, "lf_end"), self.end_var, is_start=False)

        # Pattern Mode Switch
        mode_row = tk.Frame(card, bg=BG_CARD)
        mode_row.pack(fill=tk.X, pady=(8, 8))
        tk.Radiobutton(
            mode_row,
            text=tr_lang(lang, "lf_mode_markers"),
            variable=self.marker_mode_var,
            value=True,
            fg=TEXT_PRIMARY,
            bg=BG_CARD,
            activebackground=BG_CARD,
            activeforeground=TEXT_PRIMARY,
            selectcolor=BG_INPUT,
            font=("Segoe UI", 9),
            command=self._push_pattern,
        ).pack(side=tk.LEFT, padx=(0, 14))
        tk.Radiobutton(
            mode_row,
            text=tr_lang(lang, "lf_mode_solid"),
            variable=self.marker_mode_var,
            value=False,
            fg=TEXT_PRIMARY,
            bg=BG_CARD,
            activebackground=BG_CARD,
            activeforeground=TEXT_PRIMARY,
            selectcolor=BG_INPUT,
            font=("Segoe UI", 9),
            command=self._push_pattern,
        ).pack(side=tk.LEFT)

        # Live Summary Pill
        self.summary_lbl = tk.Label(
            card,
            text="",
            fg=ACCENT_CYAN,
            bg=BG_INPUT,
            pady=7,
            font=("Consolas", 10, "bold"),
        )
        self.summary_lbl.pack(fill=tk.X, pady=(6, 12))

        # Bottom Actions
        act_row = tk.Frame(card, bg=BG_CARD)
        act_row.pack(side=tk.BOTTOM, fill=tk.X)

        apply_btn = FlatButton(
            act_row,
            text=tr_lang(lang, "lf_apply_sel"),
            bg="#0369A1" if has_selected_zone else BG_ELEVATED,
            hover_bg="#0284C7",
            padx=12,
            pady=6,
            font=("Segoe UI", 9, "bold"),
            state=tk.NORMAL if has_selected_zone else tk.DISABLED,
            command=self._apply_to_selected,
        )
        apply_btn.pack(side=tk.LEFT)

        FlatButton(
            act_row,
            text=tr_lang(lang, "lf_create_new"),
            bg="#059669",
            hover_bg=ACCENT_GREEN,
            padx=12,
            pady=6,
            font=("Segoe UI", 9, "bold"),
            command=self._create_new_zone,
        ).pack(side=tk.LEFT, padx=8)

        FlatButton(
            act_row,
            text=tr_lang(lang, "close"),
            bg=BG_ELEVATED,
            hover_bg="#334155",
            fg=TEXT_SECONDARY,
            padx=14,
            pady=6,
            font=("Segoe UI", 9),
            command=self._close,
        ).pack(side=tk.RIGHT)

        self.protocol("WM_DELETE_WINDOW", self._close)
        self._update_bus_btn_styles()
        self._push_pattern()

    def _build_stepper_row(self, parent, label_text: str, var: tk.IntVar, is_start: bool):
        row = tk.Frame(parent, bg=BG_CARD)
        row.pack(fill=tk.X, pady=5)

        tk.Label(
            row, text=label_text, fg=TEXT_SECONDARY, bg=BG_CARD, font=("Segoe UI", 9, "bold"), width=14, anchor="w"
        ).pack(side=tk.LEFT)

        for delta, txt in ((-10, "-10"), (-1, "-1")):
            FlatButton(
                row,
                text=txt,
                width=5,
                pady=4,
                bg=BG_ELEVATED,
                hover_bg="#334155",
                font=("Consolas", 9, "bold"),
                command=lambda d=delta, s=is_start: self._step_value(s, d),
            ).pack(side=tk.LEFT, padx=2)

        spin = tk.Spinbox(
            row,
            from_=0,
            to=MAX_LEDS_PER_BUS - 1,
            textvariable=var,
            width=7,
            justify="center",
            bg=BG_INPUT,
            fg=ACCENT_GREEN if is_start else ACCENT_RED,
            insertbackground=TEXT_PRIMARY,
            buttonbackground=BG_ELEVATED,
            relief=tk.FLAT,
            font=("Consolas", 11, "bold"),
            command=self._on_manual_entry,
        )
        spin.pack(side=tk.LEFT, padx=6)
        spin.bind("<Return>", lambda _e: self._on_manual_entry())
        spin.bind("<FocusOut>", lambda _e: self._on_manual_entry())

        for delta, txt in ((1, "+1"), (10, "+10")):
            FlatButton(
                row,
                text=txt,
                width=5,
                pady=4,
                bg=BG_ELEVATED,
                hover_bg="#334155",
                font=("Consolas", 9, "bold"),
                command=lambda d=delta, s=is_start: self._step_value(s, d),
            ).pack(side=tk.LEFT, padx=2)

    def _select_bus(self, new_bus: int):
        old_bus = int(self.bus_var.get())
        if old_bus != new_bus:
            # Turn off LEDs on previous bus before switching
            zeros = np.zeros((MAX_LEDS_PER_BUS, 3), dtype=np.uint8)
            self.engine.set_test_override(old_bus, zeros, raw=True, color_order=self.color_order)
        self.bus_var.set(new_bus)
        self._update_bus_btn_styles()
        self._push_pattern()

    def _update_bus_btn_styles(self):
        cur = int(self.bus_var.get())
        for idx, btn in enumerate(self.bus_btns):
            if idx == cur:
                btn.set_colors(ACCENT_INDIGO, "#818CF8")
            else:
                btn.set_colors(BG_ELEVATED, "#334155")

    def _step_value(self, is_start: bool, delta: int):
        self._sanitize_vars()
        if is_start:
            nv = max(0, min(MAX_LEDS_PER_BUS - 1, self.start_var.get() + delta))
            self.start_var.set(nv)
            if nv > self.end_var.get():
                self.end_var.set(nv)
        else:
            nv = max(0, min(MAX_LEDS_PER_BUS - 1, self.end_var.get() + delta))
            self.end_var.set(nv)
            if nv < self.start_var.get():
                self.start_var.set(nv)
        self._push_pattern()

    def _on_manual_entry(self):
        self._sanitize_vars()
        self._push_pattern()

    def _sanitize_vars(self):
        try:
            s = int(self.start_var.get())
        except Exception:
            s = 0
        try:
            e = int(self.end_var.get())
        except Exception:
            e = s
        s = max(0, min(MAX_LEDS_PER_BUS - 1, s))
        e = max(0, min(MAX_LEDS_PER_BUS - 1, e))
        if s > e:
            s, e = e, s
        self.start_var.set(s)
        self.end_var.set(e)

    def _push_pattern(self):
        self._sanitize_vars()
        bus = int(self.bus_var.get())
        s = int(self.start_var.get())
        e = int(self.end_var.get())
        count = e - s + 1

        self.summary_lbl.config(
            text=tr_lang(self.lang, "lf_summary", bus=bus, start=s, end=e, count=count)
        )

        # Send full MAX_LEDS_PER_BUS buffer so decrementing End LED immediately clears higher LEDs
        frame = np.zeros((MAX_LEDS_PER_BUS, 3), dtype=np.uint8)
        if self.marker_mode_var.get():
            frame[s : e + 1] = [180, 210, 255]  # Crisp cool white body
            frame[s] = [0, 255, 0]              # Bright Green Start LED
            if e > s:
                frame[e] = [255, 0, 0]          # Bright Red End LED
        else:
            frame[s : e + 1] = [255, 255, 255]

        self.engine.set_test_override(bus, frame, raw=True, color_order=self.color_order)

    def _apply_to_selected(self):
        self._sanitize_vars()
        bus, s, e = int(self.bus_var.get()), int(self.start_var.get()), int(self.end_var.get())
        cb = self.on_apply_selected
        self._close()
        if cb:
            cb(bus, s, e)

    def _create_new_zone(self):
        self._sanitize_vars()
        bus, s, e = int(self.bus_var.get()), int(self.start_var.get()), int(self.end_var.get())
        cb = self.on_create_zone
        self._close()
        if cb:
            cb(bus, s, e)

    def _close(self):
        try:
            self.grab_release()
        except Exception:
            pass
        # Clear LEDs on active test bus before closing
        zeros = np.zeros((MAX_LEDS_PER_BUS, 3), dtype=np.uint8)
        self.engine.set_test_override(int(self.bus_var.get()), zeros, raw=True, color_order=self.color_order)
        self.engine.clear_test_override()
        self.destroy()
        self.parent_win.lift()


class ColorOrderWizard(tk.Toplevel):
    """Modern 3-step interactive color order auto-detection wizard."""

    STEPS = [
        np.array([255.0, 0.0, 0.0]),
        np.array([0.0, 255.0, 0.0]),
        np.array([0.0, 0.0, 255.0]),
    ]

    def __init__(self, parent: tk.Tk, engine: OscapEngine, strip: dict, lang: str, on_detected):
        super().__init__(parent)
        self.parent_win = parent
        self.lang = lang
        self.title(tr_lang(lang, "cow_title"))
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
            text=tr_lang(lang, "cow_prompt"),
            fg=TEXT_PRIMARY,
            bg=BG_CARD,
            font=("Segoe UI", 12, "bold"),
            justify="center",
        ).pack(pady=(4, 18))

        btn_frame = tk.Frame(card, bg=BG_CARD)
        btn_frame.pack(pady=4)

        FlatButton(
            btn_frame,
            text=tr_lang(lang, "red"),
            bg="#DC2626",
            hover_bg="#EF4444",
            width=10,
            height=2,
            font=("Segoe UI", 10, "bold"),
            command=lambda: self._record_answer("R"),
        ).pack(side=tk.LEFT, padx=8)

        FlatButton(
            btn_frame,
            text=tr_lang(lang, "green"),
            bg="#059669",
            hover_bg="#10B981",
            width=10,
            height=2,
            font=("Segoe UI", 10, "bold"),
            command=lambda: self._record_answer("G"),
        ).pack(side=tk.LEFT, padx=8)

        FlatButton(
            btn_frame,
            text=tr_lang(lang, "blue"),
            bg="#2563EB",
            hover_bg="#3B82F6",
            width=10,
            height=2,
            font=("Segoe UI", 10, "bold"),
            command=lambda: self._record_answer("B"),
        ).pack(side=tk.LEFT, padx=8)

        FlatButton(
            card,
            text=tr_lang(lang, "cancel"),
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
        raw_rgb = self.STEPS[self.step_idx]
        self.step_label.config(text=tr_lang(self.lang, "cow_step", cur=self.step_idx + 1))
        frame = np.zeros((self.total_leds, 3), dtype=np.float32)
        s0 = min(self.strip["start_led"], self.strip["end_led"])
        s1 = max(self.strip["start_led"], self.strip["end_led"])
        frame[s0 : s1 + 1] = raw_rgb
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
                tr_lang(self.lang, "cow_invalid_title"),
                tr_lang(self.lang, "cow_invalid_msg", order=detected_order),
                parent=self,
            )
            self.step_idx = 0
            self.observed_channels.clear()
            self._apply_step()
            return

        # Close modal & release grab BEFORE showing confirmation popup so popup never hides behind on Linux
        cb = self.on_detected
        self._close()
        self.parent_win.update_idletasks()
        if cb:
            cb(detected_order)

    def _close(self):
        try:
            self.grab_release()
        except Exception:
            pass
        self.engine.clear_test_override()
        self.destroy()
        self.parent_win.lift()


class ColorCalibrationWizard(tk.Toplevel):
    """7-step decoupled color calibration studio."""

    SWATCHES_EN = [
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

    SWATCHES_NL = [
        {
            "name": "1. Puur Wit Referentie (Witbalans)",
            "desc": "Stel RGB-gains af totdat de strip helder, neutraal wit licht geeft.",
            "rgb": (255, 255, 255),
            "hex": "#ffffff",
            "controls": [
                ("Rood Gain", "gain_r", 0.30, 1.00, 0.02, lambda v: f"{v:.2f}"),
                ("Groen Gain", "gain_g", 0.30, 1.00, 0.02, lambda v: f"{v:.2f}"),
                ("Blauw Gain", "gain_b", 0.30, 1.00, 0.02, lambda v: f"{v:.2f}"),
            ],
        },
        {
            "name": "2. 50% Neutraal Grijs (Midtone Gamma)",
            "desc": "Balanceer gamma zodat grijs geen groene of paarse gloed vertoont.",
            "rgb": (128, 128, 128),
            "hex": "#808080",
            "controls": [
                ("Rood Gamma", "gamma_r", 0.60, 2.20, 0.02, lambda v: f"{v:.2f}"),
                ("Groen Gamma", "gamma_g", 0.60, 2.20, 0.02, lambda v: f"{v:.2f}"),
                ("Blauw Gamma", "gamma_b", 0.60, 2.20, 0.02, lambda v: f"{v:.2f}"),
            ],
        },
        {
            "name": "3. Puur Geel Referentie (Selectieve Tint)",
            "desc": "Corrigeer warme tinten als geel te groenig oogt (wit & grijs blijven vast).",
            "rgb": (255, 255, 0),
            "hex": "#ffff00",
            "controls": [
                ("Warme Tintverschuiving", "hue_shift_warm", -25.0, 25.0, 0.5, lambda v: f"{v:+.1f}°"),
            ],
        },
        {
            "name": "4. Warm Oranje Referentie (Selectieve Tint)",
            "desc": "Stel warme tint fijn af zodat oranje diep blijft zonder geel te worden.",
            "rgb": (255, 110, 0),
            "hex": "#ff6e00",
            "controls": [
                ("Warme Tintverschuiving", "hue_shift_warm", -25.0, 25.0, 0.5, lambda v: f"{v:+.1f}°"),
            ],
        },
        {
            "name": "5. Helder Cyaan Referentie (Selectieve Tint)",
            "desc": "Verschuif cyaan richting hemelsblauw als water/lucht te groen lijkt.",
            "rgb": (0, 210, 255),
            "hex": "#00d2ff",
            "controls": [
                ("Cyaan Tintverschuiving", "hue_shift_cyan", -25.0, 25.0, 0.5, lambda v: f"{v:+.1f}°"),
            ],
        },
        {
            "name": "6. Diep Paars Referentie (Selectieve Tint)",
            "desc": "Verschuif violet richting magenta als blauw overheerst in paarse tinten.",
            "rgb": (165, 0, 255),
            "hex": "#a500ff",
            "controls": [
                ("Paars Tintverschuiving", "hue_shift_purple", -25.0, 25.0, 0.5, lambda v: f"{v:+.1f}°"),
            ],
        },
        {
            "name": "7. Donkere Schaduw Drempel (Zwartpunt)",
            "desc": "Verhoog drempel zodat bijna-zwarte scènes volledig doven zonder restgloed.",
            "rgb": (10, 10, 10),
            "hex": "#0a0a0a",
            "controls": [
                ("Zwartdrempel", "black_cutoff", 0.0, 25.0, 0.5, lambda v: f"{v:.1f}"),
            ],
        },
    ]

    def __init__(self, parent: tk.Tk, engine: OscapEngine, config: dict, strip: dict, lang: str, on_saved):
        super().__init__(parent)
        self.parent_win = parent
        self.lang = lang
        self.swatches = self.SWATCHES_NL if lang == "nl" else self.SWATCHES_EN

        self.title(tr_lang(lang, "ccw_title"))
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
            nav_frame, text=tr_lang(lang, "prev_btn"), width=11, pady=5, bg=BG_ELEVATED, hover_bg="#334155",
            font=("Segoe UI", 9, "bold"), command=self._prev_swatch
        )
        self.prev_btn.pack(side=tk.LEFT)

        FlatButton(
            nav_frame, text=tr_lang(lang, "reset_defaults"), width=15, pady=5, bg=BG_ELEVATED, hover_bg="#334155",
            fg=TEXT_SECONDARY, font=("Segoe UI", 9), command=self._reset_defaults
        ).pack(side=tk.LEFT, padx=8)

        self.next_btn = FlatButton(
            nav_frame,
            text=tr_lang(lang, "next_btn"),
            width=16,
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
        swatch = self.swatches[self.swatch_idx]
        r, g, b = swatch["rgb"]
        self.step_pill.config(
            text=tr_lang(self.lang, "ccw_step", cur=self.swatch_idx + 1, total=len(self.swatches))
        )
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
        if self.swatch_idx == len(self.swatches) - 1:
            self.next_btn.config(text=tr_lang(self.lang, "save_finish"))
            self.next_btn.set_colors("#059669", ACCENT_GREEN)
        else:
            self.next_btn.config(text=tr_lang(self.lang, "next_btn"))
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
        rgb = np.array(self.swatches[self.swatch_idx]["rgb"], dtype=np.float32)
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
        if self.swatch_idx < len(self.swatches) - 1:
            self.swatch_idx += 1
            self._render_swatch()
        else:
            # Close modal window FIRST so confirmation dialog pops cleanly to the foreground on Linux
            cb = self.on_saved
            self._close()
            self.parent_win.update_idletasks()
            if cb:
                cb()

    def _close(self):
        try:
            self.grab_release()
        except Exception:
            pass
        self.engine.clear_test_override()
        self.destroy()
        self.parent_win.lift()


class OscapVisualizerApp:
    def __init__(self, root: tk.Tk, debug: bool = False):
        self.root = root
        self.debug = debug
        self.config = load_config()
        self.lang = self.config.get("language", "en")
        if self.lang not in ("en", "nl"):
            self.lang = "en"

        self.root.title(self.tr("window_title"))
        self.root.geometry("1240x825")
        self.root.minsize(1180, 775)
        self.root.configure(bg=BG_ROOT)

        self.engine = OscapEngine(self.config, debug=debug)
        self.engine.on_sync_state_changed = self._handle_engine_sync_changed
        self.engine.on_connection_changed = self._handle_engine_conn_changed

        self.selected_idx = 0
        self.dragging = None
        self._connect_busy = False
        self.monitors = []

        # 2D Spatial Canvas Geometry
        self.canvas_w = 740
        self.canvas_h = 420
        self.mon_x0, self.mon_y0 = 125, 64
        self.mon_x1, self.mon_y1 = 615, 334

        self._configure_ttk_theme()
        self._refresh_monitors_data()
        self._update_monitor_canvas_rect()
        self._build_ui()
        self._refresh_strip_list()
        self._load_strip_to_form()
        self._redraw_canvas()

        self._update_preview_loop()
        self.root.after(120, self._auto_connect_startup)

    def tr(self, key: str, **kwargs) -> str:
        return tr_lang(self.lang, key, **kwargs)

    def _set_language(self, new_lang: str):
        if new_lang not in ("en", "nl") or new_lang == self.lang:
            return
        self.lang = new_lang
        self.config["language"] = new_lang
        self.root.title(self.tr("window_title"))

        cur_port = self.com_var.get()
        for w in self.root.winfo_children():
            w.destroy()
        self._build_ui()
        self.com_var.set(cur_port)
        self._refresh_strip_list()
        self._load_strip_to_form()
        self._sync_header_status_labels()
        self._redraw_canvas()

    def _sync_header_status_labels(self):
        if self.engine.sync_active:
            self.start_btn.config(text=self.tr("stop_sync"))
            self.start_btn.set_colors("#DC2626", ACCENT_RED)
            self.status_pill.config(
                text=self.tr("status_active", port=self.config.get("com_port", "AUTO")),
                fg=ACCENT_CYAN,
            )
        elif self.engine.connected:
            self.start_btn.config(text=self.tr("start_sync"))
            self.start_btn.set_colors("#059669", ACCENT_GREEN)
            self.status_pill.config(
                text=self.tr("status_ready", port=self.config.get("com_port", "AUTO")),
                fg=ACCENT_GREEN,
            )
        else:
            self.start_btn.config(text=self.tr("start_sync"))
            self.start_btn.set_colors("#059669", ACCENT_GREEN)
            self.status_pill.config(text=self.tr("status_disconnected"), fg=ACCENT_RED)

    def _refresh_monitors_data(self):
        fallback_w = max(800, self.root.winfo_screenwidth())
        fallback_h = max(600, self.root.winfo_screenheight())
        self.monitors = self.engine.get_monitors(fallback_res=(fallback_w, fallback_h))
        cur_idx = int(self.config.get("monitor_idx", 0))
        if cur_idx < 0 or cur_idx >= len(self.monitors):
            self.config["monitor_idx"] = 0

    def _clean_monitor_name(self, m: dict) -> str:
        raw = (m.get("name") or "").strip()
        if not raw or raw.lower() in ("generic pnp monitor", f"display {m['index'] + 1}".lower()):
            return ""
        return raw

    def _format_monitor_choice(self, m: dict) -> str:
        idx = m["index"]
        prim = f" ({self.tr('primary_tag')})" if m.get("is_primary") else ""
        clean_name = self._clean_monitor_name(m)
        prefix = f"{idx + 1}: {clean_name}" if clean_name else f"{self.tr('display_n', n=idx + 1).title()}"
        return f"{prefix} — {m['width']} × {m['height']}{prim}"

    def _current_monitor_info(self) -> dict:
        if not self.monitors:
            self._refresh_monitors_data()
        idx = int(self.config.get("monitor_idx", 0))
        for m in self.monitors:
            if m["index"] == idx:
                return m
        return self.monitors[0]

    def _update_monitor_canvas_rect(self):
        """Scales the 2D monitor frame to match the selected display's aspect ratio (landscape or portrait)."""
        mon_info = self._current_monitor_info()
        mw = max(1, int(mon_info.get("width", 1920)))
        mh = max(1, int(mon_info.get("height", 1080)))

        max_box_w = 560.0
        max_box_h = 285.0
        scale = min(max_box_w / mw, max_box_h / mh)

        disp_w = max(90, int(round(mw * scale)))
        disp_h = max(90, int(round(mh * scale)))

        center_x = self.canvas_w * 0.5
        center_y = 192.0  # Leaves room above for top labels and below for monitor stand

        self.mon_x0 = int(round(center_x - disp_w * 0.5))
        self.mon_y0 = int(round(center_y - disp_h * 0.5))
        self.mon_x1 = self.mon_x0 + disp_w
        self.mon_y1 = self.mon_y0 + disp_h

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

        # Brand Badge + Title + Language Switcher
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
        self.engine_pill.pack(side=tk.LEFT, padx=(12, 10))

        # EN / NL Language Toggle Pill
        lang_box = tk.Frame(brand_frame, bg=BG_INPUT, padx=2, pady=2)
        lang_box.pack(side=tk.LEFT)
        FlatButton(
            lang_box,
            text="EN",
            bg=ACCENT_INDIGO if self.lang == "en" else BG_INPUT,
            hover_bg="#818CF8" if self.lang == "en" else BG_ELEVATED,
            fg=TEXT_PRIMARY if self.lang == "en" else TEXT_SECONDARY,
            padx=7,
            pady=2,
            font=("Consolas", 8, "bold"),
            command=lambda: self._set_language("en"),
        ).pack(side=tk.LEFT)
        FlatButton(
            lang_box,
            text="NL",
            bg=ACCENT_INDIGO if self.lang == "nl" else BG_INPUT,
            hover_bg="#818CF8" if self.lang == "nl" else BG_ELEVATED,
            fg=TEXT_PRIMARY if self.lang == "nl" else TEXT_SECONDARY,
            padx=7,
            pady=2,
            font=("Consolas", 8, "bold"),
            command=lambda: self._set_language("nl"),
        ).pack(side=tk.LEFT)

        # Right Header Controls: Connection + Port + Start/Stop + Background
        ctrl_bar = tk.Frame(topbar, bg=BG_CARD)
        ctrl_bar.pack(side=tk.RIGHT, pady=10)

        self.status_pill = tk.Label(
            ctrl_bar,
            text=self.tr("status_searching"),
            fg=ACCENT_AMBER,
            bg=BG_INPUT,
            font=("Segoe UI", 9, "bold"),
            pady=4,
        )
        self.status_pill.pack(side=tk.LEFT, padx=(0, 10))

        tk.Label(ctrl_bar, text=self.tr("port_lbl"), fg=TEXT_SECONDARY, bg=BG_CARD, font=("Segoe UI", 9)).pack(
            side=tk.LEFT, padx=(0, 4)
        )
        self.com_var = tk.StringVar(value=self.config.get("com_port", "AUTO"))
        self.port_combo = ttk.Combobox(
            ctrl_bar,
            textvariable=self.com_var,
            values=["AUTO"] + list_candidate_ports(),
            width=11 if sys.platform.startswith("linux") else 8,
            style="Dark.TCombobox",
        )
        self.port_combo.pack(side=tk.LEFT, padx=(0, 6))

        self.scan_btn = FlatButton(
            ctrl_bar,
            text=self.tr("scan_btn"),
            bg=BG_ELEVATED,
            hover_bg="#334155",
            padx=10,
            pady=4,
            font=("Segoe UI", 8, "bold"),
            command=self._auto_detect_port,
        )
        self.scan_btn.pack(side=tk.LEFT, padx=(0, 10))

        self.start_btn = FlatButton(
            ctrl_bar,
            text=self.tr("start_sync"),
            bg="#059669",
            hover_bg=ACCENT_GREEN,
            padx=14,
            pady=5,
            font=("Segoe UI", 9, "bold"),
            command=self._toggle_engine,
        )
        self.start_btn.pack(side=tk.LEFT)

        FlatButton(
            ctrl_bar,
            text=self.tr("bg_btn"),
            bg=BG_ELEVATED,
            hover_bg="#334155",
            fg=ACCENT_CYAN,
            padx=11,
            pady=5,
            font=("Segoe UI", 8, "bold"),
            command=self._switch_to_background_service,
        ).pack(side=tk.LEFT, padx=(8, 0))

        # ================= MAIN BODY CONTAINER =================
        body = tk.Frame(self.root, bg=BG_ROOT)
        body.pack(fill=tk.BOTH, expand=True, padx=14, pady=12)

        # LEFT COLUMN: 2D Spatial Mapper + Monitor Selector + Telemetry + Sliders
        left_col = tk.Frame(body, bg=BG_ROOT)
        left_col.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=(0, 12))

        mapper_card = self._make_card(
            left_col,
            title=self.tr("mapper_title"),
            subtitle=self.tr("mapper_sub"),
            fill=tk.X,
        )

        # Display / Monitor Selector Toolbar
        disp_bar = tk.Frame(mapper_card, bg=BG_CARD)
        disp_bar.pack(fill=tk.X, pady=(0, 8))

        tk.Label(
            disp_bar, text=self.tr("display_lbl"), fg=TEXT_SECONDARY, bg=BG_CARD, font=("Segoe UI", 9, "bold")
        ).pack(side=tk.LEFT, padx=(0, 6))

        mon_choices = [self._format_monitor_choice(m) for m in self.monitors]
        cur_mon_idx = min(max(0, int(self.config.get("monitor_idx", 0))), max(0, len(mon_choices) - 1))
        self.monitor_var = tk.StringVar(value=mon_choices[cur_mon_idx] if mon_choices else "")

        self.monitor_combo = ttk.Combobox(
            disp_bar,
            textvariable=self.monitor_var,
            values=mon_choices,
            state="readonly",
            width=42,
            style="Dark.TCombobox",
        )
        self.monitor_combo.pack(side=tk.LEFT)
        self.monitor_combo.bind("<<ComboboxSelected>>", self._on_monitor_selected)

        FlatButton(
            disp_bar,
            text="↻",
            bg=BG_ELEVATED,
            hover_bg="#334155",
            padx=8,
            pady=2,
            font=("Segoe UI", 9, "bold"),
            command=self._on_refresh_monitors_clicked,
        ).pack(side=tk.LEFT, padx=(6, 0))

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
            text=self.tr("fps_idle", target=self.config.get("target_fps", 60)),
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
            title=self.tr("tuning_title"),
            subtitle=self.tr("tuning_sub"),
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
            self.tr("s_brightness"),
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
            self.tr("s_smoothing"),
            0.0,
            1.0,
            0.05,
            self.config["smoothing"],
            fmt_func=lambda v: self.tr("instant") if v <= 0.01 else f"{int(round(v * 100))}%",
            accent=ACCENT_INDIGO,
            on_change=lambda v: self._on_tuning_change("smoothing", v),
        )
        s_smooth.grid(row=0, column=1, sticky="ew", padx=(14, 0), pady=(0, 8))

        s_sat = ModernSlider(
            sliders_grid,
            self.tr("s_saturation"),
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
            self.tr("s_depth"),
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
            fps_row, text=self.tr("fps_lock_lbl"), fg=TEXT_SECONDARY, bg=BG_CARD, font=("Segoe UI", 9, "bold")
        ).pack(side=tk.LEFT, padx=(0, 8))

        self.fps_var = tk.StringVar(value=str(self.config.get("target_fps", 60)))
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
            text=self.tr("set_btn"),
            bg=BG_ELEVATED,
            hover_bg="#334155",
            padx=8,
            pady=2,
            font=("Segoe UI", 8, "bold"),
            command=self._apply_fps_lock,
        ).pack(side=tk.LEFT, padx=(4, 14))

        tk.Label(fps_row, text=self.tr("presets_lbl"), fg=TEXT_MUTED, bg=BG_CARD, font=("Segoe UI", 8)).pack(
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
        right_col = tk.Frame(body, bg=BG_ROOT, width=415)
        right_col.pack(side=tk.RIGHT, fill=tk.Y)
        right_col.pack_propagate(False)

        # Card 1: LED Strip Zones
        zones_card = self._make_card(
            right_col, title=self.tr("zones_title"), subtitle=self.tr("zones_sub"), fill=tk.X
        )

        self.strip_listbox = tk.Listbox(
            zones_card,
            height=4,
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
        zone_btns.pack(fill=tk.X, pady=(8, 6))
        FlatButton(
            zone_btns,
            text=self.tr("add_zone"),
            bg="#059669",
            hover_bg=ACCENT_GREEN,
            padx=10,
            pady=4,
            font=("Segoe UI", 8, "bold"),
            command=self._add_strip,
        ).pack(side=tk.LEFT)
        self.dup_btn = FlatButton(
            zone_btns,
            text=self.tr("dup_zone"),
            bg=BG_ELEVATED,
            hover_bg="#334155",
            padx=10,
            pady=4,
            font=("Segoe UI", 8),
            command=self._duplicate_strip,
        )
        self.dup_btn.pack(side=tk.LEFT, padx=6)
        self.del_btn = FlatButton(
            zone_btns,
            text=self.tr("del_zone"),
            bg="#450A0A",
            hover_bg="#7F1D1D",
            fg="#FCA5A5",
            padx=10,
            pady=4,
            font=("Segoe UI", 8),
            command=self._delete_strip,
        )
        self.del_btn.pack(side=tk.RIGHT)

        FlatButton(
            zones_card,
            text=self.tr("led_finder_btn"),
            bg="#0F766E",
            hover_bg="#0D9488",
            pady=6,
            font=("Segoe UI", 9, "bold"),
            command=self._open_led_zone_finder,
        ).pack(fill=tk.X)

        # Card 2: Zone Properties Inspector
        insp_card = self._make_card(right_col, title=self.tr("insp_title"), fill=tk.X, pady=(10, 0))

        self.name_var = tk.StringVar()
        self.bus_var = tk.IntVar()
        self.start_led_var = tk.IntVar()
        self.end_led_var = tk.IntVar()
        self.order_var = tk.StringVar(value="RGB")
        self.rev_var = tk.BooleanVar()

        form = tk.Frame(insp_card, bg=BG_CARD)
        form.pack(fill=tk.X)
        form.columnconfigure(1, weight=1)

        self.name_entry = tk.Entry(
            form,
            textvariable=self.name_var,
            bg=BG_INPUT,
            fg=TEXT_PRIMARY,
            disabledbackground=BG_ROOT,
            disabledforeground=TEXT_MUTED,
            insertbackground=TEXT_PRIMARY,
            relief=tk.FLAT,
            font=("Segoe UI", 9),
        )
        self._form_row(form, self.tr("zone_name"), self.name_entry, 0)

        # 4 LED Buses: 0..3
        self.bus_spin = tk.Spinbox(
            form,
            from_=0,
            to=3,
            textvariable=self.bus_var,
            width=6,
            bg=BG_INPUT,
            fg=TEXT_PRIMARY,
            disabledbackground=BG_ROOT,
            disabledforeground=TEXT_MUTED,
            buttonbackground=BG_ELEVATED,
            relief=tk.FLAT,
            font=("Consolas", 9, "bold"),
        )
        self._form_row(form, self.tr("bus_channel"), self.bus_spin, 1)

        self.start_spin = tk.Spinbox(
            form,
            from_=0,
            to=MAX_LEDS_PER_BUS - 1,
            textvariable=self.start_led_var,
            width=8,
            bg=BG_INPUT,
            fg=TEXT_PRIMARY,
            disabledbackground=BG_ROOT,
            disabledforeground=TEXT_MUTED,
            buttonbackground=BG_ELEVATED,
            relief=tk.FLAT,
            font=("Consolas", 9),
        )
        self._form_row(form, self.tr("start_led"), self.start_spin, 2)

        self.end_spin = tk.Spinbox(
            form,
            from_=0,
            to=MAX_LEDS_PER_BUS - 1,
            textvariable=self.end_led_var,
            width=8,
            bg=BG_INPUT,
            fg=TEXT_PRIMARY,
            disabledbackground=BG_ROOT,
            disabledforeground=TEXT_MUTED,
            buttonbackground=BG_ELEVATED,
            relief=tk.FLAT,
            font=("Consolas", 9),
        )
        self._form_row(form, self.tr("end_led"), self.end_spin, 3)

        # Color Order Selector + Auto-Detect Row
        tk.Label(form, text=self.tr("color_order"), fg=TEXT_SECONDARY, bg=BG_CARD, font=("Segoe UI", 9)).grid(
            row=4, column=0, sticky="w", pady=4
        )
        order_cell = tk.Frame(form, bg=BG_CARD)
        order_cell.grid(row=4, column=1, sticky="ew", pady=4, padx=(8, 0))

        self.order_combo = ttk.Combobox(
            order_cell,
            textvariable=self.order_var,
            values=list(COLOR_ORDERS.keys()),
            state="readonly",
            width=6,
            style="Dark.TCombobox",
        )
        self.order_combo.pack(side=tk.LEFT)
        self.order_combo.bind("<<ComboboxSelected>>", lambda _e: self._on_order_changed())

        self.detect_order_btn = FlatButton(
            order_cell,
            text=self.tr("auto_detect_order"),
            bg="#0369A1",
            hover_bg="#0284C7",
            padx=10,
            pady=2,
            font=("Segoe UI", 8, "bold"),
            command=self._open_color_order_wizard,
        )
        self.detect_order_btn.pack(side=tk.LEFT, padx=(8, 0))

        self.rev_check = tk.Checkbutton(
            form,
            text=self.tr("reverse_dir"),
            variable=self.rev_var,
            fg=TEXT_PRIMARY,
            bg=BG_CARD,
            activebackground=BG_CARD,
            activeforeground=TEXT_PRIMARY,
            selectcolor=BG_INPUT,
            font=("Segoe UI", 9),
            command=self._on_reverse_toggled,
        )
        self.rev_check.grid(row=5, column=0, columnspan=2, sticky="w", pady=(6, 0))

        # Card 3: Quick Snap & Calibration Tools
        tools_card = self._make_card(
            right_col, title=self.tr("tools_title"), fill=tk.BOTH, expand=True, pady=(10, 0)
        )

        snap_grid = tk.Frame(tools_card, bg=BG_CARD)
        snap_grid.pack(fill=tk.X)
        snap_grid.columnconfigure(0, weight=1)
        snap_grid.columnconfigure(1, weight=1)
        snap_grid.columnconfigure(2, weight=1)

        self.snap_btns = []
        b_top = FlatButton(
            snap_grid, text=self.tr("snap_top"), bg=BG_ELEVATED, hover_bg="#334155", pady=4,
            font=("Segoe UI", 8, "bold"), command=lambda: self._snap_edge("top")
        )
        b_top.grid(row=0, column=1, sticky="ew", pady=2)

        b_left = FlatButton(
            snap_grid, text=self.tr("snap_left"), bg=BG_ELEVATED, hover_bg="#334155", pady=4,
            font=("Segoe UI", 8, "bold"), command=lambda: self._snap_edge("left")
        )
        b_left.grid(row=1, column=0, sticky="ew", padx=(0, 3), pady=2)

        tk.Label(
            snap_grid, text=self.tr("snap_center"), fg=TEXT_MUTED, bg=BG_INPUT, font=("Consolas", 8, "bold"), pady=4
        ).grid(row=1, column=1, sticky="ew", padx=2, pady=2)

        b_right = FlatButton(
            snap_grid, text=self.tr("snap_right"), bg=BG_ELEVATED, hover_bg="#334155", pady=4,
            font=("Segoe UI", 8, "bold"), command=lambda: self._snap_edge("right")
        )
        b_right.grid(row=1, column=2, sticky="ew", padx=(3, 0), pady=2)

        b_bot = FlatButton(
            snap_grid, text=self.tr("snap_bottom"), bg=BG_ELEVATED, hover_bg="#334155", pady=4,
            font=("Segoe UI", 8, "bold"), command=lambda: self._snap_edge("bottom")
        )
        b_bot.grid(row=2, column=1, sticky="ew", pady=2)
        self.snap_btns = [b_top, b_left, b_right, b_bot]

        FlatButton(
            tools_card,
            text=self.tr("open_cal_btn"),
            bg="#6D28D9",
            hover_bg=ACCENT_PURPLE,
            pady=7,
            font=("Segoe UI", 9, "bold"),
            command=self._open_calibration_wizard,
        ).pack(fill=tk.X, pady=(12, 6))

        self.save_btn = FlatButton(
            tools_card,
            text=self.tr("save_btn"),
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

    # --- Monitor Selection Callbacks ---

    def _on_refresh_monitors_clicked(self):
        self._refresh_monitors_data()
        choices = [self._format_monitor_choice(m) for m in self.monitors]
        self.monitor_combo["values"] = choices
        cur_idx = min(max(0, int(self.config.get("monitor_idx", 0))), max(0, len(choices) - 1))
        if choices:
            self.monitor_var.set(choices[cur_idx])
        self._redraw_canvas()

    def _on_monitor_selected(self, _event=None):
        sel_idx = self.monitor_combo.current()
        if sel_idx >= 0 and sel_idx < len(self.monitors):
            self.config["monitor_idx"] = int(self.monitors[sel_idx]["index"])
            self.engine.push_config()
            self._redraw_canvas()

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
            val = self.config.get("target_fps", 60)
        val = max(1, min(360, val))
        self.fps_var.set(str(val))
        self.config["target_fps"] = val
        self.engine.push_config()
        self._redraw_canvas()

    def _on_order_changed(self):
        if self.config["strips"] and 0 <= self.selected_idx < len(self.config["strips"]):
            self.config["strips"][self.selected_idx]["color_order"] = self.order_var.get()
            self.engine.push_config()
            self._refresh_strip_list()

    def _on_reverse_toggled(self):
        if self.config["strips"] and 0 <= self.selected_idx < len(self.config["strips"]):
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
        all_cols = [arr for arr in self.engine.latest_preview.values() if arr is not None and len(arr) > 0]
        if not all_cols or not (self.engine.sync_active or self.engine.test_override is not None):
            return "#1E1B4B"
        stacked = np.vstack(all_cols).astype(np.float32)
        mean_rgb = np.clip(stacked.mean(axis=0) * 0.45 + 15.0, 15, 220).astype(np.uint8)
        return f"#{mean_rgb[0]:02x}{mean_rgb[1]:02x}{mean_rgb[2]:02x}"

    def _redraw_canvas(self):
        self._update_monitor_canvas_rect()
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
        mid_y = (self.mon_y0 + self.mon_y1) / 2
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

        # 4. Selected Display Frame & Actual Screen Resolution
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

        mon_info = self._current_monitor_info()
        disp_w = self.mon_x1 - self.mon_x0
        disp_header = (
            self.tr("primary_display")
            if mon_info.get("is_primary")
            else self.tr("display_n", n=mon_info["index"] + 1)
        )
        clean_mon_name = self._clean_monitor_name(mon_info)
        if clean_mon_name and disp_w >= 240:
            disp_header = f"{disp_header}  •  {clean_mon_name}"

        header_font_sz = 11 if disp_w >= 240 else 9
        sub_font_sz = 10 if disp_w >= 240 else 8

        self.canvas.create_text(
            mid_x,
            mid_y - 12,
            text=disp_header,
            fill="#64748B",
            font=("Segoe UI", header_font_sz, "bold"),
        )
        self.canvas.create_text(
            mid_x,
            mid_y + 10,
            text=self.tr(
                "fps_target_fmt",
                w=mon_info["width"],
                h=mon_info["height"],
                fps=self.config.get("target_fps", 60),
            ),
            fill=ACCENT_CYAN if self.engine.sync_active else "#475569",
            font=("Consolas", sub_font_sz, "bold"),
        )

        if not self.config["strips"]:
            self.canvas.create_text(
                mid_x,
                mid_y + 38,
                text=self.tr("empty_canvas_hint"),
                fill=ACCENT_AMBER,
                font=("Segoe UI", 9),
            )
            return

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

        # 6. LED Strips, Flow Arrows, Center Move Handle & Individual LED Nodes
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

            # Directional flow arrow
            rev = strip.get("reversed", False)
            ax0, ay0 = (x2, y2) if rev else (x1, y1)
            ax1, ay1 = (x1, y1) if rev else (x2, y2)
            dx, dy = ax1 - ax0, ay1 - ay0
            length = math.hypot(dx, dy)
            mx, my = (x1 + x2) * 0.5, (y1 + y2) * 0.5
            if length > 30:
                ux, uy = dx / length, dy / length
                self.canvas.create_line(
                    mx - ux * 14,
                    my - uy * 14,
                    mx + ux * 14,
                    my + uy * 14,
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

            # Center Move Handle (diamond grab indicator on selected strip)
            if is_sel and length > 26:
                self.canvas.create_polygon(
                    mx, my - 7,
                    mx + 7, my,
                    mx, my + 7,
                    mx - 7, my,
                    fill=ACCENT_AMBER,
                    outline=TEXT_PRIMARY,
                    width=1.5,
                )

            # Start (Green) & End (Red) Anchor Handles
            self.canvas.create_oval(x1 - 7, y1 - 7, x1 + 7, y1 + 7, fill=ACCENT_GREEN, outline=TEXT_PRIMARY, width=1.5)
            self.canvas.create_oval(x2 - 7, y2 - 7, x2 + 7, y2 + 7, fill=ACCENT_RED, outline=TEXT_PRIMARY, width=1.5)

            # Strip Badge Label
            lbl_x, lbl_y = mx, my - 18
            self.canvas.create_text(
                lbl_x,
                lbl_y,
                text=f"{strip['name']}  [Bus {strip['bus_id']} • {strip['start_led']}..{strip['end_led']}]",
                fill=ACCENT_AMBER if is_sel else TEXT_PRIMARY,
                font=("Segoe UI", 8, "bold"),
            )

        # 7. Floating Coordinate HUD while dragging a handle or moving a whole strip
        if self.dragging:
            idx = self.dragging[0]
            mode = self.dragging[1]
            if 0 <= idx < len(self.config["strips"]):
                s = self.config["strips"][idx]
                if mode in ("p1", "p2"):
                    nx, ny = (s["x1"], s["y1"]) if mode == "p1" else (s["x2"], s["y2"])
                    cx, cy = self._norm_to_canvas(nx, ny)
                    hud_txt = f"({nx:.2f}, {ny:.2f})"
                    box_w = 102
                else:
                    nx = (s["x1"] + s["x2"]) * 0.5
                    ny = (s["y1"] + s["y2"]) * 0.5
                    cx, cy = self._norm_to_canvas(nx, ny)
                    hud_txt = f"({s['x1']:.2f},{s['y1']:.2f})→({s['x2']:.2f},{s['y2']:.2f})"
                    box_w = 176
                self.canvas.create_rectangle(
                    cx + 12, cy - 22, cx + 12 + box_w, cy - 4, fill=BG_CARD, outline=ACCENT_CYAN
                )
                self.canvas.create_text(
                    cx + 12 + box_w / 2,
                    cy - 13,
                    text=hud_txt,
                    fill=ACCENT_CYAN,
                    font=("Consolas", 8, "bold"),
                )

    def _select_strip_index(self, idx: int):
        self.selected_idx = idx
        self.strip_listbox.selection_clear(0, tk.END)
        self.strip_listbox.select_set(idx)
        self._load_strip_to_form()
        self._redraw_canvas()

    def _on_canvas_click(self, event):
        if not self.config["strips"]:
            return

        # Prioritize currently selected strip handles first so overlapping corners are easy to grab
        order = list(range(len(self.config["strips"])))
        if 0 <= self.selected_idx < len(order):
            order.remove(self.selected_idx)
            order.insert(0, self.selected_idx)

        # 1. Check Start (p1) & End (p2) endpoint handles
        for idx in order:
            strip = self.config["strips"][idx]
            x1, y1 = self._norm_to_canvas(strip["x1"], strip["y1"])
            x2, y2 = self._norm_to_canvas(strip["x2"], strip["y2"])
            if math.hypot(event.x - x1, event.y - y1) <= 13:
                self.dragging = (idx, "p1")
                self._select_strip_index(idx)
                return
            if math.hypot(event.x - x2, event.y - y2) <= 13:
                self.dragging = (idx, "p2")
                self._select_strip_index(idx)
                return

        # 2. Check strip middle/body segment for whole-strip translation
        for idx in order:
            strip = self.config["strips"][idx]
            x1, y1 = self._norm_to_canvas(strip["x1"], strip["y1"])
            x2, y2 = self._norm_to_canvas(strip["x2"], strip["y2"])
            if point_to_segment_dist(event.x, event.y, x1, y1, x2, y2) <= 14:
                start_nx = (event.x - self.mon_x0) / (self.mon_x1 - self.mon_x0)
                start_ny = (event.y - self.mon_y0) / (self.mon_y1 - self.mon_y0)
                self.dragging = (
                    idx,
                    "move",
                    start_nx,
                    start_ny,
                    float(strip["x1"]),
                    float(strip["y1"]),
                    float(strip["x2"]),
                    float(strip["y2"]),
                )
                self._select_strip_index(idx)
                return

    def _on_canvas_drag(self, event):
        if not self.dragging:
            return
        idx = self.dragging[0]
        mode = self.dragging[1]
        if idx < 0 or idx >= len(self.config["strips"]):
            return

        strip = self.config["strips"][idx]
        if mode == "p1":
            nx, ny = self._canvas_to_norm(event.x, event.y)
            strip["x1"], strip["y1"] = nx, ny
        elif mode == "p2":
            nx, ny = self._canvas_to_norm(event.x, event.y)
            strip["x2"], strip["y2"] = nx, ny
        elif mode == "move":
            _, _, start_nx, start_ny, ox1, oy1, ox2, oy2 = self.dragging
            cur_nx = (event.x - self.mon_x0) / (self.mon_x1 - self.mon_x0)
            cur_ny = (event.y - self.mon_y0) / (self.mon_y1 - self.mon_y0)
            dx = cur_nx - start_nx
            dy = cur_ny - start_ny

            # Clamp translation symmetrically so strip preserves its exact length and angle
            min_dx = -0.15 - min(ox1, ox2)
            max_dx = 1.15 - max(ox1, ox2)
            min_dy = -0.15 - min(oy1, oy2)
            max_dy = 1.15 - max(oy1, oy2)
            dx = max(min_dx, min(max_dx, dx))
            dy = max(min_dy, min(max_dy, dy))

            strip["x1"] = round(ox1 + dx, 3)
            strip["y1"] = round(oy1 + dy, 3)
            strip["x2"] = round(ox2 + dx, 3)
            strip["y2"] = round(oy2 + dy, 3)

        self.engine.push_config()
        self._redraw_canvas()

    def _on_canvas_release(self, _event):
        if self.dragging:
            self.dragging = None
            self.engine.push_config()
            save_config(self.config)
            self._redraw_canvas()

    def _snap_edge(self, edge: str):
        if not self.config["strips"] or self.selected_idx >= len(self.config["strips"]):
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

    # --- Zone Management & Empty State Handling ---

    def _set_inspector_enabled(self, enabled: bool):
        st = tk.NORMAL if enabled else tk.DISABLED
        for w in (
            self.name_entry,
            self.bus_spin,
            self.start_spin,
            self.end_spin,
            self.detect_order_btn,
            self.rev_check,
            self.dup_btn,
            self.del_btn,
        ):
            w.config(state=st)
        self.order_combo.config(state="readonly" if enabled else tk.DISABLED)
        for sb in self.snap_btns:
            sb.config(state=st)

    def _refresh_strip_list(self):
        self.strip_listbox.delete(0, tk.END)
        for s in self.config["strips"]:
            count = abs(s["end_led"] - s["start_led"]) + 1
            self.strip_listbox.insert(
                tk.END,
                f"  {s['name']}   |   Bus {s['bus_id']} • LED {s['start_led']}–{s['end_led']} ({count}) • {s.get('color_order', 'RGB')}",
            )
        if self.config["strips"]:
            self.selected_idx = max(0, min(self.selected_idx, len(self.config["strips"]) - 1))
            self.strip_listbox.select_set(self.selected_idx)
            self._set_inspector_enabled(True)
        else:
            self.selected_idx = 0
            self._set_inspector_enabled(False)

    def _on_select_strip(self, _event):
        sel = self.strip_listbox.curselection()
        if sel:
            self.selected_idx = sel[0]
            self._load_strip_to_form()
            self._redraw_canvas()

    def _load_strip_to_form(self):
        if not self.config["strips"] or self.selected_idx >= len(self.config["strips"]):
            self.name_var.set("")
            self.bus_var.set(0)
            self.start_led_var.set(0)
            self.end_led_var.set(0)
            self.order_var.set("RGB")
            self.rev_var.set(False)
            self._set_inspector_enabled(False)
            return

        self._set_inspector_enabled(True)
        s = self.config["strips"][self.selected_idx]
        self.name_var.set(s["name"])
        self.bus_var.set(max(0, min(3, int(s.get("bus_id", 0)))))
        self.start_led_var.set(int(s.get("start_led", 0)))
        self.end_led_var.set(int(s.get("end_led", 0)))
        self.order_var.set(s.get("color_order", "RGB"))
        self.rev_var.set(bool(s.get("reversed", False)))

    def _sync_current_form_to_config(self):
        self._apply_fps_lock()
        self.config["com_port"] = self.com_var.get().strip() or "AUTO"
        if self.config["strips"] and 0 <= self.selected_idx < len(self.config["strips"]):
            s = self.config["strips"][self.selected_idx]
            s["name"] = self.name_var.get().strip() or self.tr("zone_default_name", n=self.selected_idx + 1)
            s["bus_id"] = max(0, min(3, int(self.bus_var.get())))
            s["start_led"] = max(0, min(MAX_LEDS_PER_BUS - 1, int(self.start_led_var.get())))
            s["end_led"] = max(0, min(MAX_LEDS_PER_BUS - 1, int(self.end_led_var.get())))
            s["color_order"] = self.order_var.get()
            s["reversed"] = bool(self.rev_var.get())

    def _apply_and_save(self):
        self._sync_current_form_to_config()
        self.engine.push_config()
        save_config(self.config)
        self._refresh_strip_list()
        self._redraw_canvas()

        self.save_btn.config(text=self.tr("saved_btn"))
        self.save_btn.set_colors("#059669", ACCENT_GREEN)
        self.root.after(1400, self._reset_save_btn)

    def _reset_save_btn(self):
        if self.save_btn.winfo_exists():
            self.save_btn.config(text=self.tr("save_btn"))
            self.save_btn.set_colors("#1D4ED8", "#2563EB")

    def _add_strip(self, bus_id: int = 0, start_led: int = 0, end_led: int = 29):
        new_num = len(self.config["strips"]) + 1
        self.config["strips"].append(
            {
                "name": self.tr("zone_default_name", n=new_num),
                "bus_id": max(0, min(3, int(bus_id))),
                "start_led": max(0, min(MAX_LEDS_PER_BUS - 1, int(start_led))),
                "end_led": max(0, min(MAX_LEDS_PER_BUS - 1, int(end_led))),
                "color_order": "RGB",
                "reversed": False,
                "x1": 0.15,
                "y1": 0.04,
                "x2": 0.85,
                "y2": 0.04,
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
        self._sync_current_form_to_config()
        src = self.config["strips"][self.selected_idx].copy()
        src["name"] = f"{src['name']} {self.tr('copy_suffix')}"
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
        if not self.config["strips"]:
            return
        self.config["strips"].pop(self.selected_idx)
        self.selected_idx = max(0, min(self.selected_idx, len(self.config["strips"]) - 1))
        self.engine.push_config()
        self._refresh_strip_list()
        self._load_strip_to_form()
        self._redraw_canvas()
        save_config(self.config)

    # --- Async Non-Blocking Connection, Scan & Background Service Controls ---

    def _auto_connect_startup(self):
        if self.engine._dll is None and self.engine.dll_load_error:
            messagebox.showwarning(
                self.tr("cpp_not_loaded_title"),
                self.tr("cpp_not_loaded_msg", err=self.engine.dll_load_error),
                parent=self.root,
            )

        if self._connect_busy:
            return
        self._connect_busy = True
        desired_port = self.com_var.get()

        def _worker():
            try:
                stop_background_daemon()
                if not self.engine.connect(desired_port):
                    self.engine.connect("AUTO")
            finally:
                self._connect_busy = False

        threading.Thread(target=_worker, daemon=True).start()

    def _switch_to_background_service(self):
        self._apply_and_save()
        target_fps = int(self.config.get("target_fps", 60))
        self.engine.destroy()
        if start_background_daemon(target_fps=target_fps):
            self.root.destroy()
        else:
            err_key = "bg_err_win" if sys.platform == "win32" else "bg_err_linux"
            messagebox.showwarning(
                self.tr("bg_err_title"),
                self.tr(err_key),
                parent=self.root,
            )

    def _auto_detect_port(self):
        if self._connect_busy:
            return
        self._connect_busy = True
        self.scan_btn.config(state=tk.DISABLED)
        self.status_pill.config(text=self.tr("status_scanning"), fg=ACCENT_AMBER)

        def _worker():
            ports = list_candidate_ports()
            ok = self.engine.connect("AUTO")

            def _finish():
                self._connect_busy = False
                if self.scan_btn.winfo_exists():
                    self.scan_btn.config(state=tk.NORMAL)
                if self.port_combo.winfo_exists():
                    self.port_combo["values"] = ["AUTO"] + ports
                if ok:
                    self.com_var.set(self.config["com_port"])
                    save_config(self.config)
                else:
                    messagebox.showwarning(
                        self.tr("auto_disc_title"),
                        self.tr("auto_disc_fail"),
                        parent=self.root,
                    )

            self.root.after(0, _finish)

        threading.Thread(target=_worker, daemon=True).start()

    def _toggle_engine(self):
        if self.engine._dll is None:
            messagebox.showerror(
                self.tr("cpp_req_title"),
                self.tr("cpp_req_msg", err=self.engine.dll_load_error),
                parent=self.root,
            )
            return

        self._apply_and_save()
        if not self.engine.sync_active:
            if not self.config["strips"]:
                messagebox.showinfo(
                    self.tr("no_zones_title"),
                    self.tr("no_zones_msg"),
                    parent=self.root,
                )
                return
            if not self.engine.connected:
                if not self.engine.connect(self.com_var.get()):
                    if not self.engine.connect("AUTO"):
                        messagebox.showerror(
                            self.tr("conn_failed_title"),
                            self.tr("conn_failed_msg"),
                            parent=self.root,
                        )
                        return
            self.engine.start_sync()
        else:
            self.engine.stop_sync()

    def _handle_engine_sync_changed(self, active: bool):
        def _update():
            if not self.start_btn.winfo_exists():
                return
            if active:
                self.start_btn.config(text=self.tr("stop_sync"))
                self.start_btn.set_colors("#DC2626", ACCENT_RED)
                self.status_pill.config(
                    text=self.tr("status_active", port=self.config.get("com_port", "AUTO")),
                    fg=ACCENT_CYAN,
                )
            else:
                self.start_btn.config(text=self.tr("start_sync"))
                self.start_btn.set_colors("#059669", ACCENT_GREEN)
                if self.engine.connected:
                    self.status_pill.config(
                        text=self.tr("status_ready", port=self.config.get("com_port", "AUTO")),
                        fg=ACCENT_GREEN,
                    )
            self._redraw_canvas()

        self.root.after(0, _update)

    def _handle_engine_conn_changed(self, connected: bool, port: str):
        def _update():
            if not self.status_pill.winfo_exists():
                return
            if connected:
                self.com_var.set(port)
                self.status_pill.config(text=self.tr("status_ready", port=port), fg=ACCENT_GREEN)
            else:
                self.start_btn.config(text=self.tr("start_sync"))
                self.start_btn.set_colors("#059669", ACCENT_GREEN)
                self.status_pill.config(text=self.tr("status_disconnected"), fg=ACCENT_RED)

        self.root.after(0, _update)

    # --- Wizards & LED Zone Finder ---

    def _ensure_connected_for_wizard(self) -> bool:
        self._sync_current_form_to_config()
        if not self.engine.connected:
            if not self.engine.connect(self.com_var.get()):
                if not self.engine.connect("AUTO"):
                    messagebox.showerror(
                        self.tr("ctrl_req_title"),
                        self.tr("ctrl_req_msg"),
                        parent=self.root,
                    )
                    return False
        return True

    def _open_led_zone_finder(self):
        if not self._ensure_connected_for_wizard():
            return

        has_sel = bool(self.config["strips"]) and (0 <= self.selected_idx < len(self.config["strips"]))
        if has_sel:
            s = self.config["strips"][self.selected_idx]
            init_bus = s.get("bus_id", 0)
            init_start = min(s.get("start_led", 0), s.get("end_led", 0))
            init_end = max(s.get("start_led", 0), s.get("end_led", 0))
            c_order = s.get("color_order", "RGB")
        else:
            init_bus, init_start, init_end, c_order = 0, 0, 29, "RGB"

        def _apply_to_current(bus_id: int, start_led: int, end_led: int):
            if self.config["strips"] and 0 <= self.selected_idx < len(self.config["strips"]):
                st = self.config["strips"][self.selected_idx]
                st["bus_id"] = bus_id
                st["start_led"] = start_led
                st["end_led"] = end_led
                self._load_strip_to_form()
                self._apply_and_save()

        def _create_new(bus_id: int, start_led: int, end_led: int):
            self._add_strip(bus_id=bus_id, start_led=start_led, end_led=end_led)

        LedZoneFinderDialog(
            self.root,
            self.engine,
            lang=self.lang,
            initial_bus=init_bus,
            initial_start=init_start,
            initial_end=init_end,
            color_order=c_order,
            has_selected_zone=has_sel,
            on_apply_selected=_apply_to_current,
            on_create_zone=_create_new,
        )

    def _open_color_order_wizard(self):
        if not self.config["strips"]:
            messagebox.showinfo(self.tr("no_zones_title"), self.tr("no_zones_msg"), parent=self.root)
            return
        if not self._ensure_connected_for_wizard():
            return
        strip = self.config["strips"][self.selected_idx]

        def _on_detected(order_str: str):
            self.order_var.set(order_str)
            self._apply_and_save()
            self.root.lift()
            messagebox.showinfo(
                self.tr("order_saved_title"),
                self.tr("order_saved_msg", order=order_str),
                parent=self.root,
            )

        ColorOrderWizard(self.root, self.engine, strip, self.lang, _on_detected)

    def _open_calibration_wizard(self):
        if not self.config["strips"]:
            messagebox.showinfo(self.tr("no_zones_title"), self.tr("no_zones_msg"), parent=self.root)
            return
        if not self._ensure_connected_for_wizard():
            return
        strip = self.config["strips"][self.selected_idx]

        def _on_saved():
            self.engine.push_config()
            save_config(self.config)
            self.root.lift()
            messagebox.showinfo(
                self.tr("cal_saved_title"),
                self.tr("cal_saved_msg"),
                parent=self.root,
            )

        ColorCalibrationWizard(self.root, self.engine, self.config, strip, self.lang, _on_saved)

    # --- UI Telemetry & Preview Loop (~30 FPS) ---

    def _update_preview_loop(self):
        self.engine.poll_state()
        if self.engine_pill.winfo_exists():
            pill_txt = f"  ⚡ {self.engine.backend_name}  "
            if self.engine_pill.cget("text") != pill_txt:
                self.engine_pill.config(
                    text=pill_txt,
                    fg=ACCENT_GREEN if "C++" in self.engine.backend_name else ACCENT_AMBER,
                )

        target = self.config.get("target_fps", 60)
        if self.fps_lbl.winfo_exists():
            if self.engine.sync_active:
                actual = self.engine.current_fps
                color = ACCENT_GREEN if actual >= (target * 0.85) else ACCENT_AMBER
                self.fps_lbl.config(text=f"FPS: {actual:5.1f} / {target}", fg=color)
            else:
                self.fps_lbl.config(text=self.tr("fps_idle", target=target), fg=TEXT_MUTED)

        if self.hw_lbl.winfo_exists():
            t = self.engine.telemetry
            self.hw_lbl.config(
                text=(
                    f"CPU: {t.cpu_percent:4.2f}%  |  "
                    f"RAM: {t.ram_mb:4.1f} MB  |  "
                    f"Frame: {t.frame_time_ms:4.2f} ms  |  "
                    f"USB: {t.usb_kbps:5.1f} KB/s"
                )
            )

        if self.canvas.winfo_exists() and (self.engine.sync_active or self.engine.test_override is not None):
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
