# UI entry-point boundaries intentionally contain and sanitize unexpected failures.
# ruff: noqa: BLE001
"""Entry point cho source và frozen Windows executable."""
from __future__ import annotations

import argparse
import sys
import tkinter as tk
from tkinter import messagebox

APP_MUTEX_NAME = "{93b3858f-3dac-4dc0-99cb-0476efc5adce}"


def _show_error(message: str) -> None:
    try:
        root = tk.Tk()
        root.withdraw()
        messagebox.showerror("Roblox Account Manager", message, parent=root)
        root.destroy()
    except Exception:
        if not getattr(sys, "frozen", False):
            print(message, file=sys.stderr)


def _run_web_window(allow_insecure: bool, forced: bool) -> int | None:
    """Try the animated window. Returns None to let the Tk window start."""
    try:
        from ram_app.core import (
            AccountStore,
            RobloxAPI,
            RobloxLauncher,
            SimpleCrypto,
            get_config_dir,
        )
        from ram_app.webapp import WebApp, WebWindowUnavailable, pywebview_available
        from ram_app.webbridge import WebBackend
    except Exception as exc:
        print(f"Web window unavailable ({exc}); using the classic window", file=sys.stderr)
        return None
    if not pywebview_available():
        if forced:
            _show_error(
                "The animated window needs pywebview and the Microsoft Edge WebView2 "
                "runtime. Install them, or start with --ui tk.",
            )
            return 1
        return None
    try:
        config_dir = get_config_dir()
        crypto = SimpleCrypto(allow_insecure_dev=allow_insecure)
        store = AccountStore(config_dir, crypto)
        backend = WebBackend(store, crypto, api=RobloxAPI(), launcher=RobloxLauncher())
        app = WebApp(backend)
        status = app.run()
        if app.fell_back:
            print("The animated window never reached its bridge; opening the classic window",
                  file=sys.stderr)
            return None
        return status
    except WebWindowUnavailable as exc:
        print(f"Web window unavailable ({exc}); using the classic window", file=sys.stderr)
        if forced:
            _show_error(f"Could not open the animated window:\n{exc}")
            return 1
        return None
    except Exception as exc:
        from ram_app.core import safe_exception
        print(f"Web window failed ({safe_exception(exc)}); using the classic window", file=sys.stderr)
        if forced:
            _show_error(f"Could not open the animated window:\n{safe_exception(exc)}")
            return 1
        return None


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    # Dispatch phải xảy ra trước singleton/UI/pywebview. Helper là process riêng vì
    # pywebview.start() blocking và bắt buộc chạy trên main thread của process đó.
    if argv and argv[0] == "--web-login-helper":
        from web_login_helper import main as helper_main
        return helper_main(argv[1:])

    parser = argparse.ArgumentParser(description="Roblox Account Manager")
    parser.add_argument("--allow-insecure-dev", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--version", action="store_true")
    # A windowed (no-console) build may have no usable stdout, so release
    # verification can ask the binary to write its version to a file instead.
    parser.add_argument("--version-out", metavar="PATH", help=argparse.SUPPRESS)
    parser.add_argument(
        "--ui", choices=("auto", "web", "tk"), default="auto",
        help="Window to open: 'web' is the animated WebView2 window (falls back to "
             "'tk' when pywebview or WebView2 is missing), 'tk' forces the classic one.",
    )
    args = parser.parse_args(argv)
    if args.version:
        from ram_app.core import VERSION
        print(VERSION)
        if args.version_out:
            try:
                with open(args.version_out, "w", encoding="utf-8") as handle:
                    handle.write(VERSION + "\n")
            except OSError as exc:
                print(f"Could not write {args.version_out}: {exc}", file=sys.stderr)
                return 1
        return 0

    # Không bao giờ cho phép fallback plaintext trong frozen build.
    allow_insecure = bool(args.allow_insecure_dev and not getattr(sys, "frozen", False))
    instance = None
    if sys.platform.startswith("win"):
        from ram_app.core import NamedMutex
        instance = NamedMutex(APP_MUTEX_NAME, "Roblox Account Manager is already running!")
        if not instance.enable():
            _show_error(instance.last_error)
            return 0

    if args.ui in {"auto", "web"}:
        status = _run_web_window(allow_insecure, forced=args.ui == "web")
        if status is not None:
            if instance is not None:
                instance.disable()
            return status

    try:
        from ram_app.ui import App
        app = App(allow_insecure_dev=allow_insecure)
        app.mainloop()
        return 0
    except tk.TclError as exc:
        _show_error(f"Could not start the interface:\n{exc}")
        return 1
    except Exception as exc:
        from ram_app.core import safe_exception
        _show_error(f"Could not start the application:\n{safe_exception(exc)}")
        return 1
    finally:
        if instance is not None:
            instance.disable()


if __name__ == "__main__":
    raise SystemExit(main())
