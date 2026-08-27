"""Design tokens: palette, type scale, metrics, and the ttk defaults.

The look follows Apple's system UI conventions - a light grey canvas, white
cards, hairline separators, one accent colour, and generous whitespace - with a
matching dark appearance. Everything the widgets draw comes from here, so the
whole app restyles from a single palette swap.
"""

from __future__ import annotations

import subprocess
import sys
import tkinter.font as tkfont
from dataclasses import dataclass
from tkinter import ttk


@dataclass(frozen=True)
class Palette:
    name: str
    canvas: str          # window background
    surface: str         # cards
    surface_hover: str
    fill: str            # secondary buttons, inputs
    fill_hover: str
    fill_active: str
    text: str
    text_secondary: str
    text_tertiary: str
    separator: str
    border: str
    accent: str
    accent_hover: str
    accent_active: str
    accent_soft: str     # tinted badge background
    danger: str
    danger_hover: str
    success: str
    on_accent: str = "#FFFFFF"
    shadow: str = "#E3E3E8"   # a faint edge under cards, in place of a real shadow


LIGHT = Palette(
    name="light",
    canvas="#F2F2F7",
    surface="#FFFFFF",
    surface_hover="#F7F7FA",
    fill="#EFEFF4",
    fill_hover="#E6E6EC",
    fill_active="#DCDCE4",
    text="#1D1D1F",
    text_secondary="#6E6E73",
    text_tertiary="#8E8E93",
    separator="#E8E8ED",
    border="#D8D8DE",
    accent="#0071E3",
    accent_hover="#0077ED",
    accent_active="#0062C4",
    accent_soft="#E8F1FD",
    danger="#FF3B30",
    danger_hover="#E8352B",
    success="#34C759",
    shadow="#E1E1E8",
)

DARK = Palette(
    name="dark",
    canvas="#1C1C1E",
    surface="#2C2C2E",
    surface_hover="#333336",
    fill="#3A3A3C",
    fill_hover="#454548",
    fill_active="#505054",
    text="#F5F5F7",
    text_secondary="#A1A1A8",
    text_tertiary="#8E8E93",
    separator="#3A3A3C",
    border="#48484A",
    accent="#0A84FF",
    accent_hover="#3395FF",
    accent_active="#0069CC",
    accent_soft="#123456",
    danger="#FF453A",
    danger_hover="#FF6961",
    success="#30D158",
    shadow="#141416",
)

#: Corner radii, in pixels.
RADIUS_CARD = 14
RADIUS_CONTROL = 9
RADIUS_ROW = 8

#: Spacing scale, in pixels.
SPACE_XS, SPACE_S, SPACE_M, SPACE_L, SPACE_XL = 4, 8, 12, 18, 26

#: The active palette. Swapped by ``use()``.
palette: Palette = LIGHT
fonts: dict[str, tkfont.Font] = {}


def _first_family(candidates: tuple[str, ...], fallback: str) -> str:
    available = set(tkfont.families())
    for candidate in candidates:
        if candidate in available:
            return candidate
    return fallback


def _families() -> tuple[str, str]:
    """The display and text faces, closest to SF Pro that this machine has."""
    display = _first_family(
        ("SF Pro Display", "Segoe UI Variable Display", "Inter Display", "Helvetica Neue",
         "Segoe UI", "Inter", "DejaVu Sans"),
        "TkDefaultFont",
    )
    text = _first_family(
        ("SF Pro Text", "Segoe UI Variable Text", "Segoe UI", "Inter", "Helvetica Neue",
         "DejaVu Sans"),
        "TkDefaultFont",
    )
    return display, text


