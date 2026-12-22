"""The "Introducing RAM" welcome card.

This is the v1.4.0 art direction as a single surface: a deep navy/royal-blue
backdrop with soft folded petals, and one light glass card carrying the ribbon
mark, a short introduction, one dark pill (primary), one white pill
(secondary), a letter-spaced micro link and a close glyph.

It is plain Tk: the glass card is a canvas-painted rounded surface with a
layered shadow, and the petals are dithered ovals, because Tk has no blur and no
alpha compositing.
"""
from __future__ import annotations

import tkinter as tk

from .ui_kit import (
    SAM_BACKDROP,
    SAM_CARD,
    SAM_INK,
    GlassCard,
    PillButton,
    draw_caps_link,
    draw_logo_mark,
    paint_backdrop,
)

WINDOW_WIDTH = 780
WINDOW_HEIGHT = 540
CARD_WIDTH = 424
CARD_HEIGHT = 470


class WelcomeOverlay(tk.Toplevel):
    """Frameless welcome card, centred on the main window.

    ``on_start`` / ``on_signin`` / ``on_repo`` / ``on_close`` are called as the
    user interacts; the overlay closes itself before forwarding, so a callback
    can safely open another window.
    """

    def __init__(self, master, colors: dict | None = None, translator=None,
                 on_start=None, on_signin=None, on_repo=None, on_close=None,
                 **kwargs):
        super().__init__(master, **kwargs)
        self.colors = dict(colors or {})
        self.translator = translator
        self._on_start = on_start
        self._on_signin = on_signin
        self._on_repo = on_repo
        self._on_close = on_close
        self._closed = False
        self._dragging = {"x": 0, "y": 0}

        self.overrideredirect(True)
        self.configure(bg=SAM_BACKDROP[0])
        try:
            self.transient(master)
        except tk.TclError:
            pass
        self._centre(master)
        self.backdrop = tk.Canvas(
            self, width=WINDOW_WIDTH, height=WINDOW_HEIGHT,
            highlightthickness=0, bd=0, bg=SAM_BACKDROP[0],
        )
        self.backdrop.pack(fill="both", expand=True)
        self.backdrop.bind("<Configure>", lambda _event: self._paint())
        self.bind("<Escape>", lambda _event: self.close())
        self.backdrop.bind("<Button-1>", self._drag_start)
        self.backdrop.bind("<B1-Motion>", self._drag_move)

        self.card = GlassCard(
            self.backdrop, radius=30, pad=24,
            width=CARD_WIDTH, height=CARD_HEIGHT,
        )
        self._build_card(self.card.body)
        self._paint()
        self.after(60, self._focus_self)

    # -- geometry -------------------------------------------------------
    def _centre(self, master) -> None:
        self.update_idletasks()
        try:
            root_x = master.winfo_rootx()
            root_y = master.winfo_rooty()
            root_w = master.winfo_width()
            root_h = master.winfo_height()
        except tk.TclError:
            root_x = root_y = 0
            root_w = root_h = 0
        x = root_x + max(0, (root_w - WINDOW_WIDTH) // 2)
        y = root_y + max(0, (root_h - WINDOW_HEIGHT) // 2)
        self.geometry(f"{WINDOW_WIDTH}x{WINDOW_HEIGHT}+{x}+{y}")

    def _focus_self(self) -> None:
        try:
            self.lift()
            self.focus_force()
            self.start_button.focus_set()
        except tk.TclError:
            pass

    # -- chrome ---------------------------------------------------------
    def _paint(self) -> None:
        canvas = self.backdrop
        canvas.delete("all")
        width = max(2, canvas.winfo_width())
        height = max(2, canvas.winfo_height())
        paint_backdrop(canvas, width, height)
        canvas.create_window(
            width / 2, height / 2, anchor="center", window=self.card,
        )

    def _drag_start(self, event) -> None:
        self._dragging = {"x": event.x_root - self.winfo_x(), "y": event.y_root - self.winfo_y()}

    def _drag_move(self, event) -> None:
        x = event.x_root - self._dragging["x"]
        y = event.y_root - self._dragging["y"]
        self.geometry(f"+{x}+{y}")

    def tr(self, text: str) -> str:
        if self.translator is None:
            return text
        try:
            return self.translator.tr(text)
        except Exception:  # noqa: BLE001 - a broken catalog must not block the card
            return text

    # -- content --------------------------------------------------------
    def _build_card(self, body) -> None:
        close = tk.Label(
            body, text="✕", bg=SAM_CARD, fg="#7C88AC",
            font=("Segoe UI", 10), cursor="hand2",
        )
        close.place(relx=1.0, x=6, y=-8, anchor="ne")
        close.bind("<Button-1>", lambda _event: self.close())
        self.close_label = close

        mark = tk.Canvas(body, width=210, height=76, bg=SAM_CARD, highlightthickness=0, bd=0)
        mark.pack(pady=(6, 2))
        draw_logo_mark(mark, 105, 38, 66)
        self.mark_canvas = mark

        self.title_label = tk.Label(
            body, text=self.tr("Introducing RAM"), bg=SAM_CARD, fg=SAM_INK,
            font=("Segoe UI", 17, "bold"),
        )
        self.title_label.pack(pady=(6, 4))
        self.intro_label = tk.Label(
            body,
            text=self.tr(
                "One window for every Roblox account on this PC. Check sessions, "
                "sign in again without losing your alias, and launch the game "
                "while one fixed network keeps your cookies alive."
            ),
            bg=SAM_CARD, fg="#4A5578", font=("Segoe UI", 9),
            wraplength=300, justify="center",
        )
        self.intro_label.pack(pady=(0, 14), padx=6)

        self.start_button = PillButton(
            body, self.tr("Get started"), self._start, self.colors, "ink",
            background=SAM_CARD, width=300, caps=True,
        )
        self.start_button.pack(pady=(0, 8))

        self.signin_button = PillButton(
            body, self.tr("Sign in"), self._signin, self.colors, "glass",
            background=SAM_CARD, width=300, caps=True,
        )
        self.signin_button.pack(pady=(0, 10))

        self.link_canvas = tk.Canvas(
            body, width=300, height=22, bg=SAM_CARD, highlightthickness=0, bd=0,
        )
        self.link_canvas.pack(side="bottom", pady=(0, 2))
        self.link_item = draw_caps_link(
            self.link_canvas, 150, 11, self.tr("Visit the repo"), self._repo,
            colour=SAM_INK,
        )

    # -- actions --------------------------------------------------------
    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        callback = self._on_close
        try:
            self.destroy()
        finally:
            if callable(callback):
                callback()

    def _start(self) -> None:
        callback = self._on_start
        self.close()
        if callable(callback):
            callback()

    def _signin(self) -> None:
        callback = self._on_signin
        self.close()
        if callable(callback):
            callback()

    def _repo(self) -> None:
        callback = self._on_repo
        if callable(callback):
            callback()
