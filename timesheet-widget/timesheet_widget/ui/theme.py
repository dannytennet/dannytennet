"""Colours, fonts and ttk styling for the widget."""

from __future__ import annotations

import tkinter.font as tkfont
from tkinter import ttk

BG = "#1e2430"
CARD = "#28303f"
CARD_ALT = "#222a37"
FG = "#eef2f8"
MUTED = "#9aa8bd"
ACCENT = "#4f8cff"
ACCENT_DARK = "#3d72d6"
GO = "#2fa36b"
GO_DARK = "#258356"
STOP = "#d9534f"
STOP_DARK = "#b9403c"
BORDER = "#3a4457"

#: Populated by ``apply`` so dialogs can reuse the same fonts.
FONTS: dict = {}


def base_family() -> str:
    families = set(tkfont.families())
    for candidate in ("Segoe UI", "SF Pro Text", "Helvetica Neue", "DejaVu Sans", "Noto Sans"):
        if candidate in families:
            return candidate
    return "TkDefaultFont"


def mono_family() -> str:
    families = set(tkfont.families())
    for candidate in ("Cascadia Mono", "Consolas", "SF Mono", "DejaVu Sans Mono", "Menlo"):
        if candidate in families:
            return candidate
    return "TkFixedFont"


def body_font():
    """The UI font, once ``apply`` has run; ``None`` before that."""
    return FONTS.get("body")


def apply(root) -> dict[str, tkfont.Font]:
    """Style ttk widgets to match the dark card look and return the font set."""
    family, mono = base_family(), mono_family()
    fonts = {
        "body": tkfont.Font(family=family, size=10),
        "small": tkfont.Font(family=family, size=9),
        "bold": tkfont.Font(family=family, size=10, weight="bold"),
        "heading": tkfont.Font(family=family, size=11, weight="bold"),
        "clock": tkfont.Font(family=mono, size=30, weight="bold"),
    }
    root.configure(bg=BG)
    style = ttk.Style(root)
    try:
        style.theme_use("clam")
    except Exception:  # pragma: no cover - theme availability varies
        pass

    style.configure(".", background=BG, foreground=FG, font=fonts["body"])
    style.configure("TFrame", background=BG)
    style.configure("Card.TFrame", background=CARD, relief="flat")
    style.configure("TLabel", background=BG, foreground=FG)
    style.configure("Card.TLabel", background=CARD, foreground=FG)
    style.configure("Muted.TLabel", background=BG, foreground=MUTED, font=fonts["small"])
    style.configure("CardMuted.TLabel", background=CARD, foreground=MUTED, font=fonts["small"])
    style.configure("Heading.TLabel", background=BG, foreground=FG, font=fonts["heading"])
    style.configure("Clock.TLabel", background=CARD, foreground=FG, font=fonts["clock"])

    style.configure(
        "TButton",
        background=CARD,
        foreground=FG,
        borderwidth=0,
        focuscolor=CARD,
        padding=(10, 6),
    )
    style.map("TButton", background=[("active", BORDER), ("disabled", CARD_ALT)],
              foreground=[("disabled", MUTED)])
    for name, colour, active in (
        ("Accent.TButton", ACCENT, ACCENT_DARK),
        ("Go.TButton", GO, GO_DARK),
        ("Stop.TButton", STOP, STOP_DARK),
    ):
        style.configure(name, background=colour, foreground="#ffffff", borderwidth=0, padding=(12, 8),
                        font=fonts["bold"])
        style.map(name, background=[("active", active), ("disabled", CARD_ALT)],
                  foreground=[("disabled", MUTED)])
    style.configure("Link.TButton", background=BG, foreground=ACCENT, padding=(2, 2), font=fonts["small"])
    style.map("Link.TButton", background=[("active", BG)], foreground=[("active", FG)])

    style.configure(
        "TEntry",
        fieldbackground=CARD_ALT,
        foreground=FG,
        insertcolor=FG,
        bordercolor=BORDER,
        lightcolor=BORDER,
        darkcolor=BORDER,
        padding=6,
    )
    style.map(
        "TEntry",
        fieldbackground=[("disabled", CARD_ALT), ("readonly", CARD_ALT)],
        foreground=[("disabled", MUTED), ("readonly", FG)],
    )
    style.configure(
        "TCombobox",
        fieldbackground=CARD_ALT,
        background=CARD_ALT,
        foreground=FG,
        arrowcolor=FG,
        bordercolor=BORDER,
        padding=5,
    )
    style.map(
        "TCombobox",
        fieldbackground=[("readonly", CARD_ALT), ("disabled", CARD_ALT)],
        background=[("readonly", CARD_ALT), ("disabled", CARD_ALT)],
        foreground=[("readonly", FG), ("disabled", MUTED)],
        arrowcolor=[("disabled", MUTED)],
    )
    root.option_add("*TCombobox*Listbox.background", CARD_ALT)
    root.option_add("*TCombobox*Listbox.foreground", FG)
    root.option_add("*TCombobox*Listbox.selectBackground", ACCENT)
    root.option_add("*TCombobox*Listbox.selectForeground", "#ffffff")

    style.configure("TCheckbutton", background=BG, foreground=FG, focuscolor=BG)
    style.map("TCheckbutton", background=[("active", BG)])
    style.configure("Card.TCheckbutton", background=CARD, foreground=FG, focuscolor=CARD)
    style.map("Card.TCheckbutton", background=[("active", CARD)])
    style.configure("TNotebook", background=BG, borderwidth=0)
    style.configure("TNotebook.Tab", background=CARD_ALT, foreground=MUTED, padding=(12, 6))
    style.map("TNotebook.Tab", background=[("selected", CARD)], foreground=[("selected", FG)])

    style.configure(
        "Treeview",
        background=CARD_ALT,
        fieldbackground=CARD_ALT,
        foreground=FG,
        borderwidth=0,
        relief="flat",
        bordercolor=CARD_ALT,
        lightcolor=CARD_ALT,
        darkcolor=CARD_ALT,
        rowheight=26,
    )
    style.map("Treeview", background=[("selected", ACCENT)], foreground=[("selected", "#ffffff")])
    style.configure("Treeview.Heading", background=BG, foreground=MUTED, borderwidth=0,
                    font=fonts["small"])
    style.map("Treeview.Heading", background=[("active", BG)])
    style.configure("TSeparator", background=BORDER)
    FONTS.clear()
    FONTS.update(fonts)
    style.configure("Vertical.TScrollbar", background=BORDER, troughcolor=CARD_ALT, borderwidth=0,
                    arrowcolor=MUTED, relief="flat", bordercolor=CARD_ALT, lightcolor=BORDER,
                    darkcolor=BORDER)
    style.map("Vertical.TScrollbar", background=[("active", MUTED)])
    return fonts
