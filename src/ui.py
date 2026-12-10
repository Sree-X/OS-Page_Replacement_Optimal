"""Tkinter desktop interface for the Optimal page-replacement visualizer.

Rendering is done with plain Canvas primitives so the application has no
third-party dependencies.  The module intentionally keeps all widget code
out of the algorithm modules.
"""

from __future__ import annotations

import math
import random
import re
import tkinter as tk
from tkinter import messagebox, ttk
from typing import Dict, Optional

from .baselines import simulate_fifo, simulate_lru
from .optimal import (
    HIT as HIT_STATUS,
    SimulationResult,
    simulate_optimal,
)

# ---------------------------------------------------------------------------
# Palette and typography
# ---------------------------------------------------------------------------

BG = "#07101e"
CARD = "#0d182a"
CARD_ALT = "#0a1424"
INPUT = "#08121f"
BORDER = "#223250"
GRID = "#1a2a43"
TEXT = "#e8f0fc"
MUTED = "#8da3c0"
DIM = "#5f7694"
ACCENT = "#38bdf8"
ACCENT_SOFT = "#7dd3fc"
ACCENT_DARK = "#0b5d7a"
HIT = "#4ade80"
FAULT = "#fbbf24"
EVICT = "#fb7185"
PURPLE = "#a78bfa"

FONT = "Segoe UI"
MONO = "Consolas"

PAGE_COLORS = [
    "#67e8f9", "#c4b5fd", "#f9a8d4", "#6ee7b7", "#fdba74",
    "#93c5fd", "#f0abfc", "#fde68a", "#5eead4", "#fca5a5",
    "#d8b4fe", "#86efac",
]

PRESETS: Dict[str, dict] = {
    "Classic textbook (3 frames)": {
        "reference": [7, 0, 1, 2, 0, 3, 0, 4, 2, 3, 0, 3, 2],
        "frames": 3,
    },
    "Belady anomaly (3 frames)": {
        "reference": [1, 2, 3, 4, 1, 2, 5, 1, 2, 3, 4, 5],
        "frames": 3,
    },
    "Two-frame warm-up (2 frames)": {
        "reference": [1, 2, 3, 2, 1, 4, 5, 1, 2, 3, 4],
        "frames": 2,
    },
    "Locality loop (4 frames)": {
        "reference": [1, 2, 3, 4, 1, 2, 5, 1, 2, 3, 4, 5, 1, 2, 3, 4],
        "frames": 4,
    },
}

CUSTOM_PRESET = "Custom sequence"


def font(size: int, weight: str = "normal") -> tuple[str, int, str]:
    return (FONT, size, weight)


def mono(size: int, weight: str = "normal") -> tuple[str, int, str]:
    return (MONO, size, weight)


def hex_rgb(value: str) -> tuple[int, int, int]:
    value = value.lstrip("#")
    return tuple(int(value[i: i + 2], 16) for i in (0, 2, 4))  # type: ignore[return-value]


def blend(color_a: str, color_b: str, amount: float) -> str:
    """Mix ``amount`` of color_a into color_b and return a hex color."""

    a = hex_rgb(color_a)
    b = hex_rgb(color_b)
    result = tuple(round(a[i] * amount + b[i] * (1 - amount)) for i in range(3))
    return "#{:02x}{:02x}{:02x}".format(*result)


def page_color(page: int) -> str:
    return PAGE_COLORS[page % len(PAGE_COLORS)]


def rounded_rect(
    canvas: tk.Canvas,
    x1: float,
    y1: float,
    x2: float,
    y2: float,
    radius: float = 10,
    **kwargs,
) -> int:
    """Draw a smooth rounded rectangle on a Canvas."""

    radius = max(0.0, min(radius, (x2 - x1) / 2, (y2 - y1) / 2))
    points: list[float] = []
    corners = (
        (x2 - radius, y1 + radius, -90.0),
        (x2 - radius, y2 - radius, 0.0),
        (x1 + radius, y2 - radius, 90.0),
        (x1 + radius, y1 + radius, 180.0),
    )
    for cx, cy, start in corners:
        for index in range(7):
            angle = math.radians(start + index * 15)
            points.extend((cx + radius * math.cos(angle), cy + radius * math.sin(angle)))
    return canvas.create_polygon(points, smooth=False, **kwargs)


def _label(parent: tk.Widget, text: str, **kwargs) -> tk.Label:
    options = {"bg": CARD, "fg": TEXT, "font": font(9)}
    options.update(kwargs)
    return tk.Label(parent, text=text, **options)


class InputError(ValueError):
    """Raised when the reference-string or frame controls are invalid."""


# ---------------------------------------------------------------------------
# Application
# ---------------------------------------------------------------------------

