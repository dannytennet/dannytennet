"""The list of logged entries, drawn on a single canvas.

A Treeview cannot give rows two lines of text, hover states or rounded
selection, so the list paints itself: one row per entry, a hairline between
them, and a slim scroll indicator that only appears when the list overflows.
"""

from __future__ import annotations

import tkinter as tk
from typing import Callable, Optional, Sequence

from ..models import TimeEntry
from ..util import format_hm
from . import theme
from .widgets import ellipsize, rounded_rect

ROW_HEIGHT = 56
SIDE_PADDING = 10
TEXT_PADDING = 16


class EntryList(tk.Canvas):
    """Scrollable list of :class:`TimeEntry` rows with selection and hover."""

    def __init__(
        self,
        master,
        on_select: Optional[Callable[[Optional[str]], None]] = None,
        on_activate: Optional[Callable[[str], None]] = None,
        background: Optional[str] = None,
        **kwargs,
    ) -> None:
        self.palette = theme.palette
        self._background = background or self.palette.surface
        super().__init__(master, highlightthickness=0, bd=0, bg=self._background, **kwargs)
        self.entries: list[TimeEntry] = []
        self.selected_id: Optional[str] = None
        self._hovered_id: Optional[str] = None
        self._on_select = on_select
        self._on_activate = on_activate
        self._scroll_handle: Optional[int] = None

        self.bind("<Configure>", lambda _e: self.redraw())
        self.bind("<Motion>", self._on_motion)
        self.bind("<Leave>", lambda _e: self._set_hover(None))
        self.bind("<Button-1>", self._on_click)
        self.bind("<Double-Button-1>", self._on_double_click)
        self.bind("<MouseWheel>", self._on_wheel)                      # Windows / macOS
        self.bind("<Button-4>", lambda _e: self._scroll_by(-3))        # X11
        self.bind("<Button-5>", lambda _e: self._scroll_by(3))

    # ---------------------------------------------------------------- data
    def set_entries(self, entries: Sequence[TimeEntry]) -> None:
        self.entries = list(entries)
        if self.selected_id not in {e.id for e in self.entries}:
            self.selected_id = None
        self.redraw()

    @property
    def row_count(self) -> int:
        return len(self.entries)

    def select(self, entry_id: Optional[str]) -> None:
        self.selected_id = entry_id
        self.redraw()
        if self._on_select:
            self._on_select(entry_id)

    def selected_entry(self) -> Optional[TimeEntry]:
        return next((e for e in self.entries if e.id == self.selected_id), None)

    # -------------------------------------------------------------- events
    def _entry_at(self, y: float) -> Optional[TimeEntry]:
        index = int((self.canvasy(y)) // ROW_HEIGHT)
        if 0 <= index < len(self.entries):
            return self.entries[index]
        return None

    def _on_motion(self, event) -> None:
        entry = self._entry_at(event.y)
        self._set_hover(entry.id if entry else None)

    def _set_hover(self, entry_id: Optional[str]) -> None:
        if entry_id != self._hovered_id:
            self._hovered_id = entry_id
            self.configure(cursor="hand2" if entry_id else "")
            self.redraw()

    def _on_click(self, event) -> None:
        self.focus_set()
        entry = self._entry_at(event.y)
        self.select(entry.id if entry else None)

    def _on_double_click(self, event) -> None:
        entry = self._entry_at(event.y)
        if entry and self._on_activate:
            self._on_activate(entry.id)

    def _on_wheel(self, event) -> None:
        self._scroll_by(-1 if event.delta > 0 else 1)

    def _scroll_by(self, units: int) -> None:
        if len(self.entries) * ROW_HEIGHT > self.winfo_height():
            self.yview_scroll(units, "units")
            self._draw_scroll_indicator()

    # ------------------------------------------------------------- drawing
    def redraw(self) -> None:
        self.delete("all")
        width = self.winfo_width()
        if width <= 1:
            return
        self.palette = theme.palette
        self.configure(bg=self._background)
        if not self.entries:
            self._draw_empty_state(width)
            self.configure(scrollregion=(0, 0, width, self.winfo_height()))
            return
        for index, entry in enumerate(self.entries):
            self._draw_row(entry, index, width)
        self.configure(scrollregion=(0, 0, width, len(self.entries) * ROW_HEIGHT))
        self._draw_scroll_indicator()

    def _draw_empty_state(self, width: int) -> None:
        height = self.winfo_height()
        self.create_text(
            width / 2, height / 2 - 10, text="Nothing logged yet",
            font=theme.font("body_medium"), fill=self.palette.text_secondary,
        )
        self.create_text(
            width / 2, height / 2 + 12,
            text="Start the timer, or add an entry by hand.",
            font=theme.font("caption"), fill=self.palette.text_tertiary,
        )

    def _draw_row(self, entry: TimeEntry, index: int, width: int) -> None:
        top = index * ROW_HEIGHT
        selected = entry.id == self.selected_id
        hovered = entry.id == self._hovered_id
        if selected or hovered:
            rounded_rect(
                self, SIDE_PADDING, top + 3, width - SIDE_PADDING, top + ROW_HEIGHT - 3,
                theme.RADIUS_ROW,
                fill=self.palette.accent_soft if selected else self.palette.surface_hover,
                outline="",
            )
        elif index:
            self.create_line(TEXT_PADDING, top, width - TEXT_PADDING, top,
                             fill=self.palette.separator)

        duration = format_hm(entry.duration)
        duration_font = theme.font("body_medium")
        badge = "✓ In calendar" if entry.exported else ""
        right_edge = width - TEXT_PADDING
        left_edge = TEXT_PADDING + 6
        title_width = right_edge - left_edge - duration_font.measure(duration) - 16
        subtitle_width = right_edge - left_edge - 16 - (
            theme.font("caption").measure(badge) if badge else 0
        )

        title = entry.task_name or entry.description or "Time entry"
        self.create_text(
            left_edge, top + 19, anchor="w",
            text=ellipsize(title, theme.font("body_medium"), title_width),
            font=theme.font("body_medium"), fill=self.palette.text,
        )
        subtitle = f"{entry.start:%a %d %b} · {entry.start:%H:%M}–{entry.end:%H:%M}"
        if entry.description and entry.description != title:
            subtitle = f"{subtitle} · {entry.description}"
        self.create_text(
            left_edge, top + 37, anchor="w",
            text=ellipsize(subtitle, theme.font("caption"), subtitle_width),
            font=theme.font("caption"), fill=self.palette.text_secondary,
        )
        self.create_text(
            right_edge - 6, top + 19, anchor="e", text=duration,
            font=duration_font, fill=self.palette.text,
        )
        if badge:
            self.create_text(
                right_edge - 6, top + 37, anchor="e", text=badge,
                font=theme.font("caption"), fill=self.palette.accent,
            )

    def _draw_scroll_indicator(self) -> None:
        """A slim floating bar, only while the list is taller than the view."""
        if self._scroll_handle is not None:
            self.delete(self._scroll_handle)
            self._scroll_handle = None
        height, width = self.winfo_height(), self.winfo_width()
        content = len(self.entries) * ROW_HEIGHT
        if content <= height:
            return
        first, last = self.yview()
        top = self.canvasy(0) + first * height
        handle_height = max(28, (last - first) * height)
        x = width - 6
        self._scroll_handle = rounded_rect(
            self, x - 3, top + 4, x, top + handle_height - 4, 2,
            fill=self.palette.border, outline="",
        )
