"""Drawn UI components: rounded cards, pill buttons, switches, fields, lists.

Tk's stock widgets cannot be given rounded corners or hover states, so the
pieces that carry the look are drawn on canvases instead. They all read their
colours from :mod:`theme`, take part in normal geometry management, and expose
the small slice of the Tk API the rest of the app uses (``configure``/``cget``
with ``text`` and ``state``).
"""

from __future__ import annotations

import tkinter as tk
from typing import Any, Callable, Optional, Sequence

from . import theme


def rounded_rect(canvas: tk.Canvas, x1: float, y1: float, x2: float, y2: float,
                 radius: float, **options: Any) -> int:
    """Draw a rounded rectangle. Tk has no such primitive, so spline a polygon."""
    radius = max(0, min(radius, (x2 - x1) / 2, (y2 - y1) / 2))
    points = [
        x1 + radius, y1, x2 - radius, y1, x2, y1, x2, y1 + radius,
        x2, y2 - radius, x2, y2, x2 - radius, y2, x1 + radius, y2,
        x1, y2, x1, y2 - radius, x1, y1 + radius, x1, y1,
    ]
    return canvas.create_polygon(points, smooth=True, splinesteps=24, **options)


def ellipsize(text: str, font, width: int) -> str:
    """Trim ``text`` with an ellipsis so it fits ``width`` pixels."""
    if width <= 0 or font.measure(text) <= width:
        return text
    ellipsis = "…"
    trimmed = text
    while trimmed and font.measure(trimmed + ellipsis) > width:
        trimmed = trimmed[:-1]
    return (trimmed.rstrip() + ellipsis) if trimmed else ellipsis


def _round_points(x1: float, y1: float, x2: float, y2: float, radius: float) -> list[float]:
    return [
        x1 + radius, y1, x2 - radius, y1, x2, y1, x2, y1 + radius,
        x2, y2 - radius, x2, y2, x2 - radius, y2, x1 + radius, y2,
        x1, y2, x1, y2 - radius, x1, y1 + radius, x1, y1,
    ]


class Card(tk.Canvas):
    """A rounded panel. Put content in ``card.body``.

    By default the card sizes itself to its contents. Call :meth:`stretch_body`
    when it is packed with ``fill="x"`` so the contents follow the card's width
    instead of the other way round.
    """

    def __init__(self, master, padding: int = theme.SPACE_L, radius: int = theme.RADIUS_CARD,
                 background: Optional[str] = None, **kwargs) -> None:
        self.palette = theme.palette
        parent_bg = kwargs.pop("parent_background", None) or master.cget("bg")
        super().__init__(master, highlightthickness=0, bd=0, bg=parent_bg, **kwargs)
        self.padding = padding
        self.radius = radius
        self.background = background or self.palette.surface
        self._stretching = False
        self._shape = rounded_rect(self, 0, 0, 10, 10, radius, fill=self.background, outline="")
        self.body = tk.Frame(self, bg=self.background)
        self._window = self.create_window(padding, padding, anchor="nw", window=self.body)
        self.body.bind("<Configure>", self._fit)
        self.bind("<Configure>", self._on_resize)

    def stretch_body(self) -> None:
        self._stretching = True
        self._fit()

    def _fit(self, _event=None) -> None:
        """Follow the body's height, and its width too unless we are stretching."""
        height = self.body.winfo_reqheight() + self.padding * 2
        if self._stretching:
            width = self.winfo_width() or self.body.winfo_reqwidth() + self.padding * 2
            self.configure(height=height)
        else:
            width = self.body.winfo_reqwidth() + self.padding * 2
            self.configure(width=width, height=height)
        self._draw(width, height)

    def _on_resize(self, event) -> None:
        if self._stretching:
            self.itemconfigure(self._window, width=max(1, event.width - self.padding * 2))
        self._draw(event.width, event.height)

    def _draw(self, width: int, height: int) -> None:
        self.coords(self._shape, *_round_points(0, 0, width, height, self.radius))
        self.itemconfigure(self._shape, fill=self.background)