def system_appearance() -> str:
    """What the desktop is set to: ``"dark"`` or ``"light"`` (best effort)."""
    try:
        if sys.platform == "darwin":
            result = subprocess.run(
                ["defaults", "read", "-g", "AppleInterfaceStyle"],
                capture_output=True, text=True, timeout=2,
            )
            return "dark" if "dark" in result.stdout.strip().lower() else "light"
        if sys.platform.startswith("win"):
            import winreg  # type: ignore

            key = winreg.OpenKey(
                winreg.HKEY_CURRENT_USER,
                r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize",
            )
            with key:
                light, _ = winreg.QueryValueEx(key, "AppsUseLightTheme")
            return "light" if light else "dark"
    except Exception:  # pragma: no cover - platform dependent
        pass
    return "light"


def resolve_appearance(setting: str) -> str:
    """Turn the stored setting (``system``/``light``/``dark``) into a palette name."""
    if setting in ("light", "dark"):
        return setting
    return system_appearance()


def use(root, appearance: str = "system") -> Palette:
    """Apply a palette and build the fonts. Returns the palette in use."""
    global palette
    palette = DARK if resolve_appearance(appearance) == "dark" else LIGHT
    _build_fonts(root)
    _style_ttk(root)
    root.configure(bg=palette.canvas)
    return palette


def _build_fonts(root) -> None:
    # Font objects die with their Tk interpreter; start over if it has changed
    # (a fresh window after the previous one closed, as the tests do).
    for cached in list(fonts.values()):
        try:
            cached.actual("family")
        except Exception:
            fonts.clear()
            break
    display, text = _families()
    spec = {
        # name          family    size  weight
        "timer":       (display,   44, "normal"),
        "timer_small": (display,   16, "bold"),
        "title":       (display,   15, "bold"),
        "headline":    (text,      12, "bold"),
        "body":        (text,      11, "normal"),
        "body_medium": (text,      11, "bold"),
        "callout":     (text,      10, "normal"),
        "caption":     (text,       9, "normal"),
        "caption_bold": (text,      9, "bold"),
        "button":      (text,      11, "bold"),
    }
    for name, (family, size, weight) in spec.items():
        if name in fonts:
            fonts[name].configure(family=family, size=size, weight=weight)
        else:
            fonts[name] = tkfont.Font(root=root, family=family, size=size, weight=weight)
    # The clock needs even digit widths so it does not jitter every second.
    mono = _first_family(
        ("SF Mono", "Segoe UI Variable Display", "Inter Display", "Helvetica Neue", display),
        display,
    )
    fonts["timer"].configure(family=mono)
    fonts["timer_small"].configure(family=mono)


def font(name: str) -> tkfont.Font:
    return fonts[name]


def _style_ttk(root) -> None:
    """ttk is only used for scrollbars, entries and separators now."""
    style = ttk.Style(root)
    try:
        style.theme_use("clam")
    except Exception:  # pragma: no cover - theme availability varies
        pass
    style.configure(".", background=palette.canvas, foreground=palette.text,
                    font=fonts["body"], borderwidth=0)
    style.configure("TFrame", background=palette.canvas)
    style.configure("Surface.TFrame", background=palette.surface)
    style.configure("TLabel", background=palette.canvas, foreground=palette.text)
    style.configure(
        "Vertical.TScrollbar",
        background=palette.border, troughcolor=palette.canvas, borderwidth=0,
        arrowcolor=palette.text_tertiary, relief="flat",
        bordercolor=palette.canvas, lightcolor=palette.border, darkcolor=palette.border,
    )
    style.map("Vertical.TScrollbar", background=[("active", palette.text_tertiary)])
    # Popup menus back the Select control.
    root.option_add("*Menu.background", palette.surface)
    root.option_add("*Menu.foreground", palette.text)
    root.option_add("*Menu.activeBackground", palette.accent)
    root.option_add("*Menu.activeForeground", palette.on_accent)
    root.option_add("*Menu.borderWidth", 0)
    root.option_add("*Menu.activeBorderWidth", 0)
    root.option_add("*Menu.relief", "flat")
    root.option_add("*Menu.font", fonts["body"])
