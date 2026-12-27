# Parser/storage/network boundaries intentionally contain and sanitize failures.
# ruff: noqa: BLE001
"""Core an toàn cho Roblox Account Manager.

Tham chiếu hành vi (GPL-3.0):
- ic3w0lf22/Roblox-Account-Manager @ c2b13d146d5db609d499870145e8d2dff2506581
- niccsprojects/Roblox-Account-Manager @ 3230dfc3de662e600340f3b21705dc364e30400c

Module này không chứa code C#/Rust của hai dự án; đây là implementation Python
độc lập theo các giao thức và quy tắc retry đã đối chiếu. Xem CORE_NOTES.md.
"""
from __future__ import annotations

import base64
import codecs
import ctypes
import email.utils
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Iterable
from ctypes import wintypes
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path

from .customization import (
    clean_animation_speed,
    clean_button_padding,
    clean_button_style,
    clean_color,
    clean_color_overrides,
    clean_font_family,
    clean_font_size,
    clean_theme_name,
)
from .network_route import clean_proxy_url, ensure_bridge

APP_NAME = "RobloxAccountManager"
APP_TITLE = "Roblox Account Manager"
VERSION = "1.4.0"
COOKIE_NAME = ".ROBLOSECURITY"
IDENTITY_URL = "https://users.roblox.com/v1/users/authenticated"
LEGACY_VALIDATION_URL = "https://www.roblox.com/my/account/json"
CLIENT_ASSERTION_URL = "https://auth.roblox.com/v1/client-assertion"
AUTH_TICKET_URL = "https://auth.roblox.com/v1/authentication-ticket"
ROTATION_REFRESH_URL = "https://auth.roblox.com/v1/session/refresh"
REFRESH_SESSION_URL = "https://auth.roblox.com/v2/session/refresh"
REFERER_URL = "https://www.roblox.com/"
# Credentials are never sent to the legacy assetgame host or arbitrary
# roblox.com subdomains. Anonymous image/CDN downloads use extra_hosts below.
_CREDENTIAL_HOSTS = frozenset({
    "roblox.com", "www.roblox.com", "auth.roblox.com", "users.roblox.com",
    "thumbnails.roblox.com",
})
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"
)
MAX_BODY_BYTES = 2_000_000
MAX_AVATAR_BYTES = 3_000_000

BUILTIN_THEMES = frozenset({"midnight", "catppuccin", "light", "forest", "sunset"})
LANGUAGE_CODES = frozenset({"en", "vi", "ja", "ko", "zh"})

DEFAULT_SETTINGS = {
    "roblox_exe": "",
    "launch_delay": 2.0,
    "auto_refresh": "ask",  # ask | always | never
    "multi_instance": False,
    "apply_773_fix": False,
    "launch_mode": "auto",  # auto | protocol | direct
    "check_on_startup": False,
    # Public builds are opt-in: /v1 refresh can replace a browser session.
    "session_maintenance": False,
    # Singapore exit route (user-supplied proxy only; RAM owns no SG server).
    # When enabled, WebView login + every RobloxAPI request go through the
    # local bridge to this proxy. The Roblox game client is unaffected.
    "sg_route_enabled": False,
    "sg_proxy_url": "",
    # custom: use sg_proxy_url. auto: built-in discovery of the fastest live
    # Singapore proxy from public lists, refreshed in the background.
    "sg_route_mode": "custom",
    # Discord webhook alerts (opt-in; the URL stays inside the local vault,
    # and only event titles + account names are ever sent).
    "webhook": "",
    "webhook_enabled": False,
    "theme": "midnight",
    "sidebar_visible": True,
    "animations": True,
    "language": "en",
    "font_family": "Segoe UI",
    "font_size": 9,
    "button_style": "flat",  # flat | outlined
    "button_padding": 5,
    "animation_speed": 1.0,
    "accent_color": "",
    "theme_overrides": {},
    "logo_png": "",
    "header_png": "",
    # Window management / anti-AFK / performance (Roblox-MultiHub-inspired).
    # Everything here defaults OFF except the safe parts: normal CPU priority,
    # used-monitor detection, borderless-restore bookkeeping off, anti-AFK off,
    # graphics preset untouched (default), no relaunch watcher.
    "window_layout_mode": "auto",
    "window_cols": 0,
    "window_rows": 0,
    "window_fixed_w": 800,
    "window_fixed_h": 600,
    "window_gap": 0,
    "window_margin": 0,
    "window_scale": 100,
    "window_stretch_last": True,
    "window_borderless": False,
    "window_always_on_top": False,
    "window_use_work_area": True,
    "window_label_titles": False,
    "window_monitor": "",
    "window_sort_mode": "manual",
    "window_min_w": 0,
    "window_min_h": 0,
    "anti_afk_enabled": False,
    "anti_afk_interval": 12,
    "anti_afk_action": "nudge",
    "auto_relaunch": False,
    "relaunch_max": 3,
    "relaunch_cooldown_min": 10,
    "cpu_priority": "normal",
    "fps_cap": 0,
    "fps_cap_written": False,
    "volume_percent": -1,
    "volume_written": False,
    "gfx_preset": "default",
    "gfx_managed_keys": [],
}

# --- Risky-settings audit (v1.3.9) -------------------------------------------
# These options are all OFF/normal by default. If a saved settings.json turns
# them ON (for example by following an old tutorial), startup and every
# settings save log a plain-language risk warning, and "Apply safe settings"
# turns them back off in one click. The Singapore route is deliberately NOT
# touched: on blocked networks (Vietnam) there is no usable bare-IP path, so
# the custom-proxy finding is informational guidance about shared exits.

RISKY_FINDING_CODES = (
    "multi_instance",
    "anti_afk_enabled",
    "input_mirror_enabled",
    "apply_773_fix",
    "cpu_priority_raised",
    "sg_custom_proxy",
)


def risky_settings_findings(settings: dict | None) -> list[str]:
    """Return risk codes for dangerous options currently enabled, in order."""
    values = settings or {}
    findings: list[str] = []
    if values.get("multi_instance"):
        findings.append("multi_instance")
    if values.get("anti_afk_enabled"):
        findings.append("anti_afk_enabled")
    if values.get("input_mirror_enabled"):
        findings.append("input_mirror_enabled")
    if values.get("apply_773_fix"):
        findings.append("apply_773_fix")
    if str(values.get("cpu_priority") or "normal") in {"above_normal", "high"}:
        findings.append("cpu_priority_raised")
    if (
        values.get("sg_route_enabled")
        and str(values.get("sg_route_mode") or "custom") == "custom"
        and str(values.get("sg_proxy_url") or "").strip()
    ):
        findings.append("sg_custom_proxy")
    return findings


def apply_safe_settings(settings: dict | None) -> dict:
    """Return a copy with every risky option OFF/normal (SG route kept)."""
    safe = dict(settings or {})
    safe["multi_instance"] = False
    safe["anti_afk_enabled"] = False
    safe["input_mirror_enabled"] = False
    safe["apply_773_fix"] = False
    safe["cpu_priority"] = "normal"
    return safe


class CoreError(Exception):
    """Lỗi dự kiến, thông điệp an toàn để hiển thị cho người dùng."""


class CookieError(CoreError):
    pass


class SecurityError(CoreError):
    pass


class StorageError(CoreError):
    pass


class LaunchError(CoreError):
    pass


def utc_now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def get_config_dir() -> Path:
    if sys.platform.startswith("win"):
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        path = Path(base) / APP_NAME
    else:
        path = Path.home() / f".{APP_NAME.lower()}"
    path.mkdir(parents=True, exist_ok=True)
    return path


def redact_text(value: object, limit: int = 600) -> str:
    """Redact credentials in named contexts and known opaque formats.

    Roblox can change the cookie format without notice, so named cookie fields
    are redacted regardless of value shape. Arbitrary future formats in free
    prose cannot be identified reliably; only known opaque forms are covered
    there. This avoids both plaintext leaks in structured diagnostics and
    indiscriminate redaction of ordinary prose.
    """
    text = "" if value is None else str(value)
    cookie_key = r"(?:cookie|cookie_enc|cookie_meta_enc|\.ROBLOSECURITY)"
    patterns = [
        (r"_\|WARNING:[^\s;\"'<>]+", "<redacted-cookie>"),
        # Quoted JSON/header values may contain spaces and escaped quotes.
        (rf"(?i)({cookie_key}[\"']?\s*[:=]\s*\")((?:\\.|[^\"\\])*)(\")",
         r"\1<redacted-cookie>\3"),
        (rf"(?i)({cookie_key}[\"']?\s*[:=]\s*')((?:\\.|[^'\\])*)(')",
         r"\1<redacted-cookie>\3"),
        (r"(?i)(clientAssertion[\"']?\s*[:=]\s*\")((?:\\.|[^\"\\])*)(\")", r"\1<redacted>\3"),
        (r"(?i)(clientAssertion[\"']?\s*[:=]\s*')((?:\\.|[^'\\])*)(')", r"\1<redacted>\3"),
        (r"(?i)(\.ROBLOSECURITY\s*[:=]\s*)([^\s,;\"'<>}]+)",
         r"\1<redacted-cookie>"),
        # Unquoted names include Cookie/Set-Cookie headers and cookie=... .
        # Do not consume the .ROBLOSECURITY name before its own pattern runs.
        ((r"(?i)(\b(?:cookie|cookie_enc|cookie_meta_enc)\s*[:=]\s*)"
          r"(?!\.ROBLOSECURITY\b)([^\s,;\"'<>}]+)"),
         r"\1<redacted-cookie>"),
        (r"(?i)(rbx-authentication-ticket|x-csrf-token)(\s*[:=]\s*)([^\s,;\"'<>]+)", r"\1\2<redacted>"),
        (r"(?i)(gameinfo:)([^+\s]+)", r"\1<redacted-ticket>"),
        (r"(?i)(placelauncherurl:)([^+\s]+)", r"\1<redacted-url>"),
        (r"(?i)(--app\s+-t\s+)([^\s\"']+)", r"\1<redacted-ticket>"),
        (r"(?i)(authorization\s*[:=]\s*)([^\s,;\"'<>]+)", r"\1<redacted>"),
        (r"(?i)(clientAssertion[\"']?\s*[:=]\s*[\"']?)([^\s,;\"'<>}]+)", r"\1<redacted>"),
    ]
    for pattern, replacement in patterns:
        text = re.sub(pattern, replacement, text)
    # Keep the known prefix in the same match; an optional prefix can otherwise
    # be skipped by the regex engine and leaked before the replacement.
    text = re.sub(
        r"(?i)(?<![A-Za-z0-9_])(?:GgIQAQ\.[A-F0-9]{40,}|[A-F0-9]{40,})(?![A-Za-z0-9_])",
        "<redacted-cookie>",
        text,
    )
    return text[:limit]


def safe_exception(exc: object) -> str:
    return redact_text(exc, 500) or exc.__class__.__name__


# ---------------------------------------------------------------------------
# Cookie và account model (tương thích accounts.json của bản 2.x)
# ---------------------------------------------------------------------------

def normalize_cookie(raw: str) -> str:
    """Chuẩn hoá đúng một cookie; không âm thầm nối nhiều dòng thành cookie giả."""
    if raw is None:
        raise CookieError("Cookie is empty.")
    value = str(raw).strip().strip('"').strip("'").strip()
    if not value:
        raise CookieError("Cookie is empty.")
    lines = [line.strip() for line in value.replace("\r", "").split("\n") if line.strip()]
    if len(lines) != 1:
        raise CookieError("Enter one cookie at a time. Use Import to add multiple cookies.")
    value = lines[0]
    match = re.search(r"(?i)\.ROBLOSECURITY=([^\s;]+)", value)
    if match:
        value = match.group(1)
    elif value.lower().startswith("cookie:"):
        raise CookieError("The Cookie header does not contain .ROBLOSECURITY.")
    value = value.strip()
    if any(ch.isspace() or ch == ";" for ch in value):
        raise CookieError("The cookie contains whitespace or ';'. Copy only the Value.")
    if not 40 <= len(value) <= 4096:
        raise CookieError("Invalid cookie length (40–4096 characters required).")
    if any(ord(ch) < 33 or ord(ch) > 126 for ch in value):
        raise CookieError("The cookie contains invalid characters.")
    return value


def is_probably_cookie(raw: str) -> bool:
    try:
        normalize_cookie(raw)
        return True
    except CookieError:
        return False

class VaultBackupError(RuntimeError):
    """DPAPI vault backup cannot be exported or imported safely."""


def build_vault_backup(crypto: SimpleCrypto, accounts: list[dict]) -> dict:
    """Encrypted backup payload (this-PC DPAPI) for export via the UI."""
    if not getattr(crypto, "use_dpapi", False):
        raise VaultBackupError("DPAPI is unavailable on this machine; backup refused.")
    payload = {"format": "ram-vault-backup", "version": 1, "accounts": accounts}
    # SimpleCrypto.encrypt works on str and already returns a "dpapi:..." blob.
    blob = crypto.encrypt(json.dumps(payload, ensure_ascii=False))
    return {"format": "ram-vault-backup", "version": 1, "data": blob}


def read_vault_backup(crypto: SimpleCrypto, payload_obj: object) -> list[dict]:
    """Decode a backup made by :func:`build_vault_backup` (same PC only)."""
    if not isinstance(payload_obj, dict) or payload_obj.get("format") != "ram-vault-backup":
        raise VaultBackupError("Not a RAM vault backup file.")
    blob = payload_obj.get("data")
    if not isinstance(blob, str) or not blob:
        raise VaultBackupError("Backup data is missing.")
    try:
        payload = json.loads(crypto.decrypt(blob))
    except Exception as exc:
        raise VaultBackupError("Backup cannot be decrypted on this PC (DPAPI).") from exc
    if not isinstance(payload, dict) or not isinstance(payload.get("accounts"), list):
        raise VaultBackupError("Backup content is malformed.")
    return [a for a in payload["accounts"] if isinstance(a, dict)]