class PillButton(tk.Canvas):
    """A rounded button with hover, press and disabled states.

    Variants: ``primary`` (filled accent), ``secondary`` (soft fill),
    ``danger`` (filled red), ``plain`` (text only, accent coloured).
    """

    PADDING_X = 16

    def __init__(
        self,
        master,
        text: str = "",
        command: Optional[Callable[[], None]] = None,
        variant: str = "secondary",
        height: int = 32,
        radius: Optional[int] = None,
        width: Optional[int] = None,
        background: Optional[str] = None,
        font_name: str = "button",
        **kwargs,
    ) -> None:
        self.palette = theme.palette
        self._parent_bg = background or master.cget("bg")
        super().__init__(master, highlightthickness=0, bd=0, bg=self._parent_bg, height=height,
                         **kwargs)
        self._text = text
        self._command = command
        self._variant = variant
        self._height = height
        self._radius = radius if radius is not None else theme.RADIUS_CONTROL
        self._font = theme.font(font_name)
        self._state = "normal"
        self._hovered = False
        self._pressed = False
        self._fixed_width = width

        self._shape = rounded_rect(self, 0, 0, 10, height, self._radius, fill="", outline="")
        self._label = self.create_text(0, height / 2, text=text, font=self._font, anchor="center")
        self._resize()

        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.bind("<ButtonPress-1>", self._on_press)
        self.bind("<ButtonRelease-1>", self._on_release)

    # ------------------------------------------------------------- painting
    def _colours(self) -> tuple[str, str]:
        """(fill, text) for the current variant and state."""
        p = self.palette
        if self._state == "disabled":
            if self._variant in ("primary", "danger"):
                return p.fill, p.text_tertiary
            return p.fill, p.text_tertiary
        if self._variant == "primary":
            fill = p.accent_active if self._pressed else (p.accent_hover if self._hovered else p.accent)
            return fill, p.on_accent
        if self._variant == "danger":
            fill = p.danger_hover if (self._hovered or self._pressed) else p.danger
            return fill, p.on_accent
        if self._variant == "plain":
            colour = p.accent_active if self._pressed else p.accent
            return self._parent_bg, colour
        fill = p.fill_active if self._pressed else (p.fill_hover if self._hovered else p.fill)
        return fill, p.text

    def _resize(self) -> None:
        width = self._fixed_width or self._font.measure(self._text) + self.PADDING_X * 2
        self.configure(width=width, height=self._height)
        self.coords(self._label, width / 2, self._height / 2)
        radius = min(self._radius, self._height / 2)
        self.coords(self._shape, *_round_points(0, 0, width, self._height, radius))
        self._repaint()

    def _repaint(self) -> None:
        fill, text_colour = self._colours()
        self.itemconfigure(self._shape, fill=fill)
        self.itemconfigure(self._label, fill=text_colour, text=self._text, font=self._font)

    # --------------------------------------------------------------- events
    def _on_enter(self, _event) -> None:
        self._hovered = True
        if self._state != "disabled":
            self.configure(cursor="hand2")
        self._repaint()

    def _on_leave(self, _event) -> None:
        self._hovered = self._pressed = False
        self._repaint()

    def _on_press(self, _event) -> None:
        if self._state == "disabled":
            return
        self._pressed = True
        self._repaint()

    def _on_release(self, _event) -> None:
        was_pressed, self._pressed = self._pressed, False
        self._repaint()
        if was_pressed and self._state != "disabled" and self._command:
            self._command()

    # ------------------------------------------------------- Tk-like access
    def configure(self, **kwargs) -> Any:  # type: ignore[override]
        text = kwargs.pop("text", None)
        state = kwargs.pop("state", None)
        variant = kwargs.pop("variant", None)
        command = kwargs.pop("command", None)
        result = super().configure(**kwargs) if kwargs else None
        if command is not None:
            self._command = command
        if variant is not None:
            self._variant = variant
        if state is not None:
            self._state = "disabled" if state in ("disabled", tk.DISABLED) else "normal"
            self.configure(cursor="" if self._state == "disabled" else "hand2")
        if text is not None:
            self._text = text
            self._resize()
        else:
            self._repaint()
        return result

    config = configure

    def cget(self, key: str) -> Any:  # type: ignore[override]
        if key == "text":
            return self._text
        if key == "state":
            return self._state
        if key == "variant":
            return self._variant
        return super().cget(key)

    def state(self, flags: Sequence[str] = ()) -> None:
        """Mirrors the ttk API used elsewhere: ``state(["disabled"])``."""
        for flag in flags:
            if flag == "disabled":
                self.configure(state="disabled")
            elif flag == "!disabled":
                self.configure(state="normal")

    def invoke(self) -> None:
        if self._state != "disabled" and self._command:
            self._command()


