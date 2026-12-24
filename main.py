# UI entry-point boundaries intentionally contain and sanitize unexpected failures.
# ruff: noqa: BLE001
"""Entry point cho source và frozen Windows executable."""
from __future__ import annotations

import argparse

# http.client encodes URL hosts with the idna codec at runtime; import it
# statically so PyInstaller analysis bundles it into frozen builds.
import encodings.idna  # noqa: F401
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
    parser.add_argument("--self-check", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    if args.version:
        from ram_app.core import VERSION
        print(VERSION)
        return 0
    if args.self_check:
        from ram_app.core import transport_self_check
        ok, detail = transport_self_check()
        print(f"self-check: {detail}")
        if not ok:
            return 1
        # Tcl/Tk data must be bundled; a missing _tcl_data kills startup in
        # pyi_rth_tkinter before this code runs on broken builds, and this
        # probe catches interpreter-level Tcl failures on good ones.
        try:
            interp = tk.Tcl()
            interp.eval("set _ram_selfcheck 1")
            print("self-check: Tcl interpreter OK")
        except Exception as exc:
            print(f"self-check: Tcl interpreter FAILED: {exc}")
            return 1
        try:
            from PIL import Image
            Image.new("RGB", (1, 1))
            print("self-check: Pillow OK")
        except Exception as exc:
            print(f"self-check: Pillow FAILED: {exc}")
            return 1
        # The Singapore route bridge must be able to bind its loopback listener.
        try:
            from ram_app.network_route import bridge_self_check
            bridge_ok, bridge_detail = bridge_self_check()
            print(f"self-check: {bridge_detail}")
            if not bridge_ok:
                return 1
        except Exception as exc:
            print(f"self-check: SG bridge FAILED: {exc}")
            return 1
        print("self-check: all probes passed")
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