def merge_backup_accounts(store: list[dict], imported: list[dict]) -> int:
    """Merge imported accounts into the store list in place; returns added count.

    Skips usernames already present (case-insensitive); never overwrites an
    existing cookie silently.
    """
    def identities(acc: dict) -> set[str]:
        keys = set()
        name = (acc.get("username") or "").strip().lower()
        if name:
            keys.add(f"u:{name}")
        uid = acc.get("user_id")
        if uid not in (None, ""):
            keys.add(f"uid:{uid}")
        acc_id = str(acc.get("id") or "")
        if acc_id:
            keys.add(f"id:{acc_id}")
        return keys

    existing: set[str] = set()
    for acc in store:
        existing.update(identities(acc))
    added = 0
    for account in imported:
        keys = identities(account)
        if not keys or keys & existing:
            continue
        store.append(account)
        existing.update(keys)
        added += 1
    return added



def _as_bool(value: object, default: bool = False) -> bool:
    """JSON/user-editable settings must not turn the string 'false' into True."""
    if isinstance(value, bool):
        return value
    if value in (0, 1):
        return bool(value)
    if isinstance(value, str):
        normalized = value.strip().lower()
        if normalized in {"true", "1", "yes", "on"}:
            return True
        if normalized in {"false", "0", "no", "off", ""}:
            return False
    return default


def canonical_user(raw: dict) -> dict:
    """Chuẩn hoá UserId/UserId PascalCase và id/name camelCase của Roblox."""
    if not isinstance(raw, dict):
        raise ValueError("Account info is not an object")  # noqa: TRY004
    user_id = raw.get("id", raw.get("UserId", raw.get("user_id")))
    name = raw.get("name", raw.get("Name", raw.get("username", "")))
    display_name = raw.get("displayName", raw.get("DisplayName", raw.get("display_name", "")))
    try:
        user_id = int(user_id)
    except (TypeError, ValueError) as exc:
        raise ValueError("Account info has no valid user id") from exc
    if user_id <= 0 or not str(name).strip():
        raise ValueError("Account info is incomplete")
    return {
        "id": user_id,
        "name": str(name),
        "displayName": str(display_name or name),
        "email": raw.get("UserEmail", raw.get("email")),
        "raw": raw,
    }


def generate_tracker_id() -> str:
    # Định dạng số giống BrowserTrackerID của RAM, nhưng dùng CSPRNG.
    return f"{secrets.randbelow(75000) + 100000}{secrets.randbelow(800000) + 100000}"


def validate_tracker_id(value: str) -> str:
    tracker = (value or "").strip()
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", tracker):
        raise LaunchError("The browser tracker ID contains invalid characters.")
    return tracker


def normalize_account(raw: dict) -> dict:
    if not isinstance(raw, dict):
        raise ValueError("Account entry is not an object")  # noqa: TRY004
    acc = dict(raw)
    acc["id"] = str(acc.get("id") or secrets.token_hex(8))
    acc["label"] = str(acc.get("label") or "")[:80]
    acc["cookie_enc"] = str(acc.get("cookie_enc") or "")
    acc["cookie_meta_enc"] = str(acc.get("cookie_meta_enc") or "")[:16384]
    try:
        uid = acc.get("user_id")
        acc["user_id"] = int(uid) if uid not in (None, "") else None
    except (TypeError, ValueError):
        acc["user_id"] = None
    acc["username"] = str(acc.get("username") or "")[:120]
    acc["display_name"] = str(acc.get("display_name") or "")[:120]
    acc["status"] = str(acc.get("status") or "unknown")
    if acc["status"] not in {"valid", "expired", "unknown", "checking"}:
        acc["status"] = "unknown"
    acc["last_check"] = str(acc.get("last_check") or "")
    acc["last_error"] = str(acc.get("last_error") or "")[:500]
    acc["selected"] = _as_bool(acc.get("selected", False), False)
    tracker = str(acc.get("browser_tracker_id") or "").strip()
    try:
        acc["browser_tracker_id"] = validate_tracker_id(tracker) if tracker else generate_tracker_id()
    except LaunchError:
        acc["browser_tracker_id"] = generate_tracker_id()
    acc["alias"] = str(acc.get("alias") or "")[:80]
    acc["description"] = str(acc.get("description") or "")[:500]
    # Main-account protection (learned from RoALT): at most one main; bulk
    # select-all must never sweep it in by accident.
    acc["is_main"] = _as_bool(acc.get("is_main", False), False)
    acc["added_at"] = str(acc.get("added_at") or "")[:40]
    acc["last_launch"] = str(acc.get("last_launch") or "")[:40]
    return acc


def new_account(label: str, cookie_enc: str, user: dict | None = None) -> dict:
    user = user or {}
    return normalize_account({
        "id": secrets.token_hex(8),
        "label": label.strip()[:80],
        "cookie_enc": cookie_enc,
        "user_id": user.get("id"),
        "username": user.get("name", ""),
        "display_name": user.get("displayName", ""),
        "status": "valid" if user else "unknown",
        "last_check": utc_now_iso() if user else "",
        "selected": False,
        "added_at": utc_now_iso(),
        "browser_tracker_id": generate_tracker_id(),
    })


def account_display_name(acc: dict) -> str:
    return acc.get("alias") or acc.get("label") or acc.get("display_name") or acc.get("username") or "Account"


# ---------------------------------------------------------------------------
# DPAPI: fail closed trên Windows, không fallback base64 âm thầm
# ---------------------------------------------------------------------------

class DATA_BLOB(ctypes.Structure):
    _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_ubyte))]


class SimpleCrypto:
    def __init__(self, allow_insecure_dev: bool = False):
        self.allow_insecure_dev = allow_insecure_dev
        self.use_dpapi = sys.platform.startswith("win")
        self._crypt32 = None
        self._kernel32 = None
        self.init_error = ""
        if self.use_dpapi:
            try:
                self._crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
                self._kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
                self._configure_api()
            except Exception as exc:
                self.use_dpapi = False
                self.init_error = safe_exception(exc)

    def _configure_api(self) -> None:
        blob_p = ctypes.POINTER(DATA_BLOB)
        self._crypt32.CryptProtectData.argtypes = [
            blob_p, wintypes.LPCWSTR, blob_p, ctypes.c_void_p, ctypes.c_void_p,
            wintypes.DWORD, blob_p,
        ]
        self._crypt32.CryptProtectData.restype = wintypes.BOOL
        self._crypt32.CryptUnprotectData.argtypes = [
            blob_p, ctypes.c_void_p, blob_p, ctypes.c_void_p, ctypes.c_void_p,
            wintypes.DWORD, blob_p,
        ]
        self._crypt32.CryptUnprotectData.restype = wintypes.BOOL
        self._kernel32.LocalFree.argtypes = [ctypes.c_void_p]
        self._kernel32.LocalFree.restype = ctypes.c_void_p

    @staticmethod
    def _blob(data: bytes) -> DATA_BLOB:
        buffer = ctypes.create_string_buffer(data, max(1, len(data)))
        blob = DATA_BLOB(len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_ubyte)))
        # Giữ owner của buffer sống ít nhất bằng DATA_BLOB trong suốt lời gọi DPAPI.
        blob._buffer = buffer  # type: ignore[attr-defined]
        return blob

    def encrypt(self, plaintext: str) -> str:
        if not plaintext:
            return ""
        if not self.use_dpapi:
            if sys.platform.startswith("win") or not self.allow_insecure_dev:
                detail = f" DPAPI error: {self.init_error}" if self.init_error else ""
                raise SecurityError("DPAPI encryption failed; stopped to avoid storing a readable cookie." + detail)
            return "dev-only:" + base64.b64encode(plaintext.encode("utf-8")).decode("ascii")
        data = plaintext.encode("utf-8")
        source = self._blob(data)
        output = DATA_BLOB()
        # CRYPTPROTECT_UI_FORBIDDEN: không hiện prompt và không fallback/plaintext.
        ok = self._crypt32.CryptProtectData(
            ctypes.byref(source), None, None, None, None, 0x1, ctypes.byref(output)
        )
        if not ok:
            raise SecurityError(f"CryptProtectData failed (Windows error {ctypes.get_last_error()}).")
        try:
            encrypted = ctypes.string_at(output.pbData, output.cbData)
        finally:
            if output.pbData:
                self._kernel32.LocalFree(output.pbData)
        return "dpapi:" + base64.b64encode(encrypted).decode("ascii")

    def decrypt(self, stored: str) -> str:
        if not stored:
            return ""
        if stored.startswith("dpapi:"):
            if not self.use_dpapi:
                raise SecurityError("A DPAPI cookie can only be opened by the same Windows user on the machine that encrypted it.")
            try:
                encrypted = base64.b64decode(stored[6:], validate=True)
            except Exception as exc:
                raise SecurityError("Invalid DPAPI data.") from exc
            source = self._blob(encrypted)
            output = DATA_BLOB()
            ok = self._crypt32.CryptUnprotectData(
                ctypes.byref(source), None, None, None, None, 0x1, ctypes.byref(output)
            )
            if not ok:
                raise SecurityError(
                    f"CryptUnprotectData failed (Windows error {ctypes.get_last_error()}). "
                    "The file may belong to another user/machine; please sign in to the Roblox account again."
                )
            try:
                return ctypes.string_at(output.pbData, output.cbData).decode("utf-8")
            finally:
                if output.pbData:
                    self._kernel32.LocalFree(output.pbData)
        if stored.startswith(("b64:", "dev-only:")):
            # Chỉ để migrate file cũ; save_accounts sẽ mã hoá lại bằng DPAPI.
            prefix_len = 4 if stored.startswith("b64:") else 9
            try:
                return base64.b64decode(stored[prefix_len:], validate=True).decode("utf-8")
            except Exception as exc:
                raise SecurityError("The legacy cookie could not be decrypted.") from exc
        # File rất cũ có thể chứa plain text. Đọc để migrate, không bao giờ ghi mới plain.
        return stored

    @staticmethod
    def needs_migration(stored: str) -> bool:
        return bool(stored) and not stored.startswith("dpapi:")


# ---------------------------------------------------------------------------
# Atomic storage + backup, không ghi đè file hỏng một cách âm thầm
# ---------------------------------------------------------------------------