class IconButton(tk.Canvas):
    """A small round text/glyph button for headers and toolbars."""

    def __init__(self, master, text: str, command: Optional[Callable[[], None]] = None,
                 size: int = 30, background: Optional[str] = None, **kwargs) -> None:
        self.palette = theme.palette
        self._parent_bg = background or master.cget("bg")
        super().__init__(master, width=size, height=size, highlightthickness=0, bd=0,
                         bg=self._parent_bg, **kwargs)
        self._command = command
        self._hovered = False
        self._enabled = True
        self._shape = rounded_rect(self, 0, 0, size, size, size / 2, fill=self._parent_bg,
                                   outline="")
        self._label = self.create_text(size / 2, size / 2, text=text, font=theme.font("body"),
                                       fill=self.palette.text_secondary)
        self.bind("<Enter>", lambda _e: self._hover(True))
        self.bind("<Leave>", lambda _e: self._hover(False))
        self.bind("<Button-1>", lambda _e: self._click())

    def _click(self) -> None:
        if self._enabled and self._command:
            self._command()

    def _hover(self, hovered: bool) -> None:
        self._hovered = hovered and self._enabled
        self.itemconfigure(self._shape,
                           fill=self.palette.fill_hover if self._hovered else self._parent_bg)
        self.itemconfigure(self._label, fill=self._label_colour())
        super().configure(cursor="hand2" if self._hovered else "")

    def _label_colour(self) -> str:
        if not self._enabled:
            return self.palette.text_tertiary
        return self.palette.text if self._hovered else self.palette.text_secondary

    def set_enabled(self, enabled: bool) -> None:
        self._enabled = enabled
        self.itemconfigure(self._label, fill=self._label_colour())

    def configure(self, **kwargs):  # type: ignore[override]
        """``state`` means enabled/disabled here - Canvas would hide the items."""
        state = kwargs.pop("state", None)
        if state is not None:
            self.set_enabled(state not in ("disabled", tk.DISABLED))
        return super().configure(**kwargs) if kwargs else None

    config = configure


class Switch(tk.Canvas):
    """An iOS-style toggle bound to a ``tk.BooleanVar``."""

    WIDTH, HEIGHT = 42, 25

    def __init__(self, master, variable: tk.BooleanVar, command: Optional[Callable[[], None]] = None,
                 background: Optional[str] = None, **kwargs) -> None:
        self.palette = theme.palette
        parent_bg = background or master.cget("bg")
        super().__init__(master, width=self.WIDTH, height=self.HEIGHT, highlightthickness=0, bd=0,
                         bg=parent_bg, **kwargs)
        self.variable = variable
        self._command = command
        self._track = rounded_rect(self, 0, 0, self.WIDTH, self.HEIGHT, self.HEIGHT / 2,
                                   fill=self.palette.fill, outline="")
        inset = 2
        self._knob = self.create_oval(inset, inset, self.HEIGHT - inset, self.HEIGHT - inset,
                                      fill="#FFFFFF", outline="")
        self.bind("<Button-1>", lambda _e: self.toggle())
        self.bind("<Enter>", lambda _e: self.configure(cursor="hand2"))
        self._animation: Optional[str] = None
        self._paint(animate=False)
        variable.trace_add("write", lambda *_: self._paint())

    def toggle(self) -> None:
        self.variable.set(not self.variable.get())
        if self._command:
            self._command()

    def _paint(self, animate: bool = True) -> None:
        on = bool(self.variable.get())
        self.itemconfigure(self._track, fill=self.palette.accent if on else self.palette.fill)
        target = self.WIDTH - self.HEIGHT + 2 if on else 2
        if not animate:
            self._place_knob(target)
            return
        self._slide(target)

    def _place_knob(self, x: float) -> None:
        inset = 2
        self.coords(self._knob, x, inset, x + self.HEIGHT - inset * 2, self.HEIGHT - inset)

    def _slide(self, target: float, step: int = 0) -> None:
        if self._animation:
            self.after_cancel(self._animation)
            self._animation = None
        current = self.coords(self._knob)[0]
        distance = target - current
        if step >= 5 or abs(distance) < 1:
            self._place_knob(target)
            return
        self._place_knob(current + distance * 0.5)
        self._animation = self.after(12, lambda: self._slide(target, step + 1))


