# Process boundaries intentionally contain and sanitize unexpected failures.
# ruff: noqa: BLE001
"""Quản lý process WebView2 login tách biệt khỏi Tkinter mainloop."""
from __future__ import annotations

import json
import os
import secrets
import shutil
import subprocess
import sys
import time
from pathlib import Path

from .core import SimpleCrypto, normalize_cookie, redact_text, safe_exception
from .network_route import ROUTE_ENV_VAR, clean_proxy_url

# Biến môi trường đưa đường dẫn file trạng thái tải trang WebView2 cho helper
# (helper ghi "loading"/"loaded"/"stalled"; manager chỉ đọc token đầu tiên).
PAGE_STATE_ENV_VAR = "RAM_WEBVIEW_PAGE_STATE"
_PAGE_STATES = frozenset({"loading", "loaded", "stalled"})


class BrowserLoginManager:
    """Mở helper riêng; cookie trả về được DPAPI hoá, không xuất hiện trên argv/log."""

    def __init__(self, config_dir: Path, crypto: SimpleCrypto, timeout_seconds: int = 900):
        self.config_dir = Path(config_dir)
        self.crypto = crypto
        self.timeout_seconds = timeout_seconds
        self.process: subprocess.Popen | None = None
        self.result_path: Path | None = None
        self.profile_path: Path | None = None
        self.page_state_path: Path | None = None
        self.started_at = 0.0
        # Singapore upstream proxy URL (cleaned) or "" for a direct window.
        # Handed to the helper through the process environment only — never
        # argv, where any local process could read it from the command line.
        self.proxy_url = ""

    def set_proxy_url(self, proxy_url: str) -> None:
        self.proxy_url = clean_proxy_url(proxy_url)

    def sweep_stale_profiles(self) -> int:
        """Delete leftover ``webview-*`` login profiles from crashed sessions.

        Normal close already removes the profile, but a hard kill/crash can
        leave the WebView2 storage (including sign-in state) on disk in RAM's
        own folder. Called once at app startup, before any login can run.
        Returns how many profile directories were removed.
        """
        swept = 0
        try:
            candidates = list(self.config_dir.glob("webview-*"))
        except OSError:
            return 0
        for path in candidates:
            try:
                if not path.is_dir():
                    continue
                shutil.rmtree(path, ignore_errors=True)
                if not path.exists():
                    swept += 1
            except OSError:
                continue
        return swept

    @property
    def active(self) -> bool:
        return self.process is not None and self.process.poll() is None

    def _command(self, result_path: Path, profile_path: Path) -> list:
        if getattr(sys, "frozen", False):
            return [
                sys.executable, "--web-login-helper",
                "--result-path", str(result_path),
                "--profile-dir", str(profile_path),
            ]
        helper = Path(__file__).resolve().parent.parent / "web_login_helper.py"
        return [
            sys.executable, str(helper),
            "--result-path", str(result_path),
            "--profile-dir", str(profile_path),
        ]

    def start(self) -> None:
        if self.active:
            raise RuntimeError("The Web login window is already open.")
        self.cleanup_files()
        token = secrets.token_urlsafe(9)
        self.result_path = self.config_dir / f"web-login-{token}.json"
        self.profile_path = self.config_dir / f"webview-{token}"
        self.page_state_path = (
            self.config_dir / f"web-login-{token}.page-state.txt")
        self.started_at = time.monotonic()
        flags = 0x08000000 if sys.platform.startswith("win") else 0  # CREATE_NO_WINDOW
        env = dict(os.environ)
        if self.proxy_url:
            env[ROUTE_ENV_VAR] = self.proxy_url
        else:
            env.pop(ROUTE_ENV_VAR, None)
        env[PAGE_STATE_ENV_VAR] = str(self.page_state_path)
        try:
            self.process = subprocess.Popen(
                self._command(self.result_path, self.profile_path),
                cwd=str(self.config_dir),
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=flags,
            )
        except Exception as exc:
            self.process = None
            self.cleanup_files()
            raise RuntimeError(f"Could not start WebView2 login: {safe_exception(exc)}") from exc

    def _read_result(self) -> dict | None:
        if not self.result_path or not self.result_path.exists():
            return None
        path = self.result_path
        try:
            if path.stat().st_size > 65536:
                raise ValueError("Result file is too large")
            payload = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(payload, dict):
                raise ValueError("Invalid result")  # noqa: TRY004
            if payload.get("ok") is True:
                encrypted = payload.get("cookie_enc")
                # Không bao giờ tin field plaintext/unexpected từ file kết quả.
                if (not isinstance(encrypted, str) or not encrypted
                        or not encrypted.startswith("dpapi:")
                        or set(payload) != {"ok", "cookie_enc"}):
                    # Legacy plaintext/base64 is accepted only by AccountStore's
                    # explicit migration path, never across this process boundary.
                    raise ValueError("A successful result must contain only a valid DPAPI cookie")
                cookie = normalize_cookie(self.crypto.decrypt(encrypted))
                return {"ok": True, "cookie": cookie}
            return {
                "ok": False,
                "cancelled": payload.get("cancelled") is True,
                "error": redact_text(payload.get("error") or "Web login did not return a cookie.", 400),
            }
        except Exception as exc:
            return {"ok": False, "error": f"Could not read the WebView2 result: {safe_exception(exc)}"}
        finally:
            try:
                path.unlink()
            except OSError:
                pass

    def _reap_process(self) -> None:
        process, self.process = self.process, None
        if process is None:
            return
        try:
            if process.poll() is None:
                process.wait(timeout=4)
        except Exception:
            try:
                process.terminate()
                process.wait(timeout=2)
            except Exception:
                try:
                    process.kill()
                except Exception:  # noqa: S110
                    pass

    def page_state(self) -> str:
        """Trạng thái tải trang helper đang báo (loading/loaded/stalled, "" nếu chưa có)."""
        path = getattr(self, "page_state_path", None)
        if path is None:
            return ""
        try:
            text = path.read_text(encoding="utf-8", errors="ignore").strip()
        except OSError:
            return ""
        parts = text.split()
        if not parts:
            return ""
        return parts[0] if parts[0] in _PAGE_STATES else ""

    def poll(self) -> dict | None:
        """Gọi từ Tk main thread; trả result đúng một lần."""
        result = self._read_result()
        if result is not None:
            self._reap_process()
            self.cleanup_files()
            return result
        if self.process is None:
            return None
        if self.process.poll() is not None:
            self._reap_process()
            self.cleanup_files()
            return {"ok": False, "error": "WebView2 login closed before returning a cookie. Use the Cookie tab if needed."}
        if time.monotonic() - self.started_at > self.timeout_seconds:
            self.cancel()
            return {"ok": False, "error": "Login timed out. Please try again."}
        return None

    def _remove_profile(self) -> None:
        if not self.profile_path:
            return
        for attempt in range(5):
            try:
                shutil.rmtree(str(self.profile_path), ignore_errors=True)
                if not self.profile_path.exists():
                    break
            except OSError:
                pass
            time.sleep(0.1)

    def cleanup_files(self) -> None:
        if self.result_path:
            try:
                self.result_path.unlink()
            except OSError:
                pass
        if getattr(self, "page_state_path", None):
            try:
                self.page_state_path.unlink()
            except OSError:
                pass
        self._remove_profile()
        self.result_path = None
        self.profile_path = None
        self.page_state_path = None

    def cancel(self) -> None:
        process, self.process = self.process, None
        if process is not None and process.poll() is None:
            try:
                process.terminate()
                process.wait(timeout=3)
            except Exception:
                try:
                    process.kill()
                except Exception:  # noqa: S110
                    pass
        self.cleanup_files()