def _atomic_write_bytes(path: Path, data: bytes, backup: bool = False,
                        backup_data: bytes | None = None) -> None:
    """Atomically replace ``path`` and optionally write an explicit snapshot.

    The caller decides whether a backup is safe and supplies its exact bytes.
    This low-level writer never reads/copies the previous file: doing so could
    turn readable but invalid JSON or legacy plaintext into a new backup.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    temp_name = ""
    try:
        with tempfile.NamedTemporaryFile(dir=str(path.parent), prefix=path.name + ".", delete=False) as handle:
            temp_name = handle.name
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        if backup and path.exists():
            if backup_data is None:
                raise ValueError("An explicit backup snapshot is required")
            _atomic_write_bytes(path.with_suffix(path.suffix + ".bak"), backup_data)
        for attempt in range(3):
            try:
                os.replace(temp_name, str(path))
                temp_name = ""
                break
            except OSError:
                if attempt == 2:
                    raise
                time.sleep(0.1)
    finally:
        if temp_name:
            try:
                os.unlink(temp_name)
            except OSError:
                pass


class AccountStore:
    def __init__(self, config_dir: Path, crypto: SimpleCrypto):
        self.config_dir = Path(config_dir)
        self.crypto = crypto
        self.accounts_path = self.config_dir / "accounts.json"
        self.settings_path = self.config_dir / "settings.json"
        self.backup_path = self.config_dir / "accounts.json.bak"
        self.read_only = False
        self.warning = ""
        self._lock = threading.RLock()

    def load_settings(self) -> dict:
        settings = dict(DEFAULT_SETTINGS)
        try:
            raw = json.loads(self.settings_path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                settings.update(raw)
        except FileNotFoundError:
            pass
        except Exception as exc:
            self.warning = f"Settings could not be read; using defaults. {safe_exception(exc)}"
        # Migrate bool auto_refresh cũ sang chế độ hỏi để không tự đăng xuất phiên khác.
        if isinstance(settings.get("auto_refresh"), bool):
            settings["auto_refresh"] = "ask" if settings["auto_refresh"] else "never"
        if settings.get("auto_refresh") not in {"ask", "always", "never"}:
            settings["auto_refresh"] = "ask"
        if settings.get("launch_mode") not in {"auto", "protocol", "direct"}:
            settings["launch_mode"] = "auto"
        try:
            settings["launch_delay"] = min(60.0, max(0.0, float(settings.get("launch_delay", 2.0))))
        except (TypeError, ValueError):
            settings["launch_delay"] = 2.0
        settings["multi_instance"] = _as_bool(settings.get("multi_instance", False), False)
        settings["apply_773_fix"] = _as_bool(settings.get("apply_773_fix", False), False)
        settings["check_on_startup"] = _as_bool(settings.get("check_on_startup", False), False)
        settings["session_maintenance"] = _as_bool(settings.get("session_maintenance", False), False)
        settings["sg_route_enabled"] = _as_bool(settings.get("sg_route_enabled", False), False)
        settings["sg_proxy_url"] = clean_proxy_url(settings.get("sg_proxy_url", ""))
        settings["webhook"] = str(settings.get("webhook", ""))[:512]
        settings["webhook_enabled"] = _as_bool(settings.get("webhook_enabled"), False)
        if settings.get("sg_route_mode") not in {"custom", "auto"}:
            settings["sg_route_mode"] = "custom"
        if settings["sg_route_mode"] == "custom" and not settings["sg_proxy_url"]:
            # A missing/invalid proxy must never half-enable the custom route.
            # (Auto mode needs no stored URL: it discovers one instead.)
            settings["sg_route_enabled"] = False
        settings["sidebar_visible"] = _as_bool(settings.get("sidebar_visible", True), True)
        settings["animations"] = _as_bool(settings.get("animations", True), True)
        theme = str(settings.get("theme", "midnight"))
        custom_name = theme.removeprefix("custom:") if theme.startswith("custom:") else ""
        if theme not in BUILTIN_THEMES and not (custom_name and clean_theme_name(custom_name)):
            settings["theme"] = "midnight"
        language = str(settings.get("language", "en")).strip().lower().replace("_", "-")
        language = language.split("-", 1)[0]
        settings["language"] = language if language in LANGUAGE_CODES else "en"
        settings["font_family"] = clean_font_family(settings.get("font_family", "Segoe UI"))
        settings["font_size"] = clean_font_size(settings.get("font_size", 9))
        settings["button_style"] = clean_button_style(settings.get("button_style", "flat"))
        settings["button_padding"] = clean_button_padding(settings.get("button_padding", 5))
        settings["animation_speed"] = clean_animation_speed(settings.get("animation_speed", 1.0))
        settings["accent_color"] = clean_color(settings.get("accent_color", ""), "")
        settings["theme_overrides"] = clean_color_overrides(settings.get("theme_overrides"))
        for key in ("logo_png", "header_png"):
            value = str(settings.get(key, "")).strip()
            settings[key] = value if value and Path(value).name == value and value.lower().endswith(".png") else ""
        # Window management / anti-AFK / performance. Imported locally because
        # window_manager depends on this module's atomic writer.
        from .window_manager import (
            GFX_ALLOWLIST,
            clean_anti_afk_action,
            clean_anti_afk_interval_minutes,
            clean_choice,
            clean_fps_cap,
            clean_gfx_preset,
            clean_int,
            clean_volume_percent,
        )

        settings["window_layout_mode"] = clean_choice(
            settings.get("window_layout_mode"), ("auto", "grid", "fixed"), "auto")
        settings["window_cols"] = clean_int(settings.get("window_cols"), 0, 0, 16)
        settings["window_rows"] = clean_int(settings.get("window_rows"), 0, 0, 16)
        settings["window_fixed_w"] = clean_int(settings.get("window_fixed_w"), 800, 200, 10000)
        settings["window_fixed_h"] = clean_int(settings.get("window_fixed_h"), 600, 150, 10000)
        settings["window_gap"] = clean_int(settings.get("window_gap"), 0, 0, 500)
        settings["window_margin"] = clean_int(settings.get("window_margin"), 0, 0, 500)
        settings["window_scale"] = clean_int(settings.get("window_scale"), 100, 20, 100)
        settings["window_stretch_last"] = _as_bool(settings.get("window_stretch_last", True), True)
        settings["window_borderless"] = _as_bool(settings.get("window_borderless", False), False)
        settings["window_always_on_top"] = _as_bool(settings.get("window_always_on_top", False), False)
        settings["window_use_work_area"] = _as_bool(settings.get("window_use_work_area", True), True)
        settings["window_label_titles"] = _as_bool(settings.get("window_label_titles", False), False)
        settings["window_monitor"] = str(settings.get("window_monitor") or "")[:128]
        settings["window_sort_mode"] = clean_choice(
            settings.get("window_sort_mode"), ("manual", "name", "pid"), "manual")
        settings["window_min_w"] = clean_int(settings.get("window_min_w"), 0, 0, 10000)
        settings["window_min_h"] = clean_int(settings.get("window_min_h"), 0, 0, 10000)
        settings["anti_afk_enabled"] = _as_bool(settings.get("anti_afk_enabled", False), False)
        settings["anti_afk_interval"] = clean_anti_afk_interval_minutes(
            settings.get("anti_afk_interval", 12))
        settings["anti_afk_action"] = clean_anti_afk_action(settings.get("anti_afk_action", "nudge"))
        settings["auto_relaunch"] = _as_bool(settings.get("auto_relaunch", False), False)
        settings["relaunch_max"] = clean_int(settings.get("relaunch_max"), 3, 1, 10)
        settings["relaunch_cooldown_min"] = clean_int(
            settings.get("relaunch_cooldown_min"), 10, 1, 60)
        settings["cpu_priority"] = clean_choice(
            settings.get("cpu_priority"),
            ("normal", "below_normal", "above_normal", "high"), "normal")
        settings["fps_cap"] = clean_fps_cap(settings.get("fps_cap", 0))
        settings["fps_cap_written"] = _as_bool(settings.get("fps_cap_written", False), False)
        settings["volume_percent"] = clean_volume_percent(settings.get("volume_percent", -1))
        settings["volume_written"] = _as_bool(settings.get("volume_written", False), False)
        settings["gfx_preset"] = clean_gfx_preset(settings.get("gfx_preset", "default"))
        managed = settings.get("gfx_managed_keys")
        settings["gfx_managed_keys"] = [
            key for key in (managed if isinstance(managed, list) else [])
            if isinstance(key, str) and key in GFX_ALLOWLIST
        ][:64]
        return settings

    def save_settings(self, settings: dict) -> None:
        with self._lock:
            data = json.dumps(settings, ensure_ascii=False, indent=2).encode("utf-8")
            try:
                _atomic_write_bytes(self.settings_path, data)
            except Exception as exc:
                raise StorageError(f"Could not save settings: {safe_exception(exc)}") from exc

    def _read_account_list(self, path: Path) -> list:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(raw, list):
            raise ValueError("accounts.json must contain a list")  # noqa: TRY004
        return [normalize_account(item) for item in raw]

    def _read_account_file(self, path: Path) -> list:
        accounts = self._read_account_list(path)
        seen = set()
        for acc in accounts:
            if acc["id"] in seen:
                acc["id"] = secrets.token_hex(8)
            seen.add(acc["id"])
        return accounts

    @staticmethod
    def _serialize_accounts(accounts: list) -> bytes:
        return json.dumps(accounts, ensure_ascii=False, indent=2).encode("utf-8")

    def _protect_account_secrets(self, accounts: list) -> bool:
        """Migrate every legacy credential field; return whether bytes changed."""
        changed = False
        for acc in accounts:
            for field_name in ("cookie_enc", "cookie_meta_enc"):
                stored = acc.get(field_name, "")
                if not stored or not self.crypto.needs_migration(stored):
                    continue
                # Legacy decrypt is deliberately confined to this storage
                # migration path. Web/helper transport has a stricter policy.
                encrypted = self.crypto.encrypt(self.crypto.decrypt(stored))
                if (not isinstance(encrypted, str)
                        or self.crypto.needs_migration(encrypted)):
                    raise SecurityError("Credential protection did not produce DPAPI data.")
                acc[field_name] = encrypted
                changed = True
        return changed

    def _migrate_loaded_accounts(self, path: Path, accounts: list) -> list:
        """Re-encrypt a recovered legacy file without creating another backup."""
        protected = [dict(acc) for acc in accounts]
        if self._protect_account_secrets(protected):
            _atomic_write_bytes(path, self._serialize_accounts(protected))
        return protected

    def load_accounts(self) -> list:
        with self._lock:
            main_error: Exception = ValueError("accounts.json could not be read")
            try:
                accounts = self._read_account_file(self.accounts_path)
            except FileNotFoundError as exc:
                main_error = exc
                if not self.backup_path.exists():
                    return []
            except Exception as exc:
                main_error = exc
            else:
                # A readable, valid main is newer evidence than its backup. If
                # protection/migration fails, never silently substitute older
                # accounts or label the valid main as corrupt evidence.
                try:
                    return self._migrate_loaded_accounts(self.accounts_path, accounts)
                except Exception as exc:
                    self.read_only = True
                    self.warning = (
                        "Could not protect the valid accounts.json. The app opened in "
                        "read-only mode to avoid overwriting data or restoring an older "
                        f"backup. Restore protection and restart the app. Details: {safe_exception(exc)}"
                    )
                    return []
            # Main thiếu/hỏng nhưng backup còn đọc được: recover, không coi là danh sách rỗng.
            try:
                accounts = self._read_account_file(self.backup_path)
                evidence = ""
                if self.accounts_path.exists():
                    corrupt_copy = self.config_dir / f"accounts.corrupt-{time.time_ns()}.json"
                    try:
                        shutil.copy2(str(self.accounts_path), str(corrupt_copy))
                        evidence = f" The corrupt file was preserved at {corrupt_copy.name}."
                    except Exception:
                        evidence = " Could not copy the corrupt file; the original was left unchanged."
                accounts = self._migrate_loaded_accounts(self.backup_path, accounts)
                reason = "missing" if not self.accounts_path.exists() else "corrupt"
                self.warning = f"accounts.json was {reason}; restored from backup.{evidence}"
                return accounts
            except Exception as exc:
                self.read_only = True
                self.warning = (
                    "Could not read or protect accounts.json and its backup. The app opened "
                    "in read-only mode to avoid overwriting data. Restore the file and restart "
                    f"the app. Main: {safe_exception(main_error)} Backup: {safe_exception(exc)}"
                )
                return []

    def save_accounts(self, accounts: Iterable[dict]) -> None:
        with self._lock:
            if self.read_only:
                raise StorageError(self.warning or "Storage is in read-only mode.")
            try:
                serializable = []
                seen_ids = set()
                for original in accounts:
                    acc = normalize_account(original)
                    if acc["id"] in seen_ids:
                        raise StorageError("Duplicate internal account ID; saving stopped.")
                    seen_ids.add(acc["id"])
                    serializable.append(acc)
                self._protect_account_secrets(serializable)
                data = self._serialize_accounts(serializable)
            except StorageError:
                raise
            except Exception as exc:
                raise StorageError(f"Could not protect accounts: {safe_exception(exc)}") from exc

            # Snapshot and skip are separate decisions. Invalid main evidence is
            # never copied over a known-good backup; protection errors on a
            # valid main fail the save before either file is replaced.
            write_backup = False
            backup_data = b""
            if self.accounts_path.exists():
                try:
                    previous_accounts = self._read_account_list(self.accounts_path)
                except OSError as exc:
                    raise StorageError(
                        f"Could not read the existing accounts file: {safe_exception(exc)}",
                    ) from exc
                except Exception:
                    previous_accounts = None
                if previous_accounts is not None:
                    try:
                        self._protect_account_secrets(previous_accounts)
                        backup_data = self._serialize_accounts(previous_accounts)
                        write_backup = True
                    except Exception as exc:
                        raise StorageError(
                            f"Could not protect the accounts backup: {safe_exception(exc)}",
                        ) from exc
            try:
                _atomic_write_bytes(
                    self.accounts_path, data,
                    backup=write_backup, backup_data=backup_data,
                )
            except Exception as exc:
                raise StorageError(f"Could not save accounts.json: {safe_exception(exc)}") from exc


# ---------------------------------------------------------------------------
# HTTP/API Roblox
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class _CookieReplacementState:
    replacement: str | None = None
    invalidated: bool = False
    expires_at: str = ""
    ambiguous: bool = False


@dataclass
class HttpResult:
    status: int = 0
    headers: list = field(default_factory=list)
    body: bytes = b""
    error: str = ""
    url: str = ""
    # ``cookie_update`` carries the newest rotation across a retry sequence.
    # ``request_cookie`` identifies the credential used for this particular response.
    cookie_update: str | None = None
    request_cookie: str | None = None
    # Expiry belongs to the newest carried rotation, not to an older cookie.
    cookie_expiry_update: str | None = None

    def header_all(self, name: str) -> list:
        return [value for key, value in self.headers if key.lower() == name.lower()]

    def header(self, name: str) -> str:
        values = self.header_all(name)
        return values[0] if values else ""

    def _response_cookie_state(self) -> _CookieReplacementState:
        return _cookie_replacement_state(self.headers, self.url)

    @property
    def response_rotated_cookie(self) -> str | None:
        """Rotation in this response only, excluding rotations carried by retries."""
        return self._response_cookie_state().replacement

    @property
    def response_cookie_invalidated(self) -> bool:
        """Whether an unambiguous, applicable header deleted the session cookie."""
        return self._response_cookie_state().invalidated

    @property
    def response_cookie_ambiguous(self) -> bool:
        """Whether conflicting/malformed scope prevents a safe cookie decision."""
        return self._response_cookie_state().ambiguous

    @property
    def response_cookie_expires_at(self) -> str:
        """UTC expiry attached to this response's session Set-Cookie, if any."""
        return self._response_cookie_state().expires_at

    @property
    def rotated_cookie_expires_at(self) -> str:
        if self.cookie_expiry_update is not None:
            return self.cookie_expiry_update
        return self.response_cookie_expires_at

    @property
    def rotated_cookie(self) -> str | None:
        # Preserve a usable rotation carried by earlier retries for saving and
        # probing. Only response_rotated_cookie is final-response-only evidence;
        # a later deletion/invalidation is classified separately.
        return self.cookie_update or self.response_rotated_cookie


