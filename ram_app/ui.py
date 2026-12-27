# UI/worker boundaries intentionally contain and sanitize unexpected failures.
# ruff: noqa: BLE001
from __future__ import annotations

import copy
import json
import os
import queue
import random
import subprocess
import sys
import threading
import time
import tkinter as tk
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

try:
    from PIL import Image, ImageTk
    HAS_PIL = True
except Exception:
    HAS_PIL = False

from .account_row import AccountRow, format_timestamp
from .browser_login import BrowserLoginManager
from .core import (
    APP_TITLE,
    VERSION,
    AccountStore,
    CookieError,
    LaunchError,
    LaunchRequest,
    LaunchResult,
    LaunchTarget,
    MultiInstanceController,
    RobloxAPI,
    RobloxCookieLock,
    RobloxLauncher,
    SecurityError,
    SimpleCrypto,
    StorageError,
    ValidationResult,
    VaultBackupError,
    account_display_name,
    apply_safe_settings,
    build_vault_backup,
    get_config_dir,
    launch_rejects_cookie,
    merge_backup_accounts,
    new_account,
    normalize_cookie,
    parse_place_input,
    perform_launch,
    read_vault_backup,
    redact_text,
    risky_settings_findings,
    safe_exception,
    utc_now_iso,
    validate_latest_cookie,
    validation_covers_cookie,
    validation_rejects_cookie,
)
from .customization import import_png, load_custom_themes, resolve_png
from .dialogs import AddAccountDialog, ImportDialog, SettingsDialog, WebLoginDialog
from .i18n import (
    LANGUAGE_LABELS,
    Translator,
    language_code,
    language_values,
)
from .i18n import localize_tree as localize_widget_tree
from .network_route import (
    SG_CACHE_BACKUPS,
    SG_POOL_TARGET,
    bridge_last_open_error,
    current_bridge,
    discover_singapore_proxy,
    ensure_bridge,
    ensure_bridge_pool,
    load_sg_cache,
    redact_proxy_url,
    save_sg_pool,
    sg_cache_is_fresh,
    sg_cache_needs_refresh,
    sg_cache_pool,
    stop_route_bridge,
    validate_cached_pool,
)
from .session_maintenance import (
    MaintenanceResult,
    clear_cookie_metadata,
    clear_schedule_preserving_expiry,
    expiry_probe_state,
    expiry_recheck_due,
    maintain_session,
    maintenance_due,
    network_context,
    record_expiry_probe,
    set_network_context_extra,
    validated_network_state,
    write_maintenance_result_metadata,
)
from .theme import THEMES, ThemeManager
from .widgets import Card, ModernButton, ScrollFrame, StatusPill
from .window_manager import (
    MACRO_PRESETS,
    AntiAfkController,
    InstanceRegistry,
    LayoutSettings,
    MacroRunner,
    MonitorDesc,
    RelaunchBreaker,
    RobloxWindowManager,
    WindowInfo,
    apply_fps_cap,
    apply_volume,
    clean_anti_afk_action,
    clean_anti_afk_interval_minutes,
    clean_choice,
    clean_fps_cap,
    clean_gfx_preset,
    clean_int,
    clean_macro_preset,
    clean_volume_percent,
    clear_legacy_exe_client_settings,
    client_settings_path,
    macro_steps,
    restore_ram_setting_backups,
    write_client_settings,
)


