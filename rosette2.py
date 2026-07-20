from pyNastran.bdf.bdf import read_bdf
import pandas as pd
import numpy as np
import os, subprocess, psutil
import time
import tkinter as tk
from tkinter import filedialog, messagebox
import customtkinter as ctk
import matplotlib.pyplot as plt
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
from matplotlib.figure import Figure
import threading
import re

ctk.set_appearance_mode("dark")
ctk.set_default_color_theme("blue")

ACCENT = "#3b8ed0"
MUTED_TEXT = ("gray60", "gray45")

# Monitor point components read from the f06 MONITOR POINT output, in the
# order they're wired to the three reserved 2x2 grid slots.
MONITOR_COMPONENTS = ["CZ", "CMX", "CMY"]


class PlyAngleSweepGUI:
    def __init__(self, root):
        self.root = root
        self.root.title("Ply Angle Sweep Tool - Frequency Response")

        # Start maximized/full screen
        self.root.after(10, self._maximize_window)
        # Alternative for Linux/Mac: self.root.attributes('-zoomed', True)

        # Fonts
        self.font_title = ctk.CTkFont(family="Segoe UI", size=20, weight="bold")
        self.font_section = ctk.CTkFont(family="Segoe UI", size=14, weight="bold")
        self.font_label = ctk.CTkFont(family="Segoe UI", size=13)
        self.font_bold = ctk.CTkFont(family="Segoe UI", size=14, weight="bold")
        self.font_mono = ctk.CTkFont(family="Consolas", size=12)

        # State
        self.is_running = False
        self.frequency_data = []  # list of dicts, see run_sweep() for fields
        self.load_case = None
        self.ax1 = None  # frequency plot axis
        self.ax2 = None  # CZ monitor FRF axis
        self.ax3 = None  # CMX monitor FRF axis
        self.ax4 = None  # CMY monitor FRF axis

        self.create_left_panel()
        self.create_right_panel()
        
    def _maximize_window(self):
        """
        Maximize the window. Must run *after* the window is mapped, not during
        __init__ — calling state('zoomed') synchronously fires before CTk
        finishes its own startup geometry/DPI pass, which then overwrites it
        back to windowed size (the flicker you saw).
        """
        try:
            self.root.state('zoomed')  # Windows, some Linux WMs
        except tk.TclError:
            try:
                self.root.attributes('-zoomed', True)  # most Linux WMs
            except tk.TclError:
                # Fallback: manually size to the screen (e.g. macOS)
                w = self.root.winfo_screenwidth()
                h = self.root.winfo_screenheight()
                self.root.geometry(f"{w}x{h}+0+0")
                
    # ------------------------------------------------------------------
    # SMALL HELPERS
    # ------------------------------------------------------------------
    def _separator(self, parent, row):
        """Thin horizontal divider line, since CTk has no ttk.Separator equivalent"""
        sep = ctk.CTkFrame(parent, height=2, fg_color=("gray75", "gray25"))
        sep.grid(row=row, column=0, columnspan=2, sticky="ew", pady=(12, 12))

    def _help_badge(self, parent, title, message):
        """Small clickable '?' label that pops up a help dialog"""
        badge = ctk.CTkLabel(parent, text="?", font=self.font_bold, text_color=ACCENT,
                              cursor="hand2", width=18)
        badge.pack(side=tk.LEFT, padx=(6, 0))
        badge.bind("<Button-1>", lambda e: messagebox.showinfo(title, message))
        return badge

    # ------------------------------------------------------------------
    # LEFT PANEL
    # ------------------------------------------------------------------
    def create_left_panel(self):
        """Create left control panel"""
        left_frame = ctk.CTkFrame(self.root, corner_radius=0)
        left_frame.grid(row=0, column=0, sticky="nsew", padx=(0, 4), pady=0)

        content = ctk.CTkFrame(left_frame, fg_color="transparent")
        content.pack(fill=tk.BOTH, expand=True, padx=18, pady=18)

        row_counter = [0]

        def next_row():
            row_counter[0] += 1
            return row_counter[0]

        # Title
        ctk.CTkLabel(content, text="Ply Angle Sweep", font=self.font_title).grid(
            row=row_counter[0], column=0, columnspan=2, pady=(0, 6), sticky="w")
        next_row()

        # === FILES SECTION ===
        self._separator(content, row_counter[0])
        next_row()
        ctk.CTkLabel(content, text="📁 FILES", font=self.font_section).grid(
            row=row_counter[0], column=0, columnspan=2, sticky="w", pady=(0, 8))
        next_row()

        # BDF File
        ctk.CTkLabel(content, text="BDF File:", font=self.font_label).grid(
            row=row_counter[0], column=0, sticky="w", pady=6)
        self.bdf_path = tk.StringVar(value=r"C:\Users\User\Desktop\VSCODE\101_VT_frf_layup_opt\discrete_modal.bdf")
        bdf_frame = ctk.CTkFrame(content, fg_color="transparent")
        bdf_frame.grid(row=row_counter[0], column=1, sticky="ew", pady=6)
        ctk.CTkEntry(bdf_frame, textvariable=self.bdf_path, font=self.font_label,
                     width=260).pack(side=tk.LEFT, fill=tk.X, expand=True)
        ctk.CTkButton(bdf_frame, text="Browse", command=self.browse_file, width=80,
                      font=self.font_label).pack(side=tk.LEFT, padx=(6, 0))
        next_row()

        # Nastran Executable Path
        ctk.CTkLabel(content, text="Nastran Path:", font=self.font_label).grid(
            row=row_counter[0], column=0, sticky="w", pady=6)
        self.nastran_path = tk.StringVar(value="C:/MSC.Software/MSC_Nastran/20180/bin/nastranw.exe")
        nastran_frame = ctk.CTkFrame(content, fg_color="transparent")
        nastran_frame.grid(row=row_counter[0], column=1, sticky="ew", pady=6)
        ctk.CTkEntry(nastran_frame, textvariable=self.nastran_path, font=self.font_label,
                     width=260).pack(side=tk.LEFT, fill=tk.X, expand=True)
        ctk.CTkButton(nastran_frame, text="Browse", command=self.browse_nastran, width=80,
                      font=self.font_label).pack(side=tk.LEFT, padx=(6, 0))
        next_row()

        # === SWEEP SETTINGS SECTION ===
        self._separator(content, row_counter[0])
        next_row()
        sweep_title_frame = ctk.CTkFrame(content, fg_color="transparent")
        sweep_title_frame.grid(row=row_counter[0], column=0, columnspan=2, sticky="w", pady=(0, 8))
        ctk.CTkLabel(sweep_title_frame, text="🔧 SWEEP SETTINGS", font=self.font_section).pack(side=tk.LEFT)
        self._help_badge(
            sweep_title_frame, "Sweep Settings Help",
            "Properties: which PCOMP property IDs to rotate\n"
            "  (all / 2001 / 2001,2005 / 2001-2100)\n\n"
            "Delta Angle: degrees added to every ply theta\n"
            "each iteration. The sweep runs from 0 deg up to,\n"
            "but not including, 180 deg (0 and 180 are\n"
            "mechanically equivalent for a layup), so the\n"
            "number of iterations = 180 / delta angle.")
        next_row()

        # Property Selection
        ctk.CTkLabel(content, text="Properties:", font=self.font_label).grid(
            row=row_counter[0], column=0, sticky="w", pady=6)
        self.property_selection = tk.StringVar(value="All")
        prop_frame = ctk.CTkFrame(content, fg_color="transparent")
        prop_frame.grid(row=row_counter[0], column=1, sticky="ew", pady=6)
        ctk.CTkEntry(prop_frame, textvariable=self.property_selection, font=self.font_label,
                     width=300).pack(side=tk.LEFT, fill=tk.X, expand=True)
        self._help_badge(
            prop_frame, "Property Selection Help",
            "Examples:\n"
            "• all - Use all PCOMP properties\n"
            "• 2001 - Use only property 2001\n"
            "• 2001,2005,2010 - Use specific properties\n"
            "• 2001-2100 - Use range of properties")
        next_row()

        # Delta Angle
        ctk.CTkLabel(content, text="Delta Angle (deg):", font=self.font_label).grid(
            row=row_counter[0], column=0, sticky="w", pady=6)
        self.delta_angle = tk.DoubleVar(value=5.0)
        ctk.CTkEntry(content, textvariable=self.delta_angle, font=self.font_label,
                     width=300).grid(row=row_counter[0], column=1, sticky="ew", pady=6)
        next_row()

        # Total iterations preview (read-only, informational)
        ctk.CTkLabel(content, text="Total Iterations:", font=self.font_label).grid(
            row=row_counter[0], column=0, sticky="w", pady=6)
        self.total_iter_label = ctk.CTkLabel(content, text="36 (0 to 175 deg)",
                                              font=self.font_label, text_color=MUTED_TEXT)
        self.total_iter_label.grid(row=row_counter[0], column=1, sticky="w", pady=6)
        next_row()
        self.delta_angle.trace_add("write", lambda *args: self.update_total_iterations_preview())
        self.update_total_iterations_preview()

        # === CONTROLS ===
        self._separator(content, row_counter[0])
        next_row()
        button_frame = ctk.CTkFrame(content, fg_color="transparent")
        button_frame.grid(row=row_counter[0], column=0, columnspan=2, pady=(0, 12))
        self.start_btn = ctk.CTkButton(button_frame, text="Start Sweep", command=self.start_sweep,
                                        width=160, height=36, font=self.font_bold)
        self.start_btn.pack(side=tk.LEFT, padx=(0, 8))
        self.stop_btn = ctk.CTkButton(button_frame, text="Stop", command=self.stop_sweep,
                                       width=110, height=36, font=self.font_bold,
                                       fg_color="#a83232", hover_color="#832626", state=tk.DISABLED)
        self.stop_btn.pack(side=tk.LEFT)
        next_row()

        # Progress
        ctk.CTkLabel(content, text="Progress:", font=self.font_label).grid(
            row=row_counter[0], column=0, sticky="w", pady=6)
        self.progress = ctk.CTkProgressBar(content, height=14)
        self.progress.set(0)
        self.progress.grid(row=row_counter[0], column=1, sticky="ew", pady=6)
        next_row()

        # Status
        ctk.CTkLabel(content, text="Status:", font=self.font_label).grid(
            row=row_counter[0], column=0, sticky="w", pady=6)
        self.status_label = ctk.CTkLabel(content, text="Ready", font=self.font_bold, text_color="#2fa84f")
        self.status_label.grid(row=row_counter[0], column=1, sticky="w", pady=6)
        next_row()

        # Current shift display
        ctk.CTkLabel(content, text="Current Shift:", font=self.font_label).grid(
            row=row_counter[0], column=0, sticky="w", pady=6)
        self.shift_label = ctk.CTkLabel(content, text="N/A", font=self.font_bold)
        self.shift_label.grid(row=row_counter[0], column=1, sticky="w", pady=6)
        next_row()

        # Log Console
        ctk.CTkLabel(content, text="Console Log:", font=self.font_label).grid(
            row=row_counter[0], column=0, columnspan=2, sticky="w", pady=(6, 6))
        next_row()
        self.log_text = ctk.CTkTextbox(content, height=220, font=self.font_mono,
                                        fg_color=("gray95", "gray12"), corner_radius=8)
        self.log_text.grid(row=row_counter[0], column=0, columnspan=2, sticky="nsew", pady=(0, 4))
        self.log_text.configure(state=tk.DISABLED)

        content.columnconfigure(1, weight=1)
        content.rowconfigure(row_counter[0], weight=1)

    def update_total_iterations_preview(self):
        try:
            d_angle = self.delta_angle.get()
            if d_angle <= 0 or d_angle >= 180:
                self.total_iter_label.configure(text="Invalid (0 < angle < 180)")
                return
            shifts = list(np.arange(0, 180, d_angle))
            self.total_iter_label.configure(text=f"{len(shifts)} (0 to {shifts[-1]:g} deg)")
        except (tk.TclError, ValueError):
            self.total_iter_label.configure(text="N/A")

    # ------------------------------------------------------------------
    # RIGHT PANEL
    # ------------------------------------------------------------------
    def create_right_panel(self):
        """Create right panel with a static 2x2 grid of plots"""
        right_frame = ctk.CTkFrame(self.root, corner_radius=0)
        right_frame.grid(row=0, column=1, sticky="nsew", padx=(4, 0), pady=0)

        plot_container = ctk.CTkFrame(right_frame, corner_radius=12)
        plot_container.pack(fill=tk.BOTH, expand=True, padx=(10, 6), pady=10)

        plt.style.use('dark_background')

        # 4x1 stacked grid: modal frequency vs mode number on top, then the
        # CZ / CMX / CMY monitor point FRF plots below. Tall figure since
        # the panels are stacked vertically rather than in a 2x2 grid; a
        # generous h_pad/hspace keeps clear air between each row.
        self.fig = Figure(figsize=(13, 11), dpi=100, facecolor="#1a1a1a", constrained_layout=True)
        # w_pad/h_pad control the outer margin around each axes (kept small
        # so the plots use nearly the full frame); hspace is the *extra*
        # gap added between stacked rows specifically - large enough that a
        # title never touches the previous row's x-axis label, but not so
        # large that it leaves dead space between panels.
        self.fig.set_constrained_layout_pads(w_pad=0.06, h_pad=0.08, wspace=0.05, hspace=0.10)

        self.ax1 = self.fig.add_subplot(411)  # frequency vs mode number
        self.ax2 = self.fig.add_subplot(412)  # CZ monitor FRF
        self.ax3 = self.fig.add_subplot(413)  # CMX monitor FRF
        self.ax4 = self.fig.add_subplot(414)  # CMY monitor FRF
        for ax in (self.ax1, self.ax2, self.ax3, self.ax4):
            ax.set_facecolor("#1a1a1a")

        self.canvas = FigureCanvasTkAgg(self.fig, master=plot_container)
        canvas_widget = self.canvas.get_tk_widget()
        canvas_widget.configure(bg="#1a1a1a", highlightthickness=0)
        canvas_widget.pack(fill=tk.BOTH, expand=True, padx=4, pady=4)

        right_frame.columnconfigure(0, weight=1)
        right_frame.rowconfigure(0, weight=1)

        self.update_plots()

    # ------------------------------------------------------------------
    # FILE PICKERS
    # ------------------------------------------------------------------
    def browse_file(self):
        filename = filedialog.askopenfilename(
            title="Select BDF File", filetypes=(("BDF files", "*.bdf"), ("All files", "*.*")))
        if filename:
            self.bdf_path.set(filename)

    def browse_nastran(self):
        filename = filedialog.askopenfilename(
            title="Select Nastran Executable", filetypes=(("Executable files", "*.exe"), ("All files", "*.*")))
        if filename:
            self.nastran_path.set(filename)

    # ------------------------------------------------------------------
    # PROPERTY SELECTION PARSER
    # ------------------------------------------------------------------
    def parse_property_selection(self, prop_string, all_property_ids):
        """Parse property selection string and return list of property IDs"""
        prop_string = prop_string.strip().lower()

        if prop_string == "all":
            return all_property_ids

        selected_ids = []
        parts = [p.strip() for p in prop_string.split(',')]

        for part in parts:
            if '-' in part:
                try:
                    start, end = part.split('-')
                    start_id = int(start.strip())
                    end_id = int(end.strip())
                    for pid in all_property_ids:
                        if start_id <= pid <= end_id:
                            selected_ids.append(pid)
                except ValueError:
                    raise ValueError(f"Invalid range format: {part}")
            else:
                try:
                    pid = int(part)
                    if pid in all_property_ids:
                        selected_ids.append(pid)
                    else:
                        self.log(f"Warning: Property {pid} not found among PCOMP properties")
                except ValueError:
                    raise ValueError(f"Invalid property ID: {part}")

        return list(set(selected_ids))

    # ------------------------------------------------------------------
    # NASTRAN PROCESS HANDLING
    # ------------------------------------------------------------------
    def wait_for_nastran(self, exe_basename, f06_path, appear_timeout=30, poll_interval=0.5, stable_checks=3):
        """
        Block until this iteration's Nastran run is completely finished, so we
        never open the .f06 while it is still being written.

        Some Nastran launchers (e.g. nastranw.exe) hand off to a worker
        process and return almost immediately, so subprocess.call() finishing
        is not by itself proof that the solve is done. This:
          1) waits for a matching process to actually appear,
          2) waits for every matching process to disappear,
          3) waits for the .f06 file size to stop changing, as a final guard
             against reading a partially flushed file.
        """
        candidate_names = {exe_basename.lower(), "nastran.exe"}

        def matching_processes():
            return [p for p in psutil.process_iter(["name"])
                    if p.info["name"] and p.info["name"].lower() in candidate_names]

        # 1) Wait for the solver process to actually start
        start_wait = time.time()
        started = False
        while time.time() - start_wait < appear_timeout:
            if matching_processes():
                started = True
                break
            time.sleep(poll_interval)

        if not started:
            self.log("Warning: Nastran process was not detected after launch - continuing anyway")

        # 2) Wait for it (and any child solver process) to finish
        while matching_processes():
            time.sleep(poll_interval)

        # 3) Wait for the .f06 to exist and stop growing before reading it
        stable_count = 0
        last_size = -1
        max_wait = time.time() + 120  # safety cap so we never hang forever
        while stable_count < stable_checks and time.time() < max_wait:
            if os.path.exists(f06_path):
                size = os.path.getsize(f06_path)
                if size == last_size and size > 0:
                    stable_count += 1
                else:
                    stable_count = 0
                last_size = size
            time.sleep(poll_interval)

    # ------------------------------------------------------------------
    # F06 FREQUENCY EXTRACTION
    # ------------------------------------------------------------------
    def extract_frequencies_from_f06(self, f06_path):
        """
        Read a .f06 file and pull the CYCLES column out of the
        REAL EIGENVALUES table, e.g.:

                                              R E A L   E I G E N V A L U E S
        MODE    EXTRACTION      EIGENVALUE            RADIANS             CYCLES            GENERALIZED         GENERALIZED
         NO.       ORDER                                                                       MASS              STIFFNESS
             1         1        1.869575E+01        4.323858E+00        6.881634E-01        9.401787E+00        1.757734E+02
             2         2        1.691362E+02        1.300524E+01        2.069848E+00        2.222912E-01        3.759750E+01
             ...

        Columns are: MODE NO., EXTRACTION ORDER, EIGENVALUE, RADIANS,
        CYCLES, GENERALIZED MASS, GENERALIZED STIFFNESS -> cycles is the
        3rd numeric value on each data row.
        """
        cycles_by_mode = {}

        if not os.path.exists(f06_path):
            self.log(f"F06 file not found: {f06_path}")
            return []

        row_pattern = re.compile(
            r'^\s*(\d+)\s+(\d+)\s+([-+0-9.]+E[-+]?\d+)\s+([-+0-9.]+E[-+]?\d+)\s+'
            r'([-+0-9.]+E[-+]?\d+)\s+([-+0-9.]+E[-+]?\d+)\s+([-+0-9.]+E[-+]?\d+)\s*$'
        )

        with open(f06_path, 'r', errors='ignore') as f:
            for line in f:
                match = row_pattern.match(line)
                if match:
                    mode_no = int(match.group(1))
                    cycles = float(match.group(5))
                    # Keep first occurrence per mode number (handles page-break repeats)
                    cycles_by_mode.setdefault(mode_no, cycles)

        if not cycles_by_mode:
            return []

        return [cycles_by_mode[m] for m in sorted(cycles_by_mode.keys())]

    # ------------------------------------------------------------------
    # F06 MONITOR POINT FRF EXTRACTION (CZ / CMX / CMY)
    # ------------------------------------------------------------------
    def extract_monitor_frf_from_f06(self, f06_path, component, subcase=1):
        """
        Read a .f06 file and pull the frequency-response amplitude for one
        monitor point component (e.g. "CZ", "CMX", "CMY") out of the
        MONITOR POINT output table for a given subcase.

        For each frequency row the table lists a real and imaginary part;
        this returns the magnitude sqrt(real^2 + imag^2) at each frequency,
        stopping once the 100 Hz row is reached (mirrors the original
        reference snippet's cutoff).

        Returns (freqs, amps) - both empty if the component/subcase block
        isn't found or the file doesn't exist.
        """
        freqs, amps = [], []

        if not os.path.exists(f06_path):
            self.log(f"F06 file not found: {f06_path}")
            return freqs, amps

        with open(f06_path, "r", errors="ignore") as fin:
            text = fin.readlines()

        subcase_str = str(subcase)

        for i, line in enumerate(text):
            tokens = line.split()
            if "MONITOR PONT NAME" in line and component in tokens and subcase_str in tokens:
                j = i + 7
                while j < len(text):
                    parts = text[j].split()
                    try:
                        freq = float(parts[0])
                        amp = (float(parts[1]) ** 2 + float(parts[2]) ** 2) ** 0.5
                    except (ValueError, IndexError):
                        j += 2
                        continue
                    freqs.append(freq)
                    amps.append(amp)
                    if freq == 100:
                        break
                    j += 2
                # Found and consumed this component/subcase block - no need
                # to keep scanning the rest of the file for it.
                break

        return freqs, amps

    # ------------------------------------------------------------------
    # RESERVED METRICS: CZ / CMX / CMY monitor point FRF, one per sweep step
    # ------------------------------------------------------------------
    def record_reserved_metrics(self, bdf, shift, cycles, f06_path, subcase=1):
        """
        Called once per sweep iteration, right after frequencies are
        extracted. Pulls the CZ, CMX, CMY monitor point FRF curves out of
        this iteration's .f06 and attaches them to the just-appended entry
        in self.frequency_data so plot_reserved_2/3/4 can draw them.
        """
        if not self.frequency_data:
            return

        monitor_data = {}
        for component in MONITOR_COMPONENTS:
            freqs, amps = self.extract_monitor_frf_from_f06(f06_path, component, subcase=subcase)
            monitor_data[component] = (freqs, amps)
            if not freqs:
                self.log(f"Warning: no {component} monitor data found for shift {shift:g} deg")

        self.frequency_data[-1]['monitor'] = monitor_data

    def _draw_monitor_plot(self, ax, component):
        """
        Shared drawing routine for the three monitor-point FRF panels:
        amplitude vs frequency, one line per sweep iteration, color-graded
        the same way as the modal frequency plot.
        """
        ax.clear()
        ax.set_facecolor("#1a1a1a")
        n = len(self.frequency_data)

        has_any = any(entry.get('monitor', {}).get(component, ([], []))[0]
                      for entry in self.frequency_data)

        if n == 0 or not has_any:
            ax.set_xlabel('Frequency (Hz)')
            ax.set_ylabel(f'{component} Amplitude')
            ax.set_title(f'{component} Monitor Point FRF Across Angle Sweep')
            ax.grid(True, alpha=0.3)
            ax.set_xticks([]) if n == 0 else None
            return

        cmap = plt.get_cmap('viridis')
        for idx, entry in enumerate(self.frequency_data):
            freqs, amps = entry.get('monitor', {}).get(component, ([], []))
            if not freqs:
                continue
            color = cmap(idx / max(1, n - 1))
            # Label only the first and last iteration to keep the legend readable
            label = f"{entry['shift']:g} deg" if idx in (0, n - 1) else None
            ax.plot(freqs, amps, marker='.', markersize=3,
                    color=color, alpha=0.85, label=label)

        ax.set_xlabel('Frequency (Hz)')
        ax.set_ylabel(f'{component} Amplitude')
        ax.set_title(f'{component} Monitor Point FRF Across Angle Sweep')
        ax.grid(True, alpha=0.3)
        handles, labels = ax.get_legend_handles_labels()
        if handles:
            ax.legend()

    def plot_reserved_2(self, ax):
        """Top-right panel of the 2x2 grid - CZ monitor point FRF"""
        self._draw_monitor_plot(ax, "CZ")

    def plot_reserved_3(self, ax):
        """Bottom-left panel of the 2x2 grid - CMX monitor point FRF"""
        self._draw_monitor_plot(ax, "CMX")

    def plot_reserved_4(self, ax):
        """Bottom-right panel of the 2x2 grid - CMY monitor point FRF"""
        self._draw_monitor_plot(ax, "CMY")

    # ------------------------------------------------------------------
    # LOGGING / PLOTTING
    # ------------------------------------------------------------------
    def log(self, message):
        self.log_text.configure(state=tk.NORMAL)
        self.log_text.insert("end", f"{time.strftime('%H:%M:%S')} - {message}\n")
        self.log_text.see("end")
        self.log_text.configure(state=tk.DISABLED)
        self.root.update()

    def update_plots(self):
        """Redraw all four panels: frequency plot + the three monitor FRF plots"""
        self._draw_frequency_plot(self.ax1)
        self.plot_reserved_2(self.ax2)
        self.plot_reserved_3(self.ax3)
        self.plot_reserved_4(self.ax4)
        self.canvas.draw()

    def _draw_frequency_plot(self, ax):
        """Frequency vs mode number, one line per iteration so far"""
        ax.clear()
        ax.set_facecolor("#1a1a1a")
        n = len(self.frequency_data)

        if n == 0:
            ax.set_xlabel('Mode Number')
            ax.set_ylabel('Frequency (Hz, cycles)')
            ax.set_title('Frequency vs Mode Number Across Angle Sweep')
            ax.grid(True, alpha=0.3)
            return

        cmap = plt.get_cmap('viridis')
        for idx, entry in enumerate(self.frequency_data):
            cycles = entry['cycles']
            if not cycles:
                continue
            modes = np.arange(1, len(cycles) + 1)
            color = cmap(idx / max(1, n - 1))
            # Label only the first and last iteration to keep the legend readable
            label = f"{entry['shift']:g} deg" if idx in (0, n - 1) else None
            ax.plot(modes, cycles, marker='.', markersize=3,
                    color=color, alpha=0.85, label=label)

        ax.set_xlabel('Mode Number')
        ax.set_ylabel('Frequency (Hz, cycles)')
        ax.set_title('Frequency vs Mode Number Across Angle Sweep')
        ax.grid(True, alpha=0.3)
        handles, labels = ax.get_legend_handles_labels()
        if handles:
            ax.legend()

    # ------------------------------------------------------------------
    # START / STOP
    # ------------------------------------------------------------------
    def start_sweep(self):
        self.is_running = True
        self.start_btn.configure(state=tk.DISABLED)
        self.stop_btn.configure(state=tk.NORMAL)
        self.status_label.configure(text="Running...", text_color="#e0a800")
        self.frequency_data = []

        thread = threading.Thread(target=self.run_sweep)
        thread.daemon = True
        thread.start()

    def stop_sweep(self):
        self.is_running = False
        self.log("Sweep stopped by user")
        self.status_label.configure(text="Stopped", text_color="#c0392b")
        self.start_btn.configure(state=tk.NORMAL)
        self.stop_btn.configure(state=tk.DISABLED)

    # ------------------------------------------------------------------
    # MAIN SWEEP LOGIC
    # ------------------------------------------------------------------
    def run_sweep(self):
        try:
            path = self.bdf_path.get()
            d_angle = self.delta_angle.get()

            if d_angle <= 0 or d_angle >= 180:
                raise ValueError("Delta angle must be greater than 0 and less than 180")

            self.log(f"Loading BDF file: {path}")
            bdf = read_bdf(path)

            # Only PCOMP properties have ply thetas to rotate
            all_pcomp_ids = [pid for pid, prop in bdf.properties.items() if prop.type == "PCOMP"]
            self.log(f"Total PCOMP properties in model: {len(all_pcomp_ids)}")

            selected_property_ids = self.parse_property_selection(
                self.property_selection.get(), all_pcomp_ids)

            if not selected_property_ids:
                raise ValueError("No valid PCOMP properties selected")

            self.log(f"Selected {len(selected_property_ids)} PCOMP properties: {selected_property_ids}")

            # Snapshot original ply thetas (deep copy)
            original_thetas = {}
            for pid in selected_property_ids:
                prop = bdf.properties[pid]
                if prop.type != "PCOMP":
                    self.log(f"Warning: property {pid} is not PCOMP, skipping")
                    continue
                original_thetas[pid] = list(prop.thetas)

            if not original_thetas:
                raise ValueError("No valid PCOMP properties with theta values found")

            # Build the list of cumulative shifts: 0, d_angle, 2*d_angle, ...
            # stopping before 180 deg, since a 180 deg rotation of the whole
            # layup is mechanically equivalent to 0 deg (no new information).
            shifts = []
            shift = 0.0
            while shift < 180:
                shifts.append(shift)
                shift += d_angle

            total_iterations = len(shifts)
            self.log(f"Delta angle: {d_angle} deg -> {total_iterations} iterations "
                      f"(0 to {shifts[-1]:g} deg)")

            self.frequency_data = []
            nastran_exe = self.nastran_path.get()
            exe_basename = os.path.basename(nastran_exe)

            for i, shift in enumerate(shifts, 1):
                if not self.is_running:
                    raise StopIteration("Sweep stopped by user")

                self.log(f"--- Iteration {i}/{total_iterations}: shift = {shift:g} deg ---")

                # Apply the cumulative shift to every selected PCOMP's plies
                for pid, base_thetas in original_thetas.items():
                    prop = bdf.properties[pid]
                    prop.thetas = [t + shift for t in base_thetas]

                bdf_name = f"sweep_{shift:g}.bdf"
                bdf.write_bdf(bdf_name)
                f06_name = bdf_name.replace(".bdf", ".f06")

                # Remove any stale .f06 from a previous run of the same name,
                # so the "wait for file to stabilize" check below can't be
                # fooled by an old, already-stable file.
                if os.path.exists(f06_name):
                    os.remove(f06_name)

                subprocess.call([nastran_exe, bdf_name, "scr=yes"],
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

                # Fully wait for the solver (and its worker process) to
                # finish and the .f06 to be completely flushed before we
                # try to read anything from it.
                self.wait_for_nastran(exe_basename, f06_name)

                cycles = self.extract_frequencies_from_f06(f06_name)

                timestamp = time.strftime('%Y-%m-%d %H:%M:%S')
                if not cycles:
                    status = "No frequencies extracted"
                    self.log(f"Warning: {status} for shift {shift:g} deg")
                else:
                    status = "OK"
                    self.log(f"Extracted {len(cycles)} modal frequencies")

                entry = {
                    'iteration': i,
                    'shift': shift,
                    'bdf_file': bdf_name,
                    'f06_file': f06_name,
                    'num_modes': len(cycles),
                    'status': status,
                    'timestamp': timestamp,
                    'cycles': cycles,
                }
                self.frequency_data.append(entry)

                # CZ / CMX / CMY monitor point FRF for this iteration
                self.record_reserved_metrics(bdf, shift, cycles, f06_name)

                self.root.after(0, lambda i=i, total=total_iterations, shift=shift:
                                 self.update_progress(i, total, shift))

            self.save_results(shifts)

            self.log("Sweep complete!")
            self.status_label.configure(text="Complete", text_color="#2fa84f")

        except StopIteration:
            self.log("Sweep stopped")
        except Exception as e:
            self.log(f"ERROR: {e}")
            self.status_label.configure(text="Error", text_color="#c0392b")
            messagebox.showerror("Sweep Error", str(e))
        finally:
            self.start_btn.configure(state=tk.NORMAL)
            self.stop_btn.configure(state=tk.DISABLED)
            self.is_running = False

    def update_progress(self, iteration, total_iterations, shift):
        self.progress.set(iteration / total_iterations)
        self.shift_label.configure(text=f"{shift:g} deg")
        self.update_plots()

    # ------------------------------------------------------------------
    # RESULTS
    # ------------------------------------------------------------------
    def save_results(self, shifts):
        """Save all inputs, full iteration history, and modal frequencies to Excel"""
        max_modes = max((len(e['cycles']) for e in self.frequency_data), default=0)

        # --- Frequencies sheet: rows = mode number, one column per angle shift ---
        freq_data = {}
        for entry in self.frequency_data:
            col_name = f"{entry['shift']:g}_deg"
            col = entry['cycles'] + [None] * (max_modes - len(entry['cycles']))
            freq_data[col_name] = col
        df_freq = pd.DataFrame(freq_data)
        if max_modes:
            df_freq.insert(0, 'Mode', range(1, max_modes + 1))

        # --- History sheet: full run-by-run progress log ---
        df_history = pd.DataFrame([
            {
                'Iteration': e['iteration'],
                'Shift (deg)': e['shift'],
                'Timestamp': e['timestamp'],
                'BDF File': e['bdf_file'],
                'F06 File': e['f06_file'],
                'Modes Extracted': e['num_modes'],
                'Status': e['status'],
            }
            for e in self.frequency_data
        ])

        # --- Summary sheet: every input the user gave, plus run metadata ---
        df_summary = pd.DataFrame({
            'Parameter': [
                'BDF File',
                'Nastran Path',
                'Properties Selection',
                'Delta Angle (deg)',
                'Total Iterations',
                'Sweep Range (deg)',
                'Run Completed',
            ],
            'Value': [
                self.bdf_path.get(),
                self.nastran_path.get(),
                self.property_selection.get(),
                self.delta_angle.get(),
                len(shifts),
                f"0 to {shifts[-1]:g}" if shifts else "N/A",
                time.strftime('%Y-%m-%d %H:%M:%S'),
            ]
        })

        # --- Monitor FRF sheets: one per component (CZ, CMX, CMY), rows =
        # frequency point, one amplitude column per angle shift ---
        df_monitor = {}
        for component in MONITOR_COMPONENTS:
            # Use the longest freq list seen for this component as the
            # frequency axis/index, since the FRF frequency range is the
            # same solve setup across iterations.
            freq_col = []
            for entry in self.frequency_data:
                freqs, _ = entry.get('monitor', {}).get(component, ([], []))
                if len(freqs) > len(freq_col):
                    freq_col = freqs

            comp_data = {}
            for entry in self.frequency_data:
                freqs, amps = entry.get('monitor', {}).get(component, ([], []))
                col_name = f"{entry['shift']:g}_deg"
                comp_data[col_name] = amps + [None] * (len(freq_col) - len(amps))

            df_comp = pd.DataFrame(comp_data)
            if freq_col:
                df_comp.insert(0, 'Frequency (Hz)', freq_col)
            df_monitor[component] = df_comp

        with pd.ExcelWriter("SWEEP_RESULTS.xlsx", engine='openpyxl') as writer:
            df_summary.to_excel(writer, sheet_name='Summary', index=False)
            df_history.to_excel(writer, sheet_name='History', index=False)
            df_freq.to_excel(writer, sheet_name='Frequencies', index=False)
            for component, df_comp in df_monitor.items():
                df_comp.to_excel(writer, sheet_name=f'{component}_FRF', index=False)

        self.log("Results saved to SWEEP_RESULTS.xlsx")


def main():
    root = ctk.CTk()
    root.columnconfigure(0, weight=1)
    root.columnconfigure(1, weight=2)
    root.rowconfigure(0, weight=1)

    app = PlyAngleSweepGUI(root)
    root.mainloop()


if __name__ == "__main__":
    main()