@dataclass
class ValidationResult:
    status: str  # valid | expired | unknown
    http_status: int = 0
    user: dict | None = None
    error: str = ""
    rotated_cookie: str | None = None
    # Credential used by the successful identity response. This can differ from
    # rotated_cookie when that response itself issues a newer Set-Cookie value.
    validated_cookie: str | None = None
    # Expiry of rotated_cookie when Roblox supplied Expires/Max-Age.
    cookie_expires_at: str = ""
    # Exact credentials with authoritative Users 401 or explicit cookie
    # invalidation evidence during this chain. A rejected replacement must not
    # expire an unprobed older cookie merely because both share one result.
    rejected_cookies: tuple[str, ...] = ()
    # Keep last to preserve the existing positional constructor order.
    cookie_ambiguous: bool = False

    def __post_init__(self) -> None:
        if self.status == "valid" and not self.user:
            self.status = "unknown"
            self.error = self.error or "Account info is missing user data; the cookie could not be confirmed."

    @property
    def ok(self) -> bool:
        return self.status == "valid" and self.user is not None


def validation_covers_cookie(result: ValidationResult, cookie: str | None) -> bool:
    """Return whether a valid identity result covers the cookie being saved.

    Real API results always set ``validated_cookie``. The no-rotation fallback
    keeps older callers/fakes compatible; a rotation without that evidence is
    deliberately inconclusive rather than being labelled valid.
    """
    if not result.ok:
        return False
    if result.validated_cookie:
        if not cookie:
            return False
        try:
            return normalize_cookie(result.validated_cookie) == normalize_cookie(cookie)
        except CookieError:
            return False
    return not result.rotated_cookie


def validation_rejected_cookies(result: ValidationResult,
                                legacy_cookie: str | None = None) -> tuple[str, ...]:
    """Return credentials with authoritative rejection/invalidation evidence.

    Real API results carry ``rejected_cookies``. A legacy fake/direct probe may
    omit them only when it has no rotation/provenance fields; callers must pass
    the exact cookie they sent as ``legacy_cookie``. Changed credentials never
    inherit that fallback.
    """
    candidates = result.rejected_cookies
    if (result.status == "expired" and not candidates
            and not result.rotated_cookie and not result.validated_cookie
            and legacy_cookie):
        candidates = (legacy_cookie,)
    normalized = []
    for candidate in candidates:
        try:
            value = normalize_cookie(candidate)
        except (CookieError, TypeError):
            continue
        if value not in normalized:
            normalized.append(value)
    return tuple(normalized)


def validation_rejects_cookie(result: ValidationResult, cookie: str | None,
                              legacy_cookie: str | None = None) -> bool:
    """Whether authoritative expiration evidence covers this exact cookie."""
    if not cookie:
        return False
    try:
        target = normalize_cookie(cookie)
    except CookieError:
        return False
    return any(
        target == rejected
        for rejected in validation_rejected_cookies(result, legacy_cookie)
    )


@dataclass
class ApiResult:
    ok: bool
    value: str = ""
    status: int = 0
    error: str = ""
    rotated_cookie: str | None = None
    # Only workflow/UI sets this after an identity-endpoint confirmation.
    auth_error: bool = False
    warnings: tuple[str, ...] = ()
    # A non-identity endpoint rejected the request; confirmation is still required.
    auth_rejected: bool = False
    # Roblox explicitly deleted/expired the replacement; do not retry it blindly.
    cookie_invalidated: bool = False
    # Expiry of rotated_cookie/value when supplied by the final response.
    cookie_expires_at: str = ""
    # Conflicting/malformed cookie scope is inconclusive, not proof of expiry.
    # Keep this last to preserve the legacy positional constructor order.
    cookie_ambiguous: bool = False


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


@dataclass(frozen=True)
class _CookieCandidate:
    scope: tuple[str, bool, str]
    replacement: str | None = None
    invalidated: bool = False
    expires_at: str = ""
    malformed: bool = False

    def semantic(self) -> tuple:
        return self.replacement, self.invalidated, self.expires_at, self.malformed


def _default_cookie_path(request_path: str) -> str:
    if not request_path.startswith("/") or request_path.count("/") == 1:
        return "/"
    return request_path.rsplit("/", 1)[0] or "/"


def _cookie_path_matches(request_path: str, cookie_path: str) -> bool:
    if request_path == cookie_path:
        return True
    if not request_path.startswith(cookie_path):
        return False
    return cookie_path.endswith("/") or request_path[len(cookie_path):].startswith("/")


def _cookie_domain_matches(host: str, domain: str) -> bool:
    return host == domain or host.endswith("." + domain)


def _cookie_replacement_state(headers: Iterable, url: str = "") -> _CookieReplacementState:
    """Resolve session Set-Cookie headers without order-dependent ambiguity.

    Only headers applicable to the HTTPS request's Domain/Path participate.
    Identical duplicates in one scope are safe. Different values, deletion versus
    rotation, malformed applicable values, or multiple applicable scopes are
    inconclusive. The caller must not turn that state into expiry or a save.
    """
    items = headers.items() if hasattr(headers, "items") else headers
    session_headers = []
    for key, value in items:
        if str(key).lower() != "set-cookie":
            continue
        parts = str(value).split(";")
        name, separator, _candidate = parts[0].partition("=")
        if name.strip() == COOKIE_NAME:
            session_headers.append((separator, parts))
    if not session_headers:
        return _CookieReplacementState()
    try:
        parsed = urllib.parse.urlparse(url)
        host = (parsed.hostname or "").lower().rstrip(".")
        request_path = parsed.path or "/"
    except Exception:
        return _CookieReplacementState(ambiguous=True)
    if (parsed.scheme != "https" or host not in _CREDENTIAL_HOSTS
            or not request_path.startswith("/")):
        return _CookieReplacementState(ambiguous=True)

    now = datetime.now(UTC)
    applicable = []
    for separator, parts in session_headers:
        if not separator:
            return _CookieReplacementState(ambiguous=True)
        candidate = parts[0].partition("=")[2].strip()
        attributes = {}
        malformed_attributes = False
        for attribute in parts[1:]:
            key, has_value, attribute_value = attribute.strip().partition("=")
            key = key.strip().lower()
            if key in attributes and key in {"domain", "path", "max-age", "expires"}:
                # Last-attribute-wins would make scope/deletion depend on header
                # text order. Unknown extension attributes remain ignorable.
                return _CookieReplacementState(ambiguous=True)
            attributes[key] = attribute_value.strip() if has_value else ""

        domain_attribute = attributes.get("domain", "").strip()
        host_only = not domain_attribute
        domain = host if host_only else domain_attribute.lstrip(".").lower().rstrip(".")
        # Never accept a parent/public suffix or an unrelated Domain. Host-only
        # cookies remain distinct from Domain cookies in the scope key.
        if not domain or (domain != "roblox.com" and not domain.endswith(".roblox.com")):
            continue
        if not host_only and not _cookie_domain_matches(host, domain):
            continue
        path_attribute = attributes.get("path", "").strip()
        cookie_path = (
            path_attribute if path_attribute.startswith("/")
            else _default_cookie_path(request_path)
        )
        if not _cookie_path_matches(request_path, cookie_path):
            continue

        max_age_seconds = None
        max_age = attributes.get("max-age")
        if max_age is not None:
            normalized_age = max_age.strip()
            if (len(normalized_age) >= 2 and normalized_age[0] == normalized_age[-1]
                    and normalized_age[0] in {"\"", "'"}):
                normalized_age = normalized_age[1:-1]
            if re.fullmatch(r"-?\d+", normalized_age):
                try:
                    max_age_seconds = int(normalized_age)
                except ValueError:
                    malformed_attributes = True
            else:
                malformed_attributes = True
        expires_at = ""
        expired = False
        if max_age_seconds is not None:
            if max_age_seconds <= 0:
                expired = True
            else:
                try:
                    expires_at = (now + timedelta(seconds=max_age_seconds)).isoformat(timespec="seconds")
                except OverflowError:
                    expires_at = ""
        elif "expires" in attributes:
            raw_expires = attributes["expires"].strip()
            if not raw_expires:
                malformed_attributes = True
            else:
                try:
                    moment = email.utils.parsedate_to_datetime(raw_expires)
                    if moment.tzinfo is None:
                        moment = moment.replace(tzinfo=UTC)
                    moment = moment.astimezone(UTC)
                    expired = moment <= now
                    expires_at = moment.isoformat(timespec="seconds")
                except (TypeError, ValueError, OverflowError):
                    malformed_attributes = True

        invalidated = bool(
            not candidate or candidate.lower() in {"deleted", "logout", "loggedout"} or expired
        )
        replacement = None
        # A comma is not a cookie-octet and can indicate two combined headers.
        # Never reinterpret that ambiguous value as one credential.
        malformed = malformed_attributes or "," in candidate
        if invalidated:
            expires_at = ""
        else:
            try:
                replacement = normalize_cookie(candidate)
            except CookieError:
                malformed = True
        applicable.append(_CookieCandidate(
            (domain, host_only, cookie_path), replacement, invalidated, expires_at, malformed,
        ))

    if not applicable:
        return _CookieReplacementState()
    if len({entry.scope for entry in applicable}) != 1:
        return _CookieReplacementState(ambiguous=True)
    first = applicable[0]
    if first.malformed or any(entry.semantic() != first.semantic() for entry in applicable[1:]):
        return _CookieReplacementState(ambiguous=True)
    return _CookieReplacementState(
        first.replacement, first.invalidated, first.expires_at,
    )


def _cookie_replacement_details(headers: Iterable, url: str = "") -> tuple[str | None, bool, str]:
    state = _cookie_replacement_state(headers, url)
    return state.replacement, state.invalidated, state.expires_at


def _cookie_replacement(headers: Iterable, url: str = "") -> tuple[str | None, bool]:
    replacement, invalidated, _expires_at = _cookie_replacement_details(headers, url)
    return replacement, invalidated


def extract_rotated_cookie(headers: Iterable, url: str = "") -> str | None:
    return _cookie_replacement(headers, url)[0]


def _host_allowed(url: str, cookie: str | None, extra_hosts: Iterable[str] = ()) -> bool:
    try:
        parsed = urllib.parse.urlparse(url)
        host = (parsed.hostname or "").lower()
    except Exception:
        return False
    if parsed.scheme != "https" or not host:
        return False
    if cookie:
        # Exact hosts prevent the parent-domain suffix from re-admitting
        # assetgame.roblox.com or an unrelated Roblox subdomain.
        return host in _CREDENTIAL_HOSTS
    # Extra hosts are for anonymous avatar/CDN fetches, where subdomains such
    # as tr.rbxcdn.com are expected. No credential is attached on this path.
    return any(
        host == domain or host.endswith("." + domain)
        for domain in extra_hosts
    )


def _response_error(result: HttpResult) -> str:
    if result.error:
        return redact_text(result.error, 240)
    prefix = f"HTTP {result.status}" if result.status else "Network error"
    try:
        data = json.loads(result.body.decode("utf-8", "ignore"))
        errors = data.get("errors") if isinstance(data, dict) else None
        if isinstance(errors, list) and errors and isinstance(errors[0], dict):
            message = errors[0].get("message")
            code = errors[0].get("code")
            if message:
                return redact_text(f"{prefix}: {message}" + (f" (code {code})" if code else ""), 240)
        if isinstance(data, dict) and data.get("message"):
            return redact_text(f"{prefix}: {data['message']}", 240)
    except Exception:  # noqa: S110
        pass
    # Do not log a long HTML body: it can contain sensitive data.
    return prefix


def _is_auth_error(result: HttpResult) -> bool:
    """Return whether a response *looks like* an identity rejection.

    This is only a hint for non-identity endpoints. Callers must confirm it with
    ``users/authenticated`` before marking a session expired. A CSRF challenge is
    never an auth rejection, even when its body says ``Token Validation Failed``.
    """
    if result.status == 401:
        return True
    if result.status < 400 or result.status >= 500:
        return False
    if result.header("x-csrf-token").strip():
        return False
    try:
        body = result.body.decode("utf-8", "ignore").lower()
    except Exception:
        return False
    if "token validation failed" in body:
        # Without a usable header this is still inconclusive, not proof of expiry.
        return False
    return any(marker in body for marker in (
        "user is not authenticated", "not authenticated",
        "authorization has been denied", '"code":9002', '"code": 9002',
    ))


def transport_self_check() -> tuple[bool, str]:
    """Probe the codecs every HTTPS request needs (idna host encoding).

    http.client encodes URL hosts with the idna codec at runtime. A frozen
    build that misses encodings.idna fails every request with
    LookupError("unknown encoding: idna") while source runs stay green, so
    release builds run this check (``--self-check``) before publishing.
    Returns (ok, detail); detail is safe to print/log.
    """
    problems: list[str] = []
    for encoding in ("idna", "utf-8", "ascii"):
        try:
            codecs.lookup(encoding)
        except LookupError:
            problems.append(f"missing codec: {encoding}")
    for host in ("auth.roblox.com", "users.roblox.com", "www.roblox.com"):
        try:
            if host.encode("idna").decode("ascii") != host:
                problems.append(f"idna round-trip mismatch: {host}")
        except (LookupError, UnicodeError) as exc:
            problems.append(f"idna encode failed for {host}: {safe_exception(exc)}")
    if problems:
        return False, "; ".join(problems)
    return True, "transport codecs OK (idna/utf-8/ascii)"


