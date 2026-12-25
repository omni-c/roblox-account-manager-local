from __future__ import annotations

import tkinter as tk
from collections.abc import Callable
from tkinter import ttk

from .customization import clean_button_padding, clean_font_family, clean_font_size


def _setting(root, key, default):
    return getattr(root, "settings", {}).get(key, default)


class ModernButton(tk.Button):
    """Compact flat button with an optional, bounded 70 ms hover transition."""

    def __init__(self, parent, text: str, command: Callable | None = None,
                 colors: dict | None = None, kind: str = "secondary",
                 small: bool = False, anchor: str = "center", **kwargs):
        self.colors = colors or {}
        self.kind = kind
        self.small = small
        self._motion_id = None
        c = self.colors
        root = parent._root()
        settings = getattr(root, "settings", {})
        font_size = clean_font_size(settings.get("font_size", 9))
        padding = clean_button_padding(settings.get("button_padding", 5))
        family = clean_font_family(settings.get("font_family", "Segoe UI"))
        outlined = settings.get("button_style", "flat") == "outlined"
        fg, bg = self._colors(kind)
        super().__init__(
            parent, text=text, command=command, bg=bg, fg=fg,
            activebackground=bg, activeforeground=fg,
            relief="solid" if outlined else "flat",
            borderwidth=1 if outlined else 0,
            highlightthickness=1 if outlined else 0,
            highlightbackground=c.get("border", "#383E46"),
            font=(family, max(6, round((8 if small else 9) * font_size / 9)),
                  "bold" if kind in ("primary", "success", "danger") else "normal"),
            padx=max(2, (7 if small else 11) + padding - 5),
            pady=max(1, (3 if small else 5) + padding - 5),
            cursor="hand2", anchor=anchor, takefocus=True,
            disabledforeground=c.get("muted", "#888888"),
            **kwargs,
        )
        self._hover = False
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.bind("<Destroy>", self._on_destroy, add="+")

    def configure(self, cnf=None, **kwargs):
        options = dict(cnf or {})
        options.update(kwargs)
        if "state" in options:
            self._cancel_motion()
            if str(options["state"]) == "disabled":
                options.update(
                    bg=self.colors.get("panel_alt", "#292D33"),
                    fg=self.colors.get("muted", "#94A3B8"),
                    activebackground=self.colors.get("panel_alt", "#292D33"),
                    activeforeground=self.colors.get("muted", "#94A3B8"),
                )
            else:
                fg, bg = self._colors(self.kind)
                options.update(bg=bg, fg=fg, activebackground=bg, activeforeground=fg)
            return super().configure(options)
        return super().configure(options)

    config = configure

    def _colors(self, kind: str) -> tuple[str, str]:
        c = self.colors
        if kind == "primary":
            return c.get("on_accent", "#FFFFFF"), c.get("accent", "#8EA7C1")
        if kind == "success":
            return c.get("on_accent", "#FFFFFF"), c.get("green", "#8FC7A5")
        if kind == "danger":
            return c.get("on_accent", "#FFFFFF"), c.get("red", "#E09494")
        if kind == "ghost":
            return c.get("muted", "#94A3B8"), c.get("bg", "#101214")
        if kind == "nav":
            return c.get("muted", "#94A3B8"), c.get("sidebar", "#17191D")
        return c.get("text", "#E2E8F0"), c.get("panel_alt", "#292D33")

    def _motion_enabled(self) -> bool:
        try:
            settings = getattr(self._root(), "settings", {})
            return bool(settings.get("animations", True))
        except (tk.TclError, AttributeError):
            return False

    def _cancel_motion(self) -> None:
        after_id = getattr(self, "_motion_id", None)
        self._motion_id = None
        if after_id is not None:
            try:
                self._root().after_cancel(after_id)
            except (tk.TclError, AttributeError, ValueError):
                pass

    def _on_destroy(self, event) -> None:
        if event.widget is self:
            self._cancel_motion()

    def _blend(self, start: str, end: str, ratio: float) -> str:
        try:
            a = self.winfo_rgb(start)
            b = self.winfo_rgb(end)
            values = [round(x + (y - x) * ratio) / 257 for x, y in zip(a, b, strict=True)]
            return "#" + "".join(f"{max(0, min(255, round(value))):02x}" for value in values)
        except (tk.TclError, ValueError):
            return end

    def _animate_to(self, bg: str, fg: str) -> None:
        self._cancel_motion()
        if str(self.cget("state")) == "disabled":
            return
        if not self._motion_enabled():
            super().configure(bg=bg, fg=fg, activebackground=bg, activeforeground=fg)
            return
        start_bg, start_fg = str(self.cget("bg")), str(self.cget("fg"))
        root = self._root()
        try:
            speed = min(3.0, max(0.25, float(_setting(root, "animation_speed", 1.0))))
        except (TypeError, ValueError):
            speed = 1.0
        steps = 8
        delay = max(8, round(18 / speed))

        def frame(step: int) -> None:
            self._motion_id = None
            if not self.winfo_exists() or str(self.cget("state")) == "disabled":
                return
            t_ratio = step / steps
            ratio = 1.0 - (1.0 - t_ratio) ** 3  # ease-out cubic
            if step < steps:
                # Bước trung gian không được làm tròn thành màu đích trước
                # khi animation thật sự kết thúc ở bước cuối.
                ratio = min(ratio, 0.98)
            frame_bg = self._blend(start_bg, bg, ratio)
            frame_fg = self._blend(start_fg, fg, ratio)
            super(ModernButton, self).configure(
                bg=frame_bg, fg=frame_fg,
                activebackground=frame_bg, activeforeground=frame_fg,
            )
            if step < steps:
                self._motion_id = root.after(delay, lambda: frame(step + 1))

        frame(1)

    def _on_enter(self, _event=None) -> None:
        if str(self.cget("state")) == "disabled":
            return
        self._hover = True
        fg, bg = self._colors(self.kind)
        if self.kind == "primary":
            bg = self.colors.get("accent_hover", bg)
        elif self.kind in ("ghost", "nav"):
            fg, bg = self.colors.get("text", fg), self.colors.get("panel_alt", bg)
        elif self.kind in ("success", "danger"):
            bg = self._blend(bg, self.colors.get("text", "#FFFFFF"), 0.14)
        else:
            fg, bg = self.colors.get("text", fg), self.colors.get("border", bg)
        self._animate_to(bg, fg)

    def _on_leave(self, _event=None) -> None:
        self._hover = False
        if str(self.cget("state")) == "disabled":
            self._cancel_motion()
            bg = self.colors.get("panel_alt", "#292D33")
            fg = self.colors.get("muted", "#94A3B8")
            super().configure(bg=bg, fg=fg, activebackground=bg, activeforeground=fg)
            return
        fg, bg = self._colors(self.kind)
        self._animate_to(bg, fg)

    def set_colors(self, colors: dict) -> None:
        self._cancel_motion()
        self.colors = colors
        fg, bg = self._colors(self.kind)
        if str(self.cget("state")) == "disabled":
            fg = colors.get("muted", "#888888")
            bg = colors.get("panel_alt", "#292D33")
        super().configure(bg=bg, fg=fg, activebackground=bg, activeforeground=fg,
                          disabledforeground=colors.get("muted", "#888888"))

    def set_busy(self, busy: bool, busy_text: str | None = None) -> None:
        if busy:
            self._idle_text = self.cget("text")
            if busy_text:
                self.configure(text=busy_text)
            self.configure(state="disabled", cursor="watch")
        else:
            if hasattr(self, "_idle_text"):
                self.configure(text=self._idle_text)
            self.configure(state="normal", cursor="hand2")


class Card(tk.Frame):
    def __init__(self, parent, colors: dict, **kwargs):
        self.colors = colors
        super().__init__(parent, bg=colors["panel"],
                         highlightthickness=1, highlightbackground=colors["border"], **kwargs)

    def set_colors(self, colors: dict, border: str | None = None) -> None:
        self.colors = colors
        self.configure(bg=colors["panel"],
                       highlightbackground=border or colors["border"])


class StatusPill(tk.Label):
    def __init__(self, parent, colors: dict, text: str = "", color: str | None = None, **kwargs):
        self.colors = colors
        root = parent._root()
        settings = getattr(root, "settings", {})
        size = max(6, round(8 * clean_font_size(settings.get("font_size", 9)) / 9))
        super().__init__(parent, text=text, bg=colors["panel"],
                         fg=color or colors["muted"],
                         font=(clean_font_family(settings.get("font_family", "Segoe UI")), size, "bold"), **kwargs)

    def set(self, text: str, color: str, background: str | None = None) -> None:
        self.configure(text="● " + text,
                       fg=color, bg=background or self.colors["panel"])

    def set_colors(self, colors: dict) -> None:
        self.colors = colors
        self.configure(bg=colors["panel"])


class ScrollFrame(tk.Frame):
    """Scroll chỉ bắt MouseWheel khi con trỏ nằm trong list, không bind_all toàn app."""

    def __init__(self, parent, colors: dict, background: str | None = None):
        self.background = background or colors["bg"]
        super().__init__(parent, bg=self.background)
        self.colors = colors
        self.canvas = tk.Canvas(self, bg=self.background, highlightthickness=0,
                                confine=True, xscrollincrement=1)
        self.scrollbar = ttk.Scrollbar(self, orient="vertical", command=self.canvas.yview)
        self.interior = tk.Frame(self.canvas, bg=self.background)
        self._window = self.canvas.create_window((0, 0), window=self.interior, anchor="nw")
        self.canvas.configure(yscrollcommand=self.scrollbar.set)
        # Allocate the scrollbar first; otherwise an expanded canvas can squeeze
        # it out of the parcel when it is shown again after being auto-hidden.
        self.scrollbar.pack(side="right", fill="y")
        self.canvas.pack(side="left", fill="both", expand=True)
        self.interior.bind("<Configure>", self._update_scrollregion)
        self.canvas.bind("<Configure>", self._update_width)
        self._scrollbar_after = None
        self._wheel_bindings = []
        for sequence, callback in (
            ("<MouseWheel>", self._on_mousewheel),
            ("<Button-4>", self._on_linux_wheel),
            ("<Button-5>", self._on_linux_wheel),
        ):
            funcid = self.canvas.bind_all(sequence, callback, add="+")
            self._wheel_bindings.append((sequence, funcid))

    def _update_scrollregion(self, _event=None) -> None:
        self.canvas.configure(scrollregion=self.canvas.bbox("all"))
        self._schedule_scrollbar_update()

    def _update_width(self, event) -> None:
        self.canvas.itemconfigure(self._window, width=max(1, event.width - 2))
        self._schedule_scrollbar_update()

    def _schedule_scrollbar_update(self) -> None:
        if self._scrollbar_after is not None:
            try:
                self.after_cancel(self._scrollbar_after)
            except tk.TclError:
                pass
        self._scrollbar_after = self.after_idle(self._update_scrollbar_visibility)

    def _update_scrollbar_visibility(self) -> None:
        self._scrollbar_after = None
        try:
            if not self.winfo_exists() or self.canvas.winfo_height() <= 1:
                return
            bbox = self.canvas.bbox("all")
            content_h = bbox[3] - bbox[1] if bbox else self.interior.winfo_reqheight()
            canvas_h = self.canvas.winfo_height()
            mapped = bool(self.scrollbar.winfo_ismapped())
            # Hysteresis prevents show/hide oscillation when wrapping changes width.
            if content_h > canvas_h + 8 and not mapped:
                self.scrollbar.pack(side="right", fill="y", before=self.canvas)
            elif content_h < canvas_h - 8 and mapped:
                self.scrollbar.pack_forget()
        except tk.TclError:
            pass

    def _contains_pointer(self, event=None) -> bool:
        try:
            if not self.winfo_ismapped():
                return False
            if event is not None and hasattr(event, "x_root") and hasattr(event, "y_root"):
                x, y = event.x_root, event.y_root
            else:
                x, y = self.winfo_pointerx(), self.winfo_pointery()
            left, top = self.winfo_rootx(), self.winfo_rooty()
            return left <= x < left + self.winfo_width() and top <= y < top + self.winfo_height()
        except tk.TclError:
            return False

    def _on_mousewheel(self, event) -> None:
        if event.delta and self._contains_pointer(event):
            self.canvas.yview_scroll(-1 * (event.delta // 120 or (-1 if event.delta < 0 else 1)), "units")

    def _on_linux_wheel(self, event) -> None:
        if self._contains_pointer(event):
            self.canvas.yview_scroll(-1 if event.num == 4 else 1, "units")

    def destroy(self) -> None:
        # Gỡ đúng funcid của instance; không unbind_all làm hỏng scroll frame khác.
        if self._scrollbar_after is not None:
            try:
                self.after_cancel(self._scrollbar_after)
            except tk.TclError:
                pass
            self._scrollbar_after = None
        try:
            root = self._root()
            for sequence, funcid in getattr(self, "_wheel_bindings", []):
                root._unbind(("bind", "all", sequence), funcid)
        except (tk.TclError, AttributeError):
            pass
        self._wheel_bindings = []
        super().destroy()

    def set_colors(self, colors: dict) -> None:
        self.colors = colors
        self.configure(bg=self.background)
        self.canvas.configure(bg=self.background)
        self.interior.configure(bg=self.background)

    def scroll_top(self) -> None:
        self.canvas.yview_moveto(0)


class Dialog(tk.Toplevel):
    """Responsive dialog; workers must call app.post_event, never Tk directly."""

    def __init__(self, app, title: str, width: int = 520, height: int = 480,
                 scroll: bool = False):
        self.app = app
        self.colors = app.theme.colors
        self._dialog_title_source = title
        screen_w = max(1, app.winfo_screenwidth())
        screen_h = max(1, app.winfo_screenheight())
        width = max(1, min(width, screen_w - 32))
        height = max(1, min(height, screen_h - 72))
        self._dialog_size = (width, height)
        self.text_wrap = max(140, width - 60)
        self._wrapped_labels: list[tk.Label] = []
        super().__init__(app)
        self.title(title)
        self.geometry(f"{width}x{height}")
        self.minsize(min(420, width), min(320, height))
        self.resizable(True, True)
        self.configure(bg=self.colors["bg"], highlightthickness=1,
                       highlightbackground=self.colors["border"])
        self.transient(app)
        self.protocol("WM_DELETE_WINDOW", self.close)
        self.footer = tk.Frame(self, bg=self.colors["bg"])
        self.scroll = None
        if scroll:
            # Pack the fixed footer first so a short screen can never push it off.
            self.footer.pack(side="bottom", fill="x", padx=14, pady=(0, 12))
            self.scroll = ScrollFrame(self, self.colors)
            self.scroll.pack(fill="both", expand=True, padx=14, pady=(12, 8))
            self.body = tk.Frame(self.scroll.interior, bg=self.colors["bg"])
            self.body.pack(fill="x", expand=True)
        else:
            self.body = tk.Frame(self, bg=self.colors["bg"])
            self.body.pack(fill="both", expand=True, padx=14, pady=12)
        self.bind("<Configure>", self._on_configure)
        self._center(width, height)
        self.grab_set()

    def _center(self, width: int, height: int) -> None:
        self.update_idletasks()
        parent_x = self.app.winfo_rootx()
        parent_y = self.app.winfo_rooty()
        parent_w = self.app.winfo_width()
        parent_h = self.app.winfo_height()
        x = parent_x + max(0, (parent_w - width) // 2)
        y = parent_y + max(0, (parent_h - height) // 2)
        max_x = max(0, self.winfo_screenwidth() - width)
        max_y = max(0, self.winfo_screenheight() - height)
        x = min(max(0, x), max_x)
        y = min(max(0, y), max_y)
        self.geometry(f"{width}x{height}+{x}+{y}")

    def _on_configure(self, event) -> None:
        if event.widget is not self:
            return
        wrap = max(140, event.width - 60)
        if wrap == self.text_wrap:
            return
        self.text_wrap = wrap
        for label in self._wrapped_labels:
            try:
                if label.winfo_exists():
                    label.configure(wraplength=wrap)
            except tk.TclError:
                pass

    def track_wrap(self, label: tk.Label) -> tk.Label:
        self._wrapped_labels.append(label)
        label.configure(wraplength=self.text_wrap)
        return label

    def tr(self, text: str, **values) -> str:
        return self.app.tr(text, **values)

    def localize(self) -> None:
        self.title(self.tr(self._dialog_title_source))
        callback = getattr(self.app, "localize_tree", None)
        if callable(callback):
            callback(self)

    def header(self, title: str, subtitle: str = "") -> None:
        tk.Label(self.body, text=title, bg=self.colors["bg"], fg=self.colors["text"],
                 font=self.app.theme.font(14, True), anchor="w").pack(fill="x")
        if subtitle:
            label = tk.Label(self.body, text=subtitle, bg=self.colors["bg"], fg=self.colors["muted"],
                             font=self.app.theme.font(8), justify="left", anchor="w")
            self.track_wrap(label).pack(fill="x", pady=(3, 8))

    def label(self, text: str, muted: bool = False) -> tk.Label:
        label = tk.Label(self.body, text=text, bg=self.colors["bg"],
                         fg=self.colors["muted"] if muted else self.colors["text"],
                         font=self.app.theme.font(9), anchor="w", justify="left")
        return self.track_wrap(label)

    def entry(self, textvariable=None, show: str | None = None) -> ttk.Entry:
        return ttk.Entry(self.body, textvariable=textvariable, show=show or "",
                         font=self.app.theme.font(9))

    def button(self, parent, text: str, command: Callable, kind: str = "secondary", small: bool = False) -> ModernButton:
        return ModernButton(parent, text, command, self.colors, kind, small)

    def post(self, callback: Callable, *args) -> None:
        self.app.post_event(callback, *args)

    def exists(self) -> bool:
        try:
            return bool(self.winfo_exists())
        except tk.TclError:
            return False

    def close(self) -> None:
        try:
            self.grab_release()
        except tk.TclError:
            pass
        callback = getattr(self.app, "_dialog_closed", None)
        if callback is not None:
            callback(self)
        self.destroy()