class TextField(tk.Frame):
    """A rounded input with a focus ring, wrapping a plain ``tk.Entry``."""

    def __init__(self, master, textvariable: Optional[tk.Variable] = None, width: int = 18,
                 height: int = 34, placeholder: str = "", background: Optional[str] = None,
                 justify: str = "left", **kwargs) -> None:
        self.palette = theme.palette
        parent_bg = background or master.cget("bg")
        super().__init__(master, bg=parent_bg, **kwargs)
        # Canvas asks for 378px by default, which would elbow out anything packed
        # beside the field; ask for roughly the requested character width instead.
        self.canvas = tk.Canvas(self, width=max(64, width * 9), height=height,
                                highlightthickness=0, bd=0, bg=parent_bg)
        self.canvas.pack(fill="both", expand=True)
        self._shape = rounded_rect(self.canvas, 0, 0, 10, height, theme.RADIUS_CONTROL,
                                   fill=self.palette.fill, outline="")
        self.entry = tk.Entry(
            self.canvas, textvariable=textvariable, bd=0, highlightthickness=0, justify=justify,
            bg=self.palette.fill, fg=self.palette.text, insertbackground=self.palette.text,
            font=theme.font("body"), width=width, readonlybackground=self.palette.fill,
            disabledbackground=self.palette.fill, disabledforeground=self.palette.text_secondary,
        )
        self._window = self.canvas.create_window(12, height / 2, anchor="w", window=self.entry)
        self._height = height
        self._placeholder = placeholder
        self._showing_placeholder = False
        self.canvas.bind("<Configure>", self._fit)
        self.entry.bind("<FocusIn>", self._focus_in)
        self.entry.bind("<FocusOut>", self._focus_out)
        self.canvas.bind("<Button-1>", lambda _e: self.entry.focus_set())
        if placeholder:
            self._show_placeholder()
        if textvariable is not None:
            # Writing the variable from code (dialog prefills, tests) must lift
            # the placeholder state, just as typing would.
            textvariable.trace_add("write", lambda *_: self._variable_written())

    def _variable_written(self) -> None:
        if self._showing_placeholder and self.entry.get() != self._placeholder:
            self._showing_placeholder = False
            self.entry.configure(fg=self.palette.text)

    def _fit(self, event) -> None:
        self.canvas.coords(self._shape, *_round_points(0, 0, event.width, self._height,
                                                       theme.RADIUS_CONTROL))
        self.entry.configure(width=1)
        self.canvas.itemconfigure(self._window, width=max(10, event.width - 24))

    def _focus_in(self, _event) -> None:
        self._hide_placeholder()
        self.canvas.itemconfigure(self._shape, outline=self.palette.accent, width=2)

    def _focus_out(self, _event) -> None:
        self.canvas.itemconfigure(self._shape, outline="", width=0)
        if not self.entry.get().strip():
            self._show_placeholder()

    # ------------------------------------------------------------ contents
    def _show_placeholder(self) -> None:
        if not self._placeholder or self.entry.get():
            return
        self._showing_placeholder = True
        self.entry.insert(0, self._placeholder)
        self.entry.configure(fg=self.palette.text_tertiary)

    def _hide_placeholder(self) -> None:
        if self._showing_placeholder:
            self.entry.delete(0, "end")
            self._showing_placeholder = False
        self.entry.configure(fg=self.palette.text)

    def get(self) -> str:
        """The typed text, with the placeholder treated as empty."""
        value = self.entry.get()
        return "" if self._showing_placeholder and value == self._placeholder else value

    def set(self, value: str) -> None:
        self._showing_placeholder = False
        self.entry.delete(0, "end")
        self.entry.configure(fg=self.palette.text)
        if value:
            self.entry.insert(0, value)
        else:
            self._show_placeholder()

    def clear(self) -> None:
        self.set("")

    def focus_set(self) -> None:  # type: ignore[override]
        self.entry.focus_set()

    def bind_keys(self, sequence: str, handler) -> None:
        self.entry.bind(sequence, handler)

    def set_enabled(self, enabled: bool) -> None:
        """Read-only rather than disabled, so the text keeps its full contrast."""
        self.entry.configure(state="normal" if enabled else "readonly")