class RobloxAPI:
    def __init__(self, timeout: float = 15.0, attempts: int = 3,
                 sleep: Callable[[float], None] = time.sleep,
                 proxy_url: str = ""):
        self.timeout = timeout
        self.attempts = max(1, attempts)
        self.sleep = sleep
        # Optional Singapore exit route: a user-supplied HTTP(S)/SOCKS5 proxy.
        # Empty/invalid means direct (current behaviour). Failures to reach the
        # bridge surface as ordinary transport failures (status 0), so session
        # classification stays "unknown", never a false "expired".
        self.proxy_url = clean_proxy_url(proxy_url)

    def set_proxy_url(self, proxy_url: str) -> None:
        self.proxy_url = clean_proxy_url(proxy_url)

    def _request(self, method: str, url: str, cookie: str | None = None,
                 headers: dict | None = None, data: bytes | None = None,
                 extra_hosts: Iterable[str] = ()) -> HttpResult:
        if not _host_allowed(url, cookie, extra_hosts):
            return HttpResult(error="URL blocked because it is not on the HTTPS/Roblox allowlist.", url=url)
        request_headers = {"User-Agent": USER_AGENT, "Accept": "application/json"}
        if cookie:
            request_headers["Cookie"] = f"{COOKIE_NAME}={cookie}"
        if headers:
            request_headers.update(headers)
        request = urllib.request.Request(url, data=data, headers=request_headers, method=method)
        handlers: list = [_NoRedirect()]
        if self.proxy_url:
            try:
                bridge_url = ensure_bridge(self.proxy_url).local_url
            except Exception as exc:
                # Never leak the proxy URL (it may embed credentials) here.
                return HttpResult(
                    error=f"Singapore route unavailable ({safe_exception(exc)})", url=url)
            handlers.append(urllib.request.ProxyHandler(
                {"http": bridge_url, "https": bridge_url}))
        opener = urllib.request.build_opener(*handlers)
        try:
            with opener.open(request, timeout=self.timeout) as response:
                body = response.read(MAX_BODY_BYTES + 1)
                if len(body) > MAX_BODY_BYTES:
                    return HttpResult(error="Response is too large.", url=url)
                return HttpResult(response.status, list(response.headers.items()), body, "", url)
        except urllib.error.HTTPError as exc:
            try:
                body = exc.read(MAX_BODY_BYTES + 1)
            except Exception:
                body = b""
            if len(body) > MAX_BODY_BYTES:
                body = b""
            return HttpResult(exc.code, list((exc.headers or {}).items()), body, "", url)
        except LookupError as exc:
            # A missing codec (classic frozen-build idna loss) must surface
            # as a transport failure, never as an auth/expired signal.
            return HttpResult(
                error=f"Network request failed ({safe_exception(exc)}); "
                      "missing codec in this build.", url=url)
        except Exception as exc:
            return HttpResult(error=safe_exception(exc), url=url)

    def _retry(self, method: str, url: str, **kwargs) -> HttpResult:
        """Retry only safe methods and the explicit retryable status set."""
        result = HttpResult()
        carried_rotation = None
        carried_expiry: str | None = None
        safe_method = method.upper() in {"GET", "HEAD", "OPTIONS"}
        attempts = self.attempts if safe_method else 1
        for attempt in range(attempts):
            attempt_cookie = kwargs.get("cookie")
            result = self._request(method, url, **kwargs)
            result.request_cookie = attempt_cookie
            ambiguous = result.response_cookie_ambiguous
            rotation = None if ambiguous else result.response_rotated_cookie
            if rotation:
                carried_rotation = rotation
                carried_expiry = result.response_cookie_expires_at
                # A retry must use the replacement immediately, never the old credential.
                if kwargs.get("cookie"):
                    kwargs["cookie"] = rotation
            if carried_rotation:
                result.cookie_update = carried_rotation
                result.cookie_expiry_update = carried_expiry
            retryable = (
                not ambiguous
                and not result.response_cookie_invalidated
                and (result.status == 0 or result.status in {408, 429, 500, 502, 503, 504})
            )
            if not retryable or attempt + 1 >= attempts:
                break
            self.sleep(self._retry_delay(result, attempt))
        return result

    @staticmethod
    def _retry_delay(result: HttpResult, attempt: int) -> float:
        delay = 0.4 * (2 ** attempt)
        retry_after = result.header("Retry-After").strip()
        if retry_after.isdigit():
            delay = max(delay, min(15, int(retry_after)))
        elif retry_after:
            # HTTP-date form of Retry-After; honor it within the same cap.
            try:
                when = email.utils.parsedate_to_datetime(retry_after)
            except Exception:  # malformed header: keep plain backoff
                when = None
            if when is not None:
                if when.tzinfo is None:
                    when = when.replace(tzinfo=UTC)
                remaining = (when - datetime.now(UTC)).total_seconds()
                delay = max(delay, min(15.0, max(0.0, remaining)))
        return delay

    def _validate_endpoint(self, url: str, cookie: str) -> tuple[HttpResult, dict | None, str]:
        result = self._retry("GET", url, cookie=cookie)
        if result.response_cookie_ambiguous:
            return result, None, "Cookie replacement scope is ambiguous; state is inconclusive."
        if result.response_cookie_invalidated:
            if url == IDENTITY_URL:
                return result, None, "expired"
            return result, None, "Roblox deleted or expired the session cookie; state is inconclusive."
        if result.status == 200:
            try:
                return result, canonical_user(json.loads(result.body.decode("utf-8"))), ""
            except Exception as exc:
                return result, None, f"Could not parse account info: {safe_exception(exc)}"
        # Only a 401 from users/authenticated directly proves reauthentication is
        # required. Redirects (including legacy NewLogin), other statuses, CSRF
        # challenges and probe errors remain inconclusive rather than "expired".
        if url == IDENTITY_URL and result.status == 401:
            return result, None, "expired"
        return result, None, _response_error(result)

    def validate_cookie(self, cookie: str) -> ValidationResult:
        return self._validate_cookie(cookie, 0)

    def validate_cookie_stable(self, cookie: str, max_rounds: int = 4) -> ValidationResult:
        """Validate the newest credential, including a final-response rotation.

        A Users 200 validates the credential sent on that request, not a newer
        value in its own Set-Cookie header. Follow that newer value for a bounded
        number of rounds so Web login/maintenance never mistake the old identity
        probe for validation of the cookie actually about to be saved.
        """
        try:
            original = normalize_cookie(cookie)
        except CookieError as exc:
            return ValidationResult("unknown", error=str(exc))
        current = original
        latest: ValidationResult | None = None
        for _round in range(max(1, max_rounds)):
            result = self.validate_cookie(current)
            latest = result
            if getattr(result, "cookie_ambiguous", False):
                # A later ambiguous response invalidates the safety of chasing
                # any rotation carried by an earlier retry.
                result.rotated_cookie = None
                result.cookie_expires_at = ""
                return result
            candidate = result.rotated_cookie or result.validated_cookie or current
            try:
                candidate = normalize_cookie(candidate)
            except CookieError:
                return result
            covered = validation_covers_cookie(result, candidate)
            if result.ok and covered:
                if candidate != original and not result.rotated_cookie:
                    result.rotated_cookie = candidate
                return result
            if result.status != "expired" and candidate != current:
                current = candidate
                continue
            if candidate != original and not result.rotated_cookie:
                result.rotated_cookie = candidate
            return result

        if latest is None:
            return ValidationResult("unknown", error="Validation did not run; state is inconclusive.")
        candidate = latest.rotated_cookie or latest.validated_cookie or current
        if candidate != original and not latest.rotated_cookie:
            latest.rotated_cookie = candidate
        notice = "Cookie kept rotating; the newest replacement still needs validation."
        latest.status = "unknown"
        latest.user = None
        latest.error = redact_text(f"{latest.error}; {notice}" if latest.error else notice, 500)
        return latest

    def _validate_cookie(self, cookie: str, depth: int) -> ValidationResult:
        try:
            original = normalize_cookie(cookie)
        except CookieError as exc:
            return ValidationResult("unknown", error=str(exc))

        # The Users identity endpoint is authoritative. The old web endpoint is
        # only a compatibility fallback for transient/unsupported responses.
        primary_url = IDENTITY_URL
        fallback_url = LEGACY_VALIDATION_URL
        primary, user, error = self._validate_endpoint(primary_url, original)
        if primary.response_cookie_ambiguous:
            return ValidationResult(
                "unknown", primary.status, None, error,
                cookie_ambiguous=True,
            )
        tested_cookie = primary.request_cookie or original
        rotation = primary.rotated_cookie
        primary_expiry = primary.rotated_cookie_expires_at
        if user:
            return ValidationResult(
                "valid", primary.status, user, "", rotation,
                validated_cookie=tested_cookie, cookie_expires_at=primary_expiry,
            )

        if error == "expired":
            if rotation and rotation != tested_cookie:
                # The 401 belongs to the old credential. Validate the replacement
                # before calling the account expired; bound rotation chasing.
                if depth >= 2:
                    return ValidationResult(
                        "unknown", primary.status, None,
                        "Too many cookie rotations during validation; state is inconclusive.", rotation,
                        cookie_expires_at=primary_expiry,
                    )
                replaced = self._validate_cookie(rotation, depth + 1)
                had_rotation = replaced.rotated_cookie
                replaced.rotated_cookie = had_rotation or rotation
                replaced.rejected_cookies = tuple(dict.fromkeys((
                    tested_cookie, *replaced.rejected_cookies,
                )))
                if not had_rotation and rotation:
                    replaced.cookie_expires_at = replaced.cookie_expires_at or primary_expiry
                return replaced
            return ValidationResult(
                "expired", primary.status, None,
                "User is not authenticated — the cookie expired or was signed out.", rotation,
                cookie_expires_at=primary_expiry, rejected_cookies=(tested_cookie,),
            )

        # A 403 CSRF/challenge is not a reason to try the legacy login redirect,
        # which could turn an inconclusive challenge into a false expiration.
        transient = primary.status == 0 or primary.status == 429 or primary.status >= 500
        if transient or primary.status in (404, 405) or "parse" in error.lower():
            current_cookie = rotation or original
            fallback, fallback_user, fallback_error = self._validate_endpoint(fallback_url, current_cookie)
            if fallback.response_cookie_ambiguous:
                return ValidationResult(
                    "unknown", fallback.status or primary.status, None,
                    fallback_error or error, cookie_ambiguous=True,
                )
            fallback_tested = fallback.request_cookie or current_cookie
            fallback_rotation = fallback.rotated_cookie
            combined_rotation = fallback_rotation or rotation
            combined_expiry = (
                fallback.rotated_cookie_expires_at if fallback_rotation else primary_expiry
            )
            if fallback_user:
                return ValidationResult(
                    "valid", fallback.status, fallback_user, "", combined_rotation,
                    validated_cookie=fallback_tested, cookie_expires_at=combined_expiry,
                )
            # Legacy responses can confirm an identity, but cannot confirm expiry.
            return ValidationResult(
                "unknown", fallback.status or primary.status, None,
                fallback_error or error, combined_rotation, cookie_expires_at=combined_expiry,
            )
        return ValidationResult(
            "unknown", primary.status, None, error, rotation,
            cookie_expires_at=primary_expiry,
        )

    def get_csrf_token(self, cookie: str) -> ApiResult:
        """Legacy CSRF helper; launch and refresh retry their own POST instead."""
        try:
            cookie = normalize_cookie(cookie)
        except CookieError as exc:
            return ApiResult(False, error=str(exc))
        result = self._retry(
            "POST", AUTH_TICKET_URL, cookie=cookie,
            headers={
                "Referer": REFERER_URL,
                "RBXAuthenticationNegotiation": "1",
                "Content-Type": "application/json",
            },
            data=b"{}",
        )
        token = result.header("x-csrf-token").strip()
        rotated = result.rotated_cookie
        if result.response_cookie_ambiguous:
            return ApiResult(
                False, status=result.status,
                error="Cookie replacement scope is ambiguous; CSRF state is inconclusive.",
                rotated_cookie=rotated, cookie_ambiguous=True,
            )
        if result.response_cookie_invalidated:
            return ApiResult(
                False, status=result.status,
                error="Roblox deleted or expired the session cookie.",
                rotated_cookie=rotated, auth_rejected=True, cookie_invalidated=True,
            )
        raw_auth_error = _is_auth_error(result)
        acceptable_status = result.status == 403 or 200 <= result.status < 400
        if token and acceptable_status and not raw_auth_error:
            return ApiResult(True, token, result.status, rotated_cookie=rotated)
        return ApiResult(
            False, status=result.status, error=_response_error(result),
            rotated_cookie=rotated, auth_error=False, auth_rejected=raw_auth_error,
        )

    def _post_with_csrf(self, url: str, cookie: str, headers: dict,
                        data: bytes) -> tuple[HttpResult, str | None, str]:
        """Send a POST and retry at most one actual CSRF challenge.

        These POSTs are not blindly retried on timeout/429/5xx: repeating a
        non-idempotent operation could duplicate its server-side effect. Returns
        ``(final_response, newest_rotation, newest_cookie)``. The final response
        retains its own headers so refresh can distinguish a renewal cookie from
        a cookie returned by an earlier CSRF challenge.
        """
        current_cookie = cookie
        latest_rotation = None
        csrf = ""
        csrf_retried = False
        while True:
            request_headers = dict(headers)
            if csrf:
                request_headers["X-CSRF-TOKEN"] = csrf
            result = self._request(
                "POST", url, cookie=current_cookie,
                headers=request_headers, data=data,
            )
            result.request_cookie = current_cookie
            if result.response_cookie_ambiguous:
                return result, latest_rotation, current_cookie
            if result.response_cookie_invalidated:
                return result, latest_rotation, current_cookie
            rotation = result.response_rotated_cookie
            if rotation:
                latest_rotation = rotation
                current_cookie = rotation
            fresh = result.header("x-csrf-token").strip()
            is_challenge = bool(result.header("Rblx-Challenge-Type").strip())
            if (result.status == 403 and not is_challenge and not csrf_retried
                    and fresh and (not csrf or fresh != csrf)):
                csrf = fresh
                csrf_retried = True
                continue
            return result, latest_rotation, current_cookie

    def get_client_assertion(self, cookie: str) -> ApiResult:
        """Get the short-lived credential used by the current Play ticket flow."""
        try:
            current_cookie = normalize_cookie(cookie)
        except CookieError as exc:
            return ApiResult(False, error=str(exc))
        result = self._retry(
            "GET", CLIENT_ASSERTION_URL, cookie=current_cookie,
            headers={"Referer": REFERER_URL, "Accept": "application/json"},
        )
        rotated = result.rotated_cookie
        if result.response_cookie_ambiguous:
            return ApiResult(
                False, status=result.status,
                error="client-assertion: cookie replacement scope is ambiguous; state is inconclusive.",
                rotated_cookie=rotated, cookie_ambiguous=True,
            )
        if result.response_cookie_invalidated:
            return ApiResult(
                False, status=result.status,
                error="client-assertion: Roblox deleted or expired the session cookie.",
                rotated_cookie=rotated, auth_rejected=True, cookie_invalidated=True,
            )
        raw_auth_error = _is_auth_error(result)
        if result.status != 200:
            return ApiResult(
                False, status=result.status,
                error=f"client-assertion: {_response_error(result)}",
                rotated_cookie=rotated, auth_error=False, auth_rejected=raw_auth_error,
            )
        try:
            payload = json.loads(result.body.decode("utf-8"))
            assertion = payload.get("clientAssertion") if isinstance(payload, dict) else None
            if not isinstance(assertion, str):
                raise ValueError("clientAssertion is not a string")  # noqa: TRY004
            assertion = assertion.strip()
            if (not assertion or len(assertion) > 16384
                    or any(ord(ch) < 32 or ord(ch) == 127 for ch in assertion)):
                raise ValueError("clientAssertion is empty, too long, or contains controls")
        except Exception as exc:
            # Never include the response body or assertion in this diagnostic.
            return ApiResult(
                False, status=result.status,
                error=f"client-assertion: invalid response (HTTP {result.status}): {safe_exception(exc)}",
                rotated_cookie=rotated, auth_error=False,
            )
        return ApiResult(True, assertion, result.status, rotated_cookie=rotated)

    def get_auth_ticket(self, cookie: str) -> ApiResult:
        """Mint a ticket using assertion → ticket, with website-compatible fallback.

        Assertion failure still attempts a ticket with ``{}`` as current Roblox
        references do. Any 401/auth-looking result is marked ``auth_rejected``;
        the launch workflow must confirm it against the identity endpoint.
        """
        try:
            current_cookie = normalize_cookie(cookie)
        except CookieError as exc:
            return ApiResult(False, error=str(exc))

        assertion_result = self.get_client_assertion(current_cookie)
        if assertion_result.cookie_ambiguous:
            return ApiResult(
                False, status=assertion_result.status, error=assertion_result.error,
                rotated_cookie=assertion_result.rotated_cookie, cookie_ambiguous=True,
            )
        if assertion_result.cookie_invalidated:
            return ApiResult(
                False, status=assertion_result.status, error=assertion_result.error,
                rotated_cookie=assertion_result.rotated_cookie,
                auth_rejected=True, cookie_invalidated=True,
            )
        latest_rotation = assertion_result.rotated_cookie
        if latest_rotation:
            current_cookie = latest_rotation
        assertion_rejected = bool(assertion_result.auth_rejected or assertion_result.status == 401)
        warnings = []
        if assertion_result.ok:
            body_object = {"clientAssertion": assertion_result.value}
        else:
            body_object = {}
            detail = assertion_result.error or "could not obtain client assertion"
            warnings.append(
                f"WARNING: {redact_text(detail, 240)}; requesting ticket without assertion, as roblox.com does."
            )
        body = json.dumps(body_object, separators=(",", ":")).encode("utf-8")
        last, ticket_rotation, newest_cookie = self._post_with_csrf(
            AUTH_TICKET_URL, current_cookie,
            headers={
                "Referer": REFERER_URL,
                "RBXAuthenticationNegotiation": "1",
                "Content-Type": "application/json",
            },
            data=body,
        )
        if ticket_rotation:
            latest_rotation = ticket_rotation
        current_cookie = newest_cookie
        if last.response_cookie_ambiguous:
            return ApiResult(
                False, status=last.status,
                error="authentication-ticket: cookie replacement scope is ambiguous; state is inconclusive.",
                rotated_cookie=latest_rotation, cookie_ambiguous=True, warnings=tuple(warnings),
            )
        ticket = last.header("rbx-authentication-ticket").strip()
        raw_auth_error = _is_auth_error(last)
        auth_rejected = assertion_rejected or raw_auth_error
        if last.response_cookie_invalidated:
            return ApiResult(
                False, status=last.status,
                error="authentication-ticket: Roblox deleted or expired the session cookie.",
                rotated_cookie=latest_rotation,
                auth_rejected=True, cookie_invalidated=True, warnings=tuple(warnings),
            )
        if ticket and 200 <= last.status < 300 and not raw_auth_error:
            try:
                ticket = _validate_ticket(ticket)
            except LaunchError as exc:
                return ApiResult(
                    False, status=last.status, error=safe_exception(exc),
                    rotated_cookie=latest_rotation, auth_error=False,
                    auth_rejected=auth_rejected, warnings=tuple(warnings),
                )
            return ApiResult(
                True, ticket, last.status, rotated_cookie=latest_rotation,
                auth_error=False, auth_rejected=auth_rejected, warnings=tuple(warnings),
            )
        error = _response_error(last)
        if 200 <= last.status < 300 and not ticket:
            error = f"HTTP {last.status}: Roblox response is missing rbx-authentication-ticket."
        return ApiResult(
            False, status=last.status, error=error,
            rotated_cookie=latest_rotation, auth_error=False,
            auth_rejected=auth_rejected, warnings=tuple(warnings),
        )

    def refresh_rotation(self, cookie: str) -> ApiResult:
        """Force an up-to-date cookie with Roblox's documented v1 workaround.

        Roblox staff recommended this empty authenticated POST for periodic
        rotation maintenance in the 2026 cookie-format announcement. Unlike
        recovery renewal, an unchanged current value is a valid success when the
        final response returns it with 2xx. Missing headers remain inconclusive.
        """
        try:
            original_cookie = normalize_cookie(cookie)
        except CookieError as exc:
            return ApiResult(False, error=str(exc))
        last, latest_rotation, _newest_cookie = self._post_with_csrf(
            ROTATION_REFRESH_URL, original_cookie,
            headers={"Referer": REFERER_URL},
            data=b"",
        )
        if last.response_cookie_ambiguous:
            return ApiResult(
                False, status=last.status,
                error="Cookie replacement scope is ambiguous during rotation maintenance; state is inconclusive.",
                rotated_cookie=latest_rotation, cookie_ambiguous=True,
            )
        final_rotation = last.response_rotated_cookie
        raw_auth_error = _is_auth_error(last)
        if last.response_cookie_invalidated:
            return ApiResult(
                False, status=last.status,
                error="Roblox deleted or expired the session cookie during rotation maintenance.",
                rotated_cookie=latest_rotation, auth_rejected=True, cookie_invalidated=True,
            )
        if not (200 <= last.status < 300) or raw_auth_error:
            return ApiResult(
                False, status=last.status, error=_response_error(last),
                rotated_cookie=latest_rotation, auth_error=False, auth_rejected=raw_auth_error,
            )
        if final_rotation:
            return ApiResult(
                True, final_rotation, last.status, rotated_cookie=final_rotation,
                cookie_expires_at=last.response_cookie_expires_at,
            )
        return ApiResult(
            False, status=last.status,
            error=("Roblox did not return .ROBLOSECURITY on the final "
                   "/v1/session/refresh response; rotation is unconfirmed."),
            rotated_cookie=latest_rotation, auth_error=False,
        )

    def refresh_session(self, cookie: str) -> ApiResult:
        """Replace only the current session with ``/v2/session/refresh``.

        This never calls logout-from-all-sessions. A successful renewal requires
        a newer `.ROBLOSECURITY` value on the final refresh response; a rotation
        from an earlier CSRF challenge is not sufficient.
        """
        try:
            original_cookie = normalize_cookie(cookie)
        except CookieError as exc:
            return ApiResult(False, error=str(exc))
        last, latest_rotation, _newest_cookie = self._post_with_csrf(
            REFRESH_SESSION_URL, original_cookie,
            headers={"Referer": REFERER_URL},
            data=b"",
        )
        if last.response_cookie_ambiguous:
            return ApiResult(
                False, status=last.status,
                error="Cookie replacement scope is ambiguous during refresh; renewal is unconfirmed.",
                rotated_cookie=latest_rotation, cookie_ambiguous=True,
            )
        final_rotation = last.response_rotated_cookie
        tested_cookie = last.request_cookie or original_cookie
        raw_auth_error = _is_auth_error(last)
        if last.response_cookie_invalidated:
            return ApiResult(
                False, status=last.status,
                error="Roblox deleted or expired the session cookie during refresh.",
                rotated_cookie=latest_rotation, auth_rejected=True, cookie_invalidated=True,
            )
        if not (200 <= last.status < 300) or raw_auth_error:
            return ApiResult(
                False, status=last.status, error=_response_error(last),
                rotated_cookie=latest_rotation, auth_error=False, auth_rejected=raw_auth_error,
            )
        new_cookie = final_rotation
        if not new_cookie or new_cookie == tested_cookie or new_cookie == original_cookie:
            return ApiResult(
                False, status=last.status,
                error=("Roblox did not return a newer .ROBLOSECURITY cookie from "
                       "/v2/session/refresh; renewal is unconfirmed. Validate any rotation or sign in again."),
                rotated_cookie=latest_rotation, auth_error=False,
            )
        return ApiResult(True, new_cookie, last.status, rotated_cookie=new_cookie)

    def get_avatar_url(self, user_id: int) -> str | None:
        url = (
            "https://thumbnails.roblox.com/v1/users/avatar-bust?"
            + urllib.parse.urlencode({"userIds": int(user_id), "size": "150x150",
                                      "format": "Png", "isCircular": "true"})
        )
        result = self._retry("GET", url, extra_hosts={"roblox.com"})
        if result.status != 200:
            return None
        try:
            data = json.loads(result.body.decode("utf-8"))
            return data["data"][0].get("imageUrl") or None
        except Exception:
            return None

    def download_image(self, url: str, dest: Path) -> bool:
        if not _host_allowed(url, None, {"rbxcdn.com", "robloxusercontent.com", "roblox.com"}):
            return False
        result = self._request("GET", url, extra_hosts={"rbxcdn.com", "robloxusercontent.com", "roblox.com"})
        if result.status != 200 or not result.body or len(result.body) > MAX_AVATAR_BYTES:
            return False
        content_type = result.header("Content-Type").lower()
        if content_type and not any(kind in content_type for kind in ("image/png", "image/jpeg", "image/webp")):
            return False
        try:
            _atomic_write_bytes(Path(dest), result.body)
            return True
        except Exception:
            return False


