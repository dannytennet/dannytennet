"""The mini mode: a taskbar-height strip with the clock and a Start/Stop button.

The bar replaces the window's normal content while compact mode is on. The
window is frameless in this mode, so the bar is its own title bar: dragging
anywhere that is not a button moves it, the pin keeps it above other windows,
and the expand button brings the full widget back.
"""

from __future__ import annotations

import tkinter as tk
from typing import Callable

from . import theme
from .widgets import PillButton, VectorIcon, ellipsize

BAR_WIDTH = 384
BAR_HEIGHT = 46


class CompactBar(tk.Frame):
    def __init__(
        self,
        master,
        clock_var: tk.StringVar,
        on_toggle_timer: Callable[[], None],
        on_expand: Callable[[], None],
        on_pin_change: Callable[[bool], None],
        on_moved: Callable[[], None],
        pinned: bool,
    ) -> None:
        palette = theme.palette
        super().__init__(master, bg=palette.surface, highlightthickness=1,
                         highlightbackground=palette.border)
        self.palette = palette
        self._on_pin_change = on_pin_change
        self._on_moved = on_moved
        self._drag_offset = (0, 0)

        inner = tk.Frame(self, bg=palette.surface)
        inner.pack(fill="both", expand=True, padx=(12, 8))

        self.dot = tk.Canvas(inner, width=8, height=8, bg=palette.surface,
                             highlightthickness=0, bd=0)
        self._dot_shape = self.dot.create_oval(0, 0, 7, 7, fill=palette.text_tertiary,
                                               outline="")
        self.dot.pack(side="left", pady=(BAR_HEIGHT // 2 - 4, 0), anchor="n")

        self.task_label = tk.Label(inner, text="", font=theme.font("caption"),
                                   bg=palette.surface, fg=palette.text_secondary, anchor="w")
        self.task_label.pack(side="left", padx=(8, 6))

        self.expand_button = VectorIcon(inner, "expand", command=on_expand, size=26,
                                        background=palette.surface)
        self.expand_button.pack(side="right", pady=(BAR_HEIGHT - 26) // 2 - 1)
        self.pin_button = VectorIcon(inner, "pin", command=self._toggle_pin, size=26,
                                     active=pinned, background=palette.surface)
        self.pin_button.pack(side="right", padx=(0, 2))
        self.timer_button = PillButton(inner, text="Start", command=on_toggle_timer,
                                       variant="primary", height=28, radius=14, width=68,
                                       background=palette.surface)
        self.timer_button.pack(side="right", padx=(10, 8))
        self.clock_label = tk.Label(inner, textvariable=clock_var,
                                    font=theme.font("timer_small"), bg=palette.surface,
                                    fg=palette.text)
        self.clock_label.pack(side="right")

        # Everything that is not a button doubles as the drag handle.
        for handle in (self, inner, self.task_label, self.clock_label, self.dot):
            handle.bind("<ButtonPress-1>", self._drag_start)
            handle.bind("<B1-Motion>", self._drag_move)
            handle.bind("<ButtonRelease-1>", lambda _e: self._on_moved())

    # ---------------------------------------------------------------- state
    def set_state(self, running: bool, task_text: str) -> None:
        self.timer_button.configure(text="Stop" if running else "Start",
                                    variant="danger" if running else "primary")
        self.dot.itemconfigure(self._dot_shape,
                               fill=self.palette.success if running
                               else self.palette.text_tertiary)
        text = task_text or "No task selected"
        self.task_label.configure(
            text=ellipsize(text, theme.font("caption"), 104),
            fg=self.palette.text if running else self.palette.text_secondary,
        )

    def set_pinned(self, pinned: bool) -> None:
        self.pin_button.set_active(pinned)

    def _toggle_pin(self) -> None:
        pinned = not self.pin_button.active
        self.pin_button.set_active(pinned)
        self._on_pin_change(pinned)

    # ----------------------------------------------------------------- drag
    def _drag_start(self, event) -> None:
        window = self.winfo_toplevel()
        self._drag_offset = (event.x_root - window.winfo_x(),
                             event.y_root - window.winfo_y())

    def _drag_move(self, event) -> None:
        window = self.winfo_toplevel()
        x = event.x_root - self._drag_offset[0]
        y = event.y_root - self._drag_offset[1]
        window.geometry(f"+{max(0, x)}+{max(0, y)}")