class Select(tk.Canvas):
    """A pop-up menu button, like a macOS pop-up (non-editable choice)."""

    def __init__(self, master, values: Sequence[str] = (), variable: Optional[tk.StringVar] = None,
                 width: int = 200, height: int = 34, command: Optional[Callable[[str], None]] = None,
                 background: Optional[str] = None, **kwargs) -> None:
        self.palette = theme.palette
        self._parent_bg = background or master.cget("bg")
        super().__init__(master, width=width, height=height, highlightthickness=0, bd=0,
                         bg=self._parent_bg, **kwargs)
        self.variable = variable or tk.StringVar()
        self._values = list(values)
        self._command = command
        self._height = height
        self._enabled = True
        self._shape = rounded_rect(self, 0, 0, width, height, theme.RADIUS_CONTROL,
                                   fill=self.palette.fill, outline="")
        self._label = self.create_text(12, height / 2, anchor="w", font=theme.font("body"),
                                       fill=self.palette.text, text=self.variable.get())
        self._chevron = self.create_text(width - 14, height / 2, anchor="e", text="▾",
                                         font=theme.font("body_medium"),
                                         fill=self.palette.text_tertiary)
        self.bind("<Configure>", self._fit)
        self.bind("<Button-1>", self._popup)
        self.bind("<Enter>", lambda _e: self._hover(True))
        self.bind("<Leave>", lambda _e: self._hover(False))
        self.variable.trace_add("write", lambda *_: self._repaint())
        self._repaint()

    def _fit(self, event) -> None:
        self.coords(self._shape, *_round_points(0, 0, event.width, self._height,
                                                theme.RADIUS_CONTROL))
        self.coords(self._chevron, event.width - 14, self._height / 2)
        self._repaint()

    def _hover(self, hovered: bool) -> None:
        if not self._enabled:
            return
        self.itemconfigure(self._shape, fill=self.palette.fill_hover if hovered
                           else self.palette.fill)
        self.configure(cursor="hand2" if hovered else "")

    def _repaint(self) -> None:
        width = self.winfo_width() or int(self["width"])
        text = ellipsize(self.variable.get(), theme.font("body"), width - 40)
        colour = self.palette.text if self._enabled else self.palette.text_tertiary
        self.itemconfigure(self._label, text=text, fill=colour)
        self.itemconfigure(self._chevron, fill=self.palette.text_tertiary)

    def _popup(self, event) -> None:
        if not self._enabled or not self._values:
            return
        menu = tk.Menu(self, tearoff=0)
        for value in self._values:
            menu.add_command(label=value, command=lambda v=value: self._choose(v))
        try:
            menu.tk_popup(self.winfo_rootx(), self.winfo_rooty() + self._height + 2)
        finally:
            menu.grab_release()

    def _choose(self, value: str) -> None:
        self.variable.set(value)
        if self._command:
            self._command(value)

    # ------------------------------------------------------ list management
    def set_values(self, values: Sequence[str]) -> None:
        self._values = list(values)
        if self.variable.get() not in self._values:
            self.variable.set(self._values[0] if self._values else "")
        self._repaint()

    @property
    def values(self) -> list[str]:
        return list(self._values)

    def set_enabled(self, enabled: bool) -> None:
        self._enabled = enabled
        self.itemconfigure(self._shape, fill=self.palette.fill)
        self._repaint()