def validate_latest_cookie(api: RobloxAPI, cookie: str) -> ValidationResult:
    """Use stable validation when available; keep older API fakes compatible."""
    stable = getattr(api, "validate_cookie_stable", None)
    if callable(stable):
        return stable(cookie)
    return api.validate_cookie(cookie)


# ---------------------------------------------------------------------------
# Multi-instance và launch
# ---------------------------------------------------------------------------

class NamedMutex:
    """Named Windows mutex có ownership rõ ràng; dùng cho RAM và Roblox."""

    def __init__(self, name: str, contended_message: str):
        self.name = name
        self.contended_message = contended_message
        self._lock = threading.RLock()
        self._handle = None
        self.last_error = ""
        self.init_error = ""
        self._kernel32 = None
        if sys.platform.startswith("win"):
            try:
                self._kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
                self._kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
                self._kernel32.CreateMutexW.restype = wintypes.HANDLE
                self._kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
                self._kernel32.WaitForSingleObject.restype = wintypes.DWORD
                self._kernel32.ReleaseMutex.argtypes = [wintypes.HANDLE]
                self._kernel32.ReleaseMutex.restype = wintypes.BOOL
                self._kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
                self._kernel32.CloseHandle.restype = wintypes.BOOL
            except Exception as exc:
                self.init_error = safe_exception(exc)
                self.last_error = self.init_error

    @property
    def active(self) -> bool:
        with self._lock:
            return self._handle is not None

    def enable(self) -> bool:
        with self._lock:
            if self._handle is not None:
                return True
            self.last_error = ""
            if not self._kernel32:
                self.last_error = f"{self.name} is supported only on Windows."
                if self.init_error:
                    self.last_error += f" {self.init_error}"
                return False
            handle = self._kernel32.CreateMutexW(None, False, self.name)
            if not handle:
                self.last_error = f"CreateMutexW failed ({ctypes.get_last_error()})."
                return False
            wait = self._kernel32.WaitForSingleObject(handle, 0)
            if wait not in (0, 0x80):  # WAIT_OBJECT_0 / WAIT_ABANDONED
                self._kernel32.CloseHandle(handle)
                self.last_error = self.contended_message
                return False
            self._handle = handle
            return True

    def disable(self) -> None:
        with self._lock:
            handle, self._handle = self._handle, None
            if handle and self._kernel32:
                self._kernel32.ReleaseMutex(handle)
                self._kernel32.CloseHandle(handle)


class MultiInstanceController(NamedMutex):
    """Giữ đúng ROBLOX_singletonMutex; không tạo singletonEvent sai kiểu."""

    def __init__(self):
        super().__init__(
            "ROBLOX_singletonMutex",
            "Roblox holds the single-instance mutex. Close Roblox and Roblox Tray, "
            "then click Retry multi-instance.",
        )


