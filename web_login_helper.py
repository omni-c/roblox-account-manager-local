# Helper/process boundaries intentionally contain and sanitize unexpected failures.
# ruff: noqa: BLE001
"""Process riêng cho Roblox WebView2 login.

Cookie được mã hoá DPAPI trước khi ghi result; profile tạm bị xoá.
Không in cookie ra stdout/log và không truyền cookie qua command line.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import threading
import time
from collections.abc import Iterable
from http.cookies import SimpleCookie
from pathlib import Path

from ram_app.core import (
    COOKIE_NAME,
    RobloxAPI,
    SimpleCrypto,
    _atomic_write_bytes,
    get_config_dir,
    normalize_cookie,
    redact_text,
    safe_exception,
    validate_latest_cookie,
    validation_covers_cookie,
)


def _inside_config(path: Path, prefix: str, suffix: str = "") -> bool:
    try:
        config = get_config_dir().resolve()
        resolved = path.resolve()
        return (
            resolved.parent == config
            and resolved.name.startswith(prefix)
            and (not suffix or resolved.suffix == suffix)
        )
    except Exception:
        return False


def _domain_allowed(domain: str) -> bool:
    domain = (domain or "").lower().lstrip(".")
    # pywebview 6.2.1 EdgeChromium expose Domain; fail closed nếu thiếu/khác Roblox.
    return domain == "roblox.com" or domain.endswith(".roblox.com")


def extract_roblosecurity(cookies: Iterable) -> str | None:
    """Hỗ trợ SimpleCookie của pywebview 6.x và dict/object ở phiên bản khác."""
    for jar in cookies:
        entries = []
        if isinstance(jar, SimpleCookie):
            entries = [(name, jar[name].value, jar[name]["domain"]) for name in jar]
        elif isinstance(jar, dict):
            if "name" in jar:
                entries = [(jar.get("name"), jar.get("value", ""), jar.get("domain", ""))]
            else:
                entries = [(name, value, "") for name, value in jar.items()]
        else:
            entries = [(
                getattr(jar, "name", ""),
                getattr(jar, "value", ""),
                getattr(jar, "domain", ""),
            )]
        for name, value, domain in entries:
            if name != COOKIE_NAME or not _domain_allowed(str(domain or "")):
                continue
            try:
                return normalize_cookie(str(value or ""))
            except Exception:  # noqa: S112
                continue
    return None


def capture_validated_cookie(window, stop: threading.Event, api=None,
                             poll_interval: float = 2.0, captured: list | None = None) -> str | None:
    """Keep WebView open until Roblox validates the exact captured credential.

    A premature/expired cookie is not a successful login and never closes the
    window. Failures back off exponentially to avoid hammering Roblox while the
    user completes password, CAPTCHA or 2FA. Real API results must carry exact
    ``validated_cookie`` provenance; legacy no-provenance fakes are not enough.
    """
    api = api or RobloxAPI(timeout=10.0, attempts=2)
    last_cookie = None
    failures = 0
    while not stop.is_set():
        try:
            cookie = extract_roblosecurity(window.get_cookies())
        except Exception:
            cookie = None
        if not cookie:
            last_cookie = None
            failures = 0
            stop.wait(max(0.0, poll_interval))
            continue
        if cookie != last_cookie:
            last_cookie = cookie
            failures = 0
        try:
            result = validate_latest_cookie(api, cookie)
            candidate = result.rotated_cookie or result.validated_cookie or cookie
            if (result.ok and result.validated_cookie
                    and validation_covers_cookie(result, candidate)):
                candidate = normalize_cookie(candidate)
                # Append before destroy: webview.start() may return immediately,
                # and run() must not race the monitor and miss the capture.
                if captured is not None:
                    captured.append(candidate)
                try:
                    window.destroy()
                except Exception:  # noqa: S110
                    # The capture is already committed; destruction is best-effort.
                    pass
                stop.set()
                return candidate
        except Exception:  # noqa: S110
            # Validation errors use the same bounded backoff as inconclusive results.
            pass
        failures += 1
        exponent = min(max(0, failures - 1), 4)
        delay = min(30.0, max(0.0, poll_interval) * (2 ** exponent))
        stop.wait(delay)
    return None


def _write_result(path: Path, payload: dict) -> None:
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    _atomic_write_bytes(path, data)


def _remove_profile(path: Path) -> None:
    for _ in range(8):
        try:
            shutil.rmtree(str(path), ignore_errors=True)
            if not path.exists():
                return
        except OSError:
            pass
        time.sleep(0.15)


def run(result_path: Path, profile_path: Path) -> int:
    if not _inside_config(result_path, "web-login-", ".json"):
        raise ValueError("The result path is outside the app safe directory.")
    if not _inside_config(profile_path, "webview-"):
        raise ValueError("The profile path is outside the app safe directory.")

    crypto = SimpleCrypto()
    captured = []
    stop = threading.Event()
    profile_path.mkdir(parents=True, exist_ok=False)
    try:
        # Wheel pywebview 6.2.1 đóng gói WebView2 assemblies cho .NET Framework.
        # Phải chọn netfx TRƯỚC khi import clr/webview; Windows 10/11 thường có sẵn 4.8.
        os.environ["PYTHONNET_RUNTIME"] = "netfx"
        import clr  # noqa: F401
        import webview

        window = webview.create_window(
            "Roblox Login - Roblox Account Manager",
            "https://www.roblox.com/login",
            width=520,
            height=720,
            min_size=(380, 500),
            background_color="#0B1220",
        )

        def monitor() -> None:
            cookie = capture_validated_cookie(window, stop, captured=captured)
            if cookie:
                # Best-effort second destroy if the first call raced navigation.
                try:
                    window.destroy()
                except Exception:  # noqa: S110
                    pass

        threading.Thread(target=monitor, name="roblox-cookie-monitor", daemon=True).start()
        try:
            webview.start(
                gui="edgechromium",
                private_mode=True,
                storage_path=str(profile_path),
                debug=False,
            )
        finally:
            stop.set()

        if captured:
            _write_result(result_path, {"ok": True, "cookie_enc": crypto.encrypt(captured[0])})
        else:
            _write_result(result_path, {
                "ok": False,
                "cancelled": True,
                "error": "The login window was closed before a cookie was captured.",
            })
        return 0
    except Exception as exc:
        message = safe_exception(exc)
        if "runtime" in message.lower() or "clr" in message.lower() or "dotnet" in message.lower():
            message += ". .NET Framework 4.7.2+ and Microsoft Edge WebView2 Runtime are required."
        try:
            _write_result(result_path, {"ok": False, "error": redact_text(message, 400)})
            return 0
        except Exception:
            return 2
    finally:
        stop.set()
        _remove_profile(profile_path)


def main(argv: list | None = None) -> int:
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--result-path", required=True)
    parser.add_argument("--profile-dir", required=True)
    args = parser.parse_args(argv)
    try:
        return run(Path(args.result_path), Path(args.profile_dir))
    except Exception:
        # Không in stack trace vì process được chạy với stdout/stderr DEVNULL.
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