class OptimalPageReplacementApp:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("Optimal Page Replacement  ·  Belady's MIN")
        self.root.configure(bg=BG)
        self.root.minsize(1120, 760)
        self._center_window(1400, 940)

        self.reference_var = tk.StringVar()
        self.frames_var = tk.StringVar(value="3")
        self.preset_var = tk.StringVar(value=next(iter(PRESETS)))
        self.speed_var = tk.DoubleVar(value=5.0)
        self.step_label_var = tk.StringVar(value="READY")
        self.header_meta_var = tk.StringVar(value="")
        self.memory_sub_var = tk.StringVar(value="")
        self.speed_value_var = tk.StringVar(value="")

        self.result: Optional[SimulationResult] = None
        self.lru_result: Optional[SimulationResult] = None
        self.fifo_result: Optional[SimulationResult] = None
        self.current_step = -1
        self.playing = False
        self._play_after_id: Optional[str] = None
        self._matrix_redraw_id: Optional[str] = None
        self._frames_redraw_id: Optional[str] = None
        self._matrix_geometry: Optional[dict] = None
        self._ribbon_content_width = 0
        self._metric_values: Dict[str, tk.Label] = {}
        self._metric_subs: Dict[str, tk.Label] = {}
        self._comparison_values: Dict[str, tk.Label] = {}
        self._page_tags: set[int] = set()

        self._configure_styles()
        self._build_ui()
        self._bind_events()
        self._on_speed_change()
        self._load_preset(next(iter(PRESETS)), initial=True)

    # -- window / styles ---------------------------------------------------

    def _center_window(self, width: int, height: int) -> None:
        screen_w = self.root.winfo_screenwidth()
        screen_h = self.root.winfo_screenheight()
        width = min(width, screen_w - 60)
        height = min(height, screen_h - 60)
        x = max(0, (screen_w - width) // 2)
        y = max(0, (screen_h - height) // 2 - 10)
        self.root.geometry(f"{width}x{height}+{x}+{y}")

    def _configure_styles(self) -> None:
        style = ttk.Style(self.root)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass

        self.root.option_add("*TCombobox*Listbox.background", "#0a1526")
        self.root.option_add("*TCombobox*Listbox.foreground", TEXT)
        self.root.option_add("*TCombobox*Listbox.selectBackground", ACCENT)
        self.root.option_add("*TCombobox*Listbox.selectForeground", "#04101d")
        self.root.option_add("*TCombobox*Listbox.font", font(9))

        style.configure(".", background=BG, foreground=TEXT, font=font(9))
        style.configure(
            "Accent.TButton",
            background=ACCENT,
            foreground="#04101d",
            bordercolor=ACCENT,
            lightcolor=ACCENT,
            darkcolor=ACCENT,
            focuscolor=ACCENT,
            font=font(9, "bold"),
            padding=(13, 6),
            borderwidth=0,
            relief="flat",
        )
        style.map(
            "Accent.TButton",
            background=[("active", ACCENT_SOFT), ("pressed", "#0ea5e9")],
            foreground=[("disabled", "#33556b")],
        )
        style.configure(
            "Secondary.TButton",
            background="#16263f",
            foreground=TEXT,
            bordercolor=BORDER,
            lightcolor=BORDER,
            darkcolor=BORDER,
            focuscolor=BORDER,
            font=font(9),
            padding=(11, 6),
            borderwidth=1,
            relief="flat",
        )
        style.map(
            "Secondary.TButton",
            background=[("active", "#1e3150"), ("pressed", "#243a5c")],
            foreground=[("disabled", "#465b77")],
        )
        style.configure(
            "Ghost.TButton",
            background=CARD,
            foreground=MUTED,
            bordercolor=CARD,
            lightcolor=CARD,
            darkcolor=CARD,
            focuscolor=CARD,
            font=font(9),
            padding=(10, 6),
            borderwidth=0,
            relief="flat",
        )
        style.map(
            "Ghost.TButton",
            background=[("active", "#16253c")],
            foreground=[("active", TEXT), ("disabled", "#3b4f69")],
        )
        style.configure(
            "Dark.TEntry",
            fieldbackground=INPUT,
            background=INPUT,
            foreground=TEXT,
            insertcolor=ACCENT,
            bordercolor=BORDER,
            lightcolor=BORDER,
            darkcolor=BORDER,
            padding=(9, 6),
        )
        style.map("Dark.TEntry", bordercolor=[("focus", ACCENT)], lightcolor=[("focus", ACCENT)])
        style.configure(
            "Dark.TSpinbox",
            fieldbackground=INPUT,
            background=INPUT,
            foreground=TEXT,
            arrowcolor=MUTED,
            bordercolor=BORDER,
            lightcolor=BORDER,
            darkcolor=BORDER,
            padding=(8, 6),
        )
        style.map(
            "Dark.TSpinbox",
            bordercolor=[("focus", ACCENT)],
            lightcolor=[("focus", ACCENT)],
            arrowcolor=[("active", TEXT)],
        )
        style.configure(
            "Dark.TCombobox",
            fieldbackground=INPUT,
            background=INPUT,
            foreground=TEXT,
            arrowcolor=MUTED,
            bordercolor=BORDER,
            lightcolor=BORDER,
            darkcolor=BORDER,
            padding=(9, 6),
        )
        style.map(
            "Dark.TCombobox",
            fieldbackground=[("readonly", INPUT), ("disabled", CARD_ALT)],
            foreground=[("readonly", TEXT)],
            selectbackground=[("readonly", INPUT)],
            selectforeground=[("readonly", TEXT)],
            bordercolor=[("focus", ACCENT)],
            lightcolor=[("focus", ACCENT)],
        )
        style.configure(
            "Speed.Horizontal.TScale",
            background=CARD,
            troughcolor="#1a2a43",
            bordercolor=CARD,
            lightcolor=CARD,
            darkcolor=CARD,
            sliderrelief="flat",
            sliderlength=15,
            gripcount=0,
        )
        style.map("Speed.Horizontal.TScale", background=[("active", CARD)])
        style.configure(
            "Dark.Horizontal.TScrollbar",
            background="#29405f",
            troughcolor=CARD,
            bordercolor=CARD,
            arrowcolor=MUTED,
            lightcolor="#29405f",
            darkcolor="#29405f",
            relief="flat",
            width=10,
        )
        style.map("Dark.Horizontal.TScrollbar", background=[("active", "#3a587d")])
        style.configure(
            "Dark.Vertical.TScrollbar",
            background="#29405f",
            troughcolor=CARD,
            bordercolor=CARD,
            arrowcolor=MUTED,
            lightcolor="#29405f",
            darkcolor="#29405f",
            relief="flat",
            width=10,
        )
        style.map("Dark.Vertical.TScrollbar", background=[("active", "#3a587d")])

    # -- layout ------------------------------------------------------------

    def _card(self, parent: tk.Widget, padx: int = 14, pady: int = 12):
        card = tk.Frame(
            parent,
            bg=CARD,
            bd=0,
            highlightthickness=1,
            highlightbackground=BORDER,
            highlightcolor=BORDER,
        )
        body = tk.Frame(card, bg=CARD)
        body.pack(fill="both", expand=True, padx=padx, pady=pady)
        return card, body

    def _build_ui(self) -> None:
        main = tk.Frame(self.root, bg=BG)
        main.pack(fill="both", expand=True, padx=16, pady=7)
        main.grid_columnconfigure(0, weight=1)
        main.grid_rowconfigure(5, weight=1, minsize=140)

        self._build_header(main)
        self._build_controls(main)
        self._build_ribbon(main)
        self._build_middle(main)
        self._build_metrics(main)
        self._build_matrix(main)

    def _build_header(self, parent: tk.Widget) -> None:
        header = tk.Frame(parent, bg=BG)
        header.grid(row=0, column=0, sticky="ew", pady=(0, 7))
        header.grid_columnconfigure(1, weight=1)

        logo = tk.Canvas(header, width=42, height=42, bg=BG, highlightthickness=0)
        logo.grid(row=0, column=0, rowspan=2, sticky="w", padx=(0, 11))
        rounded_rect(logo, 1, 1, 41, 41, 11, fill="#0f2338", outline=ACCENT_DARK, width=1)
        for index, color in enumerate((ACCENT, "#60a5fa", PURPLE)):
            rounded_rect(logo, 10, 11 + index * 9, 36, 17 + index * 9, 3, fill=color, outline="")
        logo.create_oval(16, 33, 21, 38, fill="#04101d", outline="")

        title = _label(
            header,
            "OPTIMAL PAGE REPLACEMENT",
            bg=BG,
            font=font(13, "bold"),
            fg=TEXT,
        )
        title.grid(row=0, column=1, sticky="sw")
        subtitle = _label(
            header,
            "Belady's MIN algorithm  ·  an interactive textbook visualizer",
            bg=BG,
            fg=MUTED,
            font=font(9),
        )
        subtitle.grid(row=1, column=1, sticky="nw", pady=(1, 0))

        right = tk.Frame(header, bg=BG)
        right.grid(row=0, column=2, rowspan=2, sticky="e")
        meta = tk.Label(
            right,
            textvariable=self.header_meta_var,
            bg="#0e1e32",
            fg=MUTED,
            font=mono(8),
            padx=10,
            pady=6,
        )
        meta.pack(side="left", padx=(0, 8))
        badge = tk.Label(
            right,
            text="OPTIMAL  ≤  LRU / FIFO",
            bg=blend(ACCENT, CARD, 0.14),
            fg=ACCENT_SOFT,
            font=font(8, "bold"),
            padx=10,
            pady=6,
        )
        badge.pack(side="left")

    def _build_controls(self, parent: tk.Widget) -> None:
        card, body = self._card(parent, padx=13, pady=8)
        card.grid(row=1, column=0, sticky="ew")

        inputs = tk.Frame(body, bg=CARD)
        inputs.pack(fill="x")
        inputs.grid_columnconfigure(0, weight=1)

        ref_group = tk.Frame(inputs, bg=CARD)
        ref_group.grid(row=0, column=0, sticky="ew", padx=(0, 14))
        _label(
            ref_group,
            "REFERENCE STRING",
            fg=MUTED,
            font=font(8, "bold"),
            anchor="w",
        ).pack(anchor="w")
        self.reference_entry = ttk.Entry(
            ref_group,
            textvariable=self.reference_var,
            style="Dark.TEntry",
            font=mono(10),
        )
        self.reference_entry.pack(fill="x", pady=(4, 0))

        frames_group = tk.Frame(inputs, bg=CARD)
        frames_group.grid(row=0, column=1, sticky="w", padx=(0, 14))
        _label(frames_group, "FRAMES", fg=MUTED, font=font(8, "bold")).pack(anchor="w")
        self.frames_spin = ttk.Spinbox(
            frames_group,
            from_=1,
            to=10,
            textvariable=self.frames_var,
            width=5,
            style="Dark.TSpinbox",
            font=mono(10),
            justify="center",
        )
        self.frames_spin.pack(pady=(4, 0))
        self.frames_spin.set("3")

        preset_group = tk.Frame(inputs, bg=CARD)
        preset_group.grid(row=0, column=2, sticky="w", padx=(0, 14))
        _label(preset_group, "PRESET", fg=MUTED, font=font(8, "bold")).pack(anchor="w")
        self.preset_combo = ttk.Combobox(
            preset_group,
            textvariable=self.preset_var,
            values=list(PRESETS.keys()) + [CUSTOM_PRESET],
            state="readonly",
            width=28,
            style="Dark.TCombobox",
            font=font(9),
        )
        self.preset_combo.pack(pady=(4, 0))

        actions = tk.Frame(inputs, bg=CARD)
        actions.grid(row=0, column=3, sticky="se")
        self.run_button = ttk.Button(
            actions,
            text="Simulate",
            style="Accent.TButton",
            command=self._apply_inputs,
            takefocus=False,
        )
        self.run_button.pack(side="left", padx=(0, 7))
        self.random_button = ttk.Button(
            actions,
            text="Randomize",
            style="Secondary.TButton",
            command=self._randomize,
            takefocus=False,
        )
        self.random_button.pack(side="left")

        tk.Frame(body, bg=BORDER, height=1).pack(fill="x", pady=(7, 5))

        playback = tk.Frame(body, bg=CARD)
        playback.pack(fill="x")
        left = tk.Frame(playback, bg=CARD)
        left.pack(side="left")

        self.reset_button = ttk.Button(
            left, text="Reset", style="Ghost.TButton", command=self._reset, takefocus=False
        )
        self.reset_button.pack(side="left")
        self.back_button = ttk.Button(
            left,
            text="◀  Step",
            style="Secondary.TButton",
            command=self._manual_step_back,
            takefocus=False,
        )
        self.back_button.pack(side="left", padx=(6, 0))
        self.play_button = ttk.Button(
            left,
            text="▶  Play",
            style="Accent.TButton",
            command=self._toggle_play,
            takefocus=False,
        )
        self.play_button.pack(side="left", padx=6)
        self.forward_button = ttk.Button(
            left,
            text="Step  ▶",
            style="Secondary.TButton",
            command=self._manual_step_forward,
            takefocus=False,
        )
        self.forward_button.pack(side="left")

        self.step_badge = tk.Label(
            playback,
            textvariable=self.step_label_var,
            bg=CARD_ALT,
            fg=ACCENT_SOFT,
            font=mono(8, "bold"),
            padx=10,
            pady=6,
        )
        self.step_badge.pack(side="left", padx=(14, 0))

        hints = tk.Label(
            playback,
            text="← → step   ·   SPACE play",
            bg=CARD,
            fg=DIM,
            font=font(8),
        )
        hints.pack(side="right", padx=(12, 0))

        self.speed_value_label = tk.Label(
            playback,
            textvariable=self.speed_value_var,
            bg=CARD,
            fg=MUTED,
            font=mono(8),
            width=12,
            anchor="w",
        )
        self.speed_value_label.pack(side="right", padx=(6, 8))
        self.speed_canvas = tk.Canvas(
            playback,
            width=112,
            height=22,
            bg=CARD,
            highlightthickness=0,
            cursor="hand2",
        )
        self.speed_canvas.pack(side="right")
        self.speed_canvas.bind("<Button-1>", self._on_speed_pointer)
        self.speed_canvas.bind("<B1-Motion>", self._on_speed_pointer)
        tk.Label(
            playback, text="SPEED", bg=CARD, fg=MUTED, font=font(8, "bold")
        ).pack(side="right", padx=(0, 7))

    def _build_ribbon(self, parent: tk.Widget) -> None:
        card, body = self._card(parent, padx=13, pady=8)
        card.grid(row=2, column=0, sticky="ew", pady=(8, 0))

        head = tk.Frame(body, bg=CARD)
        head.pack(fill="x")
        _label(head, "REFERENCE STRING", font=font(9, "bold")).pack(side="left")
        _label(
            head,
            "the entire future is visible to MIN",
            fg=DIM,
            font=font(8),
        ).pack(side="left", padx=(9, 0))

        legend = tk.Frame(head, bg=CARD)
        legend.pack(side="right")
        for color, text, filled in (
            (DIM, "processed", False),
            (ACCENT, "current", True),
            (HIT, "resident → future", False),
        ):
            item = tk.Frame(legend, bg=CARD)
            item.pack(side="left", padx=(10, 0))
            dot = tk.Canvas(item, width=8, height=8, bg=CARD, highlightthickness=0)
            dot.pack(side="left", padx=(0, 4))
            if filled:
                dot.create_oval(1, 1, 7, 7, fill=color, outline="")
            else:
                dot.create_oval(1, 1, 7, 7, outline=color, width=1)
            tk.Label(item, text=text, bg=CARD, fg=DIM, font=font(8)).pack(side="left")

        ribbon_wrap = tk.Frame(body, bg=CARD_ALT, highlightthickness=1, highlightbackground=GRID)
        ribbon_wrap.pack(fill="x", pady=(6, 0))
        self.ribbon_canvas = tk.Canvas(
            ribbon_wrap,
            height=62,
            bg=CARD_ALT,
            highlightthickness=0,
            bd=0,
        )
        self.ribbon_canvas.pack(fill="x", padx=1, pady=(1, 0))
        self.ribbon_scrollbar = ttk.Scrollbar(
            ribbon_wrap,
            orient="horizontal",
            command=self.ribbon_canvas.xview,
            style="Dark.Horizontal.TScrollbar",
        )
        self.ribbon_scrollbar.pack(fill="x", padx=1, pady=(0, 1))
        self.ribbon_canvas.configure(xscrollcommand=self.ribbon_scrollbar.set)

    def _build_middle(self, parent: tk.Widget) -> None:
        middle = tk.Frame(parent, bg=BG)
        middle.grid(row=3, column=0, sticky="nsew", pady=(8, 0))
        middle.grid_columnconfigure(0, weight=3, minsize=560)
        middle.grid_columnconfigure(1, weight=2, minsize=340)

        frames_card, frames_body = self._card(middle, padx=14, pady=11)
        frames_card.grid(row=0, column=0, sticky="nsew", padx=(0, 10))
        frames_head = tk.Frame(frames_body, bg=CARD)
        frames_head.pack(fill="x")
        title_wrap = tk.Frame(frames_head, bg=CARD)
        title_wrap.pack(side="left")
        _label(title_wrap, "PHYSICAL MEMORY", font=font(9, "bold")).pack(anchor="w")
        tk.Label(
            title_wrap,
            textvariable=self.memory_sub_var,
            bg=CARD,
            fg=DIM,
            font=mono(7),
        ).pack(anchor="w", pady=(2, 0))
        self.memory_status = tk.Label(
            frames_head,
            text="IDLE",
            bg=CARD_ALT,
            fg=MUTED,
            font=mono(8, "bold"),
            padx=9,
            pady=5,
        )
        self.memory_status.pack(side="right", anchor="n")

        self.frames_canvas = tk.Canvas(
            frames_body,
            height=98,
            bg=CARD,
            highlightthickness=0,
            bd=0,
        )
        self.frames_canvas.pack(fill="both", expand=True, pady=(8, 0))

        inspect_card, inspect_body = self._card(middle, padx=14, pady=11)
        inspect_card.grid(row=0, column=1, sticky="nsew")
        inspect_head = tk.Frame(inspect_body, bg=CARD)
        inspect_head.pack(fill="x")
        _label(inspect_head, "LOOKAHEAD INSPECTOR", font=font(9, "bold")).pack(side="left")
        tk.Label(
            inspect_head,
            text="MIN RULE",
            bg=blend(PURPLE, CARD, 0.16),
            fg=blend(PURPLE, TEXT, 0.55),
            font=mono(7, "bold"),
            padx=7,
            pady=3,
        ).pack(side="right")

        text_wrap = tk.Frame(inspect_body, bg=CARD)
        text_wrap.pack(fill="both", expand=True, pady=(8, 0))
        text_wrap.grid_columnconfigure(0, weight=1)
        text_wrap.grid_rowconfigure(0, weight=1)
        self.inspector_text = tk.Text(
            text_wrap,
            height=6,
            bg=CARD_ALT,
            fg=TEXT,
            font=font(9),
            padx=10,
            pady=8,
            wrap="word",
            relief="flat",
            bd=0,
            highlightthickness=1,
            highlightbackground=GRID,
            highlightcolor=GRID,
            cursor="arrow",
            spacing1=1,
            spacing3=1,
        )
        self.inspector_text.grid(row=0, column=0, sticky="nsew")
        self.inspector_scroll = ttk.Scrollbar(
            text_wrap,
            orient="vertical",
            command=self.inspector_text.yview,
            style="Dark.Vertical.TScrollbar",
        )
        self.inspector_scroll.grid(row=0, column=1, sticky="ns", padx=(2, 0))
        self.inspector_text.configure(yscrollcommand=self.inspector_scroll.set)
        self.inspector_text.configure(state="disabled")

    def _build_metrics(self, parent: tk.Widget) -> None:
        card, body = self._card(parent, padx=13, pady=5)
        card.grid(row=4, column=0, sticky="ew", pady=(8, 0))
        body.grid_columnconfigure(0, weight=1)
        body.grid_columnconfigure(2, weight=0)

        metrics = tk.Frame(body, bg=CARD)
        metrics.grid(row=0, column=0, sticky="ew")
        for column in range(4):
            metrics.grid_columnconfigure(column, weight=1, uniform="metric")

        specs = (
            ("hits", "CURRENT HITS", HIT),
            ("faults", "CURRENT PAGE FAULTS", FAULT),
            ("hit_ratio", "CURRENT HIT RATIO", HIT),
            ("fault_ratio", "CURRENT FAULT RATIO", FAULT),
        )
        for column, (key, label, color) in enumerate(specs):
            tile = tk.Frame(
                metrics,
                bg=CARD_ALT,
                highlightthickness=1,
                highlightbackground=GRID,
            )
            tile.grid(row=0, column=column, sticky="ew", padx=(0 if column == 0 else 5, 0))
            tk.Frame(tile, bg=color, height=2).pack(fill="x")
            content = tk.Frame(tile, bg=CARD_ALT)
            content.pack(fill="x", padx=10, pady=(1, 2))
            tk.Label(
                content, text=label, bg=CARD_ALT, fg=DIM, font=font(7, "bold"), anchor="w"
            ).pack(anchor="w")
            value = tk.Label(
                content,
                text="0",
                bg=CARD_ALT,
                fg=color,
                font=font(13, "bold"),
                anchor="w",
            )
            value.pack(anchor="w", pady=(0, 1))
            sub = tk.Label(
                content,
                text="of 13 · final 0",
                bg=CARD_ALT,
                fg=DIM,
                font=mono(7),
                anchor="w",
            )
            sub.pack(anchor="w")
            self._metric_values[key] = value
            self._metric_subs[key] = sub

        tk.Frame(body, bg=BORDER, width=1).grid(row=0, column=1, sticky="ns", padx=14)

        compare = tk.Frame(body, bg=CARD)
        compare.grid(row=0, column=2, sticky="e")
        compare_head = tk.Frame(compare, bg=CARD)
        compare_head.pack(fill="x")
        tk.Label(
            compare_head,
            text="FULL-RUN FAULT COUNT",
            bg=CARD,
            fg=DIM,
            font=font(7, "bold"),
        ).pack(side="left")
        self.comparison_note = tk.Label(
            compare_head,
            text="",
            bg=CARD,
            fg=HIT,
            font=font(7, "bold"),
        )
        self.comparison_note.pack(side="right", padx=(14, 0))

        boxes = tk.Frame(compare, bg=CARD)
        boxes.pack(anchor="e", pady=(4, 0))
        for index, (key, label, highlight) in enumerate(
            (("optimal", "OPTIMAL", True), ("lru", "LRU", False), ("fifo", "FIFO", False))
        ):
            box = tk.Frame(
                boxes,
                bg=blend(ACCENT, CARD, 0.10) if highlight else CARD_ALT,
                highlightthickness=1,
                highlightbackground=blend(ACCENT, CARD, 0.38) if highlight else GRID,
                padx=9,
                pady=2,
            )
            box.pack(side="left", padx=(0 if index == 0 else 5, 0))
            value = tk.Label(
                box,
                text="–",
                bg=box.cget("bg"),
                fg=ACCENT_SOFT if highlight else TEXT,
                font=font(13, "bold"),
                width=3,
            )
            value.pack(side="left")
            tk.Label(
                box,
                text=label,
                bg=box.cget("bg"),
                fg=ACCENT_SOFT if highlight else DIM,
                font=font(6, "bold"),
                anchor="w",
            ).pack(side="left", padx=(3, 0))
            self._comparison_values[key] = value

    def _build_matrix(self, parent: tk.Widget) -> None:
        card, body = self._card(parent, padx=12, pady=8)
        card.grid(row=5, column=0, sticky="nsew", pady=(8, 0))
        body.grid_columnconfigure(1, weight=1)
        body.grid_rowconfigure(1, weight=1)

        head = tk.Frame(body, bg=CARD)
        head.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 5))
        _label(head, "TEXTBOOK STEP MATRIX", font=font(9, "bold")).pack(side="left")
        _label(head, "click any column to jump", fg=DIM, font=font(8)).pack(
            side="left", padx=(9, 0)
        )

        legend = tk.Frame(head, bg=CARD)
        legend.pack(side="right")
        for color, text in ((HIT, "hit"), (FAULT, "load"), (EVICT, "evict")):
            item = tk.Frame(legend, bg=CARD)
            item.pack(side="left", padx=(10, 0))
            tk.Frame(item, bg=color, width=8, height=8).pack(side="left", padx=(0, 4))
            tk.Label(item, text=text, bg=CARD, fg=DIM, font=font(8)).pack(side="left")

        self.matrix_labels = tk.Canvas(
            body,
            width=92,
            height=118,
            bg=CARD,
            highlightthickness=0,
            bd=0,
        )
        self.matrix_labels.grid(row=1, column=0, sticky="ns")
        self.matrix_canvas = tk.Canvas(
            body,
            bg=CARD,
            highlightthickness=0,
            bd=0,
            height=118,
        )
        self.matrix_canvas.grid(row=1, column=1, sticky="nsew")
        self.matrix_vscroll = ttk.Scrollbar(
            body,
            orient="vertical",
            command=self._scroll_matrix_y,
            style="Dark.Vertical.TScrollbar",
        )
        self.matrix_vscroll.grid(row=1, column=2, sticky="ns", padx=(4, 0))
        self.matrix_hscroll = ttk.Scrollbar(
            body,
            orient="horizontal",
            command=self.matrix_canvas.xview,
            style="Dark.Horizontal.TScrollbar",
        )
        self.matrix_hscroll.grid(row=2, column=1, sticky="ew", pady=(4, 0))
        self.matrix_canvas.configure(
            yscrollcommand=self._sync_matrix_yscroll,
            xscrollcommand=self.matrix_hscroll.set,
        )

    # -- state and playback ------------------------------------------------

    def _bind_events(self) -> None:
        self.root.bind("<Left>", self._on_left_key)
        self.root.bind("<Right>", self._on_right_key)
        self.root.bind("<space>", self._on_space_key)
        self.root.bind("<Escape>", self._on_escape_key)
        self.reference_entry.bind("<Return>", lambda _event: self._apply_inputs())
        self.preset_combo.bind("<<ComboboxSelected>>", self._on_preset_selected)
        self.ribbon_canvas.bind("<MouseWheel>", self._on_ribbon_wheel)
        self.ribbon_canvas.bind("<Configure>", self._on_ribbon_configure)
        self.frames_canvas.bind("<Configure>", self._on_frames_configure)
        self.matrix_canvas.bind("<Configure>", self._on_matrix_configure)
        self.matrix_canvas.bind("<Button-1>", self._on_matrix_click)
        self.matrix_canvas.bind("<MouseWheel>", self._on_matrix_wheel)
        self.matrix_canvas.bind("<Motion>", self._on_matrix_motion)
        self.matrix_canvas.bind("<Leave>", lambda _event: self.matrix_canvas.configure(cursor=""))
        self.ribbon_canvas.configure(xscrollincrement=38)
        self.matrix_canvas.configure(yscrollincrement=24)

    def _focus_is_editable(self) -> bool:
        try:
            focus = self.root.focus_get()
        except (KeyError, tk.TclError):
            return False
        return isinstance(
            focus,
            (tk.Entry, ttk.Entry, ttk.Spinbox, ttk.Combobox, tk.Text),
        )

    def _on_left_key(self, _event: tk.Event) -> Optional[str]:
        if self._focus_is_editable():
            return None
        self._manual_step_back()
        return "break"

    def _on_right_key(self, _event: tk.Event) -> Optional[str]:
        if self._focus_is_editable():
            return None
        self._manual_step_forward()
        return "break"

    def _on_space_key(self, _event: tk.Event) -> Optional[str]:
        if self._focus_is_editable():
            return None
        self._toggle_play()
        return "break"

    def _on_escape_key(self, _event: tk.Event) -> str:
        self.root.focus_set()
        return "break"

    def _on_ribbon_wheel(self, event: tk.Event) -> str:
        step = -1 if event.delta > 0 else 1
        self.ribbon_canvas.xview_scroll(step * 2, "units")
        return "break"

    def _on_matrix_wheel(self, event: tk.Event) -> str:
        step = -1 if event.delta > 0 else 1
        self._scroll_matrix_y("scroll", step * 2, "units")
        return "break"

    def _delay_ms(self) -> int:
        delays = [1500, 1250, 1050, 880, 720, 590, 480, 380, 290, 200]
        index = max(0, min(9, round(float(self.speed_var.get())) - 1))
        return delays[index]

    def _on_speed_change(self, _value: object = None) -> None:
        self.speed_value_var.set(f"{self._delay_ms()} ms")
        self._draw_speed_slider()
        if self.playing:
            self._cancel_play_timer()
            self._play_after_id = self.root.after(self._delay_ms(), self._tick)

    def _draw_speed_slider(self) -> None:
        if not hasattr(self, "speed_canvas"):
            return
        canvas = self.speed_canvas
        canvas.delete("all")
        speed = max(1.0, min(10.0, float(self.speed_var.get())))
        x1, x2, y = 8.0, 104.0, 11.0
        knob_x = x1 + (x2 - x1) * (speed - 1) / 9.0
        canvas.create_line(x1, y, x2, y, fill="#1a2a43", width=5, capstyle="round")
        canvas.create_line(x1, y, knob_x, y, fill=ACCENT, width=5, capstyle="round")
        canvas.create_oval(knob_x - 5, 6, knob_x + 5, 16, fill=CARD, outline=ACCENT, width=2)
        canvas.create_oval(knob_x - 1.5, 9.5, knob_x + 1.5, 12.5, fill=ACCENT, outline="")

    def _on_speed_pointer(self, event: tk.Event) -> None:
        ratio = max(0.0, min(1.0, (event.x - 8) / 96.0))
        self.speed_var.set(round(1 + ratio * 9))
        self._on_speed_change()

    def _cancel_play_timer(self) -> None:
        if self._play_after_id is not None:
            try:
                self.root.after_cancel(self._play_after_id)
            except tk.TclError:
                pass
            self._play_after_id = None

    def _pause_playback(self, refresh: bool = True) -> None:
        self.playing = False
        self._cancel_play_timer()
        if hasattr(self, "play_button"):
            self.play_button.configure(text="▶  Play")
            if refresh:
                self._refresh_playback_controls()

    def _refresh_playback_controls(self) -> None:
        if not hasattr(self, "back_button"):
            return
        count = self.result.step_count if self.result else 0
        back_disabled = self.current_step <= -1
        forward_disabled = count == 0 or self.current_step >= count - 1
        play_disabled = count == 0
        for button, disabled in (
            (self.back_button, back_disabled),
            (self.forward_button, forward_disabled),
            (self.play_button, play_disabled),
        ):
            button.state(["disabled"] if disabled else ["!disabled"])
        self.reset_button.state(
            ["disabled"] if self.current_step <= -1 and not self.playing else ["!disabled"]
        )
        self.play_button.configure(text="Pause" if self.playing else "▶  Play")

    def _manual_step_back(self) -> None:
        self._pause_playback(refresh=False)
        if self.result and self.current_step > -1:
            self.current_step -= 1
            self._refresh_all()
        self.root.focus_set()

    def _manual_step_forward(self) -> None:
        self._pause_playback(refresh=False)
        if self.result and self.current_step < self.result.step_count - 1:
            self.current_step += 1
            self._refresh_all()
        self.root.focus_set()

    def _toggle_play(self) -> None:
        if not self.result or not self.result.steps:
            self.root.bell()
            return
        if self.playing:
            self._pause_playback()
            return

        if self.current_step >= self.result.step_count - 1:
            self.current_step = -1
        self.playing = True
        self.play_button.configure(text="Pause")
        self._advance_one()
        if self.playing and self.current_step < self.result.step_count - 1:
            self._play_after_id = self.root.after(self._delay_ms(), self._tick)
        elif self.current_step >= self.result.step_count - 1:
            self._pause_playback()
        self.root.focus_set()

    def _tick(self) -> None:
        self._play_after_id = None
        if not self.playing or not self.result:
            return
        if self.current_step >= self.result.step_count - 1:
            self._pause_playback()
            return
        self._advance_one()
        if self.current_step >= self.result.step_count - 1:
            self._pause_playback()
            return
        self._play_after_id = self.root.after(self._delay_ms(), self._tick)

    def _advance_one(self) -> None:
        if not self.result:
            return
        if self.current_step < self.result.step_count - 1:
            self.current_step += 1
            self._refresh_all()

    def _reset(self) -> None:
        self._pause_playback(refresh=False)
        self.current_step = -1
        self._refresh_all()
        self.root.focus_set()

    def _jump_to_step(self, index: int) -> None:
        if not self.result:
            return
        self._pause_playback(refresh=False)
        index = max(-1, min(index, self.result.step_count - 1))
        self.current_step = index
        self._refresh_all()
        self.root.focus_set()

    # -- input and presets -------------------------------------------------

    def _parse_inputs(self) -> tuple[list[int], int]:
        raw = self.reference_var.get().strip()
        if not raw:
            raise InputError(
                "Enter at least one page reference, for example:\n"
                "7, 0, 1, 2, 0, 3, 0, 4"
            )
        tokens = [token for token in re.split(r"[,\s]+", raw) if token]
        pages: list[int] = []
        for token in tokens:
            if not re.fullmatch(r"[+-]?\d+", token):
                raise InputError(
                    f'"{token}" is not a whole number.\n\n'
                    "Use integers separated by commas or spaces, e.g. 7, 0, 1, 2."
                )
            value = int(token)
            if value < 0:
                raise InputError("Page numbers must be zero or positive integers.")
            pages.append(value)
        if not pages:
            raise InputError("The reference string cannot be empty.")

        frame_text = self.frames_var.get().strip()
        try:
            frame_count = int(frame_text)
        except ValueError as exc:
            raise InputError("Frame count must be a whole number from 1 to 10.") from exc
        if not 1 <= frame_count <= 10:
            raise InputError("Frame count must be between 1 and 10.")
        return pages, frame_count

    def _apply_inputs(self) -> None:
        try:
            pages, frame_count = self._parse_inputs()
        except InputError as exc:
            self.root.bell()
            messagebox.showerror("Invalid input", str(exc), parent=self.root)
            return

        self.reference_var.set(", ".join(str(page) for page in pages))
        self.frames_var.set(str(frame_count))
        self.frames_spin.set(str(frame_count))
        match = next(
            (
                name
                for name, preset in PRESETS.items()
                if preset["reference"] == pages and preset["frames"] == frame_count
            ),
            CUSTOM_PRESET,
        )
        self.preset_var.set(match)
        self._pause_playback(refresh=False)
        self._set_simulation(pages, frame_count)
        self.root.focus_set()

    def _on_preset_selected(self, _event: object = None) -> None:
        name = self.preset_var.get()
        if name in PRESETS:
            self._load_preset(name)

    def _load_preset(self, name: str, initial: bool = False) -> None:
        preset = PRESETS[name]
        pages = list(preset["reference"])
        frame_count = int(preset["frames"])
        self.reference_var.set(", ".join(str(page) for page in pages))
        self.frames_var.set(str(frame_count))
        if hasattr(self, "frames_spin"):
            self.frames_spin.set(str(frame_count))
        self.preset_var.set(name)
        self._pause_playback(refresh=False)
        self._set_simulation(pages, frame_count)
        if not initial:
            self.root.focus_set()

    def _randomize(self) -> None:
        length = random.randint(12, 21)
        pool = random.randint(4, 8)
        pages = [random.randrange(pool) for _ in range(length)]
        frame_count = random.randint(2, 5)
        self.reference_var.set(", ".join(str(page) for page in pages))
        self.frames_var.set(str(frame_count))
        self.frames_spin.set(str(frame_count))
        self.preset_var.set(CUSTOM_PRESET)
        self._pause_playback(refresh=False)
        self._set_simulation(pages, frame_count)
        self.root.focus_set()

    def _set_simulation(self, pages: list[int], frame_count: int) -> None:
        self.result = simulate_optimal(pages, frame_count)
        self.lru_result = simulate_lru(pages, frame_count)
        self.fifo_result = simulate_fifo(pages, frame_count)
        self.current_step = 0 if self.result.steps else -1
        self._refresh_all()
        self.root.after_idle(self._scroll_ribbon_to_current)

    # -- refresh dispatch --------------------------------------------------

    def _refresh_all(self) -> None:
        if not hasattr(self, "ribbon_canvas"):
            return
        result = self.result
        if result is None:
            return
        self.header_meta_var.set(
            f"{len(result.reference_string):02d} REFS  ·  {result.frame_count:02d} FRAMES"
        )
        if self.current_step < 0:
            self.memory_sub_var.set(f"{result.frame_count} frames  ·  ready for step 1")
            self.step_label_var.set(f"READY  /  {result.step_count:02d}")
        else:
            self.memory_sub_var.set(
                f"{result.frame_count} frames  ·  after step "
                f"{self.current_step + 1:02d} / {result.step_count:02d}"
            )
            self.step_label_var.set(
                f"STEP {self.current_step + 1:02d}  /  {result.step_count:02d}"
            )
        self._draw_ribbon()
        self._draw_frames()
        self._update_inspector()
        self._draw_matrix()
        self._update_metrics()
        self._refresh_playback_controls()
        self._scroll_ribbon_to_current()

    # -- reference ribbon --------------------------------------------------

    def _draw_ribbon(self) -> None:
        canvas = self.ribbon_canvas
        canvas.delete("all")
        if not self.result:
            return
        reference = self.result.reference_string
        if not reference:
            return
        width = max(canvas.winfo_width(), 300)
        chip_w, gap, pad = 38, 8, 12
        content_w = max(width, pad * 2 + len(reference) * (chip_w + gap))
        self._ribbon_content_width = content_w
        canvas.configure(scrollregion=(0, 0, content_w, 62))

        resident = {page for page in self.result.frames_at(self.current_step) if page is not None}
        step = (
            self.result.steps[self.current_step]
            if 0 <= self.current_step < self.result.step_count
            else None
        )
        y1, y2 = 9, 45

        for index, page in enumerate(reference):
            x1 = pad + index * (chip_w + gap)
            x2 = x1 + chip_w
            is_current = step is not None and index == self.current_step
            is_processed = index < self.current_step
            resident_ahead = index > self.current_step and page in resident
            color = page_color(page)

            if is_current:
                assert step is not None
                status_color = HIT if step.status == HIT_STATUS else (
                    EVICT if step.evicted_page is not None else FAULT
                )
                rounded_rect(
                    canvas, x1 - 3, y1 - 3, x2 + 3, y2 + 3, 10,
                    fill="", outline=blend(status_color, CARD_ALT, 0.34), width=1,
                )
                rounded_rect(
                    canvas, x1, y1, x2, y2, 8,
                    fill=blend(status_color, "#0a1424", 0.18),
                    outline=status_color, width=2,
                )
                canvas.create_polygon(
                    x1 + chip_w / 2 - 4, 1, x1 + chip_w / 2 + 4, 1,
                    x1 + chip_w / 2, 6,
                    fill=status_color, outline="",
                )
                text_color = status_color
            elif resident_ahead:
                rounded_rect(
                    canvas, x1, y1, x2, y2, 8,
                    fill=blend(color, "#0a1424", 0.10),
                    outline=blend(color, "#0a1424", 0.50), width=1,
                )
                canvas.create_line(
                    x1 + 10, y2 - 4, x2 - 10, y2 - 4,
                    fill=color, width=2,
                )
                text_color = color
            elif is_processed:
                rounded_rect(
                    canvas, x1, y1, x2, y2, 8,
                    fill="#08111f", outline=blend(BORDER, CARD_ALT, 0.55), width=1,
                )
                text_color = DIM
            else:
                rounded_rect(
                    canvas, x1, y1, x2, y2, 8,
                    fill="#0b1728", outline=GRID, width=1,
                )
                text_color = TEXT

            canvas.create_text(
                x1 + chip_w / 2, (y1 + y2) / 2 - 1,
                text=str(page), fill=text_color, font=mono(11, "bold"),
            )
            index_color = DIM
            if is_current:
                index_color = text_color
            elif is_processed:
                index_color = "#3c506b"
            canvas.create_text(
                x1 + chip_w / 2, 56,
                text=str(index + 1), fill=index_color,
                font=mono(7, "bold" if is_current else "normal"),
            )

    def _on_ribbon_configure(self, event: tk.Event) -> None:
        if abs(event.width - getattr(self, "_ribbon_last_width", 0)) < 6:
            return
        self._ribbon_last_width = event.width
        self._draw_ribbon()
        self.root.after_idle(self._scroll_ribbon_to_current)

    def _scroll_ribbon_to_current(self) -> None:
        if not hasattr(self, "ribbon_canvas"):
            return
        content = self._ribbon_content_width
        width = self.ribbon_canvas.winfo_width()
        if content <= 0 or width <= 1:
            return
        if content <= width:
            self.ribbon_canvas.xview_moveto(0.0)
            return
        index = max(0, self.current_step)
        chip_x = 12 + index * 46 + 19
        left = self.ribbon_canvas.canvasx(0)
        if left + 14 <= chip_x <= left + width - 14:
            return
        target = max(0.0, min(content - width, chip_x - width / 2))
        self.ribbon_canvas.xview_moveto(target / content)

    # -- memory frames -----------------------------------------------------

    def _draw_frames(self) -> None:
        canvas = self.frames_canvas
        canvas.delete("all")
        if not self.result:
            return
        width = max(canvas.winfo_width(), 560)
        height = max(canvas.winfo_height(), 98)
        result = self.result
        frames = result.frames_at(self.current_step)
        step = (
            result.steps[self.current_step]
            if 0 <= self.current_step < result.step_count
            else None
        )
        frame_count = result.frame_count

        gap = 9 if frame_count <= 6 else 7
        side_pad = 8
        available = width - side_pad * 2 - gap * (frame_count - 1)
        card_w = max(38.0, min(132.0, available / frame_count))
        card_h = min(92.0, height - 4)
        total_w = card_w * frame_count + gap * (frame_count - 1)
        start_x = (width - total_w) / 2
        y1 = (height - card_h) / 2
        y2 = y1 + card_h

        if step is None:
            self.memory_status.configure(text="IDLE", bg=CARD_ALT, fg=MUTED)
        elif step.status == HIT_STATUS:
            self.memory_status.configure(
                text=f"HIT  ·  PAGE {step.requested_page}",
                bg=blend(HIT, CARD, 0.14), fg=HIT,
            )
        elif step.evicted_page is not None:
            self.memory_status.configure(
                text=f"FAULT  ·  EVICTED {step.evicted_page}",
                bg=blend(EVICT, CARD, 0.14), fg=EVICT,
            )
        else:
            self.memory_status.configure(
                text=f"FAULT  ·  LOADED {step.requested_page}",
                bg=blend(FAULT, CARD, 0.14), fg=FAULT,
            )

        for index in range(frame_count):
            page = frames[index]
            x1 = start_x + index * (card_w + gap)
            x2 = x1 + card_w
            active = step is not None and index == step.target_frame_index
            if active and step is not None:
                accent = HIT if step.status == HIT_STATUS else (
                    EVICT if step.evicted_page is not None else FAULT
                )
                fill = blend(accent, "#0a1424", 0.12)
                outline = accent
                border_width = 2
            else:
                accent = None
                fill = "#0a1526"
                outline = GRID
                border_width = 1

            rounded_rect(
                canvas, x1, y1, x2, y2, 10,
                fill=fill, outline=outline, width=border_width,
            )
            if active:
                canvas.create_line(
                    x1 + 12, y1 + 1.5, x2 - 12, y1 + 1.5,
                    fill=accent, width=2,
                )

            canvas.create_text(
                (x1 + x2) / 2, y1 + 15,
                text=f"FRAME {index}",
                fill=accent if active else DIM,
                font=font(6 if card_w < 64 else 7, "bold"),
            )

            page_size = 24 if card_w >= 88 else (20 if card_w >= 62 else 16)
            if page is None:
                page_text, page_fill = "—", "#435975"
            else:
                page_text, page_fill = str(page), page_color(page)
            canvas.create_text(
                (x1 + x2) / 2, (y1 + y2) / 2 + 3,
                text=page_text, fill=page_fill,
                font=mono(page_size, "bold"),
            )

            if active and step is not None:
                if step.status == HIT_STATUS:
                    status_text, status_color = "HIT", HIT
                elif step.evicted_page is not None:
                    status_text, status_color = f"EVICTED {step.evicted_page}", EVICT
                else:
                    status_text, status_color = "LOADED", FAULT
            elif page is None:
                status_text, status_color = "empty", "#3d526e"
            else:
                status_text, status_color = "resident", DIM
            canvas.create_text(
                (x1 + x2) / 2, y2 - 14,
                text=status_text, fill=status_color,
                font=font(6 if card_w < 64 else 7, "bold" if active else "normal"),
            )

    def _on_frames_configure(self, event: tk.Event) -> None:
        width = event.width
        if abs(width - getattr(self, "_frames_last_width", 0)) < 6:
            return
        self._frames_last_width = width
        if self._frames_redraw_id is not None:
            try:
                self.root.after_cancel(self._frames_redraw_id)
            except tk.TclError:
                pass
        self._frames_redraw_id = self.root.after(50, self._draw_frames)

    # -- lookahead inspector ----------------------------------------------

    def _inspector_tags(self) -> None:
        text = self.inspector_text
        text.tag_configure("title", font=font(9, "bold"), foreground=TEXT, spacing3=4)
        text.tag_configure("body", font=font(8), foreground=MUTED, spacing3=1)
        text.tag_configure("strong", font=font(8, "bold"), foreground=TEXT)
        text.tag_configure("good", font=font(8, "bold"), foreground=HIT)
        text.tag_configure("warn", font=font(8, "bold"), foreground=FAULT)
        text.tag_configure("bad", font=font(8, "bold"), foreground=EVICT)
        text.tag_configure("accent", font=font(8, "bold"), foreground=ACCENT_SOFT)
        text.tag_configure("mono", font=mono(7), foreground=MUTED)
        text.tag_configure("inset", font=font(8), foreground=MUTED, lmargin1=10, lmargin2=10, spacing3=0)

    def _page_tag(self, page: int) -> str:
        tag = f"page_{page}"
        if page not in self._page_tags:
            self.inspector_text.tag_configure(
                tag, font=font(8, "bold"), foreground=page_color(page)
            )
            self._page_tags.add(page)
        return tag

    def _update_inspector(self) -> None:
        text = self.inspector_text
        text.configure(state="normal")
        text.delete("1.0", "end")
        self._inspector_tags()
        result = self.result
        if not result:
            text.insert("end", "No simulation loaded.", "body")
            text.configure(state="disabled")
            return

        if self.current_step < 0 or not result.steps:
            text.insert("end", "READY TO SIMULATE\n", "title")
            text.insert(
                "end",
                f"{len(result.reference_string)} requests  ?  {result.frame_count} frames\n\n",
                "mono",
            )
            text.insert(
                "end",
                "Belady's MIN sees the entire future. When every frame is full, "
                "it evicts the resident page whose next use is farthest away. "
                "Press Play or use ? to reveal the first decision.",
                "body",
            )
            text.configure(state="disabled")
            text.yview_moveto(0.0)
            return

        step = result.steps[self.current_step]
        page_tag = self._page_tag(step.requested_page)
        if step.status == HIT_STATUS:
            text.insert("end", "HIT", "good")
            text.insert("end", "  |  page ", "title")
            text.insert("end", str(step.requested_page), (page_tag, "title"))
            text.insert("end", f" is already in Frame {step.target_frame_index}\n", "title")
            text.insert(
                "end",
                "The frames stay exactly as they were; a hit never triggers a replacement.\n\n",
                "body",
            )
            next_index = step.lookahead_info.get(step.requested_page)
            if next_index is None:
                text.insert(
                    "end",
                    f"Page {step.requested_page} is not requested again after this point.",
                    "inset",
                )
            else:
                distance = next_index - step.step_index
                text.insert(
                    "end",
                    f"Next request for page {step.requested_page}: index {next_index} "
                    f"({distance} step{'s' if distance != 1 else ''} ahead).",
                    "inset",
                )
        elif step.evicted_page is None:
            text.insert("end", "FAULT", "warn")
            text.insert("end", "  |  page ", "title")
            text.insert("end", str(step.requested_page), (page_tag, "title"))
            text.insert("end", f" loaded into Frame {step.target_frame_index}\n", "title")
            text.insert(
                "end",
                f"Frame {step.target_frame_index} was empty, so the first free slot was used. "
                "No resident page had to be evicted.\n\n",
                "body",
            )
            free = sum(1 for page in step.frames_after if page is None)
            stance = "full" if free == 0 else f"{free} free frame{'s' if free != 1 else ''} remaining"
            text.insert("end", f"Memory is now {stance}.", "inset")
        else:
            text.insert("end", "FAULT", "warn")
            text.insert("end", "  |  page ", "title")
            text.insert("end", str(step.requested_page), (page_tag, "title"))
            text.insert("end", " must replace a resident page\n", "title")

            farthest = -1.0
            ranks: dict[int, float] = {}
            for frame_index, resident in enumerate(step.frames_before):
                if resident is None:
                    continue
                nxt = step.lookahead_info.get(resident)
                rank = float("inf") if nxt is None else float(nxt)
                ranks[frame_index] = rank
                farthest = max(farthest, rank)
            tied = [idx for idx, rank in ranks.items() if rank == farthest]
            reason = "never used again" if farthest == float("inf") else "farthest next use"

            text.insert("end", f"All {result.frame_count} frames full. Evict page ", "body")
            text.insert(
                "end", str(step.evicted_page),
                (self._page_tag(step.evicted_page), "bad"),
            )
            text.insert(
                "end",
                f" from Frame {step.target_frame_index} ({reason}).\n",
                "body",
            )
            if len(tied) > 1:
                pages = ", ".join(
                    f"page {step.frames_before[index]} / F{index}" for index in tied
                )
                text.insert(
                    "end",
                    f"Tie: {pages}. Lowest frame index wins.\n",
                    "mono",
                )

            for frame_index, resident in enumerate(step.frames_before):
                if resident is None:
                    continue
                next_index = step.lookahead_info.get(resident)
                text.insert("end", f"  F{frame_index} | page ", "inset")
                text.insert(
                    "end", str(resident), (self._page_tag(resident), "inset")
                )
                if next_index is None:
                    text.insert("end", " | Never", "inset")
                    if resident == step.evicted_page:
                        text.insert("end", "  ->  Evicted\n", "bad")
                    else:
                        text.insert("end", "  ->  kept\n", "inset")
                else:
                    distance = next_index - step.step_index
                    text.insert(
                        "end",
                        f" | {distance} step{'s' if distance != 1 else ''} "
                        f"(index {next_index})",
                        "inset",
                    )
                    if resident == step.evicted_page:
                        text.insert("end", "  ->  Evicted\n", "bad")
                    else:
                        text.insert("end", "\n", "inset")

        text.configure(state="disabled")
        text.yview_moveto(0.0)

    # -- live metrics ------------------------------------------------------

    def _update_metrics(self) -> None:
        if not self.result:
            return
        result = self.result
        processed = max(0, self.current_step + 1)
        shown = result.steps[:processed]
        hits = sum(1 for step in shown if step.status == HIT_STATUS)
        faults = processed - hits
        hit_ratio = (hits / processed * 100.0) if processed else 0.0
        fault_ratio = (faults / processed * 100.0) if processed else 0.0

        self._metric_values["hits"].configure(text=str(hits))
        self._metric_values["faults"].configure(text=str(faults))
        self._metric_values["hit_ratio"].configure(text=f"{hit_ratio:.1f}%")
        self._metric_values["fault_ratio"].configure(text=f"{fault_ratio:.1f}%")

        self._metric_subs["hits"].configure(text=f"TOTAL {result.hits}")
        self._metric_subs["faults"].configure(text=f"TOTAL {result.page_faults}")
        self._metric_subs["hit_ratio"].configure(text=f"FINAL {result.hit_ratio:.1f}%")
        self._metric_subs["fault_ratio"].configure(text=f"FINAL {result.fault_ratio:.1f}%")

        lru = self.lru_result.page_faults if self.lru_result else 0
        fifo = self.fifo_result.page_faults if self.fifo_result else 0
        optimal = result.page_faults
        self._comparison_values["optimal"].configure(text=str(optimal))
        self._comparison_values["lru"].configure(text=str(lru))
        self._comparison_values["fifo"].configure(text=str(fifo))

        best_baseline = min(lru, fifo)
        saved = best_baseline - optimal
        if saved > 0:
            note = f"MIN  ·  saves {saved} fault{'s' if saved != 1 else ''}"
            color = HIT
        elif saved == 0:
            note = "MIN  ·  ties best baseline"
            color = ACCENT_SOFT
        else:
            note = "check simulation"
            color = EVICT
        self.comparison_note.configure(text=note, fg=color)

    # -- textbook matrix ---------------------------------------------------

    def _draw_matrix(self) -> None:
        labels = self.matrix_labels
        canvas = self.matrix_canvas
        labels.delete("all")
        canvas.delete("all")
        self._matrix_geometry = None
        if not self.result or not self.result.steps:
            canvas.create_text(
                20, 28, anchor="w", text="No trace loaded.",
                fill=DIM, font=font(9),
            )
            return

        result = self.result
        steps = result.steps
        count = len(steps)
        frame_count = result.frame_count
        width = max(canvas.winfo_width(), 360)
        header_h, request_h, frame_row_h, status_h = 20, 23, 21, 24
        total_h = header_h + request_h + frame_row_h * frame_count + status_h
        pad = 6
        col_w = max(34.0, min(88.0, (width - pad * 2) / count))
        total_w = col_w * count
        x0 = pad + max(0.0, (width - pad * 2 - total_w) / 2)

        canvas.configure(scrollregion=(0, 0, max(width, total_w + pad), total_h))
        labels.configure(scrollregion=(0, 0, 92, total_h))
        labels.create_text(
            4, header_h / 2, anchor="w", text="STEP",
            fill=DIM, font=font(7, "bold"),
        )
        labels.create_text(
            4, header_h + request_h / 2, anchor="w", text="REQUEST",
            fill=MUTED, font=font(7, "bold"),
        )
        for row in range(frame_count):
            y = header_h + request_h + row * frame_row_h + frame_row_h / 2
            labels.create_text(
                4, y, anchor="w", text=f"FRAME {row}",
                fill=MUTED, font=font(7),
            )
        labels.create_text(
            4, header_h + request_h + frame_count * frame_row_h + status_h / 2,
            anchor="w", text="RESULT", fill=MUTED, font=font(7, "bold"),
        )

        canvas.create_line(
            x0, header_h, x0 + total_w, header_h,
            fill=GRID, width=1,
        )

        for column, step in enumerate(steps):
            x1 = x0 + column * col_w
            x2 = x1 + col_w
            cx = (x1 + x2) / 2
            is_current = column == self.current_step
            header_color = ACCENT_SOFT if is_current else DIM
            canvas.create_text(
                cx, header_h / 2,
                text=str(column + 1),
                fill=header_color, font=mono(7, "bold" if is_current else "normal"),
            )
            canvas.create_text(
                cx, header_h + request_h / 2,
                text=str(step.requested_page),
                fill=page_color(step.requested_page), font=mono(8, "bold"),
            )

            status_color = HIT if step.status == HIT_STATUS else FAULT
            if step.evicted_page is not None:
                status_color = EVICT
            target = step.target_frame_index

            y = header_h + request_h
            for row in range(frame_count):
                page = step.frames_after[row]
                cell_x1, cell_x2 = x1 + 1, x2 - 1
                cell_y1, cell_y2 = y + 1, y + frame_row_h - 1
                fill = "#0a1424"
                outline = GRID
                if row == target:
                    color = HIT if step.status == HIT_STATUS else (
                        EVICT if step.evicted_page is not None else FAULT
                    )
                    fill = blend(color, "#0a1424", 0.13)
                    outline = blend(color, "#0a1424", 0.55)
                canvas.create_rectangle(
                    cell_x1, cell_y1, cell_x2, cell_y2,
                    fill=fill, outline=outline, width=1,
                )
                canvas.create_text(
                    (cell_x1 + cell_x2) / 2, (cell_y1 + cell_y2) / 2,
                    text="·" if page is None else str(page),
                    fill=DIM if page is None else page_color(page),
                    font=mono(8, "bold" if row == target else "normal"),
                )
                y += frame_row_h

            status_y1 = y + 1
            status_y2 = y + status_h - 1
            status_fill = blend(status_color, "#0a1424", 0.20)
            canvas.create_rectangle(
                x1 + 1, status_y1, x2 - 1, status_y2,
                fill=status_fill, outline=blend(status_color, "#0a1424", 0.55),
                width=1,
            )
            canvas.create_text(
                cx, (status_y1 + status_y2) / 2,
                text="H" if step.status == HIT_STATUS else "F",
                fill=status_color, font=mono(8, "bold"),
            )

            if is_current:
                canvas.create_rectangle(
                    x1 + 1, 0, x2 - 1, total_h - 1,
                    outline=ACCENT, width=2,
                )
                canvas.create_line(
                    x1 + 4, 2, x2 - 4, 2, fill=ACCENT, width=2,
                )

        self._matrix_geometry = {
            "x0": x0,
            "col_w": col_w,
            "count": count,
            "total_h": total_h,
        }

        if self.current_step >= 0 and count:
            content_width = max(width, total_w + pad)
            left = canvas.canvasx(0)
            column_x = x0 + self.current_step * col_w
            visible = canvas.winfo_width()
            if column_x < left or column_x + col_w > left + visible:
                target = max(0.0, min(content_width - visible, column_x - visible / 2 + col_w / 2))
                canvas.xview_moveto(target / content_width)

    def _on_matrix_configure(self, event: tk.Event) -> None:
        width = event.width
        if abs(width - getattr(self, "_matrix_last_width", 0)) < 8:
            return
        self._matrix_last_width = width
        if self._matrix_redraw_id is not None:
            try:
                self.root.after_cancel(self._matrix_redraw_id)
            except tk.TclError:
                pass
        self._matrix_redraw_id = self.root.after(60, self._draw_matrix)

    def _on_matrix_click(self, event: tk.Event) -> None:
        if not self._matrix_geometry:
            return
        x = self.matrix_canvas.canvasx(event.x)
        geometry = self._matrix_geometry
        column = int((x - geometry["x0"]) // geometry["col_w"])
        if 0 <= column < geometry["count"]:
            self._jump_to_step(column)

    def _on_matrix_motion(self, event: tk.Event) -> None:
        if not self._matrix_geometry:
            return
        x = self.matrix_canvas.canvasx(event.x)
        geometry = self._matrix_geometry
        column = int((x - geometry["x0"]) // geometry["col_w"])
        self.matrix_canvas.configure(
            cursor="hand2" if 0 <= column < geometry["count"] else ""
        )

    def _scroll_matrix_y(self, *args) -> None:
        self.matrix_canvas.yview(*args)
        self.matrix_labels.yview(*args)

    def _sync_matrix_yscroll(self, first: str, last: str) -> None:
        self.matrix_labels.yview_moveto(first)
        self.matrix_vscroll.set(first, last)


def main() -> None:
    root = tk.Tk()
    OptimalPageReplacementApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()