class RobloxCookieLock:
    """RAM 773 fix: giữ RobloxCookies.dat ở share-mode 0, không sửa nội dung file."""

    def __init__(self, cookies_path: Path | None = None, disable_file: Path | None = None):
        self.cookies_path = Path(cookies_path) if cookies_path else None
        if disable_file:
            self.disable_file = Path(disable_file)
        elif getattr(sys, "frozen", False):
            self.disable_file = Path(sys.executable).resolve().parent / "no773fix.txt"
        else:
            self.disable_file = Path(__file__).resolve().parent.parent / "no773fix.txt"
        self._handle = None
        self._lock = threading.RLock()
        self._kernel32 = None
        self.last_error = ""
        self.init_error = ""
        if sys.platform.startswith("win"):
            try:
                self._kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
                self._kernel32.CreateFileW.argtypes = [
                    wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p,
                    wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p,
                ]
                self._kernel32.CreateFileW.restype = wintypes.HANDLE
                self._kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
                self._kernel32.CloseHandle.restype = wintypes.BOOL
            except Exception as exc:
                self.init_error = safe_exception(exc)
                self.last_error = self.init_error

    @property
    def active(self) -> bool:
        with self._lock:
            return self._handle is not None

    def _default_cookies_path(self) -> Path | None:
        local = os.environ.get("LOCALAPPDATA", "")
        return Path(local) / "Roblox" / "LocalStorage" / "RobloxCookies.dat" if local else None

    def enable(self) -> bool:
        with self._lock:
            if self._handle is not None:
                return True
            self.last_error = ""
            if not self._kernel32:
                self.last_error = self.init_error or "The 773 fix is supported only on Windows."
                return False
            if self.disable_file.exists():
                self.last_error = "The 773 fix was disabled by no773fix.txt."
                return False
            path = self.cookies_path or self._default_cookies_path()
            if not path or not path.is_file():
                self.last_error = "RobloxCookies.dat does not exist; the 773 fix was not applied."
                return False
            handle = self._kernel32.CreateFileW(
                str(path), 0x80000000 | 0x40000000, 0, None, 3, 0x80, None,
            )
            invalid = ctypes.c_void_p(-1).value
            if handle in (None, 0, invalid):
                self.last_error = f"Could not lock RobloxCookies.dat (Windows error {ctypes.get_last_error()})."
                return False
            self._handle = handle
            return True

    def disable(self) -> None:
        with self._lock:
            handle, self._handle = self._handle, None
            if handle and self._kernel32:
                self._kernel32.CloseHandle(handle)


def _exe_from_command(command: str) -> str:
    command = command.strip()
    if command.startswith('"'):
        end = command.find('"', 1)
        if end > 1:
            return command[1:end]
    return command.split()[0] if command.split() else ""


def normalize_roblox_exe(custom_path: str = "") -> str:
    if not custom_path:
        return ""
    path = Path(custom_path.strip().strip('"'))
    try:
        if path.is_file() and path.name.lower() == "robloxplayerbeta.exe":
            return str(path)
        if path.is_dir():
            direct = path / "RobloxPlayerBeta.exe"
            if direct.exists():
                return str(direct)
            versions = path / "Versions"
            for root in (path, versions):
                if root.exists():
                    candidates = list(root.glob("version-*/RobloxPlayerBeta.exe"))
                    if candidates:
                        return str(max(candidates, key=lambda p: p.stat().st_mtime))
    except OSError:
        pass
    return ""


def find_roblox_exe(custom_path: str = "") -> str:
    custom = normalize_roblox_exe(custom_path)
    if custom:
        return custom
    candidates = []
    if sys.platform.startswith("win"):
        try:
            import winreg
            for root, key_path in (
                (winreg.HKEY_CURRENT_USER, r"Software\Classes\roblox-player\shell\open\command"),
                (winreg.HKEY_CLASSES_ROOT, r"roblox-player\shell\open\command"),
            ):
                try:
                    with winreg.OpenKey(root, key_path) as key:
                        command, _ = winreg.QueryValueEx(key, None)
                    exe = normalize_roblox_exe(_exe_from_command(str(command)))
                    if exe:
                        candidates.append(exe)
                except OSError:
                    pass
            try:
                with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, r"roblox\DefaultIcon") as key:
                    icon, _ = winreg.QueryValueEx(key, None)
                exe = normalize_roblox_exe(str(icon).split(",")[0])
                if not exe and Path(str(icon).split(",")[0]).exists():
                    parent = Path(str(icon).split(",")[0]).parent
                    exe = normalize_roblox_exe(str(parent))
                if exe:
                    candidates.append(exe)
            except OSError:
                pass
        except ImportError:
            pass
    roots = []
    local = os.environ.get("LOCALAPPDATA", "")
    if local:
        for name in ("Roblox", "Bloxstrap", "Fishstrap", "Froststrap", "Voidstrap"):
            roots.append(Path(local) / name / "Versions")
    for variable in ("ProgramFiles(x86)", "ProgramFiles"):
        base = os.environ.get(variable, "")
        if base:
            roots.append(Path(base) / "Roblox" / "Versions")
    found = []
    for root in roots:
        try:
            for exe in root.glob("version-*/RobloxPlayerBeta.exe"):
                try:
                    found.append((exe.stat().st_mtime, str(exe)))
                except OSError:
                    pass
        except OSError:
            pass
    candidates.extend(path for _, path in sorted(found, reverse=True))
    return next((path for path in candidates if Path(path).is_file()), "")


def parse_place_input(value: str) -> int | None:
    """Parse Place ID/link nghiêm ngặt; input sai phải báo lỗi, không launch home."""
    text = (value or "").strip()
    if not text:
        return None
    if text.isdigit():
        place_id = int(text)
        if not 0 < place_id <= 2**63 - 1:
            raise LaunchError("Place ID must be a positive 64-bit integer.")
        return place_id
    try:
        parsed = urllib.parse.urlparse(text if "://" in text else "https://" + text)
        host = (parsed.hostname or "").lower()
        if parsed.scheme not in ("http", "https") or not (host == "roblox.com" or host.endswith(".roblox.com")):
            raise LaunchError("The game link must belong to roblox.com.")
        query = urllib.parse.parse_qs(parsed.query)
        for key in ("placeId", "place_id"):
            if query.get(key) and query[key][0].isdigit() and 0 < int(query[key][0]) <= 2**63 - 1:
                return int(query[key][0])
        parts = [part for part in parsed.path.split("/") if part]
        for index, part in enumerate(parts[:-1]):
            if part.lower() == "games" and parts[index + 1].isdigit():
                place_id = int(parts[index + 1])
                if 0 < place_id <= 2**63 - 1:
                    return place_id
    except LaunchError:
        raise
    except Exception as exc:
        raise LaunchError(f"Invalid game link: {safe_exception(exc)}") from exc
    raise LaunchError("Place ID not found. Example: 12345 or https://www.roblox.com/games/12345/...")


def validate_job_id(value: str) -> str:
    job = (value or "").strip()
    if not job:
        return ""
    if len(job) > 128 or not re.fullmatch(r"[A-Za-z0-9_-]+", job):
        raise LaunchError("Job ID may contain only letters/numbers, '_' or '-' (maximum 128 characters).")
    return job


@dataclass(frozen=True)
class LaunchTarget:
    place_id: int | None = None
    job_id: str = ""
    launch_data: str = ""
    browser_tracker_id: str = ""

    def __post_init__(self) -> None:
        if self.place_id is not None and (
            isinstance(self.place_id, bool) or not isinstance(self.place_id, int)
            or not 0 < self.place_id <= 2**63 - 1
        ):
            raise LaunchError("Place ID must be a positive 64-bit integer.")
        validate_job_id(self.job_id)
        if self.browser_tracker_id:
            validate_tracker_id(self.browser_tracker_id)
        if len(self.launch_data) > 2048 or any(ord(ch) < 32 or ord(ch) == 127 for ch in self.launch_data):
            raise LaunchError("Launch data is too long or contains control characters")


def build_place_launcher_url(target: LaunchTarget) -> str:
    if target.place_id is None:
        return ""
    tracker = validate_tracker_id(target.browser_tracker_id) if target.browser_tracker_id else ""
    params = [
        ("request", "RequestGameJob" if target.job_id else "RequestGame"),
        ("browserTrackerId", tracker),
        ("placeId", str(target.place_id)),
    ]
    if target.job_id:
        params.append(("gameId", target.job_id))
    params.append(("isPlayTogetherGame", "false"))
    if target.launch_data:
        params.append(("launchData", target.launch_data))
    # Use the www PlaceLauncher host from current launch references. Direct
    # Windows argv remains --app -t <ticket> -j <joinURL>.
    return "https://www.roblox.com/Game/PlaceLauncher.ashx?" + urllib.parse.urlencode(params)


def _validate_ticket(ticket: str) -> str:
    ticket = (ticket or "").strip()
    # '+' là delimiter của roblox-player:, không phải ký tự an toàn trong gameinfo.
    if (not ticket or len(ticket) > 4096
            or any(ch.isspace() or ord(ch) < 32 or ch == "+" for ch in ticket)):
        raise LaunchError("Invalid authentication ticket.")
    return ticket


def build_protocol_url(ticket: str, target: LaunchTarget) -> str:
    ticket = _validate_ticket(ticket)
    launch_time = int(time.time() * 1000)
    tracker = validate_tracker_id(target.browser_tracker_id or generate_tracker_id())
    if target.place_id is None:
        return (
            f"roblox-player:1+launchmode:app+gameinfo:{ticket}+launchtime:{launch_time}"
            f"+browsertrackerid:{tracker}"
        )
    join_url = build_place_launcher_url(target)
    encoded = urllib.parse.quote(join_url, safe="")
    return (
        f"roblox-player:1+launchmode:play+gameinfo:{ticket}+launchtime:{launch_time}"
        f"+placelauncherurl:{encoded}+browsertrackerid:{tracker}"
        "+robloxLocale:en_us+gameLocale:en_us+channel:+LaunchExp:InApp"
    )


def build_direct_args(exe: str, ticket: str, target: LaunchTarget) -> list:
    ticket = _validate_ticket(ticket)
    exe = normalize_roblox_exe(exe)
    if not exe:
        raise LaunchError("RobloxPlayerBeta.exe was not found. Select its path in Settings.")
    args = [exe, "--app", "-t", ticket]
    join_url = build_place_launcher_url(target)
    if join_url:
        args.extend(["-j", join_url])
    if target.browser_tracker_id:
        # Explicit tracker on the command line lets RAM match the spawned
        # process back to its account even for app-mode launches.
        args.extend(["-b", validate_tracker_id(target.browser_tracker_id)])
    return args


@dataclass
class LaunchOutcome:
    method: str
    pid: int | None = None
    detail: str = ""


class RobloxLauncher:
    def protocol_start(self, url: str) -> None:
        if not sys.platform.startswith("win") or not hasattr(os, "startfile"):
            raise LaunchError("Protocol launch is supported only on Windows.")
        try:
            os.startfile(url)  # type: ignore[attr-defined]
        except Exception as exc:
            raise LaunchError(f"Could not open the roblox-player protocol: {safe_exception(exc)}") from exc

    def direct_start(self, args: list) -> int:
        try:
            flags = 0x08000000 if sys.platform.startswith("win") else 0  # CREATE_NO_WINDOW
            process = subprocess.Popen(
                args, cwd=str(Path(args[0]).parent),
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                creationflags=flags,
            )
            return process.pid
        except Exception as exc:
            raise LaunchError(f"Could not start Roblox: {safe_exception(exc)}") from exc

    def launch(self, ticket: str, target: LaunchTarget, mode: str = "auto", custom_exe: str = "") -> LaunchOutcome:
        if mode not in {"auto", "protocol", "direct"}:
            raise LaunchError("Invalid launch mode.")
        protocol_error = None
        if mode in ("auto", "protocol"):
            try:
                self.protocol_start(build_protocol_url(ticket, target))
                return LaunchOutcome("protocol", detail="Command sent through the roblox-player protocol.")
            except LaunchError as exc:
                protocol_error = exc
                if mode == "protocol":
                    raise
        try:
            args = build_direct_args(custom_exe or find_roblox_exe(), ticket, target)
            pid = self.direct_start(args)
            detail = "Roblox process started directly."
            if protocol_error:
                detail += " Fell back from protocol."
            return LaunchOutcome("direct", pid, detail)
        except LaunchError as direct_error:
            if protocol_error:
                raise LaunchError(f"{protocol_error} | {direct_error}") from direct_error
            raise


# ---------------------------------------------------------------------------
# Launch workflow có regression test: luôn dùng cookie mới sau refresh
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class LaunchRequest:
    account_id: str
    account_name: str
    cookie: str
    target: LaunchTarget
    mode: str = "auto"
    custom_exe: str = ""


@dataclass
class LaunchResult:
    ok: bool
    account_id: str
    stage: str = ""
    error: str = ""
    error_code: str = ""
    method: str = ""
    pid: int | None = None
    detail: str = ""
    cookie_update: str | None = None
    user: dict | None = None
    auth_error: bool = False
    cookie_validated: bool = False
    http_status: int = 0
    # Authoritative rejection/invalidation provenance for UI storage decisions.
    # ``auth_error`` can stop a launch for a rejected replacement without proving that the
    # older cookie still stored on disk is expired.
    rejected_cookies: tuple[str, ...] = ()


