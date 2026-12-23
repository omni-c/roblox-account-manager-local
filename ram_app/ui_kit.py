"""Soft, rounded UI pieces: pastel gradients, rounded surfaces and pill buttons.

The window is plain Tk, which draws rectangles. The design language of modern
dashboards is rounded cards floating on a soft gradient, so these helpers paint
that with a ``tk.Canvas`` and keep ordinary Frames on top for normal widgets.

Everything here degrades to a flat colour when the theme has no gradient, so a
dark theme keeps working with the same layout.
"""
from __future__ import annotations

import tkinter as tk
import weakref

FALLBACK_GRADIENT = ("#FDF1F7", "#EFE9FF", "#E7F4FF")


def hex_to_rgb(color: str) -> tuple[int, int, int]:
    text = (color or "").strip().lstrip("#")
    if len(text) == 3:
        text = "".join(ch * 2 for ch in text)
    if len(text) != 6:
        return (255, 255, 255)
    try:
        return (int(text[0:2], 16), int(text[2:4], 16), int(text[4:6], 16))
    except ValueError:
        return (255, 255, 255)


def rgb_to_hex(rgb) -> str:
    red, green, blue = (max(0, min(255, int(value))) for value in rgb)
    return f"#{red:02x}{green:02x}{blue:02x}"


def mix(start: str, end: str, ratio: float) -> str:
    """Blend two colours; ``ratio`` 0 keeps ``start``, 1 returns ``end``."""
    ratio = max(0.0, min(1.0, float(ratio)))
    first, second = hex_to_rgb(start), hex_to_rgb(end)
    return rgb_to_hex(tuple(
        round(a + (b - a) * ratio) for a, b in zip(first, second, strict=True)
    ))


def rounded_points(x1: float, y1: float, x2: float, y2: float,
                   radius: float) -> list[float]:
    """Points for ``create_polygon(..., smooth=True)`` approximating a rounded rect."""
    radius = max(0.0, min(float(radius), abs(x2 - x1) / 2, abs(y2 - y1) / 2))
    points: list[float] = []
    corners = (
        (x1 + radius, y1 + radius, 180, 270),
        (x2 - radius, y1 + radius, 270, 360),
        (x2 - radius, y2 - radius, 0, 90),
        (x1 + radius, y2 - radius, 90, 180),
    )
    for cx, cy, start, end in corners:
        steps = 6
        for step in range(steps + 1):
            angle = start + (end - start) * step / steps
            radians = angle * 3.141592653589793 / 180.0
            points.extend((cx + radius * _cos(radians), cy + radius * _sin(radians)))
    return points


def _cos(value: float) -> float:
    import math

    return math.cos(value)


def _sin(value: float) -> float:
    import math

    return math.sin(value)


def gradient_color(stops, ratio: float) -> str:
    """Pick a colour from a linear gradient stop list."""
    colours = list(stops or FALLBACK_GRADIENT) or list(FALLBACK_GRADIENT)
    if len(colours) == 1:
        return colours[0]
    ratio = max(0.0, min(1.0, ratio))
    position = ratio * (len(colours) - 1)
    index = min(int(position), len(colours) - 2)
    local = position - index
    return mix(colours[index], colours[index + 1], local)