class Separator(tk.Frame):
    """A hairline, inset the way system lists inset theirs."""

    def __init__(self, master, background: Optional[str] = None, inset: int = 0, **kwargs) -> None:
        parent_bg = background or master.cget("bg")
        super().__init__(master, bg=parent_bg, **kwargs)
        line = tk.Frame(self, bg=theme.palette.separator, height=1)
        line.pack(fill="x", padx=(inset, 0))


class VectorIcon(tk.Canvas):
    """A small icon button whose glyph is drawn, not typed.

    Kinds: ``compact`` (shrink to the mini bar), ``expand`` (back to the full
    window), ``pin`` (keep on top - has an active state).
    """

    def __init__(self, master, kind: str, command: Optional[Callable[[], None]] = None,
                 size: int = 28, active: bool = False, background: Optional[str] = None,
                 **kwargs) -> None:
        self.palette = theme.palette
        self._parent_bg = background or master.cget("bg")
        super().__init__(master, width=size, height=size, highlightthickness=0, bd=0,
                         bg=self._parent_bg, **kwargs)
        self.kind = kind
        self._command = command
        self._size = size
        self._hovered = False
        self.active = active
        self.bind("<Enter>", lambda _e: self._hover(True))
        self.bind("<Leave>", lambda _e: self._hover(False))
        self.bind("<Button-1>", lambda _e: self.invoke())
        self._draw()

    def invoke(self) -> None:
        if self._command:
            self._command()

    def set_active(self, active: bool) -> None:
        self.active = active
        self._draw()

    def _hover(self, hovered: bool) -> None:
        self._hovered = hovered
        self.configure(cursor="hand2" if hovered else "")
        self._draw()

    def _draw(self) -> None:
        self.delete("all")
        size = self._size
        if self._hovered:
            rounded_rect(self, 0, 0, size, size, size / 2, fill=self.palette.fill_hover,
                         outline="")
        colour = (self.palette.accent if self.active
                  else self.palette.text if self._hovered else self.palette.text_secondary)
        stroke = max(2, size // 14)

        def point(fx: float, fy: float) -> tuple[float, float]:
            return fx * size, fy * size

        if self.kind == "pin":
            # A pushpin: round head, tapered body, stem.
            head = size * 0.14
            hx, hy = point(0.5, 0.36)
            self.create_oval(hx - head, hy - head, hx + head, hy + head,
                             fill=colour, outline=colour)
            self.create_polygon(*point(0.38, 0.42), *point(0.62, 0.42), *point(0.5, 0.6),
                                fill=colour, outline=colour)
            self.create_line(*point(0.5, 0.58), *point(0.5, 0.78), fill=colour, width=stroke,
                             capstyle="round")
        elif self.kind == "expand":
            # Two corner brackets pointing outwards.
            for points in ((point(0.26, 0.44), point(0.26, 0.26), point(0.44, 0.26)),
                           (point(0.74, 0.56), point(0.74, 0.74), point(0.56, 0.74))):
                self.create_line(*points[0], *points[1], *points[2], fill=colour, width=stroke,
                                 capstyle="round", joinstyle="round")
        elif self.kind == "compact":
            # A window collapsing to a bar at the bottom.
            self.create_rectangle(*point(0.24, 0.28), *point(0.76, 0.72), outline=colour,
                                  width=stroke)
            self.create_rectangle(*point(0.24, 0.6), *point(0.76, 0.72), fill=colour,
                                  outline=colour)


class TaskDropdown(tk.Toplevel):
    """The task picker: every task in one flat, scrollable list.

    A frameless panel anchored under the task field - rows highlight on hover,
    the wheel scrolls, a click picks, and Escape or clicking anywhere else
    closes it. Optional ``extra`` actions ("Manage tasks…") sit in a footer
    below the scrolling area.
    """

    ROW = 32
    MAX_VISIBLE = 9

    def __init__(self, master, tasks, on_pick: Callable[[str], None],
                 extra: Optional[list[tuple[str, Callable[[], None]]]] = None,
                 x: int = 0, y: int = 0, width: int = 300,
                 regrab=None) -> None:
        super().__init__(master)
        self.palette = theme.palette
        self._labels = [task.label for task in tasks]
        self._on_pick = on_pick
        self._extra = extra or []
        self._regrab = regrab
        self._hover_index: Optional[int] = None
        self._hover_extra: Optional[int] = None
        self._scroll_handle: Optional[int] = None

        self.overrideredirect(True)
        self.configure(bg=self.palette.border)   # 1px hairline all round
        inner = tk.Frame(self, bg=self.palette.surface)
        inner.pack(fill="both", expand=True, padx=1, pady=1)

        visible = min(self.MAX_VISIBLE, max(1, len(self._labels))) if self._labels else 1
        self.canvas = tk.Canvas(inner, width=width - 2, height=visible * self.ROW,
                                bg=self.palette.surface, highlightthickness=0, bd=0)
        self.canvas.pack(fill="both", expand=True)
        self.canvas.configure(scrollregion=(0, 0, width - 2,
                                            max(1, len(self._labels)) * self.ROW),
                              yscrollincrement=self.ROW)   # scroll whole rows
        self.canvas.bind("<Motion>", self._motion)
        self.canvas.bind("<Leave>", lambda _e: self._set_hover(None))
        self.canvas.bind("<MouseWheel>", lambda e: self._scroll_by(-2 if e.delta > 0 else 2))
        self.canvas.bind("<Button-4>", lambda _e: self._scroll_by(-3))
        self.canvas.bind("<Button-5>", lambda _e: self._scroll_by(3))

        self.footer_canvas: Optional[tk.Canvas] = None
        if self._extra:
            tk.Frame(inner, bg=self.palette.separator, height=1).pack(fill="x")
            self.footer_canvas = tk.Canvas(inner, width=width - 2,
                                           height=len(self._extra) * self.ROW,
                                           bg=self.palette.surface, highlightthickness=0, bd=0)
            self.footer_canvas.pack(fill="x")
            self.footer_canvas.bind("<Motion>", self._footer_motion)
            self.footer_canvas.bind("<Leave>", lambda _e: self._set_hover_extra(None))

        self.geometry(f"+{max(0, x)}+{max(0, y)}")
        self._redraw()
        self._redraw_footer()

        # Key events follow keyboard focus, which a frameless panel may never
        # receive - catch Escape application-wide while the panel is open.
        self.bind_all("<Escape>", lambda _e: self.close())
        self.bind("<ButtonPress-1>", self._pressed)
        self.transient(master.winfo_toplevel())
        self.lift()
        self.update_idletasks()
        try:
            self.grab_set()
            # focus_set is a request the window manager may ignore for a
            # frameless panel; the user just clicked us open, so take focus.
            self.focus_force()
        except tk.TclError:  # pragma: no cover - grab can fail during teardown
            pass

    # ------------------------------------------------------------- geometry
    @property
    def row_count(self) -> int:
        return len(self._labels)

    def _index_at(self, y: float) -> Optional[int]:
        index = int(self.canvas.canvasy(y) // self.ROW)
        return index if 0 <= index < len(self._labels) else None

    # --------------------------------------------------------------- events
    def _pressed(self, event) -> None:
        """With the grab held, every click lands here - route or dismiss."""
        target = self.winfo_containing(event.x_root, event.y_root)
        if target is self.canvas:
            index = self._index_at(event.y_root - self.canvas.winfo_rooty())
            if index is not None:
                self._pick_index(index)
            return
        if target is self.footer_canvas and self.footer_canvas is not None:
            slot = int((event.y_root - self.footer_canvas.winfo_rooty()) // self.ROW)
            if 0 <= slot < len(self._extra):
                _label, command = self._extra[slot]
                self.close()
                command()
            return
        widget = target
        while widget is not None:
            if widget is self:
                return
            widget = getattr(widget, "master", None)
        self.close()   # clicked outside the panel

    def _pick_index(self, index: int) -> None:
        label = self._labels[index]
        self.close()
        self._on_pick(label)

    def _motion(self, event) -> None:
        self._set_hover(self._index_at(event.y))

    def _set_hover(self, index: Optional[int]) -> None:
        if index != self._hover_index:
            self._hover_index = index
            self.canvas.configure(cursor="hand2" if index is not None else "")
            self._redraw()

    def _footer_motion(self, event) -> None:
        slot = int(event.y // self.ROW)
        self._set_hover_extra(slot if 0 <= slot < len(self._extra) else None)

    def _set_hover_extra(self, slot: Optional[int]) -> None:
        if slot != self._hover_extra:
            self._hover_extra = slot
            if self.footer_canvas is not None:
                self.footer_canvas.configure(cursor="hand2" if slot is not None else "")
            self._redraw_footer()

    def _scroll_by(self, units: int) -> None:
        if len(self._labels) > self.MAX_VISIBLE:
            self.canvas.yview_scroll(units, "units")
            self._redraw()

    # ------------------------------------------------------------- painting
    def _redraw(self) -> None:
        canvas = self.canvas
        canvas.delete("all")
        width = canvas.winfo_width() or int(canvas["width"])
        if not self._labels:
            canvas.create_text(width / 2, self.ROW / 2, text="No saved tasks yet",
                               font=theme.font("body"), fill=self.palette.text_tertiary)
            return
        first = max(0, int(canvas.canvasy(0) // self.ROW) - 1)
        last = min(len(self._labels), first + self.MAX_VISIBLE + 2)
        for index in range(first, last):
            top = index * self.ROW
            if index == self._hover_index:
                rounded_rect(canvas, 4, top + 2, width - 4, top + self.ROW - 2,
                             theme.RADIUS_ROW - 2, fill=self.palette.surface_hover, outline="")
            canvas.create_text(
                14, top + self.ROW / 2, anchor="w",
                text=ellipsize(self._labels[index], theme.font("body"), width - 34),
                font=theme.font("body"), fill=self.palette.text,
            )
        self._draw_scroll_indicator(width)

    def _draw_scroll_indicator(self, width: int) -> None:
        if self._scroll_handle is not None:
            self._scroll_handle = None
        if len(self._labels) <= self.MAX_VISIBLE:
            return
        height = self.canvas.winfo_height() or int(self.canvas["height"])
        first, last = self.canvas.yview()
        top = self.canvas.canvasy(0) + first * height
        handle = max(24, (last - first) * height)
        x = width - 5
        self._scroll_handle = rounded_rect(self.canvas, x - 3, top + 4, x, top + handle - 4, 2,
                                           fill=self.palette.border, outline="")

    def _redraw_footer(self) -> None:
        if self.footer_canvas is None:
            return
        canvas = self.footer_canvas
        canvas.delete("all")
        width = canvas.winfo_width() or int(canvas["width"])
        for slot, (label, _command) in enumerate(self._extra):
            top = slot * self.ROW
            if slot == self._hover_extra:
                rounded_rect(canvas, 4, top + 2, width - 4, top + self.ROW - 2,
                             theme.RADIUS_ROW - 2, fill=self.palette.surface_hover, outline="")
            canvas.create_text(14, top + self.ROW / 2, anchor="w", text=label,
                               font=theme.font("body"), fill=self.palette.accent)

    # ----------------------------------------------------------------- exit
    def close(self) -> None:
        try:
            self.unbind_all("<Escape>")
            self.grab_release()
        except tk.TclError:  # pragma: no cover
            pass
        regrab = self._regrab
        self.destroy()
        if regrab is not None:
            try:
                regrab.grab_set()   # give a modal sheet its grab back
            except tk.TclError:  # pragma: no cover
                pass