def launch_rejects_cookie(result: LaunchResult, cookie: str | None) -> bool:
    """Whether launch auth evidence confirms expiry of the stored credential."""
    if not result.auth_error or not cookie:
        return False
    try:
        target = normalize_cookie(cookie)
    except CookieError:
        return False
    rejected = []
    for candidate in result.rejected_cookies:
        try:
            rejected.append(normalize_cookie(candidate))
        except CookieError:
            continue
    if result.rejected_cookies:
        return target in rejected
    # Compatibility for older direct fakes/callers only when no replacement is
    # involved. Real perform_launch results always carry explicit provenance.
    return not result.cookie_update


def perform_launch(request: LaunchRequest, api: RobloxAPI, launcher: RobloxLauncher,
                   auto_refresh: str = "ask",
                   refresh_decider: Callable[[str, str], bool] | None = None,
                   multi_controller: MultiInstanceController | None = None,
                   multi_required: bool = True,
                   progress: Callable[[str, str], None] | None = None) -> LaunchResult:
    """Mint a ticket first; confirm suspicious auth responses before changing state.

    The function runs synchronously in a worker. UI callbacks must be marshalled
    to the main thread by the caller. ``auth_error`` is true only after the
    identity endpoint confirms rejection; network/429/5xx and CSRF are not expiry.
    """
    def report(stage: str, message: str) -> None:
        if progress:
            progress(stage, redact_text(message, 300))

    current_cookie = request.cookie
    cookie_dirty = False
    user = None
    refreshed = False
    auth_error = False
    cookie_validated = False
    rejected_cookies: tuple[str, ...] = ()

    def failed(stage: str, code: str, message: str, cookie: str | None = None,
               user: dict | None = None, http_status: int = 0) -> LaunchResult:
        return LaunchResult(
            False, request.account_id, stage, redact_text(message), code,
            cookie_update=cookie, user=user, auth_error=auth_error,
            cookie_validated=cookie_validated, http_status=http_status,
            rejected_cookies=rejected_cookies,
        )

    if multi_required and multi_controller is not None and not multi_controller.active:
        return failed("multi_instance", "multi_instance_blocked",
                      multi_controller.last_error or "Multi-instance is not active.")

    def accept_rotated(rotated: str | None) -> bool:
        nonlocal current_cookie, cookie_dirty, auth_error, cookie_validated
        if not rotated or rotated == current_cookie:
            return False
        try:
            rotated = normalize_cookie(rotated)
        except CookieError:
            return False
        current_cookie = rotated
        cookie_dirty = True
        # A Set-Cookie value is not proof that the replacement is valid.
        auth_error = False
        cookie_validated = False
        return True

    def stage_detail(stage: str, status: int, error: str) -> str:
        status_text = f"HTTP {status}" if status else "no HTTP status/network error"
        return redact_text(
            f"{stage} ({status_text}): {error or 'Roblox rejected the request'}", 500,
        )

    def apply_validation(validation: ValidationResult) -> ValidationResult:
        nonlocal user, auth_error, cookie_validated, rejected_cookies
        if getattr(validation, "cookie_ambiguous", False):
            auth_error = False
            cookie_validated = False
            return validation
        probe_cookie = current_cookie
        accept_rotated(validation.rotated_cookie)
        if validation.ok:
            user = validation.user
            auth_error = False
            # Identity confirms the credential used by the successful response,
            # not a newer Set-Cookie value returned alongside that response.
            cookie_validated = validation_covers_cookie(validation, current_cookie)
            if cookie_dirty and not validation.validated_cookie:
                # Legacy no-provenance fakes are compatible only for an
                # unchanged credential; never use them to validate a replacement.
                cookie_validated = False
        elif validation.status == "expired":
            current_rejections = validation_rejected_cookies(validation, probe_cookie)
            rejected_cookies = tuple(dict.fromkeys((
                *rejected_cookies, *current_rejections,
            )))
            # A replacement's 401 stops this launch, but is not evidence that an
            # older unprobed credential is expired. Legacy direct fakes are
            # inferred only from the exact probe cookie above.
            auth_error = bool(current_rejections)
            cookie_validated = False
        else:
            auth_error = False
            cookie_validated = False
        return validation

    def needs_confirmation(result: ApiResult) -> bool:
        return bool(
            getattr(result, "auth_rejected", False)
            or getattr(result, "auth_error", False)
            or getattr(result, "cookie_invalidated", False)
            or getattr(result, "cookie_ambiguous", False)
            or result.status == 401
        )

    def ticket_network_failure(result: ApiResult) -> bool:
        """Ticket mint failed on transport (proxy dropped the tunnel, EOF...).

        Distinct from an auth rejection: no confirmation probe runs and no
        refresh is attempted — minting again is safe because an unused
        ticket simply expires, while a dropped connection says nothing
        about the session. (v1.4.0: flaky SG exits commonly eat the first
        ticket POST mid-response with UNEXPECTED_EOF, and the launch used
        to fail right there even though the session itself was fine.)
        """
        return bool(
            not result.ok
            and result.status == 0
            and bool(result.error)
            and not getattr(result, "cookie_ambiguous", False)
            and not getattr(result, "cookie_invalidated", False)
            and not getattr(result, "auth_rejected", False)
        )

    def confirm_rejection(result: ApiResult) -> ValidationResult:
        if getattr(result, "cookie_ambiguous", False):
            return ValidationResult(
                "unknown", result.status, None, result.error, cookie_ambiguous=True,
            )
        # Use the newest rotation for the probe, never the rejected older cookie.
        accept_rotated(result.rotated_cookie)
        validation = validate_latest_cookie(api, current_cookie)
        return apply_validation(validation)

    def refresh_allowed(reason: str) -> bool:
        if auto_refresh == "always":
            return True
        if auto_refresh == "never":
            return False
        return bool(refresh_decider and refresh_decider(request.account_name, reason))

    def refresh_once(origin_stage: str, origin_status: int,
                     origin_error: str) -> tuple[bool, str, str, str, int]:
        """Refresh once after a confirmed rejection; return stage/status diagnostics."""
        nonlocal current_cookie, cookie_dirty, refreshed, user, auth_error, cookie_validated
        reason = stage_detail(origin_stage, origin_status, origin_error)
        if refreshed:
            return (False, reason + "; refresh was already attempted once.",
                    "relogin_required", origin_stage, origin_status)
        if not refresh_allowed(reason):
            return (False, reason + "; refresh declined/disabled. Use Web login to sign in again.",
                    "relogin_required", origin_stage, origin_status)
        report(
            "refreshing",
            f"{request.account_name}: {reason}. Requesting current-session refresh; "
            "this does not call logout-from-all-sessions.",
        )
        # Do not inherit the origin's confirmed state if renewal itself has a
        # network error or an inconclusive response.
        auth_error = False
        cookie_validated = False
        result = api.refresh_session(current_cookie)
        if getattr(result, "cookie_ambiguous", False):
            return False, stage_detail(
                "refresh", result.status,
                result.error or "Ambiguous cookie scope; refresh stopped.",
            ), "refresh_failed", "refresh", result.status
        accept_rotated(result.rotated_cookie)
        if needs_confirmation(result):
            confirmation = confirm_rejection(result)
            if confirmation.status == "unknown":
                message = stage_detail(
                    "refresh confirmation", confirmation.http_status,
                    confirmation.error or "Could not confirm the refresh rejection",
                )
                return False, message, "refresh_failed", "refresh", result.status
            if not auth_error:
                message = stage_detail(
                    "refresh", result.status,
                    (result.error or "Refresh request rejected")
                    + "; identity probe still validates the session",
                )
                return False, message, "refresh_failed", "refresh", result.status
            message = stage_detail(
                "refresh confirmation", confirmation.http_status,
                confirmation.error or "Identity endpoint confirmed the session is invalid",
            )
            return False, message, "relogin_required", "refresh", result.status

        if not result.ok or not result.value:
            message = stage_detail("refresh", result.status, result.error or "Refresh session failed")
            return False, message, "refresh_failed", "refresh", result.status
        try:
            new_cookie = normalize_cookie(result.value)
        except CookieError as exc:
            return False, str(exc), "refresh_failed", "refresh", result.status

        # Use and validate the replacement before retrying the ticket request.
        current_cookie = new_cookie
        cookie_dirty = True
        refreshed = True
        auth_error = False
        cookie_validated = False
        validation = validate_latest_cookie(api, current_cookie)
        apply_validation(validation)
        if validation.ok and cookie_validated:
            return True, "", "", "", validation.http_status
        if validation.status == "expired":
            code = "relogin_required"
        else:
            code = "refresh_failed"
        detail = validation.error or "Could not verify the refreshed cookie"
        if validation.ok and not cookie_validated:
            detail = "The refreshed cookie rotated again; the newest replacement still needs validation"
        message = stage_detail("refresh validation", validation.http_status, detail)
        return False, message, code, "refresh_validate", validation.http_status

    def report_warnings(result: ApiResult) -> None:
        for warning in result.warnings:
            report("ticket", warning)

    def request_ticket() -> tuple[ApiResult, ValidationResult | None]:
        nonlocal auth_error
        report("ticket", f"{request.account_name}: requesting client assertion and authentication ticket...")
        result = api.get_auth_ticket(current_cookie)
        if getattr(result, "cookie_ambiguous", False):
            auth_error = False
            report_warnings(result)
            return result, ValidationResult(
                "unknown", result.status, None, result.error, cookie_ambiguous=True,
            )
        accept_rotated(result.rotated_cookie)
        confirmation = None
        if needs_confirmation(result):
            confirmation = confirm_rejection(result)
        else:
            # A network/429/5xx/CSRF result is not an auth rejection.
            auth_error = False
        report_warnings(result)
        return result, confirmation

    def confirmation_failure(result: ApiResult, confirmation: ValidationResult) -> LaunchResult:
        message = stage_detail("ticket", result.status, result.error or "Ticket request failed")
        message += "; " + stage_detail(
            "identity confirmation", confirmation.http_status,
            confirmation.error or "Identity state is inconclusive",
        )
        return failed(
            "ticket", "validation_unknown", message,
            current_cookie if cookie_dirty else None, user, result.status,
        )

    # Current Roblox launch orchestration mints the ticket first. In particular,
    # do not let a legacy validation redirect prevent a otherwise usable ticket.
    ticket_result, confirmation = request_ticket()
    if confirmation is not None and confirmation.status == "unknown":
        return confirmation_failure(ticket_result, confirmation)

    # Ticket rejected while the identity probe still validates the session:
    # the classic transient pattern (exit IP just changed — VPN toggled — or a
    # proxy failed over mid-launch). The session is alive, so retry the ticket
    # with spacing instead of failing or refreshing from this state. A pure
    # network failure at mint time (status 0 — the SG proxy dropped the tunnel
    # mid-response) takes the same spaced retry; minting again is safe because
    # an unused ticket simply expires.
    ticket_retries = 0
    ticket_sleep = getattr(api, "sleep", None) or time.sleep
    while (not ticket_result.ok and not auth_error and ticket_retries < 2
           and ((confirmation is not None and confirmation.ok)
                or ticket_network_failure(ticket_result))):
        ticket_retries += 1
        ticket_sleep(2.0 if ticket_retries == 1 else 5.0)
        if ticket_network_failure(ticket_result):
            detail = ("ticket request failed on the network (the connection "
                      "was dropped); retrying the ticket request...")
        else:
            detail = ("identity probe still validates the session; "
                      "retrying the ticket request...")
        report("ticket", f"{request.account_name}: {detail}")
        ticket_result, confirmation = request_ticket()
        if confirmation is not None and confirmation.status == "unknown":
            return confirmation_failure(ticket_result, confirmation)

    if (auth_error and not refreshed
            and not getattr(ticket_result, "cookie_invalidated", False)):
        ok, error, code, stage, status = refresh_once(
            "ticket", ticket_result.status,
            ticket_result.error or "Authentication-ticket request returned an auth rejection",
        )
        if not ok:
            return failed(stage, code, error,
                          current_cookie if cookie_dirty else None, user, status)
        # Retry with the validated replacement cookie, never the old variable.
        ticket_result, confirmation = request_ticket()
        if confirmation is not None and confirmation.status == "unknown":
            return confirmation_failure(ticket_result, confirmation)

    if auth_error:
        message = stage_detail(
            "ticket", ticket_result.status,
            ticket_result.error or "Identity endpoint confirmed the session is invalid",
        )
        return failed("ticket", "relogin_required", message,
                      current_cookie if cookie_dirty else None, user, ticket_result.status)

    if not ticket_result.ok:
        message = stage_detail(
            "ticket", ticket_result.status,
            ticket_result.error or "Could not obtain an authentication ticket",
        )
        if confirmation is not None and confirmation.ok:
            message += "; identity probe still validates the session, so no refresh was attempted"
        if ticket_result.warnings:
            message += " | " + " | ".join(redact_text(w, 240) for w in ticket_result.warnings)
        return failed("ticket", "ticket_failed", message,
                      current_cookie if cookie_dirty else None, user, ticket_result.status)

    report("launching", f"{request.account_name}: sending launch command...")
    try:
        outcome = launcher.launch(ticket_result.value, request.target, request.mode, request.custom_exe)
    except LaunchError as exc:
        return failed("launch", "launch_failed", safe_exception(exc),
                      current_cookie if cookie_dirty else None, user, ticket_result.status)
    return LaunchResult(
        True, request.account_id, "done", method=outcome.method, pid=outcome.pid,
        detail=outcome.detail or "Launch command sent; joining a server is decided by Roblox client.",
        cookie_update=current_cookie if cookie_dirty else None, user=user,
        auth_error=False, cookie_validated=cookie_validated, http_status=ticket_result.status,
        rejected_cookies=rejected_cookies,
    )