class GradientCanvas(tk.Canvas):
    """Vertical pastel gradient with two soft light blobs.

    Redrawn on resize; bands are cheap, so no image/PIL dependency is needed.
    """

    def __init__(self, parent, background: str, stops=None, band: int = 3, **kwargs):
        super().__init__(parent, highlightthickness=0, bd=0, bg=background, **kwargs)
        self._background = background
        self._stops = list(stops or FALLBACK_GRADIENT)
        self._band = max(1, int(band))
        self._overlays: list = []
        self.bind("<Configure>", lambda _event: self.redraw())

    def add_overlay(self, hook) -> None:
        """Draw content on top of the gradient (re-run on every repaint)."""
        self._overlays.append(hook)
        self.redraw()

    def clear_overlays(self) -> None:
        self._overlays.clear()
        self.redraw()

    def set_colors(self, background: str, stops=None) -> None:
        self._background = background
        if stops:
            self._stops = list(stops)
        self.configure(bg=background)
        self.redraw()

    def redraw(self) -> None:
        self.delete("all")
        width = max(1, self.winfo_width())
        height = max(1, self.winfo_height())
        if width <= 1 or height <= 1:
            return
        steps = max(2, height // self._band)
        for index in range(steps):
            top = index * self._band
            colour = gradient_color(self._stops, index / max(1, steps - 1))
            self.create_rectangle(
                0, top, width, top + self._band + 1,
                fill=colour, outline=colour,
            )
        # Two dithered ovals fake the soft "aurora" light of the reference design.
        self.create_oval(
            -width * 0.25, -height * 0.55, width * 0.55, height * 0.45,
            fill="#FFFFFF", outline="", stipple="gray12",
        )
        self.create_oval(
            width * 0.55, height * 0.35, width * 1.3, height * 1.25,
            fill=self._stops[-1], outline="", stipple="gray12",
        )
        for hook in list(self._overlays):
            try:
                hook(self)
            except Exception:  # noqa: BLE001, S112 - decoration must not break the UI
                continue


class RoundCard(tk.Frame):
    """Rounded surface with a normal Frame (``.body``) on top for children.

    The rounded background is painted by a Canvas placed behind the content, so
    the widget still sizes itself from its children like a plain Frame.
    """

    def __init__(self, parent, colors: dict, radius: int = 18, pad: int = 14,
                 fill: str | None = None, border: str | None = None,
                 parent_bg: str | None = None, **kwargs):
        self.colors = colors
        self.radius = max(0, int(radius))
        self.pad = max(0, int(pad))
        self.fill = fill or colors.get("panel", "#FFFFFF")
        self.border = colors.get("border", "#E5E0EF") if border is None else border
        outer = parent_bg or colors.get("bg", "#FFFFFF")
        kwargs.setdefault("bg", outer)
        kwargs.setdefault("highlightthickness", 0)
        kwargs.setdefault("bd", 0)
        super().__init__(parent, **kwargs)
        self._outer = outer
        self.canvas = tk.Canvas(self, highlightthickness=0, bd=0, bg=outer)
        self.canvas.place(x=0, y=0, relwidth=1, relheight=1)
        self.body = tk.Frame(self, bg=self.fill, highlightthickness=0, bd=0)
        self.body.pack(fill="both", expand=True, padx=self.pad, pady=self.pad)
        self.bind("<Configure>", lambda _event: self.redraw())

    def set_colors(self, colors: dict) -> None:
        self.colors = colors
        self.fill = colors.get("panel", self.fill)
        self.border = colors.get("border", self.border)
        self._outer = colors.get("bg", self._outer)
        self.configure(bg=self._outer)
        self.canvas.configure(bg=self._outer)
        self.body.configure(bg=self.fill)
        self.redraw()

    def redraw(self) -> None:
        width = self.winfo_width()
        height = self.winfo_height()
        if width <= 2 or height <= 2:
            return
        self.canvas.delete("card")
        self.canvas.create_polygon(
            rounded_points(1, 1, width - 1, height - 1, self.radius),
            smooth=True, splinesteps=24, fill=self.fill,
            outline=self.border, width=1, tags="card",
        )
        send_to_back(self.canvas)

    def raise_content(self) -> None:
        self.body.lift()


_PILLS: weakref.WeakSet = weakref.WeakSet()


def pill_buttons() -> list:
    """Live pill buttons, so a language switch can retranslate their canvas text."""
    return [pill for pill in list(_PILLS) if _alive(pill)]


def _alive(widget) -> bool:
    try:
        return bool(widget.winfo_exists())
    except Exception:  # noqa: BLE001 - destroyed Tk objects raise various errors
        return False


# Solid pill fills. They belong to the button, not to a theme palette: one
# near-black action and one white action read the same in every theme.
PILL_INK = "#050A2E"


class PillButton(tk.Canvas):
    """Pill-shaped button drawn on a Canvas (Tk has no rounded buttons).

    Supports the small subset of the Button API the app uses: ``configure(text=)``,
    ``config``, ``cget("text")``, ``state``, ``command`` and ``set_colors``.
    """

    KINDS = ("primary", "soft", "ghost", "danger", "ink", "glass")

    def __init__(self, parent, text: str, command=None, colors: dict | None = None,
                 kind: str = "primary", small: bool = False, background: str | None = None,
                 width: int | None = None, caps: bool = False, **kwargs):
        self.colors = dict(colors or {})
        self.kind = kind if kind in self.KINDS else "primary"
        self.small = bool(small)
        self.caps = bool(caps)
        self._text = str(text or "")
        self._source_text = self._text
        self._command = command
        self._state = "normal"
        self._hover = False
        self._pressed = False
        self._font = ("Segoe UI", 8, "bold") if self.small else ("Segoe UI", 9, "bold")
        self._height = 26 if self.small else 34
        outer = background or self.colors.get("bg", "#FFFFFF")
        self._background = outer
        super().__init__(
            parent, highlightthickness=0, bd=0, bg=outer, height=self._height,
            width=width or 10, takefocus=0, **kwargs,
        )
        self._width_override = width
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.bind("<Button-1>", self._on_press)
        self.bind("<ButtonRelease-1>", self._on_release)
        self._measure()
        self.redraw()
        _PILLS.add(self)

    # -- painting ------------------------------------------------------
    def _display_text(self) -> str:
        """Caps labels are letter-spaced the way the reference widget does it."""
        if self.caps:
            return tracked(self._text.upper())
        return self._text

    def _palette(self) -> tuple[str, str, str]:
        c = self.colors
        if self.kind == "ink":
            return (PILL_INK, PILL_INK, "#FFFFFF") if self._state != "disabled" else (
                "#3A4260", "#3A4260", "#C9D1E8",
            )
        if self.kind == "glass":
            fill = "#F3F6FE" if self._hover and self._state != "disabled" else "#FFFFFF"
            text = PILL_INK if self._state != "disabled" else "#8A93B0"
            return fill, "#D7E0F5", text
        if self._state == "disabled":
            fill = c.get("panel_alt", "#EDEAF5")
            return fill, fill, c.get("muted", "#8B879B")
        hover = self._hover and self._state != "disabled"
        if self.kind == "primary":
            fill = c.get("accent", "#6C5CE7")
            if hover:
                fill = c.get("accent_hover", mix(fill, "#FFFFFF", 0.15))
            return fill, fill, c.get("on_accent", "#FFFFFF")
        if self.kind == "danger":
            base = mix(c.get("red", "#D6455D"), c.get("panel", "#FFFFFF"), 0.86)
            return (mix(base, c.get("red", "#D6455D"), 0.1) if hover else base,
                    base, c.get("red", "#D6455D"))
        if self.kind == "soft":
            base = c.get("panel_alt", "#F2EEFA")
            return (mix(base, c.get("accent", "#6C5CE7"), 0.12) if hover else base,
                    base, c.get("text", "#1D1B26"))
        base = c.get("panel", "#FFFFFF")
        return (mix(base, c.get("accent", "#6C5CE7"), 0.08) if hover else base,
                base, c.get("muted", "#6E6A7C"))

    def _measure(self) -> None:
        if self._width_override:
            width = int(self._width_override)
        else:
            width = self._measure_text() + (30 if self.small else 38)
        self.configure(width=width, height=self._height)

    def _measure_text(self) -> int:
        text = self._display_text()
        try:
            import tkinter.font as tkfont
            return int(tkfont.Font(font=self._font).measure(text))
        except Exception:  # noqa: BLE001 - measurement is cosmetic only
            return max(40, len(text) * 7)

    def redraw(self) -> None:
        self.delete("all")
        width = max(2, self.winfo_width() or int(self.cget("width") or 10))
        height = max(2, self.winfo_height() or self._height)
        fill, outline, text_colour = self._palette()
        self.create_polygon(
            rounded_points(1, 1, width - 1, height - 1, height / 2),
            smooth=True, splinesteps=20, fill=fill, outline=outline,
            width=0 if fill == outline else 1,
        )
        self.create_text(
            width / 2, height / 2, text=self._display_text(), fill=text_colour,
            font=self._font, anchor="center",
        )

    def localize(self, translator) -> None:
        """Retranslate the drawn label without losing the tracked source string."""
        try:
            text = translator.tr(self._source_text)
        except Exception:  # noqa: BLE001 - a translator failure must not kill the UI
            return
        if text == self._text:
            return
        self._text = text
        try:
            self._measure()
            self.redraw()
        except tk.TclError:
            return

    # -- events --------------------------------------------------------
    def _on_enter(self, _event=None) -> None:
        if self._state == "disabled":
            return
        self._hover = True
        try:
            self.configure(cursor="hand2")
        except tk.TclError:
            pass
        self.redraw()

    def _on_leave(self, _event=None) -> None:
        self._hover = False
        self._pressed = False
        self.redraw()

    def _on_press(self, _event=None) -> None:
        if self._state == "disabled":
            return
        self._pressed = True
        self.redraw()

    def _on_release(self, _event=None) -> None:
        was_pressed, self._pressed = self._pressed, False
        if self._state == "disabled":
            return
        self.redraw()
        if was_pressed and callable(self._command):
            self._command()

    # -- small Button API ---------------------------------------------
    def invoke(self) -> None:
        if self._state != "disabled" and callable(self._command):
            self._command()

    def configure(self, cnf=None, **kwargs):
        text = kwargs.pop("text", None)
        state = kwargs.pop("state", None)
        command = kwargs.pop("command", None)
        if text is not None:
            self._text = str(text)
            self._source_text = self._text
            self._measure()
        if state is not None:
            self._state = str(state)
        if command is not None:
            self._command = command
        if kwargs:
            super().configure(cnf, **kwargs)
        self.redraw()

    config = configure

    def cget(self, key: str):
        if key == "text":
            return self._text
        if key == "state":
            return self._state
        return super().cget(key)

    def set_colors(self, colors: dict) -> None:
        self.colors = dict(colors)
        background = colors.get("bg", self._background)
        self._background = background
        try:
            super().configure(bg=background)
        except tk.TclError:
            pass
        self.redraw()


__all__ = [
    "FALLBACK_GRADIENT",
    "GradientCanvas",
    "PillButton",
    "RoundCard",
    "gradient_color",
    "hex_to_rgb",
    "mix",
    "pill_buttons",
    "rgb_to_hex",
    "rounded_points",
    "send_to_back",
    "tracked",
]


def send_to_back(widget) -> None:
    """Lower a widget in the stacking order.

    ``Canvas.lower()`` is the *canvas item* command (``lower tagOrId ?belowThis?``),
    so calling it with no arguments raises "wrong # args". Widget stacking has to
    go through the Tcl command with an explicit window path.
    """
    try:
        widget.tk.call("lower", widget._w)
    except tk.TclError:
        pass


def tracked(text: str, spacing: int = 1) -> str:
    """Fake letter-spacing for the uppercase micro labels of the design."""
    words = str(text or "").split(" ")
    gap = " " * (2 + max(0, spacing))
    padded = [(" " * max(0, spacing)).join(word) if len(word) > 1 else word for word in words]
    return gap.join(padded)
