from __future__ import annotations

import tkinter as tk
import tkinter.font as tkfont
from tkinter import ttk

from .customization import (
    clean_animation_speed,
    clean_button_padding,
    clean_button_style,
    clean_color,
    clean_color_overrides,
    clean_font_family,
    clean_font_size,
    clean_theme_name,
    normalize_theme_definition,
)

# Soft gradients per theme name; ui_kit draws them behind the hero surfaces.
THEME_GRADIENTS = {
    "sam": ("#DFE7FB", "#E9EEFB", "#D7E2FA"),
    "aurora": ("#FDEFF6", "#F1E9FF", "#E6F3FF"),
    "light": ("#F3F6FB", "#EDF3FA", "#E8F1FB"),
    "sunset": ("#1B1218", "#251820", "#30202B"),
    "catppuccin": ("#11111B", "#181825", "#1E1E2E"),
    "midnight": ("#101214", "#17191D", "#1E2126"),
    "forest": ("#0E1713", "#14231C", "#1B2C23"),
}

DEFAULT_GRADIENT = ("#FDEFF6", "#F1E9FF", "#E6F3FF")


def theme_gradient(name: str) -> tuple[str, str, str]:
    return THEME_GRADIENTS.get(name, DEFAULT_GRADIENT)


THEMES = {
    # "Sam" — Milkinside-style glass blue: near-black navy type on white glass
    # cards, royal-blue accent, soft periwinkle canvas. Pairs with the deep blue
    # petal backdrop painted by ui_kit.paint_backdrop for the hero/welcome card.
    "sam": {
        "label": "Sam (glass blue)",
        "bg": "#E9EEFB", "sidebar": "#F5F8FF", "panel": "#FFFFFF",
        "panel_alt": "#EDF2FE", "input": "#F8FAFF", "border": "#D3DEF6",
        "text": "#050A2E", "muted": "#5C688F", "accent": "#1E4DC6",
        "accent_hover": "#2B5BE0", "on_accent": "#FFFFFF", "green": "#0F9D63",
        "red": "#D6455D", "amber": "#B4912B", "purple": "#6C5CE7",
    },
    # Graphite is intentionally neutral: dark gray surfaces with a restrained
    # slate accent, rather than the previous high-saturation navy/cyan panels.
    "midnight": {
        "label": "Midnight",
        "bg": "#101214", "sidebar": "#17191D", "panel": "#1E2126",
        "panel_alt": "#292D33", "input": "#14171B", "border": "#383E46",
        "text": "#E6E8EB", "muted": "#9AA3AD", "accent": "#8EA7C1",
        "accent_hover": "#A9BDD2", "on_accent": "#111418", "green": "#8FC7A5",
        "red": "#E09494", "amber": "#D7B77A", "purple": "#B9A3D4",
    },
    "catppuccin": {
        "label": "Catppuccin",
        "bg": "#11111B", "sidebar": "#181825", "panel": "#1E1E2E",
        "panel_alt": "#313244", "input": "#181825", "border": "#45475A",
        "text": "#CDD6F4", "muted": "#A6ADC8", "accent": "#89B4FA",
        "accent_hover": "#B4BEFE", "on_accent": "#11111B", "green": "#A6E3A1",
        "red": "#F38BA8", "amber": "#F9E2AF", "purple": "#CBA6F7",
    },
    "light": {
        "label": "Light",
        "bg": "#F3F6FB", "sidebar": "#E8EEF7", "panel": "#FFFFFF",
        "panel_alt": "#EDF3FA", "input": "#F8FAFD", "border": "#CBD5E1",
        "text": "#172033", "muted": "#64748B", "accent": "#0284C7",
        "accent_hover": "#0369A1", "on_accent": "#FFFFFF", "green": "#059669",
        "red": "#E11D48", "amber": "#B45309", "purple": "#7C3AED",
    },
    "forest": {
        "label": "Forest",
        "bg": "#0E1713", "sidebar": "#14231C", "panel": "#1B2C23",
        "panel_alt": "#263B2F", "input": "#111E17", "border": "#365443",
        "text": "#E4F0E8", "muted": "#9AB5A4", "accent": "#72C69A",
        "accent_hover": "#9BDAB8", "on_accent": "#102019", "green": "#8FD3A7",
        "red": "#E59A9A", "amber": "#D8BC78", "purple": "#B7A5D8",
    },
    # Pastel "aurora": soft lavender surfaces, white cards, ink text and a
    # periwinkle accent. Pairs with THEME_GRADIENTS for the hero surfaces.
    "aurora": {
        "label": "Aurora",
        "bg": "#FBF7FD", "sidebar": "#F5EFFB", "panel": "#FFFFFF",
        "panel_alt": "#F3EEFB", "input": "#FFFFFF", "border": "#E7E1F2",
        "text": "#1D1B26", "muted": "#6E6A7C", "accent": "#6C5CE7",
        "accent_hover": "#8577F0", "on_accent": "#FFFFFF", "green": "#2E9E6B",
        "red": "#D6455D", "amber": "#B4780F", "purple": "#9B7BD4",
    },
    "sunset": {
        "label": "Sunset",
        "bg": "#1B1218", "sidebar": "#251820", "panel": "#30202B",
        "panel_alt": "#402B38", "input": "#211620", "border": "#60404F",
        "text": "#F7EAF0", "muted": "#C0A3B1", "accent": "#E89AB6",
        "accent_hover": "#F3B7CD", "on_accent": "#281419", "green": "#9CCFA8",
        "red": "#F09A9A", "amber": "#E7BD78", "purple": "#C5A5E8",
    },
}


def _mix(start: str, end: str, ratio: float) -> str:
    try:
        a = tuple(int(start[index:index + 2], 16) for index in (1, 3, 5))
        b = tuple(int(end[index:index + 2], 16) for index in (1, 3, 5))
        values = [round(x + (y - x) * ratio) for x, y in zip(a, b, strict=True)]
        return "#" + "".join(f"{max(0, min(255, value)):02x}" for value in values)
    except (ValueError, TypeError):
        return end


class ThemeManager:
    """Apply built-in or data-only custom themes and presentation settings."""

    def __init__(self, root: tk.Tk, name: str = "midnight",
                 custom_themes: dict | None = None, settings: dict | None = None):
        self.root = root
        self.custom_themes = dict(custom_themes or {})
        self.settings = dict(settings or {})
        self.name = "midnight"
        self.colors = dict(THEMES["midnight"])
        self.font_family = "Segoe UI"
        self.font_size = 9
        self.button_style = "flat"
        self.button_padding = 5
        self.animation_speed = 1.0
        self.style = ttk.Style(root)
        self.apply(name, self.settings)

    def available_themes(self) -> dict:
        return {**THEMES, **self.custom_themes}

    def register_theme(self, name: str, definition: dict) -> str:
        """Code API for source users; JSON users should use load_custom_themes."""
        clean_name = clean_theme_name(name.removeprefix("custom:"))
        if not clean_name:
            raise ValueError("Invalid custom theme name")
        key = "custom:" + clean_name
        self.custom_themes[key] = normalize_theme_definition(
            definition, THEMES["midnight"], clean_name,
        )
        return key

    def _presentation(self, settings: dict, remember: bool = True) -> None:
        if remember:
            self.settings = dict(settings)
        self.font_family = clean_font_family(settings.get("font_family", "Segoe UI"))
        self.font_size = clean_font_size(settings.get("font_size", 9))
        self.button_style = clean_button_style(settings.get("button_style", "flat"))
        self.button_padding = clean_button_padding(settings.get("button_padding", 5))
        self.animation_speed = clean_animation_speed(settings.get("animation_speed", 1.0))

    def apply(self, name: str, settings: dict | None = None) -> None:
        if settings is not None:
            self._presentation(settings)
        available = self.available_themes()
        selected = name if name in available else "midnight"
        self.name = selected
        definition = available[selected]
        if selected.startswith("custom:"):
            # Optional JSON/code presentation values are theme defaults.  The
            # original settings object is retained so cycling back to a builtin
            # does not accidentally inherit the custom theme's font.
            presentation = dict(self.settings)
            for key in ("font_family", "font_size", "button_style", "button_padding", "animation_speed"):
                if key in definition:
                    presentation[key] = definition[key]
            self._presentation(presentation, remember=False)
        self.colors = dict(definition)
        overrides = clean_color_overrides(self.settings.get("theme_overrides"), self.colors)
        self.colors.update(overrides)
        accent = clean_color(self.settings.get("accent_color", ""), "")
        if accent and "accent" not in overrides:
            self.colors["accent"] = accent
            self.colors["accent_hover"] = _mix(accent, "#FFFFFF", 0.20)
        c = self.colors
        self.root.configure(bg=c["bg"])
        try:
            self.style.theme_use("clam")
        except tk.TclError:
            pass
        self.style.configure(".", background=c["bg"], foreground=c["text"],
                             fieldbackground=c["input"], bordercolor=c["border"])
        self.style.configure("TFrame", background=c["bg"])
        self.style.configure("TLabel", background=c["bg"], foreground=c["text"],
                             font=self.font(9))
        self.style.configure("Muted.TLabel", foreground=c["muted"])
        self.style.configure("TEntry", fieldbackground=c["input"], foreground=c["text"],
                             insertcolor=c["text"], bordercolor=c["border"],
                             lightcolor=c["border"], darkcolor=c["border"],
                             padding=4, font=self.font(9))
        self.style.map("TEntry",
                       bordercolor=[("focus", c["accent"])],
                       lightcolor=[("focus", c["accent"])],
                       darkcolor=[("focus", c["accent"])])
        self.style.configure("TCombobox", fieldbackground=c["input"], foreground=c["text"],
                             background=c["panel_alt"], bordercolor=c["border"],
                             arrowcolor=c["text"], padding=4, font=self.font(9))
        self.style.map("TCombobox", fieldbackground=[("readonly", c["input"])],
                       foreground=[("readonly", c["text"])])
        self.style.configure("TCheckbutton", background=c["bg"], foreground=c["text"],
                             focuscolor=c["bg"], font=self.font(9))
        self.style.map("TCheckbutton", background=[("active", c["bg"])],
                       foreground=[("active", c["text"])])
        self.style.configure("Horizontal.TScale", background=c["bg"], troughcolor=c["input"])
        self.style.configure("TButton", font=self.font(9), padding=self.button_padding)
        try:
            self.root.option_add("*TCombobox*Listbox.background", c["panel_alt"])
            self.root.option_add("*TCombobox*Listbox.foreground", c["text"])
            self.root.option_add("*TCombobox*Listbox.selectBackground", c["accent"])
            self.root.option_add("*TCombobox*Listbox.selectForeground", c["on_accent"])
            self.root.option_add("*Font", self.font(9))
        except tk.TclError:
            pass

    def font(self, size: int = 9, bold: bool = False, family: str | None = None) -> tuple:
        scale = self.font_size / 9.0
        return (family or self.font_family, max(6, round(size * scale)),
                "bold" if bold else "normal")

    def apply_fonts(self, root) -> None:
        """Scale existing Tk fonts without repeatedly compounding the scale."""
        def walk(widget) -> None:
            signature = (self.font_family, self.font_size)
            if getattr(widget, "_ram_font_signature", None) != signature:
                try:
                    current = widget.cget("font")
                    if current:
                        base = getattr(widget, "_ram_base_font", None)
                        if base is None:
                            parsed = tkfont.Font(font=current)
                            base = (
                                parsed.actual("family"), abs(int(parsed.actual("size"))),
                                parsed.actual("weight"),
                            )
                            widget._ram_base_font = base
                        family, size, weight = base
                        if family.lower() not in {"consolas", "courier new", "monospace"}:
                            family = self.font_family
                        if size > 0:
                            widget.configure(font=(family, max(6, round(size * self.font_size / 9.0)), weight))
                            widget._ram_font_signature = signature
                except (tk.TclError, AttributeError, ValueError, TypeError):
                    pass
            try:
                children = list(widget.winfo_children())
            except (tk.TclError, AttributeError):
                children = []
            for child in children:
                walk(child)
        walk(root)

    def cycle(self) -> str:
        names = list(self.available_themes())
        current = names.index(self.name) if self.name in names else 0
        next_name = names[(current + 1) % len(names)]
        self.apply(next_name, self.settings)
        return next_name
