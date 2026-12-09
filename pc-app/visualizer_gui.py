import tkinter as tk
from tkinter import ttk, messagebox
from engine import OscapEngine, load_config, save_config, COLOR_ORDERS


class OscapVisualizerApp:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title("OSCAP — 2D Room Visualizer & Sampling Engine (v0.5 / v1.0)")
        self.root.geometry("1120x680")
        self.root.configure(bg="#18181b")

        self.config = load_config()
        self.engine = OscapEngine(self.config)
        self.selected_idx = 0
        self.dragging = None  # (strip_idx, "p1" | "p2")

        # Canvas geometrie voor de hoofdmonitor
        self.canvas_w = 680
        self.canvas_h = 460
        self.mon_x0, self.mon_y0 = 110, 80
        self.mon_x1, self.mon_y1 = 570, 360

        self._build_ui()
        self._refresh_strip_list()
        self._load_strip_to_form()
        self._redraw_canvas()
        self._update_preview_loop()

    def _build_ui(self):
        style = ttk.Style()
        style.theme_use("clam")

        # Linkerzijde: 2D Canvas + Live Controls
        left_frame = tk.Frame(self.root, bg="#18181b")
        left_frame.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=12, pady=12)

        header = tk.Label(
            left_frame,
            text="2D Monitor & LED-Strip Mapper (Sleep de rode/groene eindpunten van een strip)",
            fg="#f4f4f5", bg="#18181b", font=("Segoe UI", 11, "bold")
        )
        header.pack(anchor="w", pady=(0, 6))

        self.canvas = tk.Canvas(
            left_frame, width=self.canvas_w, height=self.canvas_h,
            bg="#09090b", highlightthickness=1, highlightbackground="#3f3f46"
        )
        self.canvas.pack()
        self.canvas.bind("<Button-1>", self._on_canvas_click)
        self.canvas.bind("<B1-Motion>", self._on_canvas_drag)
        self.canvas.bind("<ButtonRelease-1>", self._on_canvas_release)

        # Onder het canvas: Live Engine Sliders
        sliders_frame = tk.LabelFrame(
            left_frame, text="Live Sampling & HDR Instellingen",
            fg="#a1a1aa", bg="#18181b", padx=10, pady=8
        )
        sliders_frame.pack(fill=tk.X, pady=(10, 0))

        self._add_slider(sliders_frame, "Helderheid", "brightness", 0.05, 1.0, 0)
        self._add_slider(sliders_frame, "Smoothing (EMA)", "smoothing", 0.0, 0.90, 1)
        self._add_slider(sliders_frame, "HDR Saturatie", "hdr_saturation", 1.0, 2.2, 2)
        self._add_slider(sliders_frame, "Rand-meetdiepte", "sample_depth", 0.02, 0.35, 3)

        # Rechterzijde: Strip-beheer & Adres-koppeling
        right_frame = tk.Frame(self.root, bg="#27272a", width=380, padx=12, pady=12)
        right_frame.pack(side=tk.RIGHT, fill=tk.Y, padx=(0, 12), pady=12)
        right_frame.pack_propagate(False)

        # Verbinding balk
        conn_frame = tk.Frame(right_frame, bg="#27272a")
        conn_frame.pack(fill=tk.X, pady=(0, 10))

        tk.Label(conn_frame, text="COM:", fg="white", bg="#27272a").pack(side=tk.LEFT)
        self.com_var = tk.StringVar(value=self.config["com_port"])
        tk.Entry(conn_frame, textvariable=self.com_var, width=8).pack(side=tk.LEFT, padx=4)

        self.start_btn = tk.Button(
            conn_frame, text="▶ Start Live Sync", bg="#16a34a", fg="white",
            font=("Segoe UI", 9, "bold"), command=self._toggle_engine
        )
        self.start_btn.pack(side=tk.RIGHT)

        # Lijst met LED-strip segmenten
        tk.Label(
            right_frame, text="LED-Strip Zones & Adresreeksen:",
            fg="#f4f4f5", bg="#27272a", font=("Segoe UI", 10, "bold")
        ).pack(anchor="w")

        self.strip_listbox = tk.Listbox(right_frame, height=6, bg="#18181b", fg="#f4f4f5")
        self.strip_listbox.pack(fill=tk.X, pady=4)
        self.strip_listbox.bind("<<ListboxSelect>>", self._on_select_strip)

        btn_row = tk.Frame(right_frame, bg="#27272a")
        btn_row.pack(fill=tk.X, pady=(0, 10))
        tk.Button(btn_row, text="+ Zone toevoegen", command=self._add_strip).pack(side=tk.LEFT)
        tk.Button(btn_row, text="Verwijder", command=self._delete_strip).pack(side=tk.RIGHT)

        # Eigenschappen van geselecteerde zone
        form = tk.LabelFrame(
            right_frame, text="Geselecteerde Zone Configuratie",
            fg="#a1a1aa", bg="#27272a", padx=8, pady=8
        )
        form.pack(fill=tk.X)

        self.name_var = tk.StringVar()
        self.bus_var = tk.IntVar()
        self.start_led_var = tk.IntVar()
        self.end_led_var = tk.IntVar()
        self.order_var = tk.StringVar()
        self.rev_var = tk.BooleanVar()

        self._form_row(form, "Naam:", tk.Entry(form, textvariable=self.name_var), 0)
        self._form_row(form, "Bus ID (0-3):", tk.Spinbox(form, from_=0, to=3, textvariable=self.bus_var, width=6), 1)
        self._form_row(form, "Start LED adres:", tk.Spinbox(form, from_=0, to=299, textvariable=self.start_led_var, width=8), 2)
        self._form_row(form, "Eind LED adres:", tk.Spinbox(form, from_=0, to=299, textvariable=self.end_led_var, width=8), 3)
        self._form_row(form, "Kleurvolgorde:", ttk.Combobox(form, textvariable=self.order_var, values=list(COLOR_ORDERS.keys()), width=8), 4)

        tk.Checkbutton(
            form, text="Richting omkeren (Reversed)", variable=self.rev_var,
            fg="white", bg="#27272a", selectcolor="#18181b"
        ).grid(row=5, column=0, columnspan=2, sticky="w", pady=4)

        # Snelknoppen om aan schermrand te koppelen
        snap_frame = tk.LabelFrame(
            right_frame, text="Snel koppelen aan Schermrand",
            fg="#a1a1aa", bg="#27272a", padx=8, pady=8
        )
        snap_frame.pack(fill=tk.X, pady=(10, 0))

        tk.Button(snap_frame, text="⬆ Boven", width=10, command=lambda: self._snap_edge("top")).grid(row=0, column=1, pady=2)
        tk.Button(snap_frame, text="⬅ Links", width=10, command=lambda: self._snap_edge("left")).grid(row=1, column=0, padx=2)
        tk.Button(snap_frame, text="➡ Rechts", width=10, command=lambda: self._snap_edge("right")).grid(row=1, column=2, padx=2)
        tk.Button(snap_frame, text="⬇ Onder", width=10, command=lambda: self._snap_edge("bottom")).grid(row=2, column=1, pady=2)

        # Opslaan knop
        tk.Button(
            right_frame, text="💾 Toepassen & Opslaan (oscap_config.json)",
            bg="#2563eb", fg="white", font=("Segoe UI", 9, "bold"),
            command=self._apply_and_save
        ).pack(fill=tk.X, pady=(14, 0))

    def _add_slider(self, parent, label, key, frm, to, row):
        tk.Label(parent, text=label, fg="#e4e4e7", bg="#18181b", width=16, anchor="w").grid(row=row, column=0)
        var = tk.DoubleVar(value=self.config[key])
        scale = tk.Scale(
            parent, from_=frm, to=to, resolution=0.05, orient=tk.HORIZONTAL,
            variable=var, length=380, bg="#18181b", fg="white", highlightthickness=0,
            command=lambda val, k=key: self.config.__setitem__(k, float(val))
        )
        scale.grid(row=row, column=1, padx=6)

    def _form_row(self, parent, label, widget, row):
        tk.Label(parent, text=label, fg="#e4e4e7", bg="#27272a").grid(row=row, column=0, sticky="w", pady=2)
        widget.grid(row=row, column=1, sticky="ew", pady=2, padx=(6, 0))

    def _norm_to_canvas(self, nx, ny):
        cx = self.mon_x0 + nx * (self.mon_x1 - self.mon_x0)
        cy = self.mon_y0 + ny * (self.mon_y1 - self.mon_y0)
        return cx, cy

    def _canvas_to_norm(self, cx, cy):
        nx = (cx - self.mon_x0) / (self.mon_x1 - self.mon_x0)
        ny = (cy - self.mon_y0) / (self.mon_y1 - self.mon_y0)
        return round(max(-0.15, min(1.15, nx)), 3), round(max(-0.15, min(1.15, ny)), 3)

    def _redraw_canvas(self):
        self.canvas.delete("all")
        # Teken hoofdmonitor
        self.canvas.create_rectangle(
            self.mon_x0, self.mon_y0, self.mon_x1, self.mon_y1,
            fill="#1e1b4b", outline="#6366f1", width=2
        )
        self.canvas.create_text(
            (self.mon_x0 + self.mon_x1) / 2, (self.mon_y0 + self.mon_y1) / 2,
            text="HOOFDMONITOR\n(2K HDR)", fill="#818cf8", font=("Segoe UI", 12, "bold"), justify="center"
        )

        # Teken alle strips
        for idx, strip in enumerate(self.config["strips"]):
            x1, y1 = self._norm_to_canvas(strip["x1"], strip["y1"])
            x2, y2 = self._norm_to_canvas(strip["x2"], strip["y2"])
            is_sel = (idx == self.selected_idx)

            self.canvas.create_line(
                x1, y1, x2, y2,
                fill="#facc15" if is_sel else "#52525b",
                width=5 if is_sel else 3
            )

            # Teken individuele LED-puntjes met live preview kleur
            count = abs(strip["end_led"] - strip["start_led"]) + 1
            bus_colors = self.engine.latest_preview.get(strip["bus_id"])
            for i in range(count):
                t = i / max(1, count - 1)
                lx = x1 + t * (x2 - x1)
                ly = y1 + t * (y2 - y1)
                led_addr = strip["start_led"] + i
                fill_hex = "#38bdf8"
                if bus_colors is not None and led_addr < len(bus_colors):
                    r, g, b = bus_colors[led_addr]
                    fill_hex = f"#{r:02x}{g:02x}{b:02x}"
                self.canvas.create_oval(lx - 4, ly - 4, lx + 4, ly + 4, fill=fill_hex, outline="")

            # Sleep-handvatten (Start = Groen, Eind = Rood)
            self.canvas.create_oval(x1 - 7, y1 - 7, x1 + 7, y1 + 7, fill="#22c55e", outline="white")
            self.canvas.create_oval(x2 - 7, y2 - 7, x2 + 7, y2 + 7, fill="#ef4444", outline="white")
            self.canvas.create_text(
                (x1 + x2) / 2, (y1 + y2) / 2 - 14,
                text=f"{strip['name']} [Bus {strip['bus_id']}: {strip['start_led']}..{strip['end_led']}]",
                fill="white", font=("Segoe UI", 8, "bold")
            )

    def _on_canvas_click(self, event):
        for idx, strip in enumerate(self.config["strips"]):
            x1, y1 = self._norm_to_canvas(strip["x1"], strip["y1"])
            x2, y2 = self._norm_to_canvas(strip["x2"], strip["y2"])
            if abs(event.x - x1) < 12 and abs(event.y - y1) < 12:
                self.selected_idx = idx
                self.dragging = (idx, "p1")
                self._load_strip_to_form()
                return
            if abs(event.x - x2) < 12 and abs(event.y - y2) < 12:
                self.selected_idx = idx
                self.dragging = (idx, "p2")
                self._load_strip_to_form()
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
                tk.END, f"{s['name']} (Bus {s['bus_id']} | LED {s['start_led']}-{s['end_led']})"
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
        self.order_var.set(s.get("color_order", "BRG"))
        self.rev_var.set(s.get("reversed", False))

    def _apply_and_save(self):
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
        self.config["strips"].append({
            "name": f"Nieuwe Zone {len(self.config['strips']) + 1}",
            "bus_id": 0,
            "start_led": 0,
            "end_led": 9,
            "color_order": "BRG",
            "reversed": False,
            "x1": 0.2, "y1": 0.5, "x2": 0.8, "y2": 0.5
        })
        self.selected_idx = len(self.config["strips"]) - 1
        self._refresh_strip_list()
        self._load_strip_to_form()
        self._redraw_canvas()
        save_config(self.config)

    def _delete_strip(self):
        if len(self.config["strips"]) <= 1:
            messagebox.showinfo("OSCAP", "Er moet minimaal één LED-zone actief blijven.")
            return
        self.config["strips"].pop(self.selected_idx)
        self.selected_idx = max(0, self.selected_idx - 1)
        self._refresh_strip_list()
        self._load_strip_to_form()
        self._redraw_canvas()
        save_config(self.config)

    def _toggle_engine(self):
        if not self.engine.running:
            self._apply_and_save()
            self.engine.start()
            self.start_btn.config(text="⏹ Stop Live Sync", bg="#dc2626")
        else:
            self.engine.stop()
            self.start_btn.config(text="▶ Start Live Sync", bg="#16a34a")

    def _update_preview_loop(self):
        if self.engine.running:
            self._redraw_canvas()
        self.root.after(50, self._update_preview_loop)  # 20 FPS UI-preview


if __name__ == "__main__":
    root = tk.Tk()
    app = OscapVisualizerApp(root)
    root.protocol("WM_DELETE_WINDOW", lambda: (app.engine.stop(), root.destroy()))
    root.mainloop()