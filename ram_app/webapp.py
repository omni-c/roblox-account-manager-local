# A window that cannot be created must fall back, never crash the app.
# ruff: noqa: BLE001
"""The animated web window (WebView2 through pywebview).

The Python side is the trusted half: it owns DPAPI, Roblox calls and process
control. This module only starts the local bridge and hands its URL to a WebView
window. If pywebview or WebView2 is missing, ``run`` raises so the caller can keep
using the Tk window instead of dying on a blank screen.
"""
from __future__ import annotations

import sys
import threading

from .webui_server import start_server, window_url

WINDOW_TITLE = "Roblox Account Manager"
# WebView2 can take a few seconds on a cold, spinning-disk start. After this long
# without a single /api/state request the page is not running, and a quiet Tk
# window beats a blank one.
WATCHDOG_SECONDS = 20.0
WINDOW_SIZE = (1000, 640)
MIN_SIZE = (780, 500)


class WebWindowUnavailable(RuntimeError):
    """pywebview / WebView2 could not be used on this machine."""


def pywebview_available() -> bool:
    try:
        import webview  # noqa: F401
    except Exception:
        return False
    return True


class WebApp:
    """Owns the local bridge for the lifetime of the window."""

    def __init__(self, backend, title: str = WINDOW_TITLE,
                 watchdog_seconds: float = WATCHDOG_SECONDS) -> None:
        self.backend = backend
        self.title = title
        self.server, self.thread = start_server(backend)
        self.url = window_url(self.server)
        self.watchdog_seconds = watchdog_seconds
        self.fell_back = False
        self._window = None

    def shutdown(self) -> None:
        # A server that is already closed raises here; the window is gone either
        # way, so the only thing left to do is not crash on the way out.
        for step in (self.server.shutdown, self.server.server_close):
            try:
                step()
            except Exception as exc:
                print(f"Bridge shutdown: {exc}", file=sys.stderr)

    def watch_first_contact(self, window=None) -> bool:
        """Close the window when the page never calls the bridge.

        Returns True when the UI did reach the bridge (the normal case).
        """
        if self.server.wait_for_first_state(self.watchdog_seconds):
            return True
        self.fell_back = True
        target = window if window is not None else self._window
        # Called from a worker thread: pywebview marshals destroy() itself.
        try:
            if target is not None:
                target.destroy()
        except Exception as exc:
            print(f"Could not close the blank window: {exc}", file=sys.stderr)
        return False

    def run(self, debug: bool = False) -> int:
        try:
            import webview
        except Exception as exc:  # pragma: no cover - depends on the machine
            self.shutdown()
            raise WebWindowUnavailable(f"pywebview is not importable: {exc}") from exc
        try:
            self._window = webview.create_window(
                self.title,
                self.url,
                width=WINDOW_SIZE[0],
                height=WINDOW_SIZE[1],
                min_size=MIN_SIZE,
                background_color="#08090D",
                text_select=False,
            )
            watchdog = threading.Thread(
                target=self.watch_first_contact, name="ram-webui-watchdog", daemon=True,
            )
            watchdog.start()
            webview.start(debug=debug)  # blocks until the window closes
            return 0
        finally:
            self.shutdown()
            self._window = None


def run_web_app(backend, debug: bool = False, title: str = WINDOW_TITLE) -> int:
    app = WebApp(backend, title=title)
    return app.run(debug=debug)


def bridge_thread_name() -> str:
    """Exposed for tests: the server thread must be a daemon."""
    return "ram-webui"


def is_daemon(thread: threading.Thread) -> bool:
    return bool(thread.daemon)