class App(tk.Tk):
    """Tk main thread sở hữu mọi widget/account mutation.

    Worker chỉ được gọi post_event(); queue được drain trong _process_events().
    """

    def __init__(self, allow_insecure_dev: bool = False):
        super().__init__()
        self._after_ids: set[str] = set()
        self.title(f"{APP_TITLE} v{VERSION}")
        screen_w = max(1, self.winfo_screenwidth())
        screen_h = max(1, self.winfo_screenheight())
        width = max(1, min(1120, screen_w - 32))
        height = max(1, min(680, screen_h - 72))
        self.geometry(f"{width}x{height}")
        self.minsize(min(940, width), min(600, height))
        self._closing = False
        self._events = queue.Queue()
        self.config_dir = get_config_dir()
        self.avatar_dir = self.config_dir / "avatars"
        self.avatar_dir.mkdir(parents=True, exist_ok=True)
        self.crypto = SimpleCrypto(allow_insecure_dev=allow_insecure_dev)
        self.store = AccountStore(self.config_dir, self.crypto)
        self.settings = self.store.load_settings()
        self.accounts = self.store.load_accounts()
        self.translator = Translator(self.settings.get("language", "en"))
        self.themes_dir = self.config_dir / "themes"
        self.assets_dir = self.config_dir / "assets"
        self._runtime_themes = {}
        self.custom_themes, self.theme_warnings = load_custom_themes(
            self.themes_dir, THEMES["midnight"],
        )
        # Singapore route state: cached auto-discovered proxy + live status
        # shown under the WebView2 login dialog. Discovery runs in a worker;
        # results land on the Tk thread via post_event (see _finish_sg_route).
        self.sg_cache_path = self.config_dir / "sg-route-cache.json"
        self._sg_cache = load_sg_cache(self.sg_cache_path)
        self._sg_status: dict = {}
        self._sg_discovery_running = False
        self._sg_fallback_active = False
        self._sg_fallback_at = 0.0
        self._sg_fallback_logged = False
        self._sg_pending_callbacks: list = []
        self._sg_last_attempt_at = 0.0
        self.api = RobloxAPI(proxy_url=self._active_proxy_url())
        self.launcher = RobloxLauncher()
        self.network_lock = threading.RLock()
        self.multi = MultiInstanceController()
        if self.settings.get("multi_instance", False):
            self.multi.enable()
        self.cookie_lock = RobloxCookieLock()
        if self.settings.get("apply_773_fix", False):
            self.cookie_lock.enable()
        self.browser = BrowserLoginManager(self.config_dir, self.crypto)
        # Bridge pool của UI process ngay từ khởi động: helper WebView2 dùng
        # cổng loopback này (failover/race thật), không dùng thẳng URL
        # upstream thắng như trước (bridge một-proxy trong helper).
        _startup_proxy = self._active_proxy_url()
        if _startup_proxy and self.settings.get("sg_route_enabled"):
            try:
                _startup_pool = (
                    [entry.url for entry in sg_cache_pool(self._sg_cache)]
                    if self.settings.get("sg_route_mode") == "auto" else [])
                _startup_bridge = (ensure_bridge_pool(_startup_pool)
                                   if _startup_pool
                                   else ensure_bridge(_startup_proxy))
                _startup_bridge.set_failure_callback(
                    self._signal_bridge_failure)
                _startup_bridge.warm_async()
                self.browser.set_proxy_url(_startup_bridge.local_url)
            except Exception:  # startup fallback: giữ URL upstream
                self.browser.set_proxy_url(_startup_proxy)
        else:
            self.browser.set_proxy_url("")
        self.theme = ThemeManager(
            self, self.settings.get("theme", "midnight"),
            custom_themes=self.custom_themes, settings=self.settings,
        )
        if self.settings.get("theme") not in self.theme.available_themes():
            self.settings["theme"] = "midnight"
            self.theme.apply("midnight", self.settings)
        self._image_references = []
        self.image_warnings = []
        self.logo_photo = None
        self.header_photo = None
        self._load_custom_images()

        self.selected_ids = {a["id"] for a in self.accounts if a.get("selected")}
        self.focused_id = self.accounts[0]["id"] if self.accounts else None
        self.rows: dict[str, AccountRow] = {}
        self.busy_stages: dict[str, str] = {}
        self.launch_ids: set[str] = set()
        self.avatar_images = {}
        self.avatar_images_big = {}
        self.avatar_loading = set()
        self.avatar_retry_after: dict[str, float] = {}
        # Accounts with one unconfirmed expiry strike (display cache only; the
        # authoritative evidence lives in DPAPI cookie metadata).
        self.expiry_suspects: set[str] = set()
        self.expiry_thread = None
        self.logs: list[tuple[str, str, str]] = []
        _swept_profiles = self.browser.sweep_stale_profiles()
        if _swept_profiles:
            self.log(f"Removed {_swept_profiles} leftover WebView2 login profile(s) from a previous session.")
        self.current_page = "accounts"
        self.toast_win = None
        self._dialogs: dict[str, tk.Toplevel] = {}

        self.launch_queue = queue.Queue()
        self.launch_cancel = threading.Event()
        self.launch_thread: threading.Thread | None = None
        self.launch_generation = 0
        self.check_cancel = threading.Event()
        self.check_thread: threading.Thread | None = None
        self.check_generation = 0
        self.maintenance_cancel = threading.Event()
        self.maintenance_thread: threading.Thread | None = None
        self.maintenance_generation = 0

        # Window management (Windows only; inert elsewhere). The registry
        # maps live Roblox PIDs back to RAM accounts, the breaker bounds
        # watcher relaunches, and the tick below drives adoption/anti-AFK.
        self.window_manager = RobloxWindowManager()
        self.instance_registry = InstanceRegistry()
        self.anti_afk_controller = AntiAfkController(self.window_manager.backend)
        self.macro_runner = MacroRunner(self.window_manager.backend)
        self._macro_stop_event: threading.Event | None = None
        self._macro_thread: threading.Thread | None = None
        self._macro_outcome: dict | None = None
        self._bridge_failure_event = threading.Event()
        self.relaunch_breaker = RelaunchBreaker(
            clean_int(self.settings.get("relaunch_max"), 3, 1, 10),
            window_seconds=600.0,
            cooldown_seconds=clean_int(self.settings.get("relaunch_cooldown_min"), 10, 1, 60) * 60.0,
        )
        self._last_launch_targets: dict[str, LaunchTarget] = {}
        self._tracked_windows: dict[int, WindowInfo] = {}
        self._input_mirror_applied = False
        self._apply_input_mirror(
            bool(self.settings.get("input_mirror_enabled", False)), quiet=True)
        self._window_first_seen: dict[int, float] = {}
        self._priority_applied: dict[int, str] = {}
        self._relaunch_due: dict[str, float] = {}
        self._relaunch_paused_until = 0.0
        self._watcher_launch_ids: set[str] = set()
        self._breaker_announced: set[str] = set()
        self._window_vars_built = False
        self._building_window_vars = False

        self._build_ui()
        self.rebuild_account_rows()
        self.update_stats()
        self.update_multi_status()
        self.update_details()
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.after(60, self._process_events)
        self.after(250, self._show_startup_warnings)
        # Keep the auto Singapore proxy fresh in the background ("luôn cập nhật").
        self.after(500, self._sg_route_tick)
        self.log(f"Started {APP_TITLE} v{VERSION}")
        for warning in self.theme_warnings + self.image_warnings:
            self.log(warning, "warning")
        if self.multi.active:
            self.log("Multi-instance mutex acquired: ROBLOX_singletonMutex")
        elif self.settings.get("multi_instance", False):
            self.log(self.multi.last_error or "Multi-instance is not active", "warning")
        if self.settings.get("apply_773_fix", False):
            if self.cookie_lock.active:
                self.log("773 fix active: RobloxCookies.dat is held with share-mode 0")
            else:
                self.log(self.cookie_lock.last_error or "773 fix is not active", "warning")
        self._warn_risky_settings()
        if self.settings.get("check_on_startup") and self.accounts:
            self.after(700, lambda: self.check_accounts(silent=True))
        self.after(15 * 60 * 1000, self._maintenance_timer)
        self.after(2500, self._window_tick)
        if self.settings.get("anti_afk_enabled", False) and not self.window_manager.available:
            self.log(self._window_control_unavailable("Anti-AFK"),
                     "warning")
        elif not self.window_manager.available:
            try:
                backend_error = self.window_manager.backend_error()
            except Exception:
                backend_error = ""
            if backend_error:
                self.log(f"Window control unavailable: {backend_error}", "warning")
        if self.settings.get("session_maintenance", False) and self.accounts:
            self.log(
                "Automatic session maintenance is ON: /v1/session/refresh may sign out "
                "the current browser/tool session using the same cookie. Opt out in Settings.",
                "warning",
            )
            self.after(1500, self.maintain_sessions)
        # Suspect sessions left over from a previous run get their probe.
        self.after(5000, self._queue_expiry_rechecks)

    # ------------------------------------------------------------------
    # Main-thread event queue và error boundary
    # ------------------------------------------------------------------
    def after(self, ms, func=None, *args):
        """Track root timers để destroy không để callback chạy sang Tk root khác."""
        if func is None:
            return super().after(ms)
        holder = {}

        def tracked(*callback_args):
            self._after_ids.discard(holder.get("id"))
            return func(*callback_args)

        holder["id"] = super().after(ms, tracked, *args)
        self._after_ids.add(holder["id"])
        return holder["id"]

    def _cancel_after(self) -> None:
        for after_id in list(getattr(self, "_after_ids", set())):
            try:
                self.after_cancel(after_id)
            except (tk.TclError, ValueError):
                pass
        getattr(self, "_after_ids", set()).clear()

    def destroy(self) -> None:
        self._closing = True
        self._cancel_after()
        super().destroy()

    def post_event(self, callback: Callable, *args) -> None:
        if not self._closing:
            self._events.put((callback, args))

    def _process_events(self) -> None:
        if self._closing:
            return
        for _ in range(250):
            try:
                callback, args = self._events.get_nowait()
            except queue.Empty:
                break
            try:
                callback(*args)
            except Exception as exc:
                self.log(f"UI callback error: {safe_exception(exc)}", "error")
        if not self._closing:
            self.after(60, self._process_events)

    def report_callback_exception(self, exc, value, tb) -> None:
        message = safe_exception(value or exc)
        self.log(f"UI error: {message}", "error")
        try:
            messagebox.showerror("Interface error", message, parent=self)
        except Exception:  # noqa: S110
            pass

    def _show_startup_warnings(self) -> None:
        if self._closing:
            return
        if self.store.warning:
            self.log(self.store.warning, "warning")
            messagebox.showwarning("Storage warning", self.store.warning, parent=self)
        if sys.platform.startswith("win") and not self.crypto.use_dpapi:
            message = self.crypto.init_error or "DPAPI is unavailable"
            self.log(message, "error")
            messagebox.showerror(
                "Cookie protection unavailable",
                "DPAPI could not be initialized. The app will not store new cookies as plaintext.\n\n" + message,
                parent=self,
            )

    def tr(self, text: object, **values) -> str:
        """Translate UI source text; diagnostic/account data remains untouched."""
        return self.translator.tr(text, **values)

    def localize_tree(self, root=None) -> None:
        target = root or self
        localize_widget_tree(target, self.translator)
        self.theme.apply_fonts(target)

    def _load_custom_images(self) -> None:
        """Load only PNGs previously imported into the local asset vault."""
        self._image_references.clear()
        self.image_warnings.clear()
        self.logo_photo = self._read_png_setting("logo_png", (52, 52))
        self.header_photo = self._read_png_setting("header_png", (360, 54))

    def _read_png_setting(self, key: str, maximum: tuple[int, int]):
        path = resolve_png(self.settings.get(key, ""), self.assets_dir)
        if path is None:
            if self.settings.get(key):
                self.image_warnings.append(f"Ignored invalid {key}; import the PNG again.")
            return None
        try:
            if HAS_PIL:
                with Image.open(path) as source:
                    image = source.convert("RGBA")
                    image.thumbnail(maximum, Image.Resampling.LANCZOS)
                    photo = ImageTk.PhotoImage(image)
            else:
                photo = tk.PhotoImage(file=str(path))
                # Nearest-neighbour fallback keeps Tk-only source installs usable.
                while photo.width() > maximum[0] or photo.height() > maximum[1]:
                    photo = photo.subsample(2, 2)
            self._image_references.append(photo)
            return photo
        except Exception as exc:
            self.image_warnings.append(f"Could not load {key}: {safe_exception(exc)}")
            return None

    def import_png_asset(self, source: str) -> str:
        name = import_png(source, self.assets_dir)
        path = resolve_png(name, self.assets_dir)
        try:
            if path is None:
                raise ValueError("Imported PNG failed path validation")
            if HAS_PIL:
                with Image.open(path) as image:
                    image.verify()
            else:
                photo = tk.PhotoImage(file=str(path))
                photo.width()
                photo.height()
        except Exception as exc:
            try:
                if path is not None:
                    path.unlink(missing_ok=True)
            except OSError:
                pass
            raise ValueError(f"Could not import PNG: invalid image data ({safe_exception(exc)})") from exc
        return name

    def open_themes_folder(self) -> None:
        try:
            self.themes_dir.mkdir(parents=True, exist_ok=True)
            self._open_folder(self.themes_dir)
        except Exception as exc:
            messagebox.showerror(self.tr("Open folder"), safe_exception(exc), parent=self)

    def reload_custom_themes(self) -> list[str]:
        loaded, self.theme_warnings = load_custom_themes(
            self.themes_dir, THEMES["midnight"],
        )
        # Code-registered themes are runtime data too; a JSON reload must not
        # silently erase them.  Runtime registration wins on a name collision.
        loaded.update(self._runtime_themes)
        self.custom_themes = loaded
        self.theme.custom_themes = self.custom_themes
        return self.theme_warnings

    def register_theme(self, name: str, definition: dict) -> str:
        """Register a validated code theme that survives settings reloads."""
        key = self.theme.register_theme(name, definition)
        self._runtime_themes[key] = self.theme.custom_themes[key]
        self.custom_themes[key] = self._runtime_themes[key]
        return key

    def _open_folder(self, path: Path) -> None:
        if sys.platform.startswith("win"):
            os.startfile(str(path))  # type: ignore[attr-defined]
        elif sys.platform == "darwin":
            subprocess.Popen(["open", str(path)])
        else:
            subprocess.Popen(["xdg-open", str(path)])

    # ------------------------------------------------------------------
    # UI construction
    # ------------------------------------------------------------------
    def _build_ui(self) -> None:
        c = self.theme.colors
        self.configure(bg=c["bg"])
        self.sidebar = tk.Frame(self, bg=c["sidebar"], width=188)
        self.sidebar.pack(side="left", fill="y")
        self.sidebar.pack_propagate(False)
        self.main = tk.Frame(self, bg=c["bg"])
        self.main.pack(side="right", fill="both", expand=True)
        self._build_sidebar()
        self._build_header()
        self._build_statusbar()
        self.content = tk.Frame(self.main, bg=c["bg"])
        self.content.pack(fill="both", expand=True)
        self._build_accounts_page()
        self._build_activity_page()
        self._build_windows_page()
        self.show_page(self.current_page)
        self.localize_tree(self)

    def _build_sidebar(self) -> None:
        c = self.theme.colors
        brand = tk.Frame(self.sidebar, bg=c["sidebar"], height=64)
        brand.pack(fill="x", padx=8, pady=(10, 6))
        logo = tk.Label(brand, text="RAM", image=self.logo_photo or "",
                        bg=c["accent"], fg=c["on_accent"],
                        font=self.theme.font(10, True), width=4, height=1)
        if self.logo_photo:
            logo.configure(width=52, height=52, bg=c["sidebar"])
        logo.pack(side="left")
        titles = tk.Frame(brand, bg=c["sidebar"])
        titles.pack(side="left", padx=6)
        tk.Label(titles, text="ROBLOX", bg=c["sidebar"], fg=c["muted"],
                 font=("Segoe UI", 7, "bold")).pack(anchor="w")
        tk.Label(titles, text="Account Manager", bg=c["sidebar"], fg=c["text"],
                 font=("Segoe UI", 9, "bold")).pack(anchor="w")

        tk.Label(self.sidebar, text="WORKSPACE", bg=c["sidebar"], fg=c["muted"],
                 font=("Segoe UI", 7, "bold"), anchor="w").pack(fill="x", padx=14, pady=(6, 3))
        self.nav_accounts = ModernButton(self.sidebar, "  Accounts", lambda: self.show_page("accounts"),
                                         c, "ghost", True, anchor="w")
        self.nav_accounts.pack(fill="x", padx=8, pady=1)
        self.nav_activity = ModernButton(self.sidebar, "  Activity", lambda: self.show_page("activity"),
                                         c, "ghost", True, anchor="w")
        self.nav_activity.pack(fill="x", padx=8, pady=1)
        self.nav_windows = ModernButton(self.sidebar, "  Windows", lambda: self.show_page("windows"),
                                        c, "ghost", True, anchor="w")
        self.nav_windows.pack(fill="x", padx=8, pady=1)

        stats = tk.Frame(self.sidebar, bg=c["sidebar"])
        stats.pack(fill="x", padx=14, pady=9)
        self.side_total = tk.Label(stats, bg=c["sidebar"], fg=c["text"], font=("Segoe UI", 8))
        self.side_total.pack(anchor="w", pady=1)
        self.side_valid = tk.Label(stats, bg=c["sidebar"], fg=c["green"], font=("Segoe UI", 8))
        self.side_valid.pack(anchor="w", pady=1)
        self.side_expired = tk.Label(stats, bg=c["sidebar"], fg=c["red"], font=("Segoe UI", 8))
        self.side_expired.pack(anchor="w", pady=1)

        tk.Frame(self.sidebar, bg=c["border"], height=1).pack(fill="x", padx=12, pady=3)
        self.sidebar_add = ModernButton(self.sidebar, "+  Add account", self.open_add_dialog,
                                        c, "primary", True, anchor="w")
        self.sidebar_add.pack(fill="x", padx=10, pady=(8, 3))
        self.sidebar_import = ModernButton(self.sidebar, "Import cookies", self.open_import_dialog,
                                           c, "panel", True, anchor="w")
        self.sidebar_import.pack(fill="x", padx=10, pady=3)
        self.sidebar_web = ModernButton(self.sidebar, "Roblox Web login", lambda: self.open_web_login(),
                                        c, "panel", True, anchor="w")
        self.sidebar_web.pack(fill="x", padx=10, pady=3)

        bottom = tk.Frame(self.sidebar, bg=c["sidebar"])
        bottom.pack(side="bottom", fill="x", padx=10, pady=8)
        tk.Label(bottom, text="MULTI-INSTANCE", bg=c["sidebar"], fg=c["muted"],
                 font=("Segoe UI", 7, "bold"), anchor="w").pack(fill="x")
        self.multi_pill = StatusPill(bottom, c)
        self.multi_pill.configure(bg=c["sidebar"], wraplength=150, justify="left", anchor="w")
        self.multi_pill.pack(fill="x", pady=3)
        self.retry_multi_btn = ModernButton(bottom, "Retry mutex", self.retry_multi,
                                            c, "ghost", True, anchor="w")
        self.retry_multi_btn.pack(fill="x")
        self.sidebar_settings = ModernButton(bottom, "Settings", self.open_settings,
                                             c, "panel", True, anchor="w")
        self.sidebar_settings.pack(fill="x", pady=(6, 0))
        tk.Label(bottom, text=f"v{VERSION}  •  GPL-3.0", bg=c["sidebar"], fg=c["muted"],
                 font=("Segoe UI", 7)).pack(anchor="w", pady=(6, 0))

    def _build_header(self) -> None:
        c = self.theme.colors
        self.header = tk.Frame(self.main, bg=c["bg"], height=64)
        self.header.pack(fill="x", padx=14, pady=(8, 2))
        self.header.pack_propagate(False)
        if self.header_photo:
            tk.Label(self.header, image=self.header_photo, bg=c["bg"]).pack(
                side="left", padx=(0, 10), pady=4,
            )
        titles = tk.Frame(self.header, bg=c["bg"])
        titles.pack(side="left", fill="y")
        self.page_title = tk.Label(titles, text="Accounts", bg=c["bg"], fg=c["text"],
                                   font=("Segoe UI", 16, "bold"))
        self.page_title.pack(anchor="w")
        self.page_subtitle = tk.Label(titles, text="Sessions and launches",
                                      bg=c["bg"], fg=c["muted"], font=("Segoe UI", 8))
        self.page_subtitle.pack(anchor="w")
        controls = tk.Frame(self.header, bg=c["bg"])
        controls.pack(side="right", fill="y")
        self.search_var = tk.StringVar()
        self.search_entry = ttk.Entry(controls, textvariable=self.search_var, width=18)
        self.search_entry.pack(side="left", padx=(0, 6), pady=14)
        self.search_var.trace_add("write", lambda *_: self.apply_filter())
        self.language_var = tk.StringVar(value=LANGUAGE_LABELS[self.translator.language])
        self.language_box = ttk.Combobox(
            controls, textvariable=self.language_var, state="readonly",
            width=13, values=language_values(),
        )
        self.language_box.pack(side="left", padx=(0, 6), pady=14)
        self.language_box.bind("<<ComboboxSelected>>", self._language_changed)
        theme_label = self.theme.available_themes()[self.theme.name]["label"]
        self.theme_btn = ModernButton(controls, f"Theme: {theme_label}",
                                      self.cycle_theme, c, "panel", True)
        self.theme_btn.pack(side="left", pady=14)

    def _build_statusbar(self) -> None:
        c = self.theme.colors
        self.statusbar = tk.Frame(self.main, bg=c["sidebar"], height=26)
        self.statusbar.pack(side="bottom", fill="x")
        self.statusbar.pack_propagate(False)
        self.status_message = tk.Label(self.statusbar, text=self.tr("Ready"), bg=c["sidebar"],
                                       fg=c["muted"], font=("Segoe UI", 8), anchor="w")
        self.status_message._ram_i18n_skip = True  # diagnostics/account data stay verbatim
        self.status_message.pack(side="left", padx=10)
        self.status_counts = tk.Label(self.statusbar, text="", bg=c["sidebar"],
                                      fg=c["muted"], font=("Segoe UI", 8), anchor="e")
        self.status_counts.pack(side="right", padx=10)

    def _build_accounts_page(self) -> None:
        c = self.theme.colors
        self.accounts_page = tk.Frame(self.content, bg=c["bg"])
        launch_card = Card(self.accounts_page, c)
        launch_card.pack(fill="x", padx=12, pady=(6, 6))
        inner = tk.Frame(launch_card, bg=c["panel"])
        inner.pack(fill="x", padx=10, pady=8)
        tk.Label(inner, text="LAUNCH TARGET", bg=c["panel"], fg=c["muted"],
                 font=("Segoe UI", 7, "bold")).grid(row=0, column=0, columnspan=6, sticky="w", pady=(0, 4))
        labels = ("Place ID or Roblox game URL", "Job ID (optional)", "Launch data (optional)")
        self.place_var = tk.StringVar()
        self.job_var = tk.StringVar()
        self.data_var = tk.StringVar()
        self.launch_entries = []
        for column, (label, variable) in enumerate(zip(labels, (self.place_var, self.job_var, self.data_var))):
            tk.Label(inner, text=label, bg=c["panel"], fg=c["muted"],
                     font=("Segoe UI", 8)).grid(row=1, column=column * 2, sticky="w", padx=(0, 4))
            entry = ttk.Entry(inner, textvariable=variable, width=20 if column == 0 else 14)
            entry.grid(row=2, column=column * 2, sticky="ew", padx=(0, 8), pady=(2, 5))
            self.launch_entries.append(entry)
        inner.columnconfigure(0, weight=3)
        inner.columnconfigure(2, weight=2)
        inner.columnconfigure(4, weight=2)
        self.mode_var = tk.StringVar(value=self.settings.get("launch_mode", "auto"))
        tk.Label(inner, text="Method", bg=c["panel"], fg=c["muted"],
                 font=("Segoe UI", 8)).grid(row=1, column=6, sticky="w", padx=(0, 4))
        ttk.Combobox(inner, textvariable=self.mode_var, state="readonly", width=10,
                     values=("auto", "protocol", "direct")).grid(row=2, column=6, sticky="ew", padx=(0, 6))
        self.launch_selected_btn = ModernButton(inner, "Launch selected", self.launch_selected,
                                                c, "success", True)
        self.launch_selected_btn.grid(row=2, column=7, sticky="e")
        self.cancel_launch_btn = ModernButton(inner, "Cancel", self.cancel_launch,
                                              c, "danger", small=True)
        self.cancel_launch_btn.grid(row=0, column=7, sticky="e", pady=(0, 2))
        self.cancel_launch_btn.configure(state="disabled")

        toolbar = tk.Frame(self.accounts_page, bg=c["bg"])
        toolbar.pack(fill="x", padx=12, pady=2)
        self.select_visible_btn = ModernButton(toolbar, "Select visible", self.select_visible,
                                               c, "ghost", True)
        self.select_visible_btn.pack(side="left")
        self.check_all_btn = ModernButton(toolbar, "Check all", self.check_accounts,
                                          c, "panel", True)
        self.check_all_btn.pack(side="left", padx=4)
        ModernButton(toolbar, "Export vault backup", self.export_backup_accounts,
                     c, "ghost", True).pack(side="left", padx=4)
        ModernButton(toolbar, "Import vault backup", self.import_backup_accounts,
                     c, "ghost", True).pack(side="left", padx=4)
        self.visible_count_label = tk.Label(toolbar, text="", bg=c["bg"], fg=c["muted"],
                                            font=("Segoe UI", 8), anchor="e")
        self.visible_count_label.pack(side="right")

        body = tk.Frame(self.accounts_page, bg=c["bg"])
        body.pack(fill="both", expand=True, padx=12, pady=(2, 8))
        self.list_scroll = ScrollFrame(body, c)
        self.list_scroll.pack(side="left", fill="both", expand=True)
        self.details = Card(body, c, width=260)
        self.details.pack(side="right", fill="y", padx=(8, 0))
        self.details.pack_propagate(False)
        if not self.settings.get("sidebar_visible", True):
            self.details.pack_forget()
        self.filter_empty_label = None

    def _build_activity_page(self) -> None:
        c = self.theme.colors
        self.activity_page = tk.Frame(self.content, bg=c["bg"])
        toolbar = tk.Frame(self.activity_page, bg=c["bg"])
        toolbar.pack(fill="x", padx=16, pady=10)
        ModernButton(toolbar, "Export redacted log", self.export_logs, c, "panel", True).pack(side="left")
        ModernButton(toolbar, "Clear", self.clear_logs, c, "ghost", True).pack(side="left", padx=6)
        holder = tk.Frame(self.activity_page, bg=c["bg"])
        holder.pack(fill="both", expand=True, padx=16, pady=(0, 12))
        self.log_text = tk.Text(holder, wrap="word", relief="flat", state="disabled",
                                bg=c["input"], fg=c["text"], insertbackground=c["text"],
                                font=("Consolas", 9), highlightthickness=1,
                                highlightbackground=c["border"])
        scrollbar = ttk.Scrollbar(holder, orient="vertical", command=self.log_text.yview)
        self.log_text.configure(yscrollcommand=scrollbar.set)
        self.log_text.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")
        self.refresh_log_text()

    # ------------------------------------------------------------------
    # Windows page: layout, anti-AFK, performance, auto-relaunch
    # ------------------------------------------------------------------
    def _build_windows_page(self) -> None:
        c = self.theme.colors
        s = self.settings
        self.windows_page = tk.Frame(self.content, bg=c["bg"])
        scroll = ScrollFrame(self.windows_page, c)
        scroll.pack(fill="both", expand=True, padx=12, pady=(6, 12))
        form = scroll.interior

        def section(title: str) -> None:
            tk.Frame(form, bg=c["border"], height=1).pack(fill="x", pady=(12, 6))
            tk.Label(form, text=title, bg=c["bg"], fg=c["text"],
                     font=("Segoe UI", 10, "bold")).pack(anchor="w", pady=(0, 4))

        def hint(text: str) -> None:
            tk.Label(form, text=text, bg=c["bg"], fg=c["muted"],
                     font=("Segoe UI", 8), wraplength=760, justify="left").pack(anchor="w", pady=(2, 4))

        def field(label_text: str, var, lo=None, hi=None, values=None, width=10):
            row = tk.Frame(form, bg=c["bg"])
            row.pack(fill="x", pady=(4, 0))
            tk.Label(row, text=label_text, bg=c["bg"], fg=c["muted"],
                     font=("Segoe UI", 8)).pack(side="left", padx=(0, 8))
            if values is not None:
                widget = ttk.Combobox(row, textvariable=var, state="readonly",
                                      values=tuple(values), width=max(width, 18))
            elif lo is not None:
                widget = ttk.Spinbox(row, from_=lo, to=hi, textvariable=var, width=width)
            else:
                widget = ttk.Entry(row, textvariable=var, width=width)
            widget.pack(side="left")
            return row

        def check(text: str, var) -> None:
            ttk.Checkbutton(form, text=text, variable=var).pack(anchor="w", pady=(3, 0))

        self._building_window_vars = True
        self.afk_enabled_var = tk.BooleanVar(value=bool(s.get("anti_afk_enabled", False)))
        self.afk_interval_var = tk.StringVar(value=str(clean_anti_afk_interval_minutes(s.get("anti_afk_interval", 12))))
        self.afk_action_var = tk.StringVar(value=clean_anti_afk_action(s.get("anti_afk_action", "nudge")))
        self.input_mirror_var = tk.BooleanVar(value=bool(s.get("input_mirror_enabled", False)))
        self.input_mirror_mode_var = tk.StringVar(value=clean_choice(s.get("input_mirror_mode"), ("focus", "message"), "focus"))
        self.input_mirror_refresh_var = tk.StringVar(value={0: "Off", 150: "150 ms", 300: "300 ms"}.get(
            clean_int(s.get("input_mirror_refresh_ms"), 0, 0, 300), "Off"))
        self.layout_mode_var = tk.StringVar(value=clean_choice(s.get("window_layout_mode"), ("auto", "grid", "fixed"), "auto"))
        self.layout_cols_var = tk.StringVar(value=str(clean_int(s.get("window_cols"), 0, 0, 16)))
        self.layout_rows_var = tk.StringVar(value=str(clean_int(s.get("window_rows"), 0, 0, 16)))
        self.layout_fixed_w_var = tk.StringVar(value=str(clean_int(s.get("window_fixed_w"), 800, 200, 10000)))
        self.layout_fixed_h_var = tk.StringVar(value=str(clean_int(s.get("window_fixed_h"), 600, 150, 10000)))
        self.layout_gap_var = tk.StringVar(value=str(clean_int(s.get("window_gap"), 0, 0, 500)))
        self.layout_margin_var = tk.StringVar(value=str(clean_int(s.get("window_margin"), 0, 0, 500)))
        self.layout_scale_var = tk.StringVar(value=str(clean_int(s.get("window_scale"), 100, 20, 100)))
        self.stretch_last_var = tk.BooleanVar(value=bool(s.get("window_stretch_last", True)))
        self.borderless_var = tk.BooleanVar(value=bool(s.get("window_borderless", False)))
        self.topmost_var = tk.BooleanVar(value=bool(s.get("window_always_on_top", False)))
        self.work_area_var = tk.BooleanVar(value=bool(s.get("window_use_work_area", True)))
        self.label_titles_var = tk.BooleanVar(value=bool(s.get("window_label_titles", False)))
        self.sort_mode_var = tk.StringVar(value=clean_choice(s.get("window_sort_mode"), ("manual", "name", "pid"), "manual"))
        self.priority_var = tk.StringVar(value=clean_choice(
            s.get("cpu_priority"), ("normal", "below_normal", "above_normal", "high"), "normal"))
        self.gfx_preset_var = tk.StringVar(value=clean_gfx_preset(s.get("gfx_preset", "default")))
        self.fps_cap_var = tk.StringVar(value=str(clean_fps_cap(s.get("fps_cap", 0))))
        self.volume_var = tk.StringVar(value=str(clean_volume_percent(s.get("volume_percent", -1))))
        self.relaunch_enabled_var = tk.BooleanVar(value=bool(s.get("auto_relaunch", False)))
        self.relaunch_max_var = tk.StringVar(value=str(clean_int(s.get("relaunch_max"), 3, 1, 10)))
        self.relaunch_cooldown_var = tk.StringVar(value=str(clean_int(s.get("relaunch_cooldown_min"), 10, 1, 60)))

        monitors = self.window_manager.monitors()
        self._monitor_devices: dict[str, str] = {m.label: m.device for m in monitors}
        current_device = str(s.get("window_monitor") or "")
        monitor_label = ""
        for monitor in monitors:
            if monitor.device == current_device:
                monitor_label = monitor.label
                break
        if not monitor_label and monitors:
            monitor_label = monitors[0].label
        self.monitor_var = tk.StringVar(value=monitor_label)
        self._building_window_vars = False
        self._window_vars_built = True

        note_text = ("" if self.window_manager.available
                     else self._window_control_unavailable(
                         "Window management (layout, anti-AFK, memory trim)"))
        self.windows_note_label = tk.Label(form, text=note_text, bg=c["bg"], fg=c["red"],
                                           font=("Segoe UI", 8), anchor="w")
        self.windows_note_label.pack(fill="x", pady=(2, 0))

        section("Anti-AFK")
        check("Keep clients awake (anti-AFK)", self.afk_enabled_var)
        field("Pulse every (minutes; Roblox kicks idle clients at about 20)",
              self.afk_interval_var, 5, 19, width=8)
        field("Pulse action", self.afk_action_var,
              values=("nudge", "space", "zoom", "rotate"), width=14)
        hint("nudge = tiny mouse move at the window centre (cursor restored afterwards; no gameplay effect). "
             "space = jump. zoom = press I then O (camera zoom). rotate = cycles nudge, space and zoom per client. The window you are currently using is skipped.")
        afk_row = tk.Frame(form, bg=c["bg"])
        afk_row.pack(fill="x", pady=(4, 0))
        ModernButton(afk_row, "Pulse all clients now", lambda: self._pulse_anti_afk_now(),
                     c, "panel", True).pack(side="left")
        self.anti_afk_status_label = tk.Label(afk_row, text="Off", bg=c["bg"], fg=c["muted"],
                                              font=("Segoe UI", 8), anchor="w")
        self.anti_afk_status_label._ram_i18n_skip = True
        self.anti_afk_status_label.pack(side="left", padx=(10, 0))

        self.macro_preset_var = tk.StringVar(value=clean_macro_preset("idle"))
        field("Macro preset", self.macro_preset_var,
              values=MACRO_PRESETS, width=14)
        hint("Macro runs a repeating input sequence on your tracked clients (same focus safety as anti-AFK: only tracked windows, previous focus restored). Stop ends it immediately.")
        macro_row = tk.Frame(form, bg=c["bg"])
        macro_row.pack(fill="x", pady=(4, 0))
        self.macro_start_button = ModernButton(macro_row, "Start macro", self._start_macro_now,
                                               c, "panel", True)
        self.macro_start_button.pack(side="left")
        self.macro_stop_button = ModernButton(macro_row, "Stop macro", self._stop_macro_now,
                                              c, "danger", True)
        self.macro_stop_button.pack(side="left", padx=(6, 0))
        self.macro_stop_button.configure(state="disabled")
        self.macro_status_label = tk.Label(macro_row, text="Macro off", bg=c["bg"], fg=c["muted"],
                                           font=("Segoe UI", 8), anchor="w")
        self.macro_status_label._ram_i18n_skip = True
        self.macro_status_label.pack(side="left", padx=(10, 0))

        section("Input link (mirror)")
        check("Mirror keyboard + clicks to all linked Roblox windows", self.input_mirror_var)
        ttk.Radiobutton(form, text="Focus-switch delivery (recommended)",
                        variable=self.input_mirror_mode_var,
                        value="focus").pack(anchor="w", pady=(3, 0))
        ttk.Radiobutton(form, text="PostMessage delivery (no window switching)",
                        variable=self.input_mirror_mode_var,
                        value="message").pack(anchor="w", pady=(1, 0))
        field("Hold refresh (focus mode)", self.input_mirror_refresh_var,
              values=("Off", "150 ms", "300 ms"), width=10)
        self.input_mirror_status_label = tk.Label(
            form, text="Input mirror: Off", bg=c["bg"], fg=c["muted"],
            font=("Segoe UI", 8), anchor="w")
        self.input_mirror_status_label._ram_i18n_skip = True
        self.input_mirror_status_label.pack(anchor="w", pady=(3, 0))
        hint("When a tracked Roblox window is focused, its key presses (WASD, jump, shortcuts) and clicks are mirrored to every other tracked Roblox window at the same relative position. Only windows RAM launched are linked, and your own input in the focused window is never altered. Turn this off when you do not want to drive every client at once.")
        hint("Focus-switch delivery briefly switches to each linked window to send real keystrokes and clicks (some games ignore posted messages, so the screen flickers while mirroring). PostMessage delivery does not switch windows.")
        hint("Keys and buttons are mirrored as held state: holding W keeps W pressed in every linked window until you release it, without repeated window switching. Clicks are sent as one move+press at the same relative position and your cursor returns to where it was. If a linked window only taps a held key instead of keeping it held, set Hold refresh to 150 ms (focus mode).")

        hint("Risk note: anti-AFK, macros and input mirroring send synthetic input into Roblox windows. Roblox and some games treat botting/automation on an account as a violation, and accounts can be banned for it. All three stay OFF unless you enable them — prefer playing manually on accounts you care about.")
        safe_row = tk.Frame(form, bg=c["bg"])
        safe_row.pack(fill="x", pady=(2, 6))
        ModernButton(safe_row, "Apply safe settings", self.apply_safe_configuration,
                     c, "success", True).pack(side="left")
        hint("One click turns OFF multi-instance, anti-AFK, input mirroring and the 773 fix, and resets CPU priority to normal. Your Singapore route is left unchanged — Vietnam still needs a stable non-Vietnam exit.")
        section("Window layout")
        field("Layout mode", self.layout_mode_var, values=("auto", "grid", "fixed"), width=14)
        field("Columns (0 = auto)", self.layout_cols_var, 0, 16, width=8)
        field("Rows (0 = auto)", self.layout_rows_var, 0, 16, width=8)
        field("Fixed window width (px)", self.layout_fixed_w_var, 200, 10000, width=10)
        field("Fixed window height (px)", self.layout_fixed_h_var, 150, 10000, width=10)
        field("Gap between windows (px)", self.layout_gap_var, 0, 500, width=8)
        field("Margin around the screen (px)", self.layout_margin_var, 0, 500, width=8)
        field("Window size (% of its cell)", self.layout_scale_var, 20, 100, width=8)
        check("Stretch the last row to fill the width", self.stretch_last_var)
        check("Borderless windows (original borders are restored when RAM closes)", self.borderless_var)
        check("Always on top", self.topmost_var)
        check("Use work area (leave the taskbar alone)", self.work_area_var)
        check("Name windows after their accounts", self.label_titles_var)
        field("Monitor", self.monitor_var, values=tuple(m.label for m in monitors), width=34)
        field("Order windows by", self.sort_mode_var, values=("manual", "name", "pid"), width=14)
        hint("Auto picks a grid whose cells stay close to a 3:2 shape and at least as large as the "
             "smallest window Roblox accepts. When too many clients fit, they overlap so every "
             "corner stays reachable.")
        layout_row = tk.Frame(form, bg=c["bg"])
        layout_row.pack(fill="x", pady=(4, 0))
        ModernButton(layout_row, "Arrange windows", self._arrange_windows_now,
                     c, "primary", True).pack(side="left")
        ModernButton(layout_row, "Minimize all", self._minimize_all_windows,
                     c, "panel", True).pack(side="left", padx=(6, 0))
        ModernButton(layout_row, "Restore all", self._restore_all_windows,
                     c, "panel", True).pack(side="left", padx=(6, 0))
        ModernButton(layout_row, "Close all clients", self._close_all_windows,
                     c, "danger", True).pack(side="left", padx=(6, 0))

        section("Performance")
        field("Client CPU priority", self.priority_var,
              values=("normal", "below_normal", "above_normal", "high"), width=16)
        hint("Leave at normal unless you have a specific reason: raising every client above normal is an unusual pattern and gains little on modern CPUs.")
        field("Graphics preset", self.gfx_preset_var,
              values=("default", "light", "lowcpu", "lowest"), width=14)
        gfx_row = tk.Frame(form, bg=c["bg"])
        gfx_row.pack(fill="x", pady=(4, 0))
        ModernButton(gfx_row, "Apply graphics preset now", self._apply_gfx_now,
                     c, "panel", True).pack(side="left")
        ModernButton(gfx_row, "Apply priority now", self._apply_priority_now,
                     c, "panel", True).pack(side="left", padx=(6, 0))
        field("FPS cap (0 = Roblox default)", self.fps_cap_var, 0, 1000, width=10)
        fps_row = tk.Frame(form, bg=c["bg"])
        fps_row.pack(fill="x", pady=(4, 0))
        ModernButton(fps_row, "Apply FPS cap now", self._apply_fps_now,
                     c, "panel", True).pack(side="left")
        field("In-game volume % (-1 = restore)", self.volume_var, -1, 100, width=8)
        vol_row = tk.Frame(form, bg=c["bg"])
        vol_row.pack(fill="x", pady=(4, 0))
        ModernButton(vol_row, "Apply volume now", self._apply_volume_now,
                     c, "panel", True).pack(side="left")
        ModernButton(vol_row, "Trim client memory", self._trim_client_memory_now,
                     c, "panel", True).pack(side="left", padx=(6, 0))
        restore_row = tk.Frame(form, bg=c["bg"])
        restore_row.pack(fill="x", pady=(4, 0))
        ModernButton(restore_row, "Restore RAM-modified settings files", self._restore_ram_files_now,
                     c, "panel", True).pack(side="left")
        hint("Graphics preset, FPS cap and volume apply only when you click Apply. "
             "Launching never modifies Roblox's files; backups of original "
             "settings are kept in RAM's own folder.")

        section("Auto-relaunch")
        check("Automatically relaunch crashed clients", self.relaunch_enabled_var)
        field("Max relaunches per account", self.relaunch_max_var, 1, 10, width=8)
        field("Cooldown after giving up (minutes)", self.relaunch_cooldown_var, 1, 60, width=8)
        hint("Relaunching stops after repeated quick exits and cools down. If several clients exit at "
             "once, relaunching pauses for 60 seconds because a Roblox update closes every client.")

        section("Tracked clients")
        self.windows_list_text = tk.Text(
            form, height=8, wrap="word", state="disabled", bg=c["input"], fg=c["text"],
            insertbackground=c["text"], font=("Consolas", 9), highlightthickness=1,
            highlightbackground=c["border"],
        )
        self.windows_list_text.pack(fill="x", pady=(0, 6))
        tracked_row = tk.Frame(form, bg=c["bg"])
        tracked_row.pack(fill="x", pady=(0, 6))
        ModernButton(tracked_row, "Refresh list", self._refresh_windows_list,
                     c, "panel", True).pack(side="left")
        ModernButton(tracked_row, "Restore window borders", self._restore_window_borders_now,
                     c, "panel", True).pack(side="left", padx=(6, 0))
        ModernButton(tracked_row, "Clear always-on-top", self._clear_topmost_now,
                     c, "panel", True).pack(side="left", padx=(6, 0))

        for variable in (
            self.afk_enabled_var, self.afk_interval_var, self.afk_action_var,
            self.layout_mode_var, self.layout_cols_var, self.layout_rows_var,
            self.layout_fixed_w_var, self.layout_fixed_h_var, self.layout_gap_var,
            self.layout_margin_var, self.layout_scale_var, self.stretch_last_var,
            self.borderless_var, self.topmost_var, self.work_area_var,
            self.label_titles_var, self.sort_mode_var, self.monitor_var,
            self.priority_var, self.gfx_preset_var, self.fps_cap_var, self.volume_var,
            self.relaunch_enabled_var, self.relaunch_max_var, self.relaunch_cooldown_var,
            self.input_mirror_var, self.input_mirror_mode_var,
            self.input_mirror_refresh_var,
        ):
            variable.trace_add("write", lambda *_args: self._window_settings_changed())
        self._refresh_windows_list()

    def _window_settings_changed(self) -> None:
        if self._building_window_vars or not self._window_vars_built:
            return
        self._collect_window_settings()

    def _collect_window_settings(self) -> None:
        settings = dict(self.settings)
        settings["anti_afk_enabled"] = bool(self.afk_enabled_var.get())
        settings["anti_afk_interval"] = clean_anti_afk_interval_minutes(self.afk_interval_var.get())
        settings["anti_afk_action"] = clean_anti_afk_action(self.afk_action_var.get())
        settings["input_mirror_enabled"] = bool(self.input_mirror_var.get())
        settings["input_mirror_mode"] = clean_choice(
            self.input_mirror_mode_var.get(), ("focus", "message"), "focus")
        settings["input_mirror_refresh_ms"] = self._input_mirror_refresh_ms()
        settings["window_layout_mode"] = clean_choice(
            self.layout_mode_var.get(), ("auto", "grid", "fixed"), "auto")
        settings["window_cols"] = clean_int(self.layout_cols_var.get(), 0, 0, 16)
        settings["window_rows"] = clean_int(self.layout_rows_var.get(), 0, 0, 16)
        settings["window_fixed_w"] = clean_int(self.layout_fixed_w_var.get(), 800, 200, 10000)
        settings["window_fixed_h"] = clean_int(self.layout_fixed_h_var.get(), 600, 150, 10000)
        settings["window_gap"] = clean_int(self.layout_gap_var.get(), 0, 0, 500)
        settings["window_margin"] = clean_int(self.layout_margin_var.get(), 0, 0, 500)
        settings["window_scale"] = clean_int(self.layout_scale_var.get(), 100, 20, 100)
        settings["window_stretch_last"] = bool(self.stretch_last_var.get())
        settings["window_borderless"] = bool(self.borderless_var.get())
        settings["window_always_on_top"] = bool(self.topmost_var.get())
        settings["window_use_work_area"] = bool(self.work_area_var.get())
        settings["window_label_titles"] = bool(self.label_titles_var.get())
        device = self._monitor_devices.get(self.monitor_var.get())
        settings["window_monitor"] = device if device is not None else settings.get("window_monitor", "")
        settings["window_sort_mode"] = clean_choice(
            self.sort_mode_var.get(), ("manual", "name", "pid"), "manual")
        settings["cpu_priority"] = clean_choice(
            self.priority_var.get(), ("normal", "below_normal", "above_normal", "high"), "normal")
        settings["gfx_preset"] = clean_gfx_preset(self.gfx_preset_var.get())
        settings["fps_cap"] = clean_fps_cap(self.fps_cap_var.get())
        settings["volume_percent"] = clean_volume_percent(self.volume_var.get())
        settings["auto_relaunch"] = bool(self.relaunch_enabled_var.get())
        settings["relaunch_max"] = clean_int(self.relaunch_max_var.get(), 3, 1, 10)
        settings["relaunch_cooldown_min"] = clean_int(self.relaunch_cooldown_var.get(), 10, 1, 60)
        self.relaunch_breaker.max_times = settings["relaunch_max"]
        self.relaunch_breaker.cooldown_seconds = settings["relaunch_cooldown_min"] * 60.0
        self.save_settings(settings)
        self._apply_input_mirror(bool(settings.get("input_mirror_enabled", False)))
        if settings["anti_afk_enabled"] and not self.window_manager.available:
            self.log(self._window_control_unavailable("Anti-AFK"),
                     "warning")

    def _mirror_hwnds(self) -> tuple[int, ...]:
        """HWND các cửa sổ Roblox RAM đang track (mirror worker đọc từ thread riêng)."""
        try:
            return tuple(window.hwnd
                         for window in list(self._tracked_windows.values())
                         if getattr(window, "hwnd", 0))
        except Exception:
            return ()

    def _apply_input_mirror(self, enabled=None, *, quiet: bool = False) -> None:
        """Bật/tắt link phím-chuột giữa các cửa sổ Roblox đã track. Idempotent:
        chỉ gọi backend khi trạng thái thật thay đổi (trang Windows lưu
        setting sau mỗi lần sửa biến nên không được log lặp). Đổi delivery
        mode khi đang ON cũng gọi lại để backend chuyển mode tại chỗ."""
        if enabled is None:
            var = getattr(self, "input_mirror_var", None)
            if var is not None:
                try:
                    enabled = bool(var.get())
                except Exception:
                    enabled = bool(self.settings.get("input_mirror_enabled", False))
            else:
                enabled = bool(self.settings.get("input_mirror_enabled", False))
        desired = bool(enabled) and self.window_manager.available
        mode = self._input_mirror_mode()
        refresh_ms = self._input_mirror_refresh_ms()
        applied = getattr(self, "_input_mirror_applied", False)
        applied_mode = getattr(self, "_input_mirror_mode_applied", "")
        applied_refresh = int(getattr(self, "_input_mirror_refresh_applied", -1))
        if desired == applied and (not desired or (mode == applied_mode
                                                   and refresh_ms == applied_refresh)):
            self._refresh_input_mirror_status()
            return
        self._input_mirror_applied = desired
        self._input_mirror_mode_applied = mode if desired else applied_mode
        self._input_mirror_refresh_applied = refresh_ms if desired else applied_refresh
        applied_ok = self.window_manager.set_input_mirror(
            desired, self._mirror_hwnds, mode, refresh_ms)
        if desired and not applied_ok:
            self._input_mirror_applied = False
            if not quiet:
                error = self.window_manager.input_mirror_error()
                self.log("Input link unavailable: "
                         + self._window_control_unavailable("Input link")
                         + (f" ({error})" if error else ""),
                         "warning")
        elif desired and not quiet:
            self.log(f"Input link ON ({mode}): keys and clicks mirror across "
                     "tracked Roblox windows.", "success")
        self._refresh_input_mirror_status()

    def _input_mirror_mode(self) -> str:
        var = getattr(self, "input_mirror_mode_var", None)
        if var is not None:
            try:
                return clean_choice(var.get(), ("focus", "message"), "focus")
            except Exception:  # noqa: S110 - fall back to the saved setting
                pass
        return clean_choice(self.settings.get("input_mirror_mode"),
                            ("focus", "message"), "focus")

    def _input_mirror_refresh_ms(self) -> int:
        var = getattr(self, "input_mirror_refresh_var", None)
        if var is not None:
            try:
                return {"150 ms": 150, "300 ms": 300}.get(str(var.get()), 0)
            except Exception:  # noqa: S110 - fall back to the saved setting
                pass
        try:
            return max(0, int(self.settings.get("input_mirror_refresh_ms", 0) or 0))
        except Exception:  # corrupt setting value: treat as Off
            return 0

    def _mirror_held_text(self) -> str:
        """Tên các phím đang được giữ ở cửa sổ đích, cho dòng trạng thái."""
        names = {0x08: "Backspace", 0x09: "Tab", 0x0D: "Enter", 0x10: "Shift",
                 0x11: "Ctrl", 0x12: "Alt", 0x1B: "Esc", 0x20: "Space"}
        parts = []
        for vk in self.window_manager.input_mirror_held():
            if vk in names:
                parts.append(names[vk])
            elif 0x41 <= vk <= 0x5A or 0x30 <= vk <= 0x39:
                parts.append(chr(vk))
            else:
                parts.append(f"VK{int(vk):02X}")
        return "+".join(parts)

    def _refresh_input_mirror_status(self) -> None:
        """Cập nhật dòng trạng thái mirror cạnh checkbox: số cửa sổ đã link +
        số event đã mirror để người dùng thấy ngay mirror có đang chạy không."""
        label = getattr(self, "input_mirror_status_label", None)
        if label is None:
            return
        try:
            if not self.window_manager.available:
                label.configure(text="Input mirror: unavailable on this OS")
                return
            enabled_var = getattr(self, "input_mirror_var", None)
            enabled = bool(enabled_var.get()) if enabled_var is not None else bool(
                self.settings.get("input_mirror_enabled", False))
            if not enabled:
                label.configure(text="Input mirror: Off")
                return
            error = self.window_manager.input_mirror_error()
            if error:
                label.configure(text=f"Input mirror: unavailable ({error})")
                return
            linked = len(self._mirror_hwnds())
            events = self.window_manager.input_mirror_stats()
            dropped = self.window_manager.input_mirror_dropped()
            held_text = self._mirror_held_text()
            suffix = f" · holding {held_text}" if held_text else ""
            dropped_suffix = f" · {dropped} dropped" if dropped else ""
            label.configure(
                text=f"Input mirror: ON ({self._input_mirror_mode()}) — "
                     f"{linked} window(s) linked · {events} event(s) mirrored{dropped_suffix}{suffix}")
        except Exception:  # noqa: S110 - status label is best-effort diagnostics
            pass

    def _tracked_instances_sorted(self):
        instances = []
        for pid in self.instance_registry.tracked_pids():
            instance = self.instance_registry.instance_for_pid(pid)
            if instance is not None:
                instances.append(instance)
        return sorted(instances, key=lambda inst: (inst.launched_at, inst.pid))

    def _tracked_window_infos(self) -> list[WindowInfo]:
        return [
            self._tracked_windows.get(inst.pid, WindowInfo(0, inst.pid))
            for inst in self._tracked_instances_sorted()
        ]

    def _account_name_for_pid(self, pid: int) -> str:
        account_id = self.instance_registry.account_for_pid(pid)
        account = self._find_account(account_id) if account_id else None
        return account_display_name(account) if account else f"PID {pid}"

    def _window_control_unavailable(self, feature: str) -> str:
        """Thông báo backend cửa sổ không khả dụng kèm nguyên nhân thật (nếu
        có) thay vì luôn đổ cho "Windows only" ngay cả trên Windows."""
        error = ""
        try:
            error = self.window_manager.backend_error()
        except Exception:
            error = ""
        if error:
            return f"{feature} unavailable: window control failed to initialise ({error})."
        return f"{feature} is available on Windows only."

    def _require_window_backend(self) -> bool:
        if self.window_manager.available:
            return True
        message = self._window_control_unavailable("Window management")
        self.log(message, "warning")
        self.toast(message, "warning")
        return False

    def _arrange_windows_now(self) -> None:
        if not self._require_window_backend():
            return
        infos = [w for w in self._tracked_window_infos() if w.has_window]
        if not infos:
            self.log(self.tr("No tracked client windows to arrange."), "warning")
            self.toast(self.tr("No tracked client windows to arrange."), "warning")
            return
        layout = LayoutSettings.from_settings(self.settings)
        monitor = self.window_manager.pick_monitor(
            self.window_manager.monitors(), str(self.settings.get("window_monitor") or ""),
        ) or MonitorDesc()
        names = {inst.pid: self._account_name_for_pid(inst.pid)
                 for inst in self._tracked_instances_sorted()}
        outcome = self.window_manager.apply_layout(infos, layout, monitor, names)
        if outcome.measured_min_changed:
            self.settings["window_min_w"] = outcome.min_w
            self.settings["window_min_h"] = outcome.min_h
            self.save_settings(self.settings)
            self.log(f"Measured Roblox minimum window size: {outcome.min_w}x{outcome.min_h}.")
        summary = f"Arranged {len(outcome.placed)} window(s) in a {outcome.cols}x{outcome.rows} grid."
        if outcome.overlap:
            summary += " Windows overlap because Roblox will not shrink below its minimum size."
            self.log(summary, "warning")
        else:
            self.log(summary)
        self.toast(self.tr("Windows arranged"), "success")
        self._refresh_windows_list()

    def _minimize_all_windows(self) -> None:
        if not self._require_window_backend():
            return
        count = self.window_manager.minimize_all(self._tracked_window_infos())
        self.log(f"Minimized {count} client window(s).")

    def _restore_all_windows(self) -> None:
        if not self._require_window_backend():
            return
        count = self.window_manager.restore_all(self._tracked_window_infos())
        self.log(f"Restored {count} client window(s).")

    def _close_all_windows(self) -> None:
        if not self._require_window_backend():
            return
        infos = [w for w in self._tracked_window_infos() if w.has_window]
        count = 0
        for window in infos:
            if self.window_manager.close_window(window):
                count += 1
        self.log(f"Asked {count} client(s) to close.")

    def _signal_bridge_failure(self) -> None:
        self._bridge_failure_event.set()

    def _poll_bridge_failure(self) -> None:
        """Bridge hỏng toàn pool liên tiếp: auto dò pool mới, custom cảnh báo proxy."""
        event = getattr(self, "_bridge_failure_event", None)
        if event is None or not event.is_set():
            return
        event.clear()
        if (self.settings.get("sg_route_enabled")
                and self.settings.get("sg_route_mode") == "auto"
                and not self._closing):
            self.log("Singapore route: every pooled upstream failed; "
                     "searching for a fresh pool in the background.")
            self.ensure_sg_route_async(force=True)
        elif (self.settings.get("sg_route_enabled")
                and self.settings.get("sg_route_mode") == "custom"
                and not self._closing):
            if getattr(self, "_sg_fallback_active", False):
                self.log(
                    "Singapore route: the automatic fallback pool is also "
                    "failing; searching for fresh exits in the background.",
                    "warning",
                )
            else:
                proxy = redact_proxy_url(self.settings.get("sg_proxy_url", ""))
                label = f" ({proxy})" if proxy and proxy != "<invalid proxy>" else ""
                self.log(
                    "Singapore route: your custom proxy" + label + " keeps dropping "
                    "tunnels. That proxy itself is unstable (overloaded, rate-limited, "
                    "or killing idle connections) — searching the automatic "
                    "Singapore pool to cover for it this session; your saved "
                    "proxy setting is not changed.",
                    "warning",
                )
            detail = bridge_last_open_error()
            if detail:
                self.log(f"Last tunnel error: {detail}", "warning")
            self._begin_sg_custom_fallback()

    def _start_macro_now(self) -> None:
        if self._macro_thread is not None and self._macro_thread.is_alive():
            return
        if not self._require_window_backend():
            return
        infos = [w for w in self._tracked_window_infos() if w.has_window]
        if not infos:
            self.log(self.tr("No tracked client windows for macro."), "warning")
            return
        preset = clean_macro_preset(self.macro_preset_var.get())
        self._macro_stop_event = threading.Event()
        self._macro_outcome = None
        stop_event = self._macro_stop_event
        steps = macro_steps(preset)

        def _run() -> None:
            result = self.macro_runner.run(infos, steps, stop_event)
            self._macro_outcome = {"preset": preset, "result": result}

        self._macro_thread = threading.Thread(target=_run, name="ram-macro", daemon=True)
        self._macro_thread.start()
        start_button = getattr(self, "macro_start_button", None)
        if start_button is not None:
            start_button.configure(state="disabled")
        stop_button = getattr(self, "macro_stop_button", None)
        if stop_button is not None:
            stop_button.configure(state="normal")
        status_label = getattr(self, "macro_status_label", None)
        if status_label is not None:
            status_label.configure(text=f"Macro running ({preset})...")
        self.log(f"Macro started ({preset}) on {len(infos)} client(s).")

    def _stop_macro_now(self) -> None:
        if self._macro_stop_event is not None:
            self._macro_stop_event.set()
            status_label = getattr(self, "macro_status_label", None)
            if status_label is not None:
                status_label.configure(text="Macro stopping...")

    def _poll_macro_finished(self) -> None:
        thread = getattr(self, "_macro_thread", None)
        if thread is None or thread.is_alive():
            return
        self._macro_thread = None
        outcome = self._macro_outcome or {}
        self._macro_outcome = None
        result = outcome.get("result")
        start_button = getattr(self, "macro_start_button", None)
        if start_button is not None:
            start_button.configure(state="normal")
        stop_button = getattr(self, "macro_stop_button", None)
        if stop_button is not None:
            stop_button.configure(state="disabled")
        status_label = getattr(self, "macro_status_label", None)
        if status_label is not None:
            if result is not None:
                status_label.configure(
                    text=f"Macro off ({result.steps_run} steps, {result.windows_touched} client(s))")
            else:
                status_label.configure(text="Macro off")
        if result is not None:
            self.log(f"Macro stopped ({outcome.get('preset', '?')}): {result.steps_run} steps "
                     f"on {result.windows_touched} client(s).")

    def _restore_ram_files_now(self) -> None:
        if not messagebox.askyesno(
                "Restore settings files?",
                "Restore your original Roblox settings files from before RAM edited them? "
                "GlobalBasicSettings is copied back from RAM's setting backups and RAM-managed "
                "graphics flags are removed from ClientAppSettings.json. Other keys stay untouched."):
            return
        restored_count, restored_names = restore_ram_setting_backups()
        path = client_settings_path(str(self.settings.get("roblox_exe") or ""))
        previously = self.settings.get("gfx_managed_keys") or []
        result = write_client_settings(
            path, "default",
            [str(k) for k in previously] if isinstance(previously, list) else [])
        if result.ok:
            self.settings["gfx_managed_keys"] = list(result.managed_flags)
        legacy_cleaned = clear_legacy_exe_client_settings(
            str(self.settings.get("roblox_exe") or ""),
            [str(k) for k in previously] if isinstance(previously, list) else [])
        self.gfx_preset_var.set("default")
        self.fps_cap_var.set("0")
        self.volume_var.set("-1")
        self.settings["fps_cap_written"] = False
        self.settings["volume_written"] = False
        self.save_settings(self.settings)
        parts = []
        if restored_count:
            parts.append(f"{restored_count} file(s) restored from RAM setting backups ({', '.join(restored_names)})")
        if result.ok and result.changed:
            parts.append("RAM graphics flags removed from ClientAppSettings.json")
        if legacy_cleaned:
            parts.append("RAM graphics flags removed from the legacy beside-exe ClientAppSettings.json")
        if parts:
            message = "Settings files restored: " + "; ".join(parts) + "."
        else:
            message = "Nothing to restore (no RAM backups or managed flags found)."
        self.log(message)
        self.toast("RAM-modified settings files restored", "success")

    def _pulse_anti_afk_now(self) -> None:
        if not self._require_window_backend():
            return
        infos = [w for w in self._tracked_window_infos() if w.has_window]
        if not infos:
            self.log(self.tr("No tracked client windows for anti-AFK."), "warning")
            return
        self._run_anti_afk_pulse(infos, force=True)

    def _run_anti_afk_pulse(self, windows: list[WindowInfo], force: bool) -> None:
        action = clean_anti_afk_action(self.settings.get("anti_afk_action", "nudge"))
        interval = clean_anti_afk_interval_minutes(self.settings.get("anti_afk_interval", 12))
        result = self.anti_afk_controller.pulse(windows, action, interval, force=force)
        if result.busy:
            self.toast(self.tr("An anti-AFK pulse is already running"), "warning")
            return
        message = f"Anti-AFK pulse ({action}): {result.pulsed} client(s) kept awake"
        if result.failed_hwnds:
            message += f", {len(result.failed_hwnds)} unreachable"
        if result.skipped_foreground:
            message += f", {result.skipped_foreground} skipped (that window is in use)"
        self.log(message + ".")
        self.toast(self.tr("Anti-AFK pulse sent to {count} client(s)", count=result.pulsed), "success")

    def _apply_gfx_now(self) -> None:
        path = client_settings_path(str(self.settings.get("roblox_exe") or ""))
        previously = self.settings.get("gfx_managed_keys") or []
        result = write_client_settings(
            path, clean_gfx_preset(self.settings.get("gfx_preset", "default")),
            [str(k) for k in previously] if isinstance(previously, list) else [],
        )
        if result.ok:
            self.settings["gfx_managed_keys"] = list(result.managed_flags)
            self.save_settings(self.settings)
            self.log(f"Graphics preset applied ({path})." if result.changed
                     else "Graphics preset already applied.")
            self.toast(self.tr("Graphics preset applied"), "success")
        else:
            self.log(f"Graphics preset: {result.error}", "error")
            self.toast(self.tr("Graphics preset could not be applied"), "error")

    def _apply_fps_now(self) -> None:
        message = apply_fps_cap(self.settings)
        if message:
            self.log(message, "warning" if "not found" in message or "could not" in message else "info")
        self.save_settings(self.settings)

    def _apply_volume_now(self) -> None:
        message = apply_volume(self.settings)
        if message:
            self.log(message, "warning" if "not found" in message or "could not" in message else "info")
        self.save_settings(self.settings)

    def _apply_priority_now(self) -> None:
        if not self._require_window_backend():
            return
        level = clean_choice(self.settings.get("cpu_priority"),
                             ("normal", "below_normal", "above_normal", "high"), "normal")
        applied = 0
        for pid in sorted(self.instance_registry.tracked_pids()):
            if self.window_manager.set_priority([pid], level):
                self._priority_applied[pid] = level
                applied += 1
        self.log(f"CPU priority '{level}' applied to {applied} client(s).")

    def _trim_client_memory_now(self) -> None:
        if not self._require_window_backend():
            return
        pids = sorted(self.instance_registry.tracked_pids())
        if not pids:
            self.log(self.tr("No tracked clients to trim."), "warning")
            return
        result = self.window_manager.trim_memory(pids)
        for pid, before, _after, freed in result.per_pid:
            name = self._account_name_for_pid(pid)
            if freed is not None:
                self.log(f"{name} (PID {pid}): freed {freed / (1024 * 1024):.1f} MB.")
            elif before is not None:
                self.log(f"{name} (PID {pid}): could not trim (working set {before / (1024 * 1024):.1f} MB).",
                         "warning")
            else:
                self.log(f"{name} (PID {pid}): could not read or trim memory.", "warning")
        self.log(f"Trimmed client memory: {result.total_freed / (1024 * 1024):.1f} MB freed.")
        self.toast(self.tr("Client memory trimmed"), "success")

    def _restore_window_borders_now(self) -> None:
        if not self._require_window_backend():
            return
        count = self.window_manager.restore_borders()
        self.log(f"Restored window borders on {count} window(s).")

    def _clear_topmost_now(self) -> None:
        if not self._require_window_backend():
            return
        count = self.window_manager.clear_always_on_top()
        self.log(f"Cleared always-on-top on {count} window(s).")

    def _refresh_windows_list(self) -> None:
        widget = getattr(self, "windows_list_text", None)
        if widget is None:
            return
        try:
            if not widget.winfo_exists():
                return
        except tk.TclError:
            return
        lines: list[str] = []
        for instance in self._tracked_instances_sorted():
            account = self._find_account(instance.account_id)
            name = account_display_name(account) if account else instance.account_id
            window = self._tracked_windows.get(instance.pid)
            if window is None or not window.has_window:
                state = "starting (no window yet)"
            elif window.rect is not None:
                state = f"{window.rect.width}x{window.rect.height}"
                if window.minimized:
                    state += " minimized"
                elif window.zoomed:
                    state += " maximized"
            else:
                state = "window open"
            lines.append(f"{name} — PID {instance.pid} — {state}")
        untracked = [pid for pid in self._tracked_windows
                     if pid not in self.instance_registry.tracked_pids()]
        if untracked:
            lines.append(f"({len(untracked)} other Roblox process(es) not launched by RAM are left alone.)")
        if not lines:
            lines = ["No RAM-launched clients are being tracked yet. Launch an account and its client appears here automatically."]
        widget.configure(state="normal")
        widget.delete("1.0", "end")
        widget.insert("end", "\n".join(lines))
        widget.configure(state="disabled")
        status = getattr(self, "anti_afk_status_label", None)
        if status is not None and status.winfo_exists():
            if not self.settings.get("anti_afk_enabled", False):
                status.configure(text="Anti-AFK: Off")
            elif not self.window_manager.available:
                status.configure(text="Anti-AFK: unavailable on this OS")
            else:
                infos = [w for w in self._tracked_window_infos() if w.has_window]
                interval = clean_anti_afk_interval_minutes(self.settings.get("anti_afk_interval", 12))
                remaining = self.anti_afk_controller.next_due_in(infos, interval)
                status.configure(
                    text=f"Anti-AFK: next pulse in ~{max(0.0, remaining / 60.0):.1f} min"
                    if remaining is not None else "Anti-AFK: waiting for tracked windows")
        self._refresh_input_mirror_status()

    # ------------------------------------------------------------------
    # Window watcher tick: adoption, deaths, relaunch, anti-AFK pulses
    # ------------------------------------------------------------------
    def _window_tick(self) -> None:
        if self._closing:
            return
        try:
            self._window_tick_inner()
        except Exception as exc:
            self.log(f"Window watcher: {safe_exception(exc)}", "warning")
        finally:
            if not self._closing:
                self.after(2500, self._window_tick)

    def _window_tick_inner(self) -> None:
        self._poll_bridge_failure()
        self._poll_macro_finished()
        manager = self.window_manager
        if not manager.available:
            return
        now = time.monotonic()
        windows = manager.find_windows()
        live_pids = {w.pid for w in windows}
        self._tracked_windows = {w.pid: w for w in windows}
        for pid in live_pids:
            self._window_first_seen.setdefault(pid, now)
        for pid in [p for p in self._window_first_seen if p not in live_pids]:
            del self._window_first_seen[pid]
        adopted = self.instance_registry.adopt(
            windows, manager.backend.process_command_line, self._window_first_seen, now)
        for instance in adopted:
            self.log(f"{self._account_name_for_pid(instance.pid)}: client window registered "
                     f"(PID {instance.pid}).")
        self.instance_registry.prune_pending(now)
        dead_pids = self.instance_registry.tracked_pids() - live_pids
        if dead_pids:
            dead_instances = []
            for pid in sorted(dead_pids):
                instance = self.instance_registry.untrack(pid)
                self._priority_applied.pop(pid, None)
                if instance is not None:
                    dead_instances.append(instance)
            self._handle_dead_instances(dead_instances, now)
        self._maybe_relaunch_due(now)
        self._apply_tracked_priority()
        if self.settings.get("anti_afk_enabled", False):
            infos = [w for w in self._tracked_window_infos() if w.has_window]
            if infos:
                interval = clean_anti_afk_interval_minutes(self.settings.get("anti_afk_interval", 12))
                due = self.anti_afk_controller.due_windows(infos, interval)
                if due:
                    self._run_anti_afk_pulse(due, force=False)
        if self.current_page == "windows":
            self._refresh_windows_list()

    def _handle_dead_instances(self, dead_instances, now: float) -> None:
        relaunch = bool(self.settings.get("auto_relaunch", False))
        for instance in dead_instances:
            account = self._find_account(instance.account_id)
            name = account_display_name(account) if account else instance.account_id
            if relaunch:
                self._relaunch_due[instance.account_id] = now
                self.log(f"{name}: client exited; auto-relaunch will be considered.")
            else:
                self.log(f"{name}: client closed.")
        if relaunch and len(dead_instances) >= 3:
            self._relaunch_paused_until = now + 60.0
            self.log("Several clients exited at once; pausing auto-relaunch for 60 seconds "
                     "(a Roblox update closes every client).", "warning")

    def _maybe_relaunch_due(self, now: float) -> None:
        for key in self.relaunch_breaker.gave_up_keys(now):
            if key not in self._breaker_announced:
                account = self._find_account(key)
                name = account_display_name(account) if account else key
                cooldown = clean_int(self.settings.get("relaunch_cooldown_min"), 10, 1, 60)
                self.log(f"{name}: auto-relaunch paused after repeated exits "
                         f"(cooldown {cooldown} minutes).", "warning")
                self._breaker_announced.add(key)
        if now < self._relaunch_paused_until:
            return
        for account_id in list(self._relaunch_due):
            account = self._find_account(account_id)
            if account is None:
                self._relaunch_due.pop(account_id, None)
                continue
            if account_id in self.launch_ids or account_id in self.busy_stages:
                continue
            if not self.relaunch_breaker.allows(account_id, now):
                continue
            self.relaunch_breaker.record(account_id, now)
            self._relaunch_due.pop(account_id, None)
            target = self._last_launch_targets.get(account_id)
            if target is None:
                continue
            self._watcher_launch_ids.add(account_id)
            self.log(f"{account_display_name(account)}: relaunching crashed client.")
            self._launch_account_with_target(account, target)
            break

    def _launch_account_with_target(self, account: dict, target: LaunchTarget) -> None:
        previous = (self.place_var.get(), self.job_var.get(), self.data_var.get())
        try:
            self.place_var.set(str(target.place_id) if target.place_id else "")
            self.job_var.set(target.job_id or "")
            self.data_var.set(target.launch_data or "")
            self.launch_accounts([account])
        finally:
            self.place_var.set(previous[0])
            self.job_var.set(previous[1])
            self.data_var.set(previous[2])

    def _apply_tracked_priority(self) -> None:
        level = clean_choice(self.settings.get("cpu_priority"),
                             ("normal", "below_normal", "above_normal", "high"), "normal")
        for pid in sorted(self.instance_registry.tracked_pids()):
            if self._priority_applied.get(pid) == level:
                continue
            if self.window_manager.set_priority([pid], level):
                self._priority_applied[pid] = level

    def show_page(self, page: str) -> None:
        self.current_page = page
        self.accounts_page.pack_forget()
        self.activity_page.pack_forget()
        self.windows_page.pack_forget()
        if page == "activity":
            self.activity_page.pack(fill="both", expand=True)
            self.page_title.configure(text="Activity")
            self.page_subtitle.configure(text="Redacted local events")
            self.search_entry.configure(state="disabled")
            self.refresh_log_text()
        elif page == "windows":
            self.windows_page.pack(fill="both", expand=True)
            self.page_title.configure(text="Windows")
            self.page_subtitle.configure(text="Layout, anti-AFK and performance for running clients")
            self.search_entry.configure(state="disabled")
            self._refresh_windows_list()
        else:
            self.accounts_page.pack(fill="both", expand=True)
            self.page_title.configure(text="Accounts")
            self.page_subtitle.configure(text="Sessions and launches")
            self.search_entry.configure(state="normal")
        c = self.theme.colors
        for button, name in ((self.nav_accounts, "accounts"), (self.nav_activity, "activity"),
                             (self.nav_windows, "windows")):
            active = page == name
            button.kind = "primary" if active else "nav"
            button.set_colors(c)
        self.localize_tree(self.header)
        self.localize_tree(self.sidebar)

    # ------------------------------------------------------------------
    # Theme (rebuild view nhưng giữ input/page/selection)
    # ------------------------------------------------------------------
    def _rebuild_main_view(self) -> None:
        values = {
            "search": self.search_var.get(), "place": self.place_var.get(),
            "job": self.job_var.get(), "data": self.data_var.get(),
            "mode": self.mode_var.get(), "page": self.current_page,
        }
        self.sidebar.destroy()
        self.main.destroy()
        self.rows = {}
        self._build_ui()
        self.search_var.set(values["search"])
        self.place_var.set(values["place"])
        self.job_var.set(values["job"])
        self.data_var.set(values["data"])
        self.mode_var.set(values["mode"])
        self.rebuild_account_rows()
        self.update_stats()
        self.update_multi_status()
        self.update_details()
        self.show_page(values["page"])
        self.refresh_log_text()

    def _language_changed(self, _event=None) -> None:
        code = language_code(self.language_var.get())
        self.settings["language"] = code
        self.translator.set_language(code)
        self.localize_tree(self)
        # Refresh data-bearing rows/details so their static fragments use the
        # new language without running account names or diagnostics through tr().
        self.update_account_rows()
        self.status_message.configure(text=self.tr("Ready"))
        self.save_settings(self.settings)

    def cycle_theme(self) -> None:
        new_name = self.theme.cycle()
        self.settings["theme"] = new_name
        self._rebuild_main_view()
        self.save_settings(self.settings)
        label = self.theme.available_themes()[new_name]["label"]
        self.toast(self.tr("Theme: {name}", name=label))

    def _active_proxy_url(self) -> str:
        """Proxy upstream đang hiệu lực ("" = đi thẳng, không qua route)."""
        if not self.settings.get("sg_route_enabled"):
            return ""
        if self.settings.get("sg_route_mode") == "auto":
            cache = getattr(self, "_sg_cache", None) or {}
            return str(cache.get("url", "") or "")
        return str(self.settings.get("sg_proxy_url", "") or "")

    def sg_route_status(self) -> dict:
        """Trạng thái route để hiển thị trực tiếp dưới hộp WebView2 login."""
        enabled = bool(self.settings.get("sg_route_enabled"))
        mode = self.settings.get("sg_route_mode", "custom")
        bridge = current_bridge()
        fail_streak = 0
        if bridge is not None:
            try:
                fail_streak = bridge.failure_streak
            except Exception:  # trạng thái là hiển thị phụ
                fail_streak = 0
        status = {
            "enabled": enabled,
            "mode": mode,
            "fallback": bool(getattr(self, "_sg_fallback_active", False)),
            "fail_streak": fail_streak,
            "state": "off",
            "proxy_url": self._active_proxy_url(),
            "exit_ip": "",
            "country_code": "",
            "latency_ms": 0,
            "updated_at": 0,
            "detail_stage": "",
            "detail_count": 0,
        }
        if not enabled:
            return status
        live = getattr(self, "_sg_status", {}) or {}
        searching = bool(getattr(self, "_sg_discovery_running", False)) \
            or live.get("state") == "searching"
        if not searching:
            # Chỉ trình bày cache khi nó là proxy đang hiệu lực thật; lúc đang
            # dò lại, cache cũ chỉ là dữ kiện nội bộ, không phải trạng thái.
            cache = getattr(self, "_sg_cache", None) or {}
            status["exit_ip"] = str(cache.get("exit_ip", "") or "")
            status["country_code"] = str(cache.get("country_code", "") or "")
            status["latency_ms"] = int(cache.get("latency_ms", 0) or 0)
            status["updated_at"] = float(cache.get("checked_at", 0) or 0)
        for key in ("state", "exit_ip", "country_code", "latency_ms", "updated_at",
                    "detail_stage", "detail_count"):
            if live.get(key):
                status[key] = live[key]
        if not status["state"] or status["state"] == "off":
            status["state"] = "ready" if status["proxy_url"] else "searching"
        if getattr(self, "_sg_discovery_running", False):
            status["state"] = "searching"
        return status

    def sg_route_needs_discovery(self) -> bool:
        """True khi auto mode chưa có proxy đủ mới để mở WebView ngay.

        Ngoài độ tươi 30 phút, proxy chỉ được tin là validate trong vòng
        10 phút gần nhất; cũ hơn thì hộp login chờ một vòng đua pool
        (thường 1-2 giây) thay vì mở WebView bằng một proxy có thể đã chết."""
        if not (self.settings.get("sg_route_enabled")
                and self.settings.get("sg_route_mode") == "auto"):
            return False
        cache = getattr(self, "_sg_cache", None)
        if not sg_cache_is_fresh(cache):
            return True
        checked_at = float(cache.get("checked_at", 0) or 0) if cache else 0
        return checked_at > 0 and (time.time() - checked_at) > 10 * 60

    def webview_page_state(self) -> str:
        """Trạng thái tải trang WebView2 (loading/loaded/stalled hoặc "")."""
        getter = getattr(getattr(self, "browser", None), "page_state", None)
        if not callable(getter):
            return ""
        try:
            return str(getter() or "")
        except Exception:
            return ""

    def _apply_network_route(self) -> None:
        """Đồng bộ SG route cho API + WebView login; tắt thì dừng bridge."""
        proxy_url = self._active_proxy_url()
        self.api.set_proxy_url(proxy_url)
        if not self.settings.get("sg_route_enabled"):
            self.browser.set_proxy_url("")
            set_network_context_extra("")
            stop_route_bridge()
            self._sg_status = {"state": "off"}
            self._sg_fallback_active = False
            self._sg_fallback_logged = False
            return
        if proxy_url:
            try:
                # Tự động: nạp cả pool dự phòng để bridge failover tại chỗ
                # trong cùng cổng loopback; custom: một upstream duy nhất.
                pool_urls = ([entry.url for entry in sg_cache_pool(self._sg_cache)]
                             if self.settings.get("sg_route_mode") == "auto" else [])
                if pool_urls:
                    bridge = ensure_bridge_pool(pool_urls)
                else:
                    bridge = ensure_bridge(proxy_url)
                if getattr(self, "_sg_fallback_active", False):
                    # Lưu cài đặt = quay về đúng cấu hình đã lưu: custom
                    # thuần (hoặc pool auto) thay pool fallback tạm thời.
                    self._sg_fallback_active = False
                    self._sg_fallback_logged = False
                    if not pool_urls:
                        try:
                            bridge.set_upstreams([proxy_url])
                        except Exception:  # noqa: S110 - bridge vừa dựng bởi ensure_*
                            pass
                    self.log("Singapore route: back to your saved proxy settings.")
                bridge.set_failure_callback(self._signal_bridge_failure)
                bridge.warm_async()
                # Helper (tiến trình riêng) phải dùng cổng bridge pool của
                # UI process qua local_url — đưa thẳng URL upstream thắng
                # là tự tạo bridge một-proxy trong helper, mất failover.
                self.browser.set_proxy_url(bridge.local_url)
                # Ngữ cảnh mạng của cookie phải nhìn thấy proxy đang gánh
                # traffic Roblox: đổi proxy khác winner = đổi mạng.
                set_network_context_extra(proxy_url)
                if self.settings.get("sg_route_mode") != "auto":
                    # Custom mode không có discovery cập nhật mốc trạng thái:
                    # làm tươi mốc "updated" tại đây để dialog không hiện
                    # thời điểm kiểm tra của hôm trước cạnh proxy đang dùng.
                    previous = self._sg_status if isinstance(
                        getattr(self, "_sg_status", None), dict) else {}
                    same_proxy = previous.get("proxy_url") == proxy_url
                    self._sg_status = {
                        "state": "ready",
                        "proxy_url": proxy_url,
                        "exit_ip": str(previous.get("exit_ip", "")) if same_proxy else "",
                        "country_code": (str(previous.get("country_code", "SG"))
                                         if same_proxy else "SG"),
                        "latency_ms": (int(previous.get("latency_ms", 0) or 0)
                                       if same_proxy else 0),
                        "updated_at": time.time(),
                    }
            except Exception as exc:
                self.log(f"Singapore route unavailable: {safe_exception(exc)}", "warning")
                return
            self.log(f"Singapore route ON via {redact_proxy_url(proxy_url)} "
                     "(Roblox Web login + API checks)")
        elif self.settings.get("sg_route_mode") == "auto":
            self.browser.set_proxy_url("")
            set_network_context_extra("")
            self.log("Finding the fastest Singapore proxy...")
            self.ensure_sg_route_async()

    def ensure_sg_route_async(self, callback=None, force: bool = False) -> None:
        """Đảm bảo có proxy Singapore (auto mode) mà không chặn Tk thread.

        Callback nhận (ok, message) và luôn chạy trên Tk main thread.
        Single-flight: đang dò thì các callback mới chỉ xếp hàng chờ kết quả.
        """
        if self._closing:
            return
        if not self.settings.get("sg_route_enabled") \
                or self.settings.get("sg_route_mode") != "auto":
            if callback is not None:
                active = self._active_proxy_url()
                callback(bool(active), "" if active else "Singapore route is off.")
            return
        if not force and sg_cache_is_fresh(self._sg_cache) \
                and self._active_proxy_url():
            checked_at = float((self._sg_cache or {}).get("checked_at", 0) or 0)
            if checked_at and (time.time() - checked_at) <= 10 * 60:
                if callback is not None:
                    callback(True, "Singapore proxy ready.")
                return
            # Đã quá 10 phút kể từ lần validate cuối: rơi xuống worker để đua
            # lại pool thay vì tin mù cache đang tươi.
        if self._sg_discovery_running:
            if callback is not None:
                self._sg_pending_callbacks.append(callback)
            return
        self._sg_discovery_running = True
        self._sg_last_attempt_at = time.time()
        self._sg_pending_callbacks = [callback] if callback is not None else []
        self._sg_status = {"state": "searching", "updated_at": time.time()}
        threading.Thread(
            target=self._sg_discovery_worker, args=(force,),
            name="ram-sg-discovery", daemon=True,
        ).start()

    def _begin_sg_custom_fallback(self) -> bool:
        """Proxy custom hỏng liên tiếp: dò pool SG tự động và dùng tạm.

        Custom mode chỉ có một upstream — nó chết là cửa sổ login chết
        theo (ERR_CONNECTION_CLOSED mọi lần tải lại). Fallback đặt pool
        tự động lên trước trên cùng cổng bridge (custom giữ ở cuối pool,
        settings không đổi); lưu Settings sẽ khôi phục custom thuần.
        Throttle 120s/lần dò và single-flight với discovery đang chạy.
        """
        if self._closing or getattr(self, "_sg_fallback_active", False):
            return False
        if not (self.settings.get("sg_route_enabled")
                and self.settings.get("sg_route_mode") == "custom"
                and str(self.settings.get("sg_proxy_url", "") or "")):
            return False
        now = time.time()
        if now - float(getattr(self, "_sg_fallback_at", 0.0) or 0.0) < 120:
            return False
        if self._sg_discovery_running:
            return False
        self._sg_fallback_active = True
        self._sg_fallback_at = now
        self._sg_fallback_logged = False
        self._sg_discovery_running = True
        self._sg_last_attempt_at = now
        self._sg_pending_callbacks = []
        self._sg_status = {"state": "searching", "updated_at": now}
        self.log(
            "Singapore route: searching the automatic pool to cover for your "
            "unreachable custom proxy (saved settings are not changed)...")
        threading.Thread(
            target=self._sg_discovery_worker, args=(False,),
            name="ram-sg-fallback-discovery", daemon=True,
        ).start()
        return True

    def _sg_discovery_worker(self, force: bool) -> None:
        """Chạy ở worker thread: đua validate pool cache trước (nhanh), không
        được mới dò mới toàn bộ với tiến trình từng bước."""
        outcome: dict = {
            "ok": False, "url": "", "latency_ms": 0, "exit_ip": "",
            "country_code": "", "message": "", "discovered": None, "pool": [],
        }
        try:
            if not force:
                # Burst-validate như lúc dò thật: một GET đơn lẻ cho qua cả
                # proxy gục dưới tải song song của Chromium.
                pool = validate_cached_pool(
                    sg_cache_pool(self._sg_cache), timeout=6.0)
                if pool:
                    entry = pool[0]
                    outcome.update(
                        ok=True, url=entry.url, latency_ms=entry.latency_ms,
                        exit_ip=entry.exit_ip,
                        country_code=entry.country_code or "SG",
                        pool=list(pool),
                        message="Cached Singapore proxy pool revalidated.",
                    )
                    self.post_event(self._finish_sg_route, outcome)
                    return
            discovered = discover_singapore_proxy(
                progress=self._sg_progress_cb,
                on_partial=lambda pool: self.post_event(
                    self._sg_partial_ready, [entry.url for entry in pool]))
            outcome.update(
                ok=True, url=discovered.url, latency_ms=discovered.latency_ms,
                exit_ip=discovered.exit_ip, country_code=discovered.country_code,
                discovered=discovered,
                pool=[discovered, *discovered.pool],
                message=(
                    f"Fastest Singapore proxy: {redact_proxy_url(discovered.url)} "
                    f"({discovered.latency_ms} ms to roblox.com)."
                ),
            )
        except Exception as exc:
            outcome["message"] = safe_exception(exc)
        self.post_event(self._finish_sg_route, outcome)

    def _sg_progress_cb(self, stage: str, count: int) -> None:
        """Worker thread: chuyển tiến trình dò về Tk thread qua hàng đợi."""
        self.post_event(self._sg_progress, stage, count)

    def _sg_partial_ready(self, urls: list) -> None:
        """Tk thread: winner đầu tiên đã verify xong giữa chừng — dựng bridge
        ngay để dialog mở cửa sổ login thay vì chờ discovery trọn vòng."""
        if self._closing or not urls:
            return
        fallback = bool(
            getattr(self, "_sg_fallback_active", False)
            and self.settings.get("sg_route_enabled")
            and self.settings.get("sg_route_mode") != "auto")
        if not fallback and not (self.settings.get("sg_route_enabled")
                and self.settings.get("sg_route_mode") == "auto"):
            return
        key = tuple(urls)
        if key == getattr(self, "_sg_partial_urls", ()):
            return
        self._sg_partial_urls = key
        apply_urls = list(urls)
        if fallback:
            custom_url = str(self.settings.get("sg_proxy_url", "") or "")
            if custom_url and custom_url not in apply_urls:
                apply_urls.append(custom_url)
        try:
            bridge = ensure_bridge_pool(apply_urls)
            bridge.set_preferred_index(0)
            bridge.set_failure_callback(self._signal_bridge_failure)
            bridge.warm_async()
            self.browser.set_proxy_url(bridge.local_url)
            self.api.set_proxy_url(urls[0])
            set_network_context_extra(urls[0])
            if fallback:
                if not getattr(self, "_sg_fallback_logged", False):
                    self._sg_fallback_logged = True
                    self.log(
                        "Singapore route: first automatic exit ready — this "
                        "session is using the automatic Singapore pool while "
                        "your custom proxy is unreachable.")
            else:
                self.log("Singapore route: first verified exit ready — "
                         "the login window can open now while more backups are searched.")
        except Exception as exc:
            self.log(f"Singapore route early bridge: {safe_exception(exc)}", "warning")

    def _sg_progress(self, stage: str, count: int) -> None:
        """Tk thread: cập nhật trạng thái searching chi tiết cho hộp login."""
        if self._closing:
            return
        counts = getattr(self, "_sg_stage_counts", None)
        if counts is None:
            counts = self._sg_stage_counts = {}
        counts[str(stage or "")] = int(count or 0)
        self._sg_status = {
            "state": "searching",
            "detail_stage": str(stage or ""),
            "detail_count": int(count or 0),
            "updated_at": time.time(),
        }

    def _maybe_top_up_sg_pool(self, pool_size: int) -> None:
        """Pool auto còn mỏng (<SG_POOL_TARGET đường): hẹn vòng dò ở nền để tìm
        thêm proxy dự phòng đã xác minh. Tối đa 3 lần/giờ để không dò vô hạn
        khi thực tế chỉ có một proxy sống; discovery đang chạy sẽ được
        single-flight bỏ qua nhẹ nhàng."""
        if pool_size >= SG_POOL_TARGET or self._closing:
            return
        now = time.time()
        stamps = [stamp for stamp in getattr(self, "_sg_topup_times", [])
                  if now - stamp < 3600]
        self._sg_topup_times = stamps
        if len(stamps) >= 3:
            return
        stamps.append(now)
        self.log("Singapore route: verified pool is small; "
                 "searching for extra backups in the background.")
        self.after(3000, lambda: self.ensure_sg_route_async(force=True))

    def _finish_sg_route(self, outcome: dict) -> None:
        """Tk thread: áp dụng kết quả dò, cập nhật trạng thái + cache + callback."""
        self._sg_discovery_running = False
        pending, self._sg_pending_callbacks = self._sg_pending_callbacks, []
        still_auto = bool(
            self.settings.get("sg_route_enabled")
            and self.settings.get("sg_route_mode") == "auto"
        )
        fallback = bool(
            getattr(self, "_sg_fallback_active", False)
            and self.settings.get("sg_route_enabled")
            and self.settings.get("sg_route_mode") != "auto"
        )
        ok = bool(outcome.get("ok") and outcome.get("url"))
        message = str(outcome.get("message") or "")
        if ok and still_auto:
            discovered = outcome.get("discovered")
            pool = [
                entry for entry in (outcome.get("pool") or [])
                if getattr(entry, "url", "")
            ]
            if discovered is not None and discovered not in pool:
                pool = [discovered, *pool]
            if pool:
                winner = pool[0]
                # Vừa validate lại từ pool thì mốc tươi là bây giờ; proxy mới
                # dò dùng mốc checked_at của chính nó.
                checked_at = (
                    float(winner.checked_at or time.time())
                    if discovered is not None else time.time()
                )
                self._sg_cache = {
                    "url": winner.url,
                    "latency_ms": int(outcome.get("latency_ms") or winner.latency_ms),
                    "exit_ip": winner.exit_ip,
                    "country_code": winner.country_code,
                    "checked_at": checked_at,
                    "pool": [
                        {
                            "url": entry.url,
                            "latency_ms": int(entry.latency_ms),
                            "exit_ip": entry.exit_ip,
                            "country_code": entry.country_code,
                            "checked_at": float(entry.checked_at or 0),
                        }
                        for entry in pool[1:SG_CACHE_BACKUPS + 1]
                    ],
                }
                try:
                    save_sg_pool(self.sg_cache_path, pool)
                except OSError:
                    pass
            elif self._sg_cache:
                self._sg_cache = {
                    **self._sg_cache,
                    "latency_ms": int(outcome.get("latency_ms", 0) or 0),
                }
            proxy_url = str(outcome.get("url", ""))
            self.api.set_proxy_url(proxy_url)
            set_network_context_extra(proxy_url)
            bridge = None
            try:
                pool_urls = [entry.url for entry in pool]
                bridge = (ensure_bridge_pool(pool_urls) if pool_urls
                          else ensure_bridge(proxy_url))
                bridge.set_failure_callback(self._signal_bridge_failure)
                bridge.warm_async()
            except Exception:  # noqa: S110 - first request surfaces it cleanly
                pass
            # WebView2 nằm ở helper tiến trình riêng: cho nó dùng cổng bridge
            # pool của UI process (local_url) để được failover/race thật;
            # đưa thẳng URL upstream thắng vào env là bridge một-proxy
            # trong helper — proxy thắng gục là trang login chết theo.
            self.browser.set_proxy_url(
                bridge.local_url if bridge is not None else proxy_url)
            self._maybe_top_up_sg_pool(len(pool))
            self._sg_status = {
                "state": "ready",
                "exit_ip": str(outcome.get("exit_ip", "") or ""),
                "country_code": str(outcome.get("country_code", "") or ""),
                "latency_ms": int(outcome.get("latency_ms", 0) or 0),
                "updated_at": time.time(),
            }
            if message:
                self.log(message, "success")
        elif fallback:
            if ok:
                pool = [
                    entry for entry in (outcome.get("pool") or [])
                    if getattr(entry, "url", "")
                ]
                discovered = outcome.get("discovered")
                if discovered is not None and discovered not in pool:
                    pool = [discovered, *pool]
                urls = [entry.url for entry in pool]
                custom_url = str(self.settings.get("sg_proxy_url", "") or "")
                if custom_url and custom_url not in urls:
                    urls.append(custom_url)
                if urls:
                    try:
                        bridge = ensure_bridge_pool(urls)
                        bridge.set_preferred_index(0)
                        bridge.set_failure_callback(self._signal_bridge_failure)
                        bridge.warm_async()
                        self.browser.set_proxy_url(bridge.local_url)
                    except Exception:  # noqa: S110 - request đầu tiên sẽ lộ lỗi thật
                        pass
                    self.api.set_proxy_url(urls[0])
                    set_network_context_extra(urls[0])
                    try:
                        save_sg_pool(self.sg_cache_path, pool)
                    except OSError:
                        pass
                    self._sg_status = {
                        "state": "ready",
                        "exit_ip": str(outcome.get("exit_ip", "") or ""),
                        "country_code": str(outcome.get("country_code", "") or ""),
                        "latency_ms": int(outcome.get("latency_ms", 0) or 0),
                        "updated_at": time.time(),
                    }
                    self.log(
                        "Singapore route: automatic pool is covering for your "
                        "unreachable custom proxy this session. Save Settings "
                        "to go back to using only your custom proxy.",
                        "success",
                    )
            else:
                self._sg_fallback_active = False
                self._sg_fallback_logged = False
                self._sg_status = {"state": "ready", "updated_at": time.time()}
                self.log(
                    "Singapore route: could not find a working automatic "
                    "Singapore pool either — check your custom proxy or your "
                    "connection, then retry.",
                    "warning",
                )
        elif still_auto:
            self._sg_status = {
                "state": "error", "updated_at": time.time(), "message": message,
            }
            if message:
                self.log(f"Singapore route: {message}", "warning")
        _counts = getattr(self, "_sg_stage_counts", {}) or {}
        if _counts:
            summary = ", ".join(
                f"{stage}={_counts[stage]}" for stage in sorted(_counts))
            self.log(f"Singapore discovery summary: {summary}", "success" if ok else "warning")
            self._sg_stage_counts = {}
        self._sg_partial_urls = ()
        effective_ok = bool(ok and still_auto)
        for callback in pending:
            try:
                callback(effective_ok,
                         message if still_auto else "Singapore route is off.")
            except Exception as exc:
                self.log(f"SG route callback: {safe_exception(exc)}", "warning")

    def _sg_route_tick(self) -> None:
        """Định kỳ làm mới proxy auto ("luôn cập nhật") ở nền mỗi phút.

        Kích hoạt khi cache đã cũ, khi lần dò trước lỗi, hoặc khi chưa có
        proxy hiệu lực — worker sẽ đua validate pool cache trước rồi mới dò
        lại toàn bộ nếu cả pool đều chết."""
        if self._closing:
            return
        try:
            if self.settings.get("sg_route_enabled") \
                    and self.settings.get("sg_route_mode") == "auto":
                state = (getattr(self, "_sg_status", {}) or {}).get("state", "")
                # Backoff: discovery thất bại không được lặp lại mỗi phút
                # (mỗi vòng dò tốn hàng chục giây + spinner không bao giờ
                # tắt). Lỗi thì chờ 5 phút giữa các lần dò lại toàn bộ;
                # làm mới cache thường chờ 2 phút sau lần dò gần nhất.
                last_attempt = float(
                    getattr(self, "_sg_last_attempt_at", 0.0) or 0.0)
                now = time.time()
                if state == "error":
                    if now - last_attempt >= 300:
                        self.ensure_sg_route_async(force=True)
                elif (sg_cache_needs_refresh(self._sg_cache)
                        or not self._active_proxy_url()) \
                        and now - last_attempt >= 120:
                    self.ensure_sg_route_async()
        finally:
            if not self._closing:
                self.after(60000, self._sg_route_tick)

    def _warn_risky_settings(self) -> None:
        findings = risky_settings_findings(self.settings)
        if not findings:
            return
        messages = {
            "multi_instance": (
                "warning",
                "Risk warning: multi-instance is ON. Roblox may terminate accounts launched with multi-instance tools — leave it OFF for accounts you value.",
            ),
            "anti_afk_enabled": (
                "warning",
                "Risk warning: anti-AFK automation is ON (synthetic input on a timer). Roblox can detect automation and ban accounts for it.",
            ),
            "input_mirror_enabled": (
                "warning",
                "Risk warning: input mirroring is ON — synthetic keystrokes and clicks are sent into Roblox windows.",
            ),
            "apply_773_fix": (
                "warning",
                "Risk warning: the 773 fix is ON (exclusive lock on RobloxCookies.dat). Leave it OFF unless multi-launch fails with error 773.",
            ),
            "cpu_priority_raised": (
                "warning",
                "Risk warning: client CPU priority is raised above normal. Leave it at normal unless you have a specific reason.",
            ),
            "sg_custom_proxy": (
                "info",
                "Singapore route uses your custom proxy exit. Accounts sharing one exit IP can be linked — prefer a stable exit you control (your own SG VPS or a reputable VPN SG server) and never toggle it mid-session.",
            ),
        }
        for code in findings:
            level, message = messages[code]
            self.log(message, level)
        if any(code != "sg_custom_proxy" for code in findings):
            self.log(
                "Tip: 'Apply safe settings' (Settings → Advanced, or the Windows "
                "section) turns the risky options OFF in one click. The Singapore "
                "route is left unchanged.",
            )

    def apply_safe_configuration(self) -> bool:
        """Turn every risky option OFF/normal in one click (SG route kept)."""
        findings = [
            code for code in risky_settings_findings(self.settings)
            if code != "sg_custom_proxy"
        ]
        if not findings:
            self.log("Safe settings already applied — no risky options are on.")
            return False
        if self.launch_ids and self.settings.get("multi_instance", False):
            self.log(
                "Cancel and wait for the launch queue to stop before disabling "
                "multi-instance.",
                "error",
            )
            return False
        if not self.save_settings(apply_safe_settings(self.settings)):
            self.log("Could not save the safe settings.", "error")
            return False
        self.apply_settings()
        self.log(
            "Safe settings applied: multi-instance, anti-AFK, input mirroring and "
            "the 773 fix are OFF; CPU priority is normal. Singapore route unchanged.",
        )
        return True

    def apply_settings(self) -> None:
        self._apply_network_route()
        self.translator.set_language(self.settings.get("language", "en"))
        self.reload_custom_themes()
        selected_theme = self.settings.get("theme", "midnight")
        if selected_theme not in self.theme.available_themes():
            selected_theme = "midnight"
            self.settings["theme"] = selected_theme
        self.theme.apply(selected_theme, self.settings)
        self._load_custom_images()
        self._rebuild_main_view()
        self.mode_var.set(self.settings.get("launch_mode", "auto"))
        if self.settings.get("multi_instance", False):
            self.multi.enable()
        else:
            self.multi.disable()
        if self.settings.get("apply_773_fix", False):
            self.cookie_lock.enable()
        else:
            self.cookie_lock.disable()
        self.update_multi_status()
        if self.settings.get("apply_773_fix", False) and not self.cookie_lock.active:
            self.log(self.cookie_lock.last_error or "773 fix is not active", "warning")
        if not self.settings.get("session_maintenance", False):
            self.maintenance_cancel.set()
        elif self.accounts:
            self.after(500, self.maintain_sessions)
        for warning in self.theme_warnings + self.image_warnings:
            self.log(warning, "warning")
        self.log("Settings applied")
        self._warn_risky_settings()

    # ------------------------------------------------------------------
    # Account list, selection, details và avatar
    # ------------------------------------------------------------------
    def rebuild_account_rows(self) -> None:
        self._refresh_expiry_suspects()
        for child in self.list_scroll.interior.winfo_children():
            child.destroy()
        self.rows = {}
        self.filter_empty_label = None
        if not self.accounts:
            empty = tk.Frame(self.list_scroll.interior, bg=self.theme.colors["bg"])
            empty.pack(fill="both", expand=True, pady=70)
            tk.Label(empty, text="RAM", bg=self.theme.colors["panel_alt"],
                     fg=self.theme.colors["accent"], font=("Segoe UI", 20, "bold"),
                     width=8, height=3).pack()
            tk.Label(empty, text="No accounts yet", bg=self.theme.colors["bg"],
                     fg=self.theme.colors["text"], font=("Segoe UI", 14, "bold")).pack(pady=(18, 4))
            tk.Label(empty, text="Add a cookie or sign in through the isolated Roblox WebView2 window.",
                     bg=self.theme.colors["bg"], fg=self.theme.colors["muted"],
                     font=("Segoe UI", 9)).pack()
            buttons = tk.Frame(empty, bg=self.theme.colors["bg"])
            buttons.pack(pady=16)
            ModernButton(buttons, "Add account", self.open_add_dialog,
                         self.theme.colors, "primary").pack(side="left", padx=4)
            ModernButton(buttons, "Web login", lambda: self.open_web_login(),
                         self.theme.colors, "panel").pack(side="left", padx=4)
        else:
            for account in self.accounts:
                row = AccountRow(self.list_scroll.interior, self, account)
                self.rows[account["id"]] = row
                self.load_avatar(account)
        self.apply_filter()
        self.localize_tree(self.list_scroll.interior)

    def update_account_rows(self) -> None:
        for account_id, row in self.rows.items():
            account = self._find_account(account_id)
            if account:
                self.load_avatar(account)
                row.update(account)
        if self.search_var.get():
            self.apply_filter()
        self.update_stats()
        self.update_details()

    def _visible_accounts(self) -> list:
        query = self.search_var.get().strip().lower()
        if not query:
            return list(self.accounts)
        visible = []
        for account in self.accounts:
            haystack = " ".join(str(account.get(key, "")) for key in (
                "username", "display_name", "label", "alias", "user_id", "description"
            )).lower()
            if query in haystack:
                visible.append(account)
        return visible

    def apply_filter(self) -> None:
        if not hasattr(self, "list_scroll"):
            return
        visible = self._visible_accounts()
        for account in self.accounts:
            row = self.rows.get(account["id"])
            if row:
                row.pack_forget()
        for account in visible:
            row = self.rows.get(account["id"])
            if row:
                row.pack(fill="x", padx=3, pady=4)
        if self.filter_empty_label:
            self.filter_empty_label.destroy()
            self.filter_empty_label = None
        if self.accounts and not visible:
            self.filter_empty_label = tk.Label(
                self.list_scroll.interior, text="No accounts match this filter.",
                bg=self.theme.colors["bg"], fg=self.theme.colors["muted"], font=("Segoe UI", 10),
            )
            self.filter_empty_label.pack(pady=40)
        self.visible_count_label.configure(text=f"{len(visible)} / {len(self.accounts)} accounts")
        self.localize_tree(self.visible_count_label)
        self.localize_tree(self.list_scroll.interior)

    def toggle_select(self, account_id: str, selected: bool) -> None:
        if selected:
            self.selected_ids.add(account_id)
        else:
            self.selected_ids.discard(account_id)
        account = self._find_account(account_id)
        if account:
            account["selected"] = selected
        self.update_account_rows()

    def select_visible(self) -> None:
        visible = self._visible_accounts()
        # The MAIN account is never swept in by bulk select (still clickable
        # manually). Clearing visible also leaves a manually picked main alone.
        bulk = [a for a in visible if not a.get("is_main")]
        should_select = any(a["id"] not in self.selected_ids for a in bulk)
        for account in bulk:
            account["selected"] = should_select
            if should_select:
                self.selected_ids.add(account["id"])
            else:
                self.selected_ids.discard(account["id"])
        self.select_visible_btn.configure(text="Clear visible" if should_select else "Select visible")
        self.localize_tree(self.select_visible_btn)
        self.update_account_rows()

    def focus_account(self, account_id: str) -> None:
        self.focused_id = account_id
        for account_id_iter, row in self.rows.items():
            account = self._find_account(account_id_iter)
            if account:
                row.update(account)
        self.update_details()

    def _find_account(self, account_id: str) -> dict | None:
        return next((a for a in self.accounts if a["id"] == account_id), None)

    def _cookie_changed(self, account: dict, candidate: str | None) -> bool:
        """Whether candidate is a different credential from the stored one.

        An unreadable old value is treated as changed: identity metadata must not
        be carried across a replacement when sameness cannot be established.
        """
        if not candidate:
            return False
        try:
            previous = normalize_cookie(self.crypto.decrypt(account.get("cookie_enc", "")))
            return normalize_cookie(candidate) != previous
        except (SecurityError, CookieError):
            return True

    def _set_identity_metadata(self, account: dict, user: dict | None) -> None:
        """Set or clear Roblox identity fields together with avatar attribution."""
        user_id = user.get("id") if user else None
        if account.get("user_id") != user_id:
            self.avatar_images.pop(account["id"], None)
            self.avatar_images_big.pop(account["id"], None)
        account["user_id"] = user_id
        account["username"] = str(user.get("name") or "") if user else ""
        account["display_name"] = str(
            user.get("displayName") or user.get("name") or "",
        ) if user else ""

    def update_stats(self) -> None:
        total = len(self.accounts)
        valid = sum(a.get("status") == "valid" for a in self.accounts)
        expired = sum(a.get("status") == "expired" for a in self.accounts)
        selected = len(self.selected_ids)
        self.side_total.configure(text=f"Total accounts   {total}")
        self.side_valid.configure(text=f"Valid   {valid}")
        self.side_expired.configure(text=f"Expired   {expired}")
        self.status_counts.configure(text=f"{selected} selected   •   {valid} valid   •   {expired} expired   •   v{VERSION}")
        self.launch_selected_btn.configure(text=f"Launch selected ({selected})" if selected else "Launch selected")
        self.localize_tree(self.sidebar)
        self.localize_tree(self.statusbar)
        self.localize_tree(self.launch_selected_btn)

    def update_details(self) -> None:
        if not hasattr(self, "details") or not self.details.winfo_exists():
            return
        old_scroll = getattr(self, "details_scroll", None)
        position = 0.0
        if old_scroll:
            try:
                position = old_scroll.canvas.yview()[0]
            except tk.TclError:
                pass
        account = self._find_account(self.focused_id) if self.focused_id else None
        photo = self.avatar_photo_big(account) if account else None
        if photo is None and account:
            photo = self.avatar_photo(account)
        account_signature = None if not account else (
            tuple(account.get(key) for key in (
                "alias", "label", "display_name", "username", "user_id", "description",
                "status", "last_error", "last_check", "last_launch", "is_main", "cookie_meta_enc",
            ))
            + (account["id"] in self.expiry_suspects,)
        )
        signature = (
            self.theme.name, self.translator.language, self.focused_id,
            self.busy_stages.get(self.focused_id),
            account_signature, id(photo) if photo else None,
        )
        if old_scroll and signature == getattr(self, "_details_signature", None):
            try:
                if old_scroll.winfo_exists():
                    return  # selection-only/update trùng dữ liệu không được xoá draft
            except tk.TclError:
                pass
        draft = None
        if old_scroll and getattr(self, "details_account_id", None) == self.focused_id:
            try:
                draft = (self.details_alias_var.get(), self.details_description_var.get())
            except (AttributeError, tk.TclError):
                pass
        for child in self.details.winfo_children():
            child.destroy()
        c = self.theme.colors
        self.details_scroll = ScrollFrame(self.details, c, background=c["panel"])
        self.details_scroll.pack(fill="both", expand=True)
        container = tk.Frame(self.details_scroll.interior, bg=c["panel"])
        container.pack(fill="x", padx=10, pady=10)
        self.after(30, lambda scroll=self.details_scroll, pos=position: self._restore_details_scroll(scroll, pos))
        self._details_signature = signature
        self.details_account_id = account["id"] if account else None
        tk.Label(container, text="ACCOUNT DETAILS", bg=c["panel"], fg=c["muted"],
                 font=("Segoe UI", 7, "bold")).pack(anchor="w", pady=(0, 8))
        if not account:
            tk.Label(container, text="Select an account to see details.", bg=c["panel"],
                     fg=c["muted"], wraplength=210, font=self.theme.font(9)).pack(pady=20)
            self.localize_tree(self.details)
            return
        avatar = tk.Label(container, text="" if photo else AccountRow._initials(account),
                          image=photo or "", bg=c["panel_alt"], fg=c["accent"],
                          font=("Segoe UI", 16, "bold"),
                          **({} if photo else {"width": 5, "height": 2}))
        avatar._ram_i18n_skip = True
        avatar.pack(anchor="w")
        self.load_avatar(account)
        name_label = tk.Label(
            container, text=account_display_name(account), bg=c["panel"], fg=c["text"],
            font=("Segoe UI", 11, "bold"), wraplength=210, justify="left",
        )
        name_label._ram_i18n_skip = True
        name_label.pack(anchor="w", pady=(7, 2))
        username = account.get("username") or self.tr("unknown")
        identity_label = tk.Label(
            container, text=f"@{username}\nID {account.get('user_id') or '?'}",
            bg=c["panel"], fg=c["muted"], font=("Segoe UI", 8), justify="left",
        )
        identity_label._ram_i18n_skip = True
        identity_label.pack(anchor="w")
        status = StatusPill(container, c, wraplength=210, justify="left")
        status.pack(fill="x", pady=6)
        if account["id"] in self.busy_stages:
            status.set(self.busy_stages[account["id"]].title(), c["accent"])
        elif account.get("status") == "valid":
            if account["id"] in self.expiry_suspects:
                status.set("Valid · rechecking", c["amber"])
            elif account.get("last_error"):
                status.set("Valid · last known", c["amber"])
            else:
                status.set("Valid session", c["green"])
        elif account.get("status") == "expired":
            status.set("Expired — relogin required", c["red"])
        elif account.get("last_error"):
            status.set("Check inconclusive", c["amber"])
        else:
            status.set("Not checked", c["muted"])
        last_check = account.get("last_check", "")
        last_check_text = format_timestamp(last_check) if last_check else self.tr("Never")
        tk.Label(container, text=f"Last check: {last_check_text}",
                 bg=c["panel"], fg=c["muted"], font=("Segoe UI", 8)).pack(anchor="w")
        if account.get("last_launch"):
            tk.Label(container, text=f"Last launch request: {format_timestamp(account['last_launch'])}",
                     bg=c["panel"], fg=c["muted"], font=("Segoe UI", 8), wraplength=210).pack(anchor="w", pady=(3, 0))
        net_state, net_probe_at = "unknown", ""
        try:
            net_state, net_probe_at = validated_network_state(
                self.crypto, account,
                normalize_cookie(self.crypto.decrypt(account.get("cookie_enc", ""))))
        except Exception:  # noqa: S110 - label is advisory only
            pass
        if net_state == "match":
            net_text = self.tr("Session validated on this network")
            if net_probe_at:
                net_text += " — " + self.tr("last validated {value}", value=format_timestamp(net_probe_at))
            tk.Label(container, text=net_text, bg=c["panel"], fg=c["green"],
                     font=("Segoe UI", 8), wraplength=210, justify="left").pack(anchor="w", pady=(3, 0))
        elif net_state == "different":
            tk.Label(
                container,
                text=self.tr("Session last validated on a different network (VPN/IP changed). "
                             "A rejection from here is inconclusive, not proof of expiry — return to the "
                             "validated network (same VPN exit, or the same SG route) and check again instead of relogging."),
                bg=c["panel"], fg=c["amber"], font=("Segoe UI", 8), wraplength=210, justify="left",
            ).pack(anchor="w", pady=(3, 0))
        if account.get("last_error"):
            error_label = tk.Label(
                container, text=redact_text(account["last_error"], 240), bg=c["panel"],
                fg=c["amber"], font=("Segoe UI", 8), wraplength=210, justify="left",
            )
            error_label._ram_i18n_skip = True
            error_label.pack(anchor="w", pady=(6, 0))
        if account["id"] in self.expiry_suspects and account.get("status") != "expired":
            tk.Label(
                container,
                text=self.tr("Not confirmed expired — rechecking automatically. "
                             "A network/IP change can cause a temporary 401."),
                bg=c["panel"], fg=c["amber"], font=("Segoe UI", 8),
                wraplength=210, justify="left",
            ).pack(anchor="w", pady=(3, 0))
        main_btn = ModernButton(
            container,
            "Main account (protected from bulk select)" if account.get("is_main") else "Mark as main account",
            lambda: self.set_main_account(account, not account.get("is_main")),
            c, "primary" if account.get("is_main") else "panel", True,
        )
        main_btn.pack(fill="x", pady=(8, 2))
        tk.Label(
            container,
            text="The main account is skipped by Select visible, so a batch launch/check never takes it by accident. Only one main at a time.",
            bg=c["panel"], fg=c["muted"], font=("Segoe UI", 8), wraplength=210, justify="left",
        ).pack(anchor="w", pady=(0, 2))
        tk.Frame(container, bg=c["border"], height=1).pack(fill="x", pady=8)
        tk.Label(container, text="Alias", bg=c["panel"], fg=c["muted"], font=("Segoe UI", 8)).pack(anchor="w")
        alias_value, description_value = draft if draft is not None else (
            account.get("alias", ""), account.get("description", ""),
        )
        alias_var = self.details_alias_var = tk.StringVar(value=alias_value)
        ttk.Entry(container, textvariable=alias_var).pack(fill="x", pady=(3, 5))
        tk.Label(container, text="Description", bg=c["panel"], fg=c["muted"], font=("Segoe UI", 8)).pack(anchor="w")
        description_var = self.details_description_var = tk.StringVar(value=description_value)
        ttk.Entry(container, textvariable=description_var).pack(fill="x", pady=(3, 5))
        ModernButton(container, "Save details", lambda: self.save_account_details(
            account, alias_var.get(), description_var.get()), c, "panel", True).pack(anchor="w")
        tk.Frame(container, bg=c["border"], height=1).pack(fill="x", pady=8)
        ModernButton(container, "Launch", lambda: self.launch_accounts([account]),
                     c, "success", True).pack(fill="x", pady=2)
        ModernButton(container, "Check session", lambda: self.check_accounts([account]),
                     c, "panel", True).pack(fill="x", pady=2)
        needs_relogin = account.get("status") == "expired"
        ModernButton(
            container, "Re-login" if needs_relogin else "Relink with Web login",
            lambda: self.open_web_login("relink", account, auto_open=needs_relogin),
            c, "primary" if needs_relogin else "panel", True,
        ).pack(fill="x", pady=2)
        ModernButton(container, "Remove", lambda: self.delete_account(account),
                     c, "ghost", True).pack(fill="x", pady=2)
        self.localize_tree(self.details)

    def _restore_details_scroll(self, scroll: ScrollFrame, position: float) -> None:
        try:
            if scroll.winfo_exists():
                # A rebuilt canvas can still be 1x1 when the timer fires.  Flush
                # geometry first so yview_moveto does not clamp the saved position
                # to zero; this also keeps low-DPI/slow Windows machines stable.
                scroll.canvas.update_idletasks()
                scroll.canvas.yview_moveto(position)
        except tk.TclError:
            pass

    def save_account_details(self, account: dict, alias: str, description: str) -> None:
        snapshot = copy.deepcopy(self.accounts)
        alias = alias.strip()[:80]
        description = description.strip()[:500]
        account["alias"] = alias
        account["description"] = description
        if self._save_accounts():
            if getattr(self, "details_account_id", None) == account["id"]:
                self.details_alias_var.set(alias)
                self.details_description_var.set(description)
            self.update_account_rows()
            self.toast(self.tr("Account details saved"), "success")
        else:
            self.accounts = snapshot
            self.rebuild_account_rows()

    def avatar_photo(self, account: dict):
        return self.avatar_images.get(account["id"])

    def avatar_photo_big(self, account: dict):
        return self.avatar_images_big.get(account["id"])

    def load_avatar(self, account: dict) -> None:
        uid = account.get("user_id")
        account_id = account["id"]
        if not uid or not HAS_PIL or account_id in self.avatar_images or account_id in self.avatar_loading:
            return
        retry_after = self.avatar_retry_after.get(account_id)
        if retry_after is not None and time.monotonic() < retry_after:
            return
        cache = self.avatar_dir / f"{int(uid)}.png"
        if cache.exists():
            self._read_avatar(account_id, cache)
            return
        self.avatar_loading.add(account_id)
        def worker() -> None:
            try:
                url = self.api.get_avatar_url(int(uid))
                if url:
                    self.api.download_image(url, cache)
            except Exception:  # noqa: S110
                pass
            self.post_event(self._on_avatar_ready, account_id, cache)
        threading.Thread(target=worker, daemon=True).start()

    def _on_avatar_ready(self, account_id: str, cache: Path) -> None:
        self.avatar_loading.discard(account_id)
        if not cache.exists():
            # Download failed (offline, CDN blocked, avatar still pending):
            # back off instead of retrying on every row refresh.
            self.avatar_retry_after[account_id] = time.monotonic() + 120
        self._read_avatar(account_id, cache)
        row = self.rows.get(account_id)
        account = self._find_account(account_id)
        if row and account:
            row.update(account)
        if self.focused_id == account_id:
            self.update_details()

    def _read_avatar(self, account_id: str, cache: Path) -> None:
        if not HAS_PIL or not cache.exists():
            return
        try:
            with Image.open(cache) as image:
                base = image.convert("RGBA")
                row_image = base.copy()
                row_image.thumbnail((48, 48), Image.Resampling.LANCZOS)
                big_image = base.copy()
                big_image.thumbnail((132, 132), Image.Resampling.LANCZOS)
                self.avatar_images[account_id] = ImageTk.PhotoImage(row_image)
                self.avatar_images_big[account_id] = ImageTk.PhotoImage(big_image)
            self.avatar_retry_after.pop(account_id, None)
        except Exception:
            try:
                cache.unlink()
            except OSError:
                pass
            self.avatar_retry_after[account_id] = time.monotonic() + 300

    # ------------------------------------------------------------------
    # Storage và account actions (chỉ gọi trên Tk main thread)
    # ------------------------------------------------------------------
    def _save_accounts(self) -> bool:
        try:
            self.store.save_accounts(self.accounts)
            return True
        except (StorageError, SecurityError, OSError) as exc:
            message = safe_exception(exc)
            self.log(message, "error")
            self.toast(self.tr("Could not save accounts"), "error")
            messagebox.showerror("Storage error", message, parent=self)
            return False

    def save_settings(self, settings: dict) -> bool:
        previous = self.settings
        self.settings = settings
        try:
            self.store.save_settings(settings)
            return True
        except StorageError as exc:
            self.settings = previous
            self.log(safe_exception(exc), "error")
            messagebox.showerror("Settings error", safe_exception(exc), parent=self)
            return False

    def save_account_from_dialog(self, mode: str, account: dict | None, cookie: str,
                                 user: dict | None, label: str,
                                 duplicate_policy: str = "ask",
                                 check_attempted: bool = False) -> str:
        snapshot = copy.deepcopy(self.accounts)
        snapshot_selected = set(self.selected_ids)
        snapshot_focused = self.focused_id

        def restore_snapshot() -> None:
            self.accounts = snapshot
            self.selected_ids = snapshot_selected
            self.focused_id = snapshot_focused
            self.rebuild_account_rows()
            self.update_stats()
            self.update_details()

        if mode not in {"add", "relink"}:
            return "error"
        try:
            cookie = normalize_cookie(cookie)
            encrypted = self.crypto.encrypt(cookie)
        except (SecurityError, CookieError) as exc:
            self.log(safe_exception(exc), "error")
            messagebox.showerror("Cookie protection error", safe_exception(exc), parent=self)
            return "error"
        user_id = user.get("id") if user else None
        current_id = account.get("id") if account else None
        cookie_changed = bool(
            mode == "relink" and account and self._cookie_changed(account, cookie),
        )
        if mode == "relink" and current_id in self.busy_stages:
            messagebox.showinfo("Account is busy", "Wait for the current check/launch or cancel it before relinking.", parent=self)
            return "error"
        duplicate = next((a for a in self.accounts if user_id and a.get("user_id") == user_id and a["id"] != current_id), None)
        if duplicate is None:
            # Unverified accounts may not have user_id; exact cookie duplicates vẫn phải bị chặn.
            for candidate in self.accounts:
                if candidate["id"] == current_id:
                    continue
                try:
                    existing_cookie = normalize_cookie(self.crypto.decrypt(candidate.get("cookie_enc", "")))
                except (SecurityError, CookieError):
                    continue
                if existing_cookie == cookie:
                    duplicate = candidate
                    break
        if duplicate:
            if duplicate_policy == "skip":
                return "duplicate"
            if duplicate["id"] in self.busy_stages:
                messagebox.showinfo(
                    "Account is busy",
                    "Wait for the existing account's current check/launch before replacing it.",
                    parent=self,
                )
                return "error"
            identity = (
                f"Roblox user {user.get('name')} (ID {user_id})"
                if user else "This cookie"
            )
            replace = messagebox.askyesno(
                "Duplicate account",
                f"{identity} already exists.\n\nReplace the existing entry with this cookie?",
                default=messagebox.NO, parent=self,
            )
            if not replace:
                return "duplicate"
            self.accounts = [a for a in self.accounts if a["id"] != duplicate["id"]]
            self.selected_ids.discard(duplicate["id"])
        try:
            if mode == "relink" and current_id:
                target = self._find_account(current_id)
                if not target:
                    restore_snapshot()
                    return "error"
                target["cookie_enc"] = encrypted
                target["status"] = "valid" if user else "unknown"
                target["last_error"] = "" if user else "Saved without successful validation"
                target["last_check"] = utc_now_iso() if user or check_attempted else ""
                target["label"] = label.strip()[:80]
                if user:
                    self._set_identity_metadata(target, user)
                elif cookie_changed:
                    self._set_identity_metadata(target, None)
                if cookie_changed:
                    clear_cookie_metadata(target)
                result_id = target["id"]
                outcome = "updated"
            else:
                target = new_account(label, encrypted, user)
                if not user:
                    target["status"] = "unknown"
                    target["last_error"] = "Saved without successful validation"
                    target["last_check"] = utc_now_iso() if check_attempted else ""
                self.accounts.append(target)
                result_id = target["id"]
                outcome = "added"
            if not self._save_accounts():
                restore_snapshot()
                return "error"
        except Exception as exc:
            restore_snapshot()
            self.log(safe_exception(exc), "error")
            return "error"
        self.selected_ids.add(result_id)
        self.focused_id = result_id
        self.rebuild_account_rows()
        self.update_stats()
        self.update_details()
        name = account_display_name(target)
        self.log(f"{outcome.title()} account: {name}")
        self.toast(self.tr("Account {outcome}", outcome=outcome), "success")
        return outcome

    def delete_account(self, account: dict) -> None:
        name = account_display_name(account)
        if account["id"] in self.busy_stages:
            messagebox.showinfo("Account is busy", "Wait for the current operation or cancel the launch queue first.", parent=self)
            return
        if not messagebox.askyesno(
            "Remove account", f"Remove '{name}' and its saved cookie from this app?",
            default=messagebox.NO, parent=self,
        ):
            return
        snapshot = copy.deepcopy(self.accounts)
        snapshot_selected = set(self.selected_ids)
        snapshot_focused = self.focused_id
        self.accounts = [a for a in self.accounts if a["id"] != account["id"]]
        self.selected_ids.discard(account["id"])
        if self.focused_id == account["id"]:
            self.focused_id = self.accounts[0]["id"] if self.accounts else None
        if not self._save_accounts():
            self.accounts = snapshot
            self.selected_ids = snapshot_selected
            self.focused_id = snapshot_focused
            self.rebuild_account_rows()
            self.update_stats()
            self.update_details()
            return
        self.rebuild_account_rows()
        self.update_stats()
        self.update_details()
        self.instance_registry.forget_account(account["id"])
        self.relaunch_breaker.clear(account["id"])
        self._breaker_announced.discard(account["id"])
        self._relaunch_due.pop(account["id"], None)
        self._last_launch_targets.pop(account["id"], None)
        self.log(f"Removed account: {name}")

    def validate_async(self, cookie: str, callback: Callable) -> None:
        def worker() -> None:
            try:
                with self.network_lock:
                    result = validate_latest_cookie(self.api, cookie)
            except Exception as exc:
                result = ValidationResult("unknown", error=safe_exception(exc))
            self.post_event(callback, result)
        threading.Thread(target=worker, daemon=True).start()

    def check_accounts(self, accounts: list | None = None, silent: bool = False) -> None:
        if self.check_thread and self.check_thread.is_alive():
            if not silent:
                self.toast(self.tr("A cookie check is already running"))
            return
        targets = list(self.accounts if accounts is None else accounts)
        snapshots = []
        for account in targets:
            if account["id"] in self.busy_stages:
                continue
            try:
                cookie = self.crypto.decrypt(account.get("cookie_enc", ""))
                if not cookie:
                    raise SecurityError("Cookie is empty")
                snapshots.append((account["id"], account_display_name(account), cookie))
                self.busy_stages[account["id"]] = "checking"
            except SecurityError as exc:
                self.log(f"{account_display_name(account)}: {safe_exception(exc)}", "error")
        if not snapshots:
            if not silent:
                self.toast(self.tr("No account available to check"))
            self.update_account_rows()
            return
        self.check_cancel.clear()
        self.check_all_btn.configure(state="disabled")
        self.update_account_rows()
        self.check_generation += 1
        generation = self.check_generation
        self.check_thread = threading.Thread(
            target=self._check_worker, args=(snapshots, generation), daemon=True,
            name=f"roblox-check-{generation}",
        )
        self.check_thread.start()

    def _check_worker(self, snapshots: list, generation: int) -> None:
        try:
            for account_id, name, cookie in snapshots:
                if self.check_cancel.is_set():
                    self.post_event(self._on_check_cancelled, account_id, generation)
                    continue
                try:
                    with self.network_lock:
                        result = validate_latest_cookie(self.api, cookie)
                except Exception as exc:
                    result = ValidationResult("unknown", error=safe_exception(exc))
                self.post_event(self._on_check_result, account_id, name, result, generation)
                self.check_cancel.wait(0.25)
        finally:
            self.post_event(self._on_check_worker_done, generation)

    def _on_check_cancelled(self, account_id: str, generation: int | None = None) -> None:
        if generation is not None and generation != self.check_generation:
            return
        if self.busy_stages.get(account_id) == "checking":
            self.busy_stages.pop(account_id, None)
        self.update_account_rows()

    # Exact wording appended to last_error when the first expiry strike lands.
    _EXPIRY_SUSPECT_SUFFIX = (
        "; not confirmed expired yet — a network/IP change can cause a temporary "
        "401, so automatic recheck is scheduled and the last-known status is kept"
    )
    # Appended instead when the rejection came from a network this cookie
    # never validated on (VPN toggled off/on, different ISP/country): the
    # cookie may be perfectly fine there — validity is partly IP-bound.
    _EXPIRY_NETWORK_SUFFIX = (
        "; network/IP changed since this cookie was last validated — treated "
        "as inconclusive, not expiry; automatic recheck is scheduled"
    )

    def _expiry_suffix(self, verdict: str | None) -> str:
        if verdict == "network":
            return self._EXPIRY_NETWORK_SUFFIX
        return self._EXPIRY_SUSPECT_SUFFIX

    def _apply_expiry_gate(self, account: dict, cookie: str, rejected: bool) -> str:
        """Record expiry evidence for one probe and sync the display cache.

        Returns ``record_expiry_probe``'s verdict. Only ``"confirmed"`` may
        persist status ``"expired"``; ``"suspect"`` (first strike on the
        validated network) and ``"network"`` (rejected from a network this
        cookie never validated on) keep the last-known status and schedule
        an automatic recheck.
        """
        verdict = record_expiry_probe(
            self.crypto, account, cookie, rejected, context=network_context(),
        )
        if verdict in ("suspect", "network"):
            self.expiry_suspects.add(account["id"])
        else:
            self.expiry_suspects.discard(account["id"])
        return verdict

    def _on_check_result(self, account_id: str, name: str, result: ValidationResult,
                         generation: int | None = None) -> None:
        if generation is not None and generation != self.check_generation:
            return
        account = self._find_account(account_id)
        if not account:
            return
        if self.busy_stages.get(account_id) == "checking":
            self.busy_stages.pop(account_id, None)
        snapshot = copy.deepcopy(self.accounts)
        try:
            original_cookie = normalize_cookie(
                self.crypto.decrypt(account.get("cookie_enc", "")),
            )
        except (SecurityError, CookieError):
            original_cookie = ""
        effective_cookie = (
            result.rotated_cookie or result.validated_cookie or original_cookie or None
        )
        cookie_changed = self._cookie_changed(account, effective_cookie)
        validated = validation_covers_cookie(result, effective_cookie)
        if cookie_changed and not result.validated_cookie:
            validated = False
        save_replacement = bool(cookie_changed and validated)
        unsaved_rotation = bool(cookie_changed and not save_replacement)
        confirmed_expired = validation_rejects_cookie(
            result, original_cookie,
            legacy_cookie=original_cookie if not cookie_changed else None,
        )
        try:
            if cookie_changed:
                # Observed rotation invalidates schedule metadata even when the
                # replacement is deliberately not persisted. Expiry strikes
                # bound to the still-stored cookie must survive that reset.
                if save_replacement:
                    clear_cookie_metadata(account)
                else:
                    clear_schedule_preserving_expiry(
                        self.crypto, account, original_cookie,
                    )
            if save_replacement:
                rotated = normalize_cookie(effective_cookie)
                account["cookie_enc"] = self.crypto.encrypt(rotated)
        except (SecurityError, CookieError) as exc:
            self.accounts = snapshot
            self.rebuild_account_rows()
            self.update_stats()
            self.update_details()
            self.log(safe_exception(exc), "error")
            messagebox.showerror("Cookie protection error", safe_exception(exc), parent=self)
            return
        account["last_check"] = utc_now_iso()
        if unsaved_rotation:
            self._set_identity_metadata(account, None)
        stored_cookie = effective_cookie if save_replacement else original_cookie
        if validated:
            account["status"] = "valid"
            account["last_error"] = ""
            if result.user:
                self._set_identity_metadata(account, result.user)
            if stored_cookie:
                self._apply_expiry_gate(account, stored_cookie, False)
            self.log(f"{name}: cookie valid")
        elif confirmed_expired:
            verdict = (
                self._apply_expiry_gate(account, original_cookie, True)
                if original_cookie else "confirmed"
            )
            error = redact_text(result.error or "Reauthentication required", 500)
            if unsaved_rotation:
                error = redact_text(error + "; rejected replacement was not saved", 500)
            if verdict == "confirmed":
                account["status"] = "expired"
                account["last_error"] = error
                self.log(f"{name}: stored cookie received authoritative rejection/invalidation", "warning")
            else:
                # One 401 in one network window is never enough: keep the
                # last-known status and let the scheduled recheck decide.
                account["last_error"] = redact_text(error + self._expiry_suffix(verdict), 500)
                self.log(
                    f"{name}: identity endpoint rejected the stored cookie once; "
                    "not marked expired without an independent repeat",
                    "warning",
                )
        elif unsaved_rotation:
            account["status"] = "unknown"
            detail = result.error or (
                "Cookie rotated; the replacement still needs validation."
                if result.ok else "Validation inconclusive."
            )
            account["last_error"] = redact_text(
                f"{detail}; replacement cookie was not saved because it was not validated", 500,
            )
            self.log(f"{name}: {account['last_error']}", "warning")
        elif result.ok:
            account["status"] = "unknown"
            account["last_error"] = "Cookie identity provenance did not cover the stored cookie."
            self.log(f"{name}: {account['last_error']}", "warning")
        else:
            # Network/429/5xx on the same cookie preserves last-known status.
            account["last_error"] = redact_text(
                result.error or "Validation inconclusive", 500,
            )
            self.log(f"{name}: check inconclusive: {account['last_error']}", "warning")
        if not self._save_accounts():
            self.accounts = snapshot
            self.rebuild_account_rows()
            self.update_stats()
            self.update_details()
            return
        self.update_account_rows()

    def _on_check_worker_done(self, generation: int) -> None:
        if generation != self.check_generation:
            return  # callback cũ không được bật UI hoặc xoá worker thế hệ mới
        self.check_thread = None
        self.check_all_btn.configure(state="normal")
        self.update_account_rows()

    def _maintenance_timer(self) -> None:
        if self._closing:
            return
        # Suspect sessions always get their independent confirmation probe,
        # regardless of the (opt-in) rotation-maintenance setting.
        self._queue_expiry_rechecks()
        if self.settings.get("session_maintenance", False) and self.accounts:
            self.maintain_sessions(silent=True)
        if not self._closing:
            self.after(15 * 60 * 1000, self._maintenance_timer)

    def maintain_sessions(self, silent: bool = False) -> None:
        """Run due v1 rotation maintenance sequentially in a worker."""
        if self._closing or not self.settings.get("session_maintenance", False):
            return
        if self.maintenance_thread is not None:
            # Keep the finished worker object until its done event is dequeued;
            # otherwise a new generation could make older result events stale
            # while their busy markers are still set.
            if not silent and self.maintenance_thread.is_alive():
                self.toast(self.tr("Session maintenance is already running"))
            return
        snapshots = []
        for account in list(self.accounts):
            if account["id"] in self.busy_stages:
                continue
            try:
                cookie = normalize_cookie(self.crypto.decrypt(account.get("cookie_enc", "")))
            except (SecurityError, CookieError) as exc:
                self.log(f"{account_display_name(account)}: {safe_exception(exc)}", "error")
                continue
            if not maintenance_due(account, cookie, crypto=self.crypto):
                continue
            snapshots.append((account["id"], account_display_name(account), cookie))
            self.busy_stages[account["id"]] = "maintenance"
        if not snapshots:
            self.update_account_rows()
            return
        self.maintenance_cancel.clear()
        self.maintenance_generation += 1
        generation = self.maintenance_generation
        self.update_account_rows()
        self.maintenance_thread = threading.Thread(
            target=self._maintenance_worker, args=(snapshots, generation), daemon=True,
            name=f"roblox-maintenance-{generation}",
        )
        self.maintenance_thread.start()

    def _maintenance_worker(self, snapshots: list, generation: int) -> None:
        try:
            for index, (account_id, name, cookie) in enumerate(snapshots):
                if self.maintenance_cancel.is_set():
                    self.post_event(self._on_maintenance_cancelled, account_id, generation)
                    continue
                try:
                    with self.network_lock:
                        result = maintain_session(self.api, cookie)
                except Exception as exc:
                    result = MaintenanceResult(
                        "unknown", cookie=cookie, error=safe_exception(exc),
                    )
                self.post_event(
                    self._on_maintenance_result, account_id, name, result, generation,
                )
                # Jittered spacing between accounts: a metronomic 1s cadence
                # across many accounts is exactly the pattern rate limiters
                # flag. No wait after the last one — the worker is done.
                if index + 1 < len(snapshots):
                    self.maintenance_cancel.wait(random.uniform(2.0, 5.0))
        finally:
            self.post_event(self._on_maintenance_worker_done, generation)

    def _on_maintenance_cancelled(self, account_id: str, generation: int) -> None:
        if generation != self.maintenance_generation:
            return
        if self.busy_stages.get(account_id) == "maintenance":
            self.busy_stages.pop(account_id, None)
        self.update_account_rows()

    def _on_maintenance_result(self, account_id: str, name: str,
                               result: MaintenanceResult, generation: int) -> None:
        if generation != self.maintenance_generation:
            return
        self._apply_maintenance_result(account_id, name, result, finish_busy=True)

    def _on_maintenance_worker_done(self, generation: int) -> None:
        if generation != self.maintenance_generation:
            return
        self.maintenance_thread = None
        self.update_account_rows()

    def _refresh_expiry_suspects(self) -> None:
        """Rebuild the display-only suspect set from DPAPI expiry evidence."""
        suspects = set()
        for account in self.accounts:
            if account.get("status") == "expired":
                continue
            try:
                cookie = normalize_cookie(self.crypto.decrypt(account.get("cookie_enc", "")))
            except (SecurityError, CookieError):
                continue
            if expiry_probe_state(self.crypto, account, cookie)[0] >= 1:
                suspects.add(account["id"])
        self.expiry_suspects = suspects

    def _queue_expiry_rechecks(self) -> None:
        """Probe suspect accounts whose confirmation window has elapsed.

        A suspect is an account with one authoritative identity rejection on
        record. The recheck is a plain validation (no refresh) run
        sequentially in a worker; its result flows through
        ``_on_check_result`` so the two-strike gate decides the outcome:
        a repeat rejection after the interval confirms expiry, a valid
        result clears the strike, and a network failure keeps it for the
        next timer cycle.
        """
        if self._closing:
            return
        if self.expiry_thread is not None and self.expiry_thread.is_alive():
            return
        snapshots = []
        for account in list(self.accounts):
            if account.get("status") == "expired" or account["id"] in self.busy_stages:
                continue
            try:
                cookie = normalize_cookie(self.crypto.decrypt(account.get("cookie_enc", "")))
            except (SecurityError, CookieError):
                continue
            if not expiry_recheck_due(self.crypto, account, cookie):
                continue
            snapshots.append((account["id"], account_display_name(account), cookie))
        if not snapshots:
            return
        self.expiry_thread = threading.Thread(
            target=self._expiry_recheck_worker, args=(snapshots,), daemon=True,
            name="roblox-expiry-recheck",
        )
        self.expiry_thread.start()

    def _expiry_recheck_worker(self, snapshots: list) -> None:
        try:
            for account_id, name, cookie in snapshots:
                if self._closing:
                    break
                try:
                    with self.network_lock:
                        result = validate_latest_cookie(self.api, cookie)
                except Exception as exc:
                    result = ValidationResult("unknown", error=safe_exception(exc))
                self.post_event(self._on_check_result, account_id, name, result, None)
                time.sleep(random.uniform(1.0, 3.0))
        finally:
            self.post_event(self._on_expiry_recheck_done)

    def _on_expiry_recheck_done(self) -> None:
        self.expiry_thread = None

    def _apply_maintenance_result(self, account_id: str, name: str,
                                  result: MaintenanceResult, finish_busy: bool) -> dict:
        """Apply one worker result on the Tk thread and return launch guidance."""
        account = self._find_account(account_id)
        if not account:
            return {
                "status": "unknown", "cookie": None, "validated": False,
                "maintained": False, "auth_error": False,
                "error": "Account no longer exists", "http_status": 0,
            }
        if finish_busy and self.busy_stages.get(account_id) == "maintenance":
            self.busy_stages.pop(account_id, None)
        snapshot = copy.deepcopy(self.accounts)
        try:
            original = normalize_cookie(self.crypto.decrypt(account.get("cookie_enc", "")))
        except (SecurityError, CookieError):
            original = ""
        candidate = result.cookie or original
        try:
            candidate = normalize_cookie(candidate)
        except CookieError as exc:
            candidate = original
            result = MaintenanceResult("unknown", cookie=original, error=safe_exception(exc))
        if not candidate:
            return {
                "status": "unknown", "cookie": None, "validated": False,
                "maintained": False, "auth_error": False,
                "error": result.error or "No readable cookie", "http_status": result.http_status,
            }

        cookie_changed = self._cookie_changed(account, candidate)
        is_valid = bool(result.status == "valid" and result.validated and result.user)
        auth_rejected = bool(result.status == "expired" and result.auth_error)
        expiry_verdict = None
        save_replacement = bool(result.cookie and cookie_changed and is_valid)
        unsaved_rotation = bool(cookie_changed and not save_replacement)
        stored_cookie = candidate if save_replacement else original
        if not stored_cookie:
            return {
                "status": "unknown", "cookie": None, "validated": False,
                "maintained": False, "auth_error": False,
                "error": result.error or "No readable stored cookie", "http_status": result.http_status,
            }
        try:
            if cookie_changed:
                # Observed rotation invalidates schedule metadata even when the
                # replacement is deliberately not persisted. Expiry strikes
                # bound to the still-stored cookie must survive that reset.
                if save_replacement:
                    clear_cookie_metadata(account)
                else:
                    clear_schedule_preserving_expiry(
                        self.crypto, account, original,
                    )
            if save_replacement:
                account["cookie_enc"] = self.crypto.encrypt(candidate)
            # Metadata is always bound to the credential actually left in DPAPI,
            # never to an unvalidated/rejected replacement merely observed online.
            write_maintenance_result_metadata(self.crypto, account, stored_cookie, result)
        except Exception as exc:
            self.accounts = snapshot
            self.rebuild_account_rows()
            self.update_stats()
            self.update_details()
            message = f"Could not protect/save session maintenance: {safe_exception(exc)}"
            self.log(message, "error")
            self.toast(self.tr("Could not save session maintenance"), "error")
            return {
                "status": "unknown", "cookie": original or None, "validated": False,
                "maintained": False, "auth_error": False,
                "error": message, "http_status": result.http_status,
            }

        account["last_check"] = utc_now_iso()
        if unsaved_rotation:
            self._set_identity_metadata(account, None)
        if is_valid:
            account["status"] = "valid"
            account["last_error"] = redact_text(result.error, 500)
            self._set_identity_metadata(account, result.user)
            if stored_cookie:
                expiry_verdict = self._apply_expiry_gate(account, stored_cookie, False)
        elif auth_rejected:
            expiry_verdict = self._apply_expiry_gate(account, stored_cookie, True)
            error = result.error or "Reauthentication required"
            if unsaved_rotation:
                error += "; rejected replacement was not saved"
            if expiry_verdict == "confirmed":
                account["status"] = "expired"
                account["last_error"] = redact_text(error, 500)
            else:
                # Suspect/network only: keep last-known status; recheck decides.
                account["last_error"] = redact_text(error + self._expiry_suffix(expiry_verdict), 500)
        else:
            error = result.error or "Session maintenance is inconclusive"
            if unsaved_rotation:
                error += "; replacement cookie was not saved because it was not validated"
            account["last_error"] = redact_text(error, 500)
            if cookie_changed:
                account["status"] = "unknown"
        if not self._save_accounts():
            self.accounts = snapshot
            self.rebuild_account_rows()
            self.update_stats()
            self.update_details()
            return {
                "status": "unknown", "cookie": original or None, "validated": False,
                "maintained": False, "auth_error": False,
                "error": "Could not save session maintenance", "http_status": result.http_status,
            }

        confirmed_expired = bool(auth_rejected and expiry_verdict == "confirmed")
        outcome_status = "valid" if is_valid else "expired" if confirmed_expired else "unknown"
        if is_valid and result.maintained:
            self.log(f"{name}: rotation maintenance complete; validated cookie saved")
        elif is_valid:
            self.log(f"{name}: session valid; rotation maintenance unconfirmed", "warning")
        elif confirmed_expired:
            self.log(f"{name}: identity endpoint confirmed reauthentication is required", "warning")
        elif expiry_verdict == "suspect":
            self.log(
                f"{name}: identity endpoint rejected the stored cookie once; "
                "not marked expired without an independent repeat",
                "warning",
            )
        elif expiry_verdict == "network":
            self.log(
                f"{name}: cookie rejected from a different network than it "
                "last validated on; treated as inconclusive, not expiry",
                "warning",
            )
        else:
            self.log(f"{name}: maintenance inconclusive: {account['last_error']}", "warning")
        self.update_account_rows()
        return {
            "status": outcome_status,
            "cookie": stored_cookie,
            "validated": is_valid,
            "maintained": bool(result.maintained and is_valid and not unsaved_rotation),
            "auth_error": confirmed_expired,
            "expiry_suspect": expiry_verdict in ("suspect", "network"),
            "error": account["last_error"],
            "http_status": result.http_status,
        }

    def refresh_account(self, account: dict) -> None:
        name = account_display_name(account)
        if account["id"] in self.busy_stages:
            self.toast(self.tr("Wait for the current operation on this account"))
            return
        warning = (
            f"Renew the current Roblox session for '{name}'?\n\n"
            "This calls /v2/session/refresh. Roblox will replace the current session cookie; "
            "the browser/session that supplied this cookie may be signed out. "
            "This does not call logout-from-all-sessions. Continue?"
        )
        if not messagebox.askyesno(
            "Renew current session", warning, icon="warning",
            default=messagebox.NO, parent=self,
        ):
            return
        try:
            cookie = normalize_cookie(self.crypto.decrypt(account.get("cookie_enc", "")))
        except (SecurityError, CookieError) as exc:
            messagebox.showerror("Cookie error", safe_exception(exc), parent=self)
            return
        account_id = account["id"]
        self.busy_stages[account_id] = "refreshing"
        self.update_account_rows()

        def worker() -> None:
            refreshed = None
            validation = None
            try:
                with self.network_lock:
                    refreshed = self.api.refresh_session(cookie)
                    if getattr(refreshed, "cookie_ambiguous", False):
                        self.post_event(self._on_refresh_account_result, account_id, refreshed, None)
                        return
                    candidate = (refreshed.value if refreshed.ok else "") or refreshed.rotated_cookie
                    if candidate:
                        # Kể cả endpoint refresh báo lỗi, cookie thay thế vẫn phải được kiểm tra
                        # trước khi gán expired/valid cho credential mới.
                        validation = validate_latest_cookie(self.api, candidate)
                    elif (refreshed.status == 401 or refreshed.auth_rejected
                          or refreshed.auth_error):
                        # A non-identity 401 is only a hint. Confirm it against
                        # users/authenticated before changing the account state.
                        validation = validate_latest_cookie(self.api, cookie)
            except Exception as exc:
                validation = ValidationResult("unknown", error=safe_exception(exc))
            self.post_event(self._on_refresh_account_result, account_id, refreshed, validation)

        threading.Thread(target=worker, daemon=True).start()

    def _on_refresh_account_result(self, account_id: str, refreshed, validation: ValidationResult | None) -> None:
        account = self._find_account(account_id)
        if not account:
            return
        self.busy_stages.pop(account_id, None)
        name = account_display_name(account)
        snapshot = copy.deepcopy(self.accounts)

        def restore_snapshot() -> None:
            self.accounts = snapshot
            self.rebuild_account_rows()
            self.update_stats()
            self.update_details()

        try:
            original_cookie = normalize_cookie(self.crypto.decrypt(account.get("cookie_enc", "")))
        except (SecurityError, CookieError):
            original_cookie = ""
        cookie_ambiguous = bool(refreshed and getattr(refreshed, "cookie_ambiguous", False))
        if cookie_ambiguous:
            # Do not let an inconsistent caller turn ambiguous evidence into a
            # replacement, identity change, expiration, or a second probe result.
            validation = None
        replacement_cookie = None
        if validation and validation.rotated_cookie:
            replacement_cookie = validation.rotated_cookie
        elif (refreshed and not cookie_ambiguous
              and ((refreshed.value if refreshed.ok else "") or refreshed.rotated_cookie)):
            replacement_cookie = (refreshed.value if refreshed.ok else "") or refreshed.rotated_cookie
        effective_cookie = (
            replacement_cookie
            or (validation.validated_cookie if validation else "")
            or original_cookie
        )
        cookie_changed = self._cookie_changed(account, effective_cookie)
        validated = bool(validation and validation_covers_cookie(validation, effective_cookie))
        if cookie_changed and validation and not validation.validated_cookie:
            validated = False
        save_replacement = bool(cookie_changed and validated)
        unsaved_rotation = bool(cookie_changed and not save_replacement)
        confirmed_expired = bool(
            validation and validation_rejects_cookie(
                validation, original_cookie,
                legacy_cookie=original_cookie if not cookie_changed else None,
            )
        )
        try:
            if cookie_changed:
                # Observed rotation invalidates schedule metadata even when the
                # replacement is deliberately not persisted. Expiry strikes
                # bound to the still-stored cookie must survive that reset.
                if save_replacement:
                    clear_cookie_metadata(account)
                else:
                    clear_schedule_preserving_expiry(
                        self.crypto, account, original_cookie,
                    )
            if save_replacement:
                account["cookie_enc"] = self.crypto.encrypt(normalize_cookie(effective_cookie))
        except (SecurityError, CookieError) as exc:
            restore_snapshot()
            self.log(safe_exception(exc), "error")
            messagebox.showerror("Cookie protection error", safe_exception(exc), parent=self)
            return

        account["last_check"] = utc_now_iso()
        if unsaved_rotation:
            self._set_identity_metadata(account, None)
        if validated:
            account["status"] = "valid"
            account["last_error"] = ""
            if validation.user:
                self._set_identity_metadata(account, validation.user)
            stored_cookie = effective_cookie if save_replacement else original_cookie
            if stored_cookie:
                self._apply_expiry_gate(account, stored_cookie, False)
        else:
            error = ((validation.error if validation else "") or
                     (refreshed.error if refreshed else "") or "Refresh failed")
            if validation and validation.ok:
                error = "Cookie rotated; the replacement still needs validation."
            if unsaved_rotation:
                error += "; replacement cookie was not saved because it was not validated"
            expiry_verdict = None
            if confirmed_expired and original_cookie:
                expiry_verdict = self._apply_expiry_gate(account, original_cookie, True)
                if expiry_verdict != "confirmed":
                    error += self._expiry_suffix(expiry_verdict)
            account["last_error"] = redact_text(error, 500)
            if confirmed_expired and expiry_verdict == "confirmed":
                account["status"] = "expired"
            elif confirmed_expired:
                pass  # suspect: keep last-known status; recheck decides
            elif cookie_changed:
                account["status"] = "unknown"
            # No replacement + network/inconclusive response preserves last-known
            # status. A refresh 401 alone is never authoritative expiration.

        if not self._save_accounts():
            restore_snapshot()
            return
        self.update_account_rows()
        if validated:
            if refreshed and refreshed.ok:
                self.log(f"{name}: current session renewed and new cookie saved")
                self.toast(self.tr("Current session renewed"), "success")
            elif replacement_cookie:
                self.log(f"{name}: replacement cookie is valid; refresh endpoint returned an error", "warning")
                self.toast(self.tr("Replacement cookie valid; refresh endpoint needs attention"), "warning")
            else:
                self.log(f"{name}: identity probe is valid; refresh request was not completed", "warning")
                self.toast(self.tr("Session is valid; renewal was not completed"), "warning")
            return

        error = account.get("last_error") or "Refresh failed"
        self.log(f"{name}: refresh failed: {error}", "error")
        suffix = "Use Web login to reauthenticate." if account.get("status") == "expired" else "Try again later or use Web login."
        messagebox.showerror("Refresh failed", error + "\n\n" + suffix, parent=self)

    # ------------------------------------------------------------------
    # Launch queue
    # ------------------------------------------------------------------
    def _recently_validated(self, account: dict) -> bool:
        """Cookie vừa được validate thành công gần đây (trạng thái valid + mốc
        last_check trong 15 phút): launch ngay thay vì chặn ở bước
        maintenance mạng — timer nền vẫn sẽ xử lý maintenance sau đó."""
        if account.get("status") != "valid":
            return False
        raw = str(account.get("last_check") or "").strip()
        if not raw:
            return False
        try:
            moment = datetime.fromisoformat(raw)  # Python 3.11+ nhận cả hậu tố "Z"
        except ValueError:
            return False
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=UTC)
        age = (datetime.now(UTC) - moment).total_seconds()
        return age <= 15 * 60

    def launch_selected(self) -> None:
        selected = [a for a in self.accounts if a["id"] in self.selected_ids]
        if not selected:
            messagebox.showinfo("No selection", "Tick at least one account first.", parent=self)
            return
        self.launch_accounts(selected)

    def launch_accounts(self, accounts: list) -> None:
        if self.store.read_only:
            messagebox.showerror("Read-only storage", self.store.warning, parent=self)
            return
        if self.launch_thread is not None and self.launch_cancel.is_set():
            self.toast(self.tr("Wait for the current launch to stop before queueing more"))
            return
        try:
            place_id = parse_place_input(self.place_var.get())
            from .core import validate_job_id
            job_id = validate_job_id(self.job_var.get())
            launch_data = self.data_var.get().strip()
            if len(launch_data) > 2048 or any(ord(ch) < 32 for ch in launch_data):
                raise LaunchError("Launch data is too long or contains control characters")
        except LaunchError as exc:
            messagebox.showerror("Invalid launch target", str(exc), parent=self)
            return
        multi_required = bool(self.settings.get("multi_instance", False))
        if multi_required and not self.multi.active:
            self.retry_multi()
            if not self.multi.active:
                messagebox.showerror("Multi-instance blocked", self.multi.last_error, parent=self)
                return
        queued = 0
        try:
            pids_before = (set(self.window_manager.backend.roblox_pids())
                           if self.window_manager.available else set())
        except Exception:
            pids_before = set()
        for account in accounts:
            account_id = account["id"]
            if account_id in self.busy_stages:
                continue
            try:
                cookie = normalize_cookie(self.crypto.decrypt(account.get("cookie_enc", "")))
            except (SecurityError, CookieError) as exc:
                self.log(f"{account_display_name(account)}: {safe_exception(exc)}", "error")
                continue
            target = LaunchTarget(
                place_id=place_id, job_id=job_id, launch_data=launch_data,
                browser_tracker_id=account.get("browser_tracker_id") or "",
            )
            request = LaunchRequest(
                account_id=account_id, account_name=account_display_name(account), cookie=cookie,
                target=target, mode=self.mode_var.get(),
                custom_exe=self.settings.get("roblox_exe", ""),
            )
            due_for_maintenance = bool(
                self.settings.get("session_maintenance", False)
                and maintenance_due(account, cookie, crypto=self.crypto)
                and not self._recently_validated(account)
            )
            self.launch_queue.put({
                "request": request,
                "auto_refresh": self.settings.get("auto_refresh", "ask"),
                "multi_required": multi_required,
                "maintenance_due": due_for_maintenance,
                # Jittered spacing: identical launch cadence across clients
                # is a needless fingerprint; keep the user's delay as mean.
                "delay": float(self.settings.get("launch_delay", 2.0)) * random.uniform(0.7, 1.4),
            })
            self.busy_stages[account_id] = "queued"
            self.launch_ids.add(account_id)
            queued += 1
            self._last_launch_targets[account_id] = target
            self.instance_registry.add_pending(
                account_id, target.browser_tracker_id, time.monotonic(), pids_before)
        # Launching never writes Roblox's own settings files. Graphics
        # preset / FPS cap / volume apply only from the explicit Apply
        # buttons on the Windows page (see _apply_gfx_now/_apply_fps_now).
        if not queued:
            self.update_account_rows()
            return
        if not self.launch_thread or not self.launch_thread.is_alive():
            self.launch_cancel.clear()
            self._start_launch_worker()
        self.cancel_launch_btn.configure(state="normal", text="Cancel")
        self.update_account_rows()
        self.log(f"Queued {queued} launch request(s)")

    def _start_launch_worker(self) -> None:
        self.launch_generation += 1
        generation = self.launch_generation
        self.launch_thread = threading.Thread(
            target=self._launch_worker, args=(generation,), daemon=True,
            name=f"roblox-launch-{generation}",
        )
        self.launch_thread.start()

    def _worker_launch_maintenance(self, request: LaunchRequest,
                                   generation: int | None = None) -> dict:
        self.post_event(
            self._on_launch_progress, request.account_id, "maintenance",
            f"{request.account_name}: checking whether cookie rotation maintenance is due...",
            generation,
        )
        try:
            with self.network_lock:
                result = maintain_session(self.api, request.cookie)
        except Exception as exc:
            result = MaintenanceResult(
                "unknown", cookie=request.cookie, error=safe_exception(exc),
            )
        response = queue.Queue(maxsize=1)
        self.post_event(
            self._on_launch_maintenance_result,
            request.account_id, request.account_name, result, response, generation,
        )
        try:
            return response.get(timeout=30)
        except queue.Empty:
            return {
                "status": "unknown", "cookie": request.cookie, "validated": False,
                "maintained": False, "auth_error": False,
                "error": "Session maintenance result timed out", "http_status": result.http_status,
            }

    def _on_launch_maintenance_result(self, account_id: str, name: str,
                                      result: MaintenanceResult,
                                      response: queue.Queue,
                                      generation: int | None = None) -> None:
        if generation is not None and generation != self.launch_generation:
            response.put({
                "status": "unknown", "cookie": None, "validated": False,
                "maintained": False, "auth_error": False,
                "error": "Stale launch maintenance result", "http_status": result.http_status,
            })
            return
        outcome = self._apply_maintenance_result(
            account_id, name, result, finish_busy=False,
        )
        response.put(outcome)

    def _launch_worker(self, generation: int) -> None:
        try:
            while not self.launch_cancel.is_set():
                try:
                    job = self.launch_queue.get_nowait()
                except queue.Empty:
                    break
                request = job["request"]
                if self.launch_cancel.is_set():
                    self.post_event(self._on_cancel_queued, request.account_id, generation)
                    continue
                def progress(stage: str, message: str, account_id=request.account_id) -> None:
                    self.post_event(self._on_launch_progress, account_id, stage, message, generation)
                def decider(name: str, reason: str, account_id=request.account_id) -> bool:
                    return self._worker_refresh_decision(account_id, name, reason, generation)
                if (job.get("maintenance_due")
                        and self.settings.get("session_maintenance", False)):
                    outcome = self._worker_launch_maintenance(request, generation)
                    if self.launch_cancel.is_set():
                        self.post_event(self._on_cancel_queued, request.account_id, generation)
                        continue
                    if (outcome.get("status") == "valid" and outcome.get("validated")
                            and outcome.get("cookie")):
                        # The main thread has already DPAPI-saved this exact validated
                        # credential; only now may the ticket flow use it.
                        request = replace(request, cookie=outcome["cookie"])
                    elif outcome.get("auth_error") or not outcome.get("cookie"):
                        confirmed = bool(outcome.get("auth_error"))
                        result = LaunchResult(
                            False, request.account_id, "maintenance",
                            outcome.get("error") or "Session maintenance did not validate the cookie",
                            "relogin_required" if confirmed else "maintenance_failed",
                            auth_error=confirmed, http_status=outcome.get("http_status", 0),
                        )
                        self.post_event(self._on_launch_result, request.account_id, result, generation)
                        continue
                    else:
                        # Inconclusive maintenance (network/429/5xx/proxy blip)
                        # must not block a launch whose stored session may be
                        # perfectly fine: proceed with the stored credential
                        # and let the ticket flow surface any real auth error.
                        # Only a confirmed rejection aborts above.
                        request = replace(request, cookie=outcome["cookie"])
                        progress("maintenance",
                                 "Session maintenance inconclusive (network); "
                                 "launching with the stored session")
                try:
                    # Không giữ network_lock khi chờ consent: prompt có thể mở tới 120 giây.
                    # Launch queue tự tuần tự; check/import vẫn dùng lock riêng.
                    result = perform_launch(
                        request, self.api, self.launcher,
                        auto_refresh=job["auto_refresh"], refresh_decider=decider,
                        multi_controller=self.multi, multi_required=job["multi_required"],
                        progress=progress,
                    )
                except Exception as exc:
                    result = LaunchResult(False, request.account_id, "worker", safe_exception(exc), "worker_error")
                self.post_event(self._on_launch_result, request.account_id, result, generation)
                if job.get("delay", 0) and not self.launch_queue.empty():
                    self.launch_cancel.wait(job["delay"])
            if self.launch_cancel.is_set():
                while True:
                    try:
                        job = self.launch_queue.get_nowait()
                    except queue.Empty:
                        break
                    self.post_event(self._on_cancel_queued, job["request"].account_id, generation)
        finally:
            self.post_event(self._on_launch_worker_done, generation)

    def _worker_refresh_decision(self, account_id: str, name: str, reason: str,
                                 generation: int | None = None) -> bool:
        response = queue.Queue(maxsize=1)
        self.post_event(self._show_refresh_prompt, account_id, name, reason, response, generation)
        try:
            return bool(response.get(timeout=120))
        except queue.Empty:
            return False

    def _show_refresh_prompt(self, account_id: str, name: str, reason: str,
                             response: queue.Queue, generation: int | None = None) -> None:
        if (self._closing
                or (generation is not None and generation != self.launch_generation)):
            response.put(False)
            return
        answer = messagebox.askyesno(
            "Confirmed session rejection — renew current session?",
            f"'{name}': {redact_text(reason, 500)}\n\n"
            "The identity endpoint confirmed the session rejection. Renewal calls "
            "/v2/session/refresh and replaces the current session cookie; the "
            "browser/session that supplied it may be signed out. This does not call "
            "logout-from-all-sessions.\n\n"
            "Choose No to keep the current cookie and use Re-login/Web login instead.\n\n"
            "Continue and retry with the new cookie?",
            icon="warning", default=messagebox.NO, parent=self,
        )
        response.put(bool(answer))

    def _on_launch_progress(self, account_id: str, stage: str, message: str,
                            generation: int | None = None) -> None:
        if generation is not None and generation != self.launch_generation:
            return
        self.busy_stages[account_id] = stage
        self.status_message.configure(text=message)
        account = self._find_account(account_id)
        if account and account_id in self.rows:
            self.rows[account_id].update(account)
        if self.focused_id == account_id:
            self.update_details()
        if stage in ("refreshing", "ticket", "launching"):
            self.log(message)

    def _on_launch_result(self, account_id: str, result,
                          generation: int | None = None) -> None:
        if generation is not None and generation != self.launch_generation:
            return
        self.busy_stages.pop(account_id, None)
        self.launch_ids.discard(account_id)
        account = self._find_account(account_id)
        if not account:
            self._update_cancel_button()
            return
        name = account_display_name(account)
        snapshot = copy.deepcopy(self.accounts)
        try:
            original_cookie = normalize_cookie(
                self.crypto.decrypt(account.get("cookie_enc", "")),
            )
        except (SecurityError, CookieError):
            original_cookie = ""
        cookie_changed = self._cookie_changed(account, result.cookie_update)
        save_replacement = bool(
            cookie_changed and result.cookie_update
            and result.cookie_validated and result.user
        )
        unsaved_rotation = bool(cookie_changed and not save_replacement)
        confirmed_expired = launch_rejects_cookie(result, original_cookie)
        cookie_error = ""
        try:
            if cookie_changed:
                # Observed rotation invalidates schedule metadata even when the
                # replacement is deliberately not persisted. Expiry strikes
                # bound to the still-stored cookie must survive that reset.
                if save_replacement:
                    clear_cookie_metadata(account)
                else:
                    clear_schedule_preserving_expiry(
                        self.crypto, account, original_cookie,
                    )
            if save_replacement:
                account["cookie_enc"] = self.crypto.encrypt(
                    normalize_cookie(result.cookie_update),
                )
        except (SecurityError, CookieError) as exc:
            cookie_error = f"Rotated cookie could not be protected/saved: {safe_exception(exc)}"
        if cookie_changed and (unsaved_rotation or cookie_error):
            self._set_identity_metadata(account, None)
        if not cookie_error and not unsaved_rotation and result.user and result.cookie_validated:
            self._set_identity_metadata(account, result.user)

        launch_message = ""
        if result.ok:
            account["last_launch"] = utc_now_iso()
            account["last_pid"] = result.pid
            self._register_launched_instance(account_id, account, result)
            pid_text = f" PID {result.pid}" if result.pid else ""
            launch_message = (
                f"{name}: launch requested via {result.method}{pid_text}. "
                "Not a confirmation of joining a server."
            )

        if cookie_error:
            account["status"] = "unknown"
            account["last_error"] = redact_text(
                (result.error + "; " if result.error else "") + cookie_error, 500,
            )
            self.log((launch_message + " " if launch_message else "") + cookie_error, "error")
            self.status_message.configure(text=cookie_error)
            self.toast(cookie_error, "error")
        elif result.ok and result.cookie_validated and result.user and not unsaved_rotation:
            account["status"] = "valid"
            account["last_error"] = ""
            self.log(launch_message)
            self.status_message.configure(text=launch_message)
            self.toast(self.tr("Launch requested — check Roblox client"), "success")
        elif result.ok and unsaved_rotation:
            notice = "Launch requested, but rotated cookie was not saved because it was not validated."
            account["status"] = "unknown"
            account["last_error"] = redact_text(
                (result.error + "; " if result.error else "") + notice, 500,
            )
            self.log(f"{launch_message} {notice}", "warning")
            self.status_message.configure(text=notice)
            self.toast(self.tr("Launch requested — rotated cookie not saved"), "warning")
        elif result.ok:
            # Ticket-first launch does not invent an identity validation result.
            notice = "Launch requested; identity was not rechecked before this launch."
            self.log(f"{launch_message} {notice}")
            self.status_message.configure(text=launch_message)
            self.toast(self.tr("Launch requested — check Roblox client"), "success")
        else:
            error = result.error or "Launch failed"
            if unsaved_rotation:
                error += "; rotated cookie was not saved because it was not validated"
            account["last_error"] = redact_text(error, 500)
            if confirmed_expired and original_cookie:
                verdict = self._apply_expiry_gate(account, original_cookie, True)
                if verdict == "confirmed":
                    account["status"] = "expired"
                else:
                    # Suspect only: a launch-chain 401 in one network window
                    # must not persist "expired" on its own.
                    account["last_error"] = redact_text(
                        account["last_error"] + self._expiry_suffix(verdict), 500,
                    )
            elif confirmed_expired:
                account["status"] = "expired"
            elif result.cookie_validated and result.user and not unsaved_rotation:
                account["status"] = "valid"
            elif unsaved_rotation:
                account["status"] = "unknown"
            # Network errors on the same cookie preserve last-known status. An
            # auth error for only a replacement does not expire the stored original.
            self.log(f"{name}: {result.stage} failed: {account['last_error']}", "error")
            self.status_message.configure(text=account["last_error"])
            self.toast(redact_text(account["last_error"], 240), "error")
            if result.error_code == "multi_instance_blocked":
                self.update_multi_status()
        if (result.ok or (result.cookie_validated and result.user)) and not cookie_error:
            # A successful ticket (or a validated identity) proves the stored
            # session is alive right now — wipe any earlier expiry strike.
            stored_cookie = result.cookie_update if save_replacement else original_cookie
            if stored_cookie:
                self._apply_expiry_gate(account, stored_cookie, False)
        if not self._save_accounts():
            self.accounts = snapshot
            self.rebuild_account_rows()
            self.update_stats()
            self.update_details()
        else:
            self.update_account_rows()
        self._update_cancel_button()

    def _register_launched_instance(self, account_id: str, account: dict, result) -> None:
        if account_id in self._watcher_launch_ids:
            self._watcher_launch_ids.discard(account_id)
        else:
            # A manual launch proves the client path works again.
            self.relaunch_breaker.clear(account_id)
            self._breaker_announced.discard(account_id)
        target = self._last_launch_targets.get(account_id)
        tracker = target.browser_tracker_id if target else (account.get("browser_tracker_id") or "")
        if result.pid:
            self.instance_registry.track(
                account_id, int(result.pid), tracker, time.monotonic())
            self.instance_registry.discard_pending(account_id)

    def _on_cancel_queued(self, account_id: str, generation: int | None = None) -> None:
        if generation is not None and generation != self.launch_generation:
            return
        self.launch_ids.discard(account_id)
        if self.busy_stages.get(account_id) in {"queued", "maintenance"}:
            self.busy_stages.pop(account_id, None)
        self.update_account_rows()
        self._update_cancel_button()

    def _on_launch_worker_done(self, generation: int) -> None:
        if generation != self.launch_generation:
            return  # callback cũ không được đụng tới worker thế hệ mới
        self.launch_thread = None
        if not self._closing and not self.launch_cancel.is_set() and not self.launch_queue.empty():
            self._start_launch_worker()
        self._update_cancel_button()
        self.update_account_rows()

    def _update_cancel_button(self) -> None:
        active = bool(self.launch_ids) or not self.launch_queue.empty() or bool(
            self.launch_thread and self.launch_thread.is_alive()
        )
        cancelling = active and self.launch_cancel.is_set()
        self.cancel_launch_btn.configure(
            state="disabled" if cancelling or not active else "normal",
            text="Cancelling..." if cancelling else "Cancel",
        )

    def cancel_launch(self) -> None:
        self.launch_cancel.set()
        self.cancel_launch_btn.configure(state="disabled", text="Cancelling...")
        while True:
            try:
                job = self.launch_queue.get_nowait()
            except queue.Empty:
                break
            account_id = job["request"].account_id
            self.launch_ids.discard(account_id)
            if self.busy_stages.get(account_id) == "queued":
                self.busy_stages.pop(account_id, None)
        self.log("Launch cancellation requested; the current network operation will finish first", "warning")
        self.update_account_rows()

    # ------------------------------------------------------------------
    # Dialog/actions phụ
    # ------------------------------------------------------------------
    def _focus_dialog(self, dialog) -> None:
        try:
            if not dialog.winfo_exists():
                return
            dialog.lift()
            dialog.focus_force()
            dialog.grab_set()
        except tk.TclError:
            pass

    def _open_managed_dialog(self, key: str, factory, *args):
        # One modal manager dialog at a time; repeated clicks only focus it.
        for other_key, other in list(self._dialogs.items()):
            try:
                exists = bool(other.winfo_exists())
            except tk.TclError:
                exists = False
            if not exists:
                self._dialogs.pop(other_key, None)
                continue
            if other_key != key:
                self._focus_dialog(other)
                self.toast(self.tr("Close the open dialog first; duplicate windows are blocked"))
                return other
            if key in {"add", "web"}:
                mode = args[0] if args else "add"
                account = args[1] if len(args) > 1 else None
                old_account = getattr(other, "account", None)
                old_context = (getattr(other, "mode", "add"),
                               old_account.get("id") if old_account else None)
                new_context = (mode, account.get("id") if account else None)
                if old_context != new_context:
                    self._focus_dialog(other)
                    self.toast(self.tr("Finish or close the current account dialog first"))
                    return other
            self._focus_dialog(other)
            return other
        dialog = factory(self, *args)
        self._dialogs[key] = dialog
        return dialog

    def _dialog_closed(self, dialog) -> None:
        for key, current in list(self._dialogs.items()):
            if current is dialog:
                self._dialogs.pop(key, None)

    def open_add_dialog(self, mode: str = "add", account: dict | None = None):
        if account and account["id"] in self.busy_stages:
            self.toast(self.tr("Wait for the current operation before relinking"))
            return None
        return self._open_managed_dialog("add", AddAccountDialog, mode, account)

    def open_web_login(self, mode: str = "add", account: dict | None = None,
                       auto_open: bool = False):
        if account and account["id"] in self.busy_stages:
            self.toast(self.tr("Wait for the current operation before relinking"))
            return None
        return self._open_managed_dialog("web", WebLoginDialog, mode, account, bool(auto_open))

    def open_import_dialog(self):
        return self._open_managed_dialog("import", ImportDialog)

    def open_settings(self):
        return self._open_managed_dialog("settings", SettingsDialog)

    def retry_multi(self) -> None:
        if self.settings.get("multi_instance", False):
            self.multi.enable()
        self.update_multi_status()
        self.update_account_rows()

    def update_multi_status(self) -> None:
        if not hasattr(self, "multi_pill"):
            return
        c = self.theme.colors
        if not self.settings.get("multi_instance", False):
            self.multi_pill.set("Disabled by settings", c["muted"], c["sidebar"])
        elif self.multi.active:
            self.multi_pill.set("Mutex held — keep app open", c["green"], c["sidebar"])
        else:
            self.multi_pill.set("Blocked / unavailable", c["amber"], c["sidebar"])
            self.status_message.configure(text=self.multi.last_error)
        self.localize_tree(self.multi_pill)

    def copy_to_clipboard(self, text: str) -> None:
        if not text:
            return
        self.clipboard_clear()
        self.clipboard_append(text)
        self.toast(self.tr("Copied user ID"))
        self.after(30000, lambda: self._clear_clipboard_if(text))

    def _clear_clipboard_if(self, text: str) -> None:
        try:
            if self.clipboard_get() == text:
                self.clipboard_clear()
        except Exception:  # noqa: S110
            pass

    def open_data_folder(self) -> None:
        try:
            self.config_dir.mkdir(parents=True, exist_ok=True)
            self._open_folder(self.config_dir)
        except Exception as exc:
            messagebox.showerror(self.tr("Open folder"), safe_exception(exc), parent=self)

    # ------------------------------------------------------------------
    # Log và toast
    # ------------------------------------------------------------------
    def log(self, message: str, level: str = "info") -> None:
        clean = redact_text(message, 700)
        timestamp = datetime.now().astimezone().strftime("%H:%M:%S")
        self.logs.append((timestamp, level, clean))
        if len(self.logs) > 600:
            self.logs = self.logs[-600:]
        if hasattr(self, "log_text") and self.log_text.winfo_exists():
            self.log_text.configure(state="normal")
            self.log_text.insert("end", f"[{timestamp}] [{level.upper()}] {clean}\n")
            self.log_text.see("end")
            self.log_text.configure(state="disabled")
        if level == "error":
            lowered = clean.lower()
            if "expired" in lowered or ("launch" in lowered and ("fail" in lowered or "error" in lowered)):
                self._notify_webhook(clean)
            self.status_message.configure(text=clean)

    def refresh_log_text(self) -> None:
        if not hasattr(self, "log_text"):
            return
        self.log_text.configure(state="normal")
        self.log_text.delete("1.0", "end")
        for timestamp, level, message in self.logs:
            self.log_text.insert("end", f"[{timestamp}] [{level.upper()}] {message}\n")
        self.log_text.see("end")
        self.log_text.configure(state="disabled")

    def clear_logs(self) -> None:
        self.logs.clear()
        self.refresh_log_text()
        self.log("Activity cleared")

    def set_main_account(self, account: dict, is_main: bool) -> None:
        """Mark exactly one account as MAIN (bulk-select protected)."""
        snapshot = copy.deepcopy(self.accounts)
        for other in self.accounts:
            other["is_main"] = bool(is_main and other["id"] == account["id"])
            if other["id"] == account["id"] and is_main:
                other["selected"] = False
        if is_main:
            self.selected_ids.discard(account["id"])
        if not self._save_accounts():
            self.accounts = snapshot
            self.selected_ids = {a["id"] for a in snapshot if a.get("selected")}
            self.rebuild_account_rows()
            return
        self.update_account_rows()
        self.update_details()

    def export_backup_accounts(self) -> None:
        path = filedialog.asksaveasfilename(
            parent=self, title="Export encrypted vault backup", defaultextension=".ram-backup.json",
            filetypes=(("RAM vault backup", "*.ram-backup.json"), ("JSON file", "*.json")),
        )
        if not path:
            return
        try:
            payload = build_vault_backup(self.store.crypto, list(self.accounts))
            Path(path).write_text(json.dumps(payload), encoding="utf-8")
            self.toast(self.tr("Vault backup exported ({count} accounts)", count=len(self.accounts)), "success")
        except (VaultBackupError, OSError, ValueError) as exc:
            messagebox.showerror("Export failed", safe_exception(exc), parent=self)

    def import_backup_accounts(self) -> None:
        path = filedialog.askopenfilename(
            parent=self, title="Import vault backup (same PC only)",
            filetypes=(("RAM vault backup", "*.ram-backup.json"), ("JSON file", "*.json")),
        )
        if not path:
            return
        try:
            obj = json.loads(Path(path).read_text(encoding="utf-8"))
            imported = read_vault_backup(self.store.crypto, obj)
        except (VaultBackupError, OSError, ValueError) as exc:
            messagebox.showerror("Import failed", f"{safe_exception(exc)} Backups are DPAPI-encrypted for the PC/user that made them.", parent=self)
            return
        snapshot = copy.deepcopy(self.accounts)
        added = merge_backup_accounts(self.accounts, imported)
        if added and not self._save_accounts():
            self.accounts = snapshot
            self.rebuild_account_rows()
            return
        self.rebuild_account_rows()
        if added:
            self.toast(self.tr("Imported {added} account(s) from vault backup", added=added), "success")
        else:
            self.toast(self.tr("No new accounts in backup (duplicates skipped)"), "warning")

    def _notify_webhook(self, message: str) -> None:
        """Best-effort Discord alert (opt-in). Only the event text leaves the PC."""
        settings = getattr(self, "settings", {}) or {}
        if not settings.get("webhook_enabled", False):
            return
        url = str(settings.get("webhook", "")).strip()
        if not url.startswith("https://discord.com/api/webhooks/"):
            return
        content = f"Roblox Account Manager: {message}"[:1900]
        def worker() -> None:
            try:
                request = urllib.request.Request(
                    url, data=json.dumps({"content": content}).encode("utf-8"),
                    headers={"Content-Type": "application/json"}, method="POST",
                )
                urllib.request.urlopen(request, timeout=5).close()
            except Exception:  # noqa: S110 - alerts must never break the app
                pass
        threading.Thread(target=worker, daemon=True).start()

    def export_logs(self) -> None:
        path = filedialog.asksaveasfilename(
            parent=self, title="Export redacted activity log", defaultextension=".log",
            filetypes=(("Log file", "*.log"), ("Text file", "*.txt")),
        )
        if not path:
            return
        try:
            content = "".join(f"[{ts}] [{level.upper()}] {redact_text(message)}\n" for ts, level, message in self.logs)
            Path(path).write_text(content, encoding="utf-8")
            self.toast(self.tr("Redacted log exported"), "success")
        except Exception as exc:
            messagebox.showerror("Export failed", safe_exception(exc), parent=self)

    def toast(self, message: str, kind: str = "info") -> None:
        if self._closing:
            return
        if self.toast_win:
            try:
                if self.toast_win.winfo_exists():
                    self.toast_win.destroy()
            except tk.TclError:
                pass
            self.toast_win = None
        c = self.theme.colors
        color = {"success": c["green"], "error": c["red"], "warning": c["amber"]}.get(kind, c["accent"])
        win = tk.Toplevel(self)
        self.toast_win = win
        win.overrideredirect(True)
        win.configure(bg=c["panel"], highlightthickness=1, highlightbackground=color)
        tk.Frame(win, bg=color, width=3).pack(side="left", fill="y")
        wrap = max(140, min(330, self.winfo_screenwidth() - 72))
        # Toast callers translate static UI messages explicitly. Raw account
        # names and diagnostics must never become catalog keys.
        tk.Label(win, text=redact_text(message, 240), bg=c["panel"], fg=c["text"],
                 font=self.theme.font(8), wraplength=wrap, justify="left", padx=10, pady=8).pack(side="left")
        win.update_idletasks()
        win_w, win_h = win.winfo_width(), win.winfo_height()
        x = self.winfo_rootx() + self.winfo_width() - win_w - 20
        y = self.winfo_rooty() + self.winfo_height() - win_h - 40
        x = min(max(0, x), max(0, self.winfo_screenwidth() - win_w - 8))
        y = min(max(0, y), max(0, self.winfo_screenheight() - win_h - 8))
        if not self.settings.get("animations", True):
            win.geometry(f"+{x}+{y}")
            self.after(3600, lambda: self._close_toast(win))
            return

        try:
            speed = min(3.0, max(0.25, float(self.settings.get("animation_speed", 1.0))))
        except (TypeError, ValueError):
            speed = 1.0
        frame_delay = max(10, round(30 / speed))
        start_y = y + 12
        win.geometry(f"+{x}+{start_y}")
        try:
            win.attributes("-alpha", 0.0)
        except tk.TclError:
            pass

        def frame(step: int) -> None:
            if self._closing or self.toast_win is not win:
                return
            try:
                if not win.winfo_exists():
                    return
                ratio = step / 4
                frame_y = round(start_y + (y - start_y) * ratio)
                win.geometry(f"+{x}+{frame_y}")
                win.attributes("-alpha", ratio)
            except tk.TclError:
                pass
            if step < 4:
                self.after(frame_delay, lambda next_step=step + 1: frame(next_step))

        frame(1)
        self.after(3600, lambda: self._close_toast(win))

    def _close_toast(self, win: tk.Toplevel) -> None:
        try:
            if win.winfo_exists():
                win.destroy()
        except tk.TclError:
            pass
        if self.toast_win is win:
            self.toast_win = None

    # ------------------------------------------------------------------
    # Shutdown
    # ------------------------------------------------------------------
    def _on_close(self) -> None:
        if self._closing:
            return
        self._closing = True
        try:
            self.window_manager.set_input_mirror(False)
        except Exception:  # noqa: S110 - shutdown must not hang
            pass
        self.launch_cancel.set()
        self.check_cancel.set()
        self.maintenance_cancel.set()
        self.browser.cancel()
        stop_route_bridge()
        self.multi.disable()
        self.cookie_lock.disable()
        try:
            restored = self.window_manager.restore_borders()
            if restored:
                self.log(f"Restored window borders on {restored} window(s).")
        except Exception as exc:
            self.log(f"Window borders: {safe_exception(exc)}", "warning")
        if not self.store.read_only:
            try:
                self.store.save_accounts(self.accounts)
            except Exception as exc:
                self.log(safe_exception(exc), "error")
        self.destroy()
