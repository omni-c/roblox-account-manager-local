# UI/worker boundaries intentionally contain and sanitize unexpected failures.
# ruff: noqa: BLE001
from __future__ import annotations

import copy
import os
import queue
import subprocess
import sys
import threading
import time
import tkinter as tk
import webbrowser
from collections.abc import Callable
from dataclasses import replace
from datetime import datetime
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
    account_display_name,
    get_config_dir,
    launch_rejects_cookie,
    new_account,
    normalize_cookie,
    parse_place_input,
    perform_launch,
    redact_text,
    safe_exception,
    utc_now_iso,
    validate_latest_cookie,
    validation_covers_cookie,
    validation_rejects_cookie,
)
from .customization import import_png, load_custom_themes, resolve_png
from .dialogs import (
    AddAccountDialog,
    ImportDialog,
    SessionDoctorDialog,
    SettingsDialog,
    WebLoginDialog,
)
from .i18n import (
    LANGUAGE_LABELS,
    Translator,
    language_code,
    language_values,
)
from .i18n import localize_tree as localize_widget_tree
from .session_health import (
    EgressTracker,
    automatic_probe_allowed,
    describe_account,
    diagnose_validation,
    needs_rejection_recheck,
    network_changed_since_valid,
    recheck_rejection,
    record_session_failure,
    record_session_success,
    unverified_rotation_diagnosis,
)
from .session_maintenance import (
    MaintenanceResult,
    clear_cookie_metadata,
    maintain_session,
    maintenance_due,
    write_maintenance_result_metadata,
)
from .sessions import (
    format_memory,
    list_roblox_processes,
    match_processes,
    terminate,
)
from .sessions import summarize as summarize_sessions
from .theme import THEMES, ThemeManager
from .ui_kit import (
    SAM_BACKDROP,
    SAM_CARD,
    SAM_INK,
    GlassCard,
    PillButton,
    RoundCard,
    draw_caps_link,
    draw_logo_mark,
    paint_backdrop,
    pill_buttons,
    rounded_points,
    tracked,
)
from .widgets import Card, ModernButton, ScrollFrame, StatusPill
from .workflow import (
    OUTCOME_SIGNED_IN,
    ReloginQueue,
    launch_retry_delay,
    launch_summary,
    relogin_skip_reason,
)


def _pid(value) -> int:
    try:
        return int(str(value).strip() or 0)
    except (TypeError, ValueError):
        return 0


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
        self.api = RobloxAPI()
        self.launcher = RobloxLauncher()
        self.network_lock = threading.RLock()
        self.multi = MultiInstanceController()
        if self.settings.get("multi_instance", True):
            self.multi.enable()
        self.cookie_lock = RobloxCookieLock()
        if self.settings.get("apply_773_fix", True):
            self.cookie_lock.enable()
        self.browser = BrowserLoginManager(self.config_dir, self.crypto)
        # Local routing fingerprint: detects VPN/Wi-Fi changes without any
        # third-party request. Cached briefly so repaints stay cheap.
        self.egress = EgressTracker()
        self.relogin_progress = ReloginQueue()
        self.last_relogin_summary: dict | None = None
        self.pending_launch_ids: set[str] = set()
        self._batch_expired_prompts = 0
        self._paused_network_log: set[tuple[str, str]] = set()
        self._paused_network_fingerprint = ""
        self._doctor_refresh_after = None
        self.sessions_rows: list = []
        self.session_cards: dict = {}
        self.session_signature: tuple = ()
        self.session_refreshing = False
        self._sessions_timer = None
        self._sessions_primed = False
        self._hero_state = None
        self.hero_stats = ()
        self.welcome_overlay = None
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
        self.avatar_loading = set()
        self.logs: list[tuple[str, str, str]] = []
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

        self._build_ui()
        self.rebuild_account_rows()
        self.update_stats()
        self.update_multi_status()
        self.update_details()
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.after(60, self._process_events)
        self.after(250, self._show_startup_warnings)
        self.log(f"Started {APP_TITLE} v{VERSION}")
        for warning in self.theme_warnings + self.image_warnings:
            self.log(warning, "warning")
        if self.multi.active:
            self.log("Multi-instance mutex acquired: ROBLOX_singletonMutex")
        elif self.settings.get("multi_instance", True):
            self.log(self.multi.last_error or "Multi-instance is not active", "warning")
        if self.settings.get("apply_773_fix", True):
            if self.cookie_lock.active:
                self.log("773 fix active: RobloxCookies.dat is held with share-mode 0")
            else:
                self.log(self.cookie_lock.last_error or "773 fix is not active", "warning")
        if self.settings.get("check_on_startup") and self.accounts:
            self.after(700, lambda: self.check_accounts(silent=True))
        self.after(15 * 60 * 1000, self._maintenance_timer)
        if self.settings.get("session_maintenance", False) and self.accounts:
            self.log(
                "Automatic session maintenance is ON: /v1/session/refresh may sign out "
                "the current browser/tool session using the same cookie. Opt out in Settings.",
                "warning",
            )
            self.after(1500, self.maintain_sessions)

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
        self._report_startup_session_state()
        if sys.platform.startswith("win") and not self.crypto.use_dpapi:
            message = self.crypto.init_error or "DPAPI is unavailable"
            self.log(message, "error")
            messagebox.showerror(
                "Cookie protection unavailable",
                "DPAPI could not be initialized. The app will not store new cookies as plaintext.\n\n" + message,
                parent=self,
            )

    def _report_startup_session_state(self) -> None:
        """Say once, at launch, whether the network moved or sessions already ended.

        A user who turned a VPN off between runs would otherwise see a list of
        rows silently turning red with no explanation of why.
        """
        if not self.accounts:
            return
        fingerprint = self.network_fingerprint(force=True)
        moved = [
            account for account in self.accounts
            if account.get("status") != "expired"
            and network_changed_since_valid(account, fingerprint)
        ]
        expired = [account for account in self.accounts if account.get("status") == "expired"]
        if moved:
            self.log(
                f"Network code {fingerprint or 'unknown'} differs from the one that "
                f"verified {len(moved)} session(s) — automatic refresh stays paused "
                "until you re-login on the network you will keep using",
                "warning",
            )
            self.toast("Network changed — automatic session refresh paused", "warning")
        if expired:
            self.log(
                f"{len(expired)} session(s) are expired — use Session Doctor or "
                "Re-login expired; the account entries stay",
                "warning",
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
        self._build_sessions_page()
        self._build_activity_page()
        self.show_page(self.current_page)
        self.localize_tree(self)
        self._localize_pills()
        self._refresh_hero(force=True)
        if not self._sessions_primed:
            self._sessions_primed = True
            self.after(800, self.refresh_sessions)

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
        self.nav_sessions = ModernButton(self.sidebar, "  Sessions", lambda: self.show_page("sessions"),
                                         c, "ghost", True, anchor="w")
        self.nav_sessions.pack(fill="x", padx=8, pady=1)
        self.nav_activity = ModernButton(self.sidebar, "  Activity", lambda: self.show_page("activity"),
                                         c, "ghost", True, anchor="w")
        self.nav_activity.pack(fill="x", padx=8, pady=1)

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
        self.help_btn = ModernButton(controls, "?", self.show_welcome, c, "panel", True)
        self.help_btn.pack(side="left", padx=(0, 6), pady=14)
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
        self._build_hero()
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

        self.network_banner = tk.Label(
            self.accounts_page, text="", bg=c["panel"], fg=c["amber"],
            font=("Segoe UI", 8), anchor="w", justify="left", wraplength=720,
        )
        self.network_banner_visible = False
        # The banner is the fastest route to the explanation behind it.
        try:
            self.network_banner.configure(cursor="hand2")
            self.network_banner.bind(
                "<Button-1>", lambda _event: self.open_session_doctor(),
            )
        except tk.TclError:
            pass
        toolbar = tk.Frame(self.accounts_page, bg=c["bg"])
        toolbar.pack(fill="x", padx=12, pady=2)
        self.accounts_toolbar = toolbar
        self.select_visible_btn = ModernButton(toolbar, "Select visible", self.select_visible,
                                               c, "ghost", True)
        self.select_visible_btn.pack(side="left")
        self.check_all_btn = ModernButton(toolbar, "Check all", self.check_accounts,
                                          c, "panel", True)
        self.check_all_btn.pack(side="left", padx=4)
        self.relogin_all_btn = ModernButton(toolbar, "Re-login expired", self.relogin_expired,
                                            c, "primary", True)
        self.relogin_all_btn.pack(side="left", padx=4)
        self.doctor_btn = ModernButton(toolbar, "Session Doctor", self.open_session_doctor,
                                       c, "panel", True)
        self.doctor_btn.pack(side="left", padx=4)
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
    # Hero — the "Introducing" glass card on the blue petal backdrop
    # ------------------------------------------------------------------
    def _build_hero(self) -> None:
        self.hero = tk.Frame(self.accounts_page, bg=SAM_BACKDROP[0], height=224)
        self.hero.pack(fill="x", padx=12, pady=(8, 8))
        self.hero.pack_propagate(False)
        self.hero_canvas = tk.Canvas(
            self.hero, highlightthickness=0, bd=0, bg=SAM_BACKDROP[0],
        )
        self.hero_canvas.pack(fill="both", expand=True)
        self.hero_canvas.bind("<Configure>", lambda _event: self._paint_hero(self.hero_canvas))

        self.hero_card = GlassCard(
            self.hero_canvas, radius=24, pad=18, width=470, height=176,
        )
        body = self.hero_card.body
        head = tk.Frame(body, bg=SAM_CARD)
        head.pack(fill="x")
        mark = tk.Canvas(head, width=58, height=46, bg=SAM_CARD, highlightthickness=0, bd=0)
        mark.pack(side="left")
        draw_logo_mark(mark, 29, 23, 38)
        titles = tk.Frame(head, bg=SAM_CARD)
        titles.pack(side="left", padx=(8, 0), fill="x", expand=True)
        self.hero_title = tk.Label(
            titles, text="", bg=SAM_CARD, fg=SAM_INK,
            font=("Segoe UI", 13, "bold"), anchor="w",
        )
        self.hero_title.pack(anchor="w")
        self.hero_subtitle_label = tk.Label(
            titles, text="", bg=SAM_CARD, fg="#4A5578",
            font=("Segoe UI", 8), anchor="w", justify="left",
        )
        self.hero_subtitle_label.pack(anchor="w")

        actions = tk.Frame(body, bg=SAM_CARD)
        actions.pack(fill="x", pady=(10, 2))
        # Two pills only: the reference puts one dark CTA beside one quiet
        # control, and three letter-spaced pills overflow a 434 px card.
        self.hero_relogin = PillButton(
            actions, "Re-login expired", self.relogin_expired, self.theme.colors,
            "ink", True, background=SAM_CARD, width=196, caps=True,
        )
        self.hero_relogin.pack(side="left")
        self.hero_check = PillButton(
            actions, "Check all", self.check_accounts, self.theme.colors,
            "glass", True, background=SAM_CARD, width=124, caps=True,
        )
        self.hero_check.pack(side="left", padx=(8, 0))

        self.hero_links = tk.Canvas(
            body, height=20, bg=SAM_CARD, highlightthickness=0, bd=0,
        )
        self.hero_links.pack(fill="x")
        self.hero_links.bind("<Configure>", lambda _event: self._draw_hero_links())
        self._hero_link_items = []
        self._draw_hero_links()

    def _draw_hero_links(self) -> None:
        canvas = self.hero_links
        canvas.delete("all")
        width = canvas.winfo_width() if canvas.winfo_width() > 4 else 420
        left = draw_caps_link(
            canvas, 0, 10, self.tr("Sessions"), lambda: self.show_page("sessions"),
            colour="#3E4B79", anchor="w",
        )
        middle = draw_caps_link(
            canvas, width / 2, 10, self.tr("Session Doctor"), self.open_session_doctor,
            colour="#3E4B79", anchor="center",
        )
        right = draw_caps_link(
            canvas, width, 10, self.tr("Activity log"), lambda: self.show_page("activity"),
            colour="#3E4B79", anchor="e",
        )
        self._hero_link_items = [left, middle, right]
        self.hero_sessions = left

    def _localize_pills(self) -> None:
        """PillButton draws its own text, so localize_tree cannot reach it."""
        for pill in pill_buttons():
            pill.localize(self.translator)

    def _hero_greeting(self) -> str:
        hour = time.localtime().tm_hour
        if hour < 12:
            return self.tr("Good morning")
        if hour < 18:
            return self.tr("Good afternoon")
        return self.tr("Good evening")

    def _paint_hero(self, canvas) -> None:
        width = max(1, canvas.winfo_width())
        height = max(1, canvas.winfo_height())
        if width <= 4 or height <= 4:
            return
        canvas.delete("all")
        paint_backdrop(canvas, width, height)
        canvas.create_window(26, height / 2, anchor="w", window=self.hero_card)
        stats = getattr(self, "hero_stats", ())
        chip_width, chip_height = 232, 104
        if not stats or width < 470 + 26 + chip_width + 40:
            return
        left = width - 28 - chip_width
        top = (height - chip_height) / 2
        # White numerals need a dark plate: the petals behind them are mid-blue.
        canvas.create_polygon(
            rounded_points(left, top, left + chip_width, top + chip_height, 22),
            smooth=True, splinesteps=24, fill="#061033", outline="#1E4DC6", width=1,
        )
        for index, (label, value) in enumerate(stats):
            x = left + 24 + index * 68
            canvas.create_text(
                x, top + 34, text=str(value), fill="#FFFFFF",
                font=("Segoe UI", 19, "bold"), anchor="w",
            )
            canvas.create_text(
                x, top + 64, text=tracked(label.upper()), fill="#9FB4E0",
                font=("Segoe UI", 7, "bold"), anchor="w",
            )

    def _refresh_hero(self, force: bool = False) -> None:
        """Update the hero copy/stat block only when something actually changed."""
        if not hasattr(self, "hero_canvas"):
            return
        total = len(self.accounts)
        valid = sum(account.get("status") == "valid" for account in self.accounts)
        expired = sum(account.get("status") == "expired" for account in self.accounts)
        running = len(self.sessions_rows)
        fingerprint = self.network_fingerprint()
        subtitle = "   ·   ".join((
            self.tr("{count} accounts", count=total),
            self.tr("{count} running", count=running),
            f"net {fingerprint}" if fingerprint else "net ?",
        ))
        stats = (
            (self.tr("valid"), valid),
            (self.tr("expired"), expired),
            (self.tr("open"), running),
        )
        state = (self._hero_greeting(), subtitle, stats)
        if not force and state == getattr(self, "_hero_state", None):
            return
        self._hero_state = state
        self.hero_title.configure(text=state[0])
        self.hero_subtitle_label.configure(text=subtitle)
        self.hero_stats = stats
        self._draw_hero_links()
        self._paint_hero(self.hero_canvas)

    # ------------------------------------------------------------------
    # Welcome card (the reference shot, as a real window)
    # ------------------------------------------------------------------
    def show_welcome(self) -> None:
        existing = getattr(self, "welcome_overlay", None)
        if existing is not None:
            try:
                if existing.winfo_exists():
                    existing.lift()
                    return
            except tk.TclError:
                pass
        from .welcome import WelcomeOverlay
        self.welcome_overlay = WelcomeOverlay(
            self, self.theme.colors, translator=self.translator,
            on_start=self._welcome_start, on_signin=self._welcome_signin,
            on_repo=self._open_project_page, on_close=self._welcome_closed,
        )

    def _welcome_start(self) -> None:
        self.show_page("accounts")
        self.toast(self.tr("Welcome aboard — pick an account when you are ready"))

    def _welcome_signin(self) -> None:
        self.open_web_login("add")

    def _welcome_closed(self) -> None:
        self.welcome_overlay = None

    def _open_project_page(self) -> None:
        url = "https://github.com/omni-c/roblox-account-manager-local"
        try:
            webbrowser.open(url)
        except Exception as exc:
            self.log(f"Could not open {url}: {safe_exception(exc)}", "warning")

    # ------------------------------------------------------------------
    # Running sessions page
    # ------------------------------------------------------------------
    def _build_sessions_page(self) -> None:
        c = self.theme.colors
        self.sessions_page = tk.Frame(self.content, bg=c["bg"])
        header = RoundCard(self.sessions_page, c, radius=20, pad=16)
        header.pack(fill="x", padx=12, pady=(10, 8))
        head = header.body
        tk.Label(
            head, text="Roblox clients on this PC", bg=c["panel"], fg=c["text"],
            font=self.theme.font(11, True), anchor="w",
        ).pack(side="left")
        self.sessions_summary = tk.Label(
            head, text="", bg=c["panel"], fg=c["muted"], font=self.theme.font(8), anchor="w",
        )
        self.sessions_summary.pack(side="left", padx=(12, 0))
        self.sessions_end_all_btn = PillButton(
            head, "End all", self.end_all_sessions, c, "danger", True, background=c["panel"],
        )
        self.sessions_end_all_btn.pack(side="right")
        self.sessions_refresh_btn = PillButton(
            head, "Refresh", self.refresh_sessions, c, "soft", True, background=c["panel"],
        )
        self.sessions_refresh_btn.pack(side="right", padx=(0, 8))
        hint = tk.Label(
            self.sessions_page,
            text=self.tr(
                "A running client does not prove the cookie is still valid — "
                "use Check session to ask Roblox.",
            ),
            bg=c["bg"], fg=c["muted"], font=self.theme.font(8), anchor="w", justify="left",
        )
        hint.pack(fill="x", padx=16, pady=(0, 6))
        self.sessions_scroll = ScrollFrame(self.sessions_page, c)
        self.sessions_scroll.pack(fill="both", expand=True, padx=12, pady=(0, 12))
        self.sessions_body = self.sessions_scroll.interior
        self.session_cards = {}
        self.session_signature = ()
        self.sessions_empty = tk.Label(
            self.sessions_body, text="", bg=c["bg"], fg=c["muted"],
            font=self.theme.font(9), anchor="w", justify="left",
        )
        self._render_sessions()

    def _cancel_sessions_refresh(self) -> None:
        if self._sessions_timer is not None:
            try:
                self.after_cancel(self._sessions_timer)
            except (tk.TclError, ValueError):
                pass
            self._after_ids.discard(self._sessions_timer)
            self._sessions_timer = None

    def _schedule_sessions_refresh(self) -> None:
        self._cancel_sessions_refresh()
        if self._closing or self.current_page != "sessions":
            return
        try:
            self._sessions_timer = self.after(4000, self._sessions_tick)
        except tk.TclError:
            self._sessions_timer = None

    def _sessions_tick(self) -> None:
        self._sessions_timer = None
        if self._closing or self.current_page != "sessions":
            return
        self.refresh_sessions()
        self._schedule_sessions_refresh()

    def refresh_sessions(self) -> None:
        """List Roblox processes off the UI thread (tasklist/ps can take ~100ms)."""
        if self._closing or self.session_refreshing:
            return
        self.session_refreshing = True
        self.sessions_summary.configure(text=self.tr("Scanning…"))
        threading.Thread(
            target=self._sessions_worker, daemon=True, name="roblox-sessions",
        ).start()

    def _sessions_worker(self) -> None:
        try:
            processes = list_roblox_processes()
        except Exception as exc:
            self.post_event(self._on_sessions_failed, safe_exception(exc))
            return
        self.post_event(self._on_sessions_loaded, processes)

    def _on_sessions_failed(self, message: str) -> None:
        self.session_refreshing = False
        self.sessions_summary.configure(text=self.tr("Could not list processes"))
        self.log(f"Session scan failed: {redact_text(message, 200)}", "warning")

    def _on_sessions_loaded(self, processes) -> None:
        self.session_refreshing = False
        self.sessions_rows = match_processes(processes, self.accounts)
        summary = summarize_sessions(self.sessions_rows)
        self.sessions_summary.configure(text=self.tr(
            "{total} client(s) · {matched} matched to an account · {memory} RAM",
            total=summary["total"], matched=summary["matched"],
            memory=format_memory(summary["memory_kb"]),
        ))
        signature = tuple(
            (row.process.pid, row.account_id, row.name) for row in self.sessions_rows
        )
        if signature != self.session_signature:
            self.session_signature = signature
            self._render_sessions()
        self._refresh_hero()

    def _render_sessions(self) -> None:
        if not hasattr(self, "sessions_body") or not self.sessions_body.winfo_exists():
            return
        for child in self.sessions_body.winfo_children():
            child.destroy()
        self.session_cards = {}
        if not self.sessions_rows:
            self.sessions_empty = tk.Label(
                self.sessions_body,
                text=self.tr(
                    "No Roblox client is running. Launch an account and it appears here.",
                ),
                bg=self.theme.colors["bg"], fg=self.theme.colors["muted"],
                font=self.theme.font(9), anchor="w", justify="left",
            )
            self.sessions_empty.pack(fill="x", pady=12)
            self.sessions_end_all_btn.configure(state="disabled")
            return
        self.sessions_end_all_btn.configure(state="normal")
        for row in self.sessions_rows:
            self._render_session_row(row)

    def _render_session_row(self, row) -> None:
        c = self.theme.colors
        card = RoundCard(self.sessions_body, c, radius=16, pad=12, parent_bg=c["bg"])
        card.pack(fill="x", pady=4)
        body = card.body
        head = tk.Frame(body, bg=c["panel"])
        head.pack(fill="x")
        name = row.name or self.tr("Unknown account")
        colour = c["text"] if row.matched else c["muted"]
        tk.Label(
            head, text=name, bg=c["panel"], fg=colour,
            font=self.theme.font(10, True), anchor="w",
        ).pack(side="left")
        if row.matched:
            tk.Label(
                head, text=self.tr("matched by last launch"), bg=c["panel"],
                fg=c["green"], font=self.theme.font(7, True),
            ).pack(side="left", padx=(8, 0))
        actions = tk.Frame(head, bg=c["panel"])
        actions.pack(side="right")
        PillButton(
            actions, "End client", lambda pid=row.process.pid, who=name: self.end_process(pid, who),
            c, "danger", True, background=c["panel"],
        ).pack(side="right")
        if row.matched:
            PillButton(
                actions, "Check session",
                lambda account_id=row.account_id: self.check_session_of(account_id),
                c, "soft", True, background=c["panel"],
            ).pack(side="right", padx=(0, 6))
        meta = [f"PID {row.process.pid}"]
        if row.process.image:
            meta.append(row.process.image)
        if row.process.elapsed:
            meta.append(self.tr("up {value}", value=row.process.elapsed))
        if row.process.memory_kb:
            meta.append(format_memory(row.process.memory_kb))
        tk.Label(
            body, text="   ·   ".join(meta), bg=c["panel"], fg=c["muted"],
            font=self.theme.font(8), anchor="w", justify="left",
        ).pack(fill="x", pady=(4, 0))
        self.session_cards[row.process.pid] = card

    def check_session_of(self, account_id: str) -> None:
        account = self._find_account(account_id)
        if account is None:
            self.toast(self.tr("That account is no longer in the list"))
            return
        self.check_accounts([account])

    def end_process(self, pid: int, name: str = "") -> None:
        if not messagebox.askyesno(
            "End Roblox client",
            self.tr(
                "End the Roblox client (PID {pid}) belonging to {name}?\n\n"
                "Any unsaved progress in the game is lost, and RAM cannot reopen it "
                "for you automatically.",
                pid=pid, name=name or self.tr("an unknown account"),
            ),
            icon="warning", default=messagebox.NO, parent=self,
        ):
            return
        threading.Thread(
            target=self._end_process_worker, args=(pid,), daemon=True,
            name=f"end-roblox-{pid}",
        ).start()

    def _end_process_worker(self, pid: int) -> None:
        ok, message = terminate(pid)
        self.post_event(self._after_end_process, pid, ok, message)

    def _after_end_process(self, pid: int, ok: bool, message: str) -> None:
        if ok:
            self.log(redact_text(message, 200))
            self.toast(self.tr("Ended the Roblox client (PID {pid})", pid=pid), "success")
            for account in self.accounts:
                if _pid(account.get("last_pid")) == _pid(pid):
                    account["last_pid"] = 0
                    self._save_accounts()
                    break
        else:
            self.log(f"Could not end PID {pid}: {redact_text(message, 200)}", "error")
            self.toast(redact_text(message, 200) or self.tr("Could not end that client"), "error")
        self.session_signature = ()
        self.refresh_sessions()

    def end_all_sessions(self) -> None:
        pids = [row.process.pid for row in self.sessions_rows]
        if not pids:
            return
        if not messagebox.askyesno(
            "End all Roblox clients",
            self.tr(
                "End {count} Roblox client(s)?\n\nUnsaved game progress is lost.",
                count=len(pids),
            ),
            icon="warning", default=messagebox.NO, parent=self,
        ):
            return
        for pid in pids:
            threading.Thread(
                target=self._end_process_worker, args=(pid,), daemon=True,
                name=f"end-roblox-{pid}",
            ).start()

    def show_page(self, page: str) -> None:
        self.current_page = page
        for name, frame in (
            ("accounts", self.accounts_page),
            ("sessions", self.sessions_page),
            ("activity", self.activity_page),
        ):
            if name != page:
                frame.pack_forget()
        if page == "activity":
            self.activity_page.pack(fill="both", expand=True)
            self.page_title.configure(text="Activity")
            self.page_subtitle.configure(text="Redacted local events")
            self.search_entry.configure(state="disabled")
            self.refresh_log_text()
        elif page == "sessions":
            self.sessions_page.pack(fill="both", expand=True)
            self.page_title.configure(text="Running sessions")
            self.page_subtitle.configure(text="Roblox clients open on this PC")
            self.search_entry.configure(state="disabled")
            self.refresh_sessions()
        else:
            self.accounts_page.pack(fill="both", expand=True)
            self.page_title.configure(text="Accounts")
            self.page_subtitle.configure(text="Sessions and launches")
            self.search_entry.configure(state="normal")
        if page == "sessions":
            self._schedule_sessions_refresh()
        else:
            self._cancel_sessions_refresh()
        c = self.theme.colors
        for button, name in (
            (self.nav_accounts, "accounts"),
            (self.nav_sessions, "sessions"),
            (self.nav_activity, "activity"),
        ):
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
        self._render_sessions()
        self._localize_pills()
        self._draw_hero_links()
        self._refresh_hero(force=True)
        self.status_message.configure(text=self.tr("Ready"))
        self.save_settings(self.settings)

    def cycle_theme(self) -> None:
        new_name = self.theme.cycle()
        self.settings["theme"] = new_name
        self._rebuild_main_view()
        self.save_settings(self.settings)
        label = self.theme.available_themes()[new_name]["label"]
        self.toast(self.tr("Theme: {name}", name=label))

    def apply_settings(self) -> None:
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
        if self.settings.get("multi_instance", True):
            self.multi.enable()
        else:
            self.multi.disable()
        if self.settings.get("apply_773_fix", True):
            self.cookie_lock.enable()
        else:
            self.cookie_lock.disable()
        self.update_multi_status()
        if self.settings.get("apply_773_fix", True) and not self.cookie_lock.active:
            self.log(self.cookie_lock.last_error or "773 fix is not active", "warning")
        if not self.settings.get("session_maintenance", False):
            self.maintenance_cancel.set()
        elif self.accounts:
            self.after(500, self.maintain_sessions)
        for warning in self.theme_warnings + self.image_warnings:
            self.log(warning, "warning")
        self.log("Settings applied")

    # ------------------------------------------------------------------
    # Account list, selection, details và avatar
    # ------------------------------------------------------------------
    def rebuild_account_rows(self) -> None:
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
                row.update(account)
        if self.search_var.get():
            self.apply_filter()
        self.update_stats()
        self.update_details()
        self._refresh_session_doctor()

    def update_account_row(self, account_id: str) -> None:
        """Refresh one row after a per-account result instead of every row.

        Bulk repaints are O(rows x widgets) and ran once per account in a
        check/launch/maintenance run, which made large lists feel sluggish.
        """
        row = self.rows.get(account_id)
        account = self._find_account(account_id)
        if row is not None and account is not None:
            try:
                row.update(account)
            except tk.TclError:
                pass
        if self.search_var.get():
            self.apply_filter()
        self.update_stats()
        self.update_details()
        self._refresh_session_doctor()

    def _refresh_session_doctor(self, delay: int = 400) -> None:
        """Re-render an open Session Doctor once results land (debounced).

        Results arrive per account, so a naive repaint would rebuild the whole
        dialog dozens of times. One pending timer is enough for a batch.
        """
        if self._closing or self._doctor_refresh_after is not None:
            return
        try:
            self._doctor_refresh_after = self.after(delay, self._run_doctor_refresh)
        except tk.TclError:
            self._doctor_refresh_after = None

    def _run_doctor_refresh(self) -> None:
        self._doctor_refresh_after = None
        if self._closing:
            return
        for dialog in list(self._dialogs.values()):
            if not isinstance(dialog, SessionDoctorDialog):
                continue
            try:
                dialog.render()
            except tk.TclError:
                continue
            except Exception as exc:  # a repaint must not break the app
                self.log(f"Session Doctor refresh failed: {safe_exception(exc)}", "error")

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
        should_select = any(a["id"] not in self.selected_ids for a in visible)
        for account in visible:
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

    @property
    def relogin_queue(self) -> list[str]:
        """Pending ids; the queue object stays the single source of truth."""
        return self.relogin_progress.queue

    @property
    def relogin_active(self) -> bool:
        return self.relogin_progress.current is not None or bool(self.relogin_progress.queue)

    def network_fingerprint(self, force: bool = False) -> str:
        """Current local egress fingerprint ("" when the OS cannot answer).

        ``force`` bypasses the short TTL at decision points where the answer
        pins a session (login, check, launch, maintenance start).
        """
        try:
            return self.egress.current(force=force)
        except Exception:
            return ""

    def session_diagnosis(self, account: dict | None):
        """Stored-state diagnosis for one account (never raises)."""
        if not account:
            return None
        try:
            return describe_account(account, self.network_fingerprint())
        except Exception:
            return None

    def _record_session_success(self, account: dict, fingerprint: str | None = None) -> None:
        if not account:
            return
        value = self.network_fingerprint() if fingerprint is None else fingerprint
        try:
            record_session_success(account, value)
        except Exception as exc:
            self.log(safe_exception(exc), "warning")

    def _diagnose(self, account: dict, result: ValidationResult,
                  fingerprint: str | None = None, *, remember: bool = True):
        value = self.network_fingerprint() if fingerprint is None else fingerprint
        try:
            diagnosis = diagnose_validation(
                result,
                network_changed=network_changed_since_valid(account, value),
                last_valid_at=account.get("last_valid_at", ""),
            )
            if remember and diagnosis.kind != "valid":
                record_session_failure(account, diagnosis)
        except Exception:
            return None
        return diagnosis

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
        fingerprint = self.network_fingerprint()
        network = f"net {fingerprint}" if fingerprint else "net ?"
        self.status_counts.configure(
            text=f"{selected} selected   •   {valid} valid   •   {expired} expired"
                 f"   •   {network}   •   v{VERSION}"
        )
        self.launch_selected_btn.configure(text=f"Launch selected ({selected})" if selected else "Launch selected")
        self._refresh_network_banner()
        self.localize_tree(self.sidebar)
        self.localize_tree(self.statusbar)
        self.localize_tree(self.launch_selected_btn)
        self._refresh_hero()

    def _refresh_network_banner(self) -> None:
        """Explain a moved egress once, instead of letting it silently kill rows."""
        banner = getattr(self, "network_banner", None)
        if banner is None or not hasattr(self, "accounts_toolbar"):
            return
        fingerprint = self.network_fingerprint()
        moved = [
            account for account in self.accounts
            if account.get("status") != "expired"
            and network_changed_since_valid(account, fingerprint)
        ]
        text = (
            self.tr(
                "Network changed since these sessions were verified — Roblox may end "
                "them. Automatic refresh is paused; sign in again after you settle on "
                "one network."
            ) + (f"   •   code {fingerprint}" if fingerprint else "")
            + "   •   "
            + self.tr("Click here for Session Doctor.")
        ) if moved else ""
        try:
            if text:
                if not self.network_banner_visible:
                    banner.configure(text=text)
                    banner.pack(fill="x", padx=12, pady=(0, 4), before=self.accounts_toolbar)
                    self.network_banner_visible = True
                elif banner.cget("text") != text:
                    banner.configure(text=text)
            elif self.network_banner_visible:
                banner.pack_forget()
                self.network_banner_visible = False
        except tk.TclError:
            pass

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
        photo = self.avatar_photo(account) if account else None
        account_signature = None if not account else tuple(account.get(key) for key in (
            "alias", "label", "display_name", "username", "user_id", "description",
            "status", "last_error", "last_check", "last_launch",
            "session_note", "valid_network", "last_valid_at",
        ))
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
                          font=("Segoe UI", 16, "bold"), width=5, height=2)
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
            if account.get("last_error"):
                status.set("Valid · last known", c["amber"])
            else:
                status.set("Valid session", c["green"])
        elif account.get("status") == "expired":
            status.set("Expired — relogin required", c["red"])
        elif account.get("last_error"):
            status.set("Check inconclusive", c["amber"])
        else:
            status.set("Not checked", c["muted"])
        diagnosis = self.session_diagnosis(account)
        if diagnosis is not None and diagnosis.kind != "valid":
            diagnosis_title = tk.Label(
                container, text=self.tr(diagnosis.title), bg=c["panel"],
                fg=c["red"] if diagnosis.severity == "error" else c["amber"],
                font=("Segoe UI", 8, "bold"), wraplength=230, justify="left",
            )
            diagnosis_title.pack(anchor="w", pady=(4, 1))
            diagnosis_advice = tk.Label(
                container, text=self.tr(diagnosis.advice), bg=c["panel"],
                fg=c["muted"], font=("Segoe UI", 8), wraplength=230, justify="left",
            )
            diagnosis_advice.pack(anchor="w")
        last_check = account.get("last_check", "")
        last_check_text = format_timestamp(last_check) if last_check else self.tr("Never")
        tk.Label(container, text=f"Last check: {last_check_text}",
                 bg=c["panel"], fg=c["muted"], font=("Segoe UI", 8)).pack(anchor="w")
        last_valid = account.get("last_valid_at", "")
        if last_valid:
            tk.Label(
                container,
                text=self.tr("Last verified: {value}", value=format_timestamp(last_valid)),
                bg=c["panel"], fg=c["muted"], font=("Segoe UI", 8),
            ).pack(anchor="w")
        if account.get("last_launch"):
            tk.Label(container, text=f"Last launch request: {format_timestamp(account['last_launch'])}",
                     bg=c["panel"], fg=c["muted"], font=("Segoe UI", 8), wraplength=210).pack(anchor="w", pady=(3, 0))
        if account.get("last_error"):
            error_label = tk.Label(
                container, text=redact_text(account["last_error"], 240), bg=c["panel"],
                fg=c["amber"], font=("Segoe UI", 8), wraplength=210, justify="left",
            )
            error_label._ram_i18n_skip = True
            error_label.pack(anchor="w", pady=(6, 0))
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

    def load_avatar(self, account: dict) -> None:
        uid = account.get("user_id")
        account_id = account["id"]
        if not uid or not HAS_PIL or account_id in self.avatar_images or account_id in self.avatar_loading:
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
                image = image.convert("RGBA")
                image.thumbnail((64, 64), Image.Resampling.LANCZOS)
                self.avatar_images[account_id] = ImageTk.PhotoImage(image)
        except Exception:
            try:
                cache.unlink()
            except OSError:
                pass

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
                    # The session is now pinned to the egress that just logged in,
                    # so read the route again instead of trusting a cached value.
                    self._record_session_success(target, self.network_fingerprint(force=True))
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
        fingerprint = self.network_fingerprint(force=True)
        candidates = []
        for account in targets:
            if account["id"] in self.busy_stages:
                continue
            try:
                cookie = self.crypto.decrypt(account.get("cookie_enc", ""))
                if not cookie:
                    raise SecurityError("Cookie is empty")
                # A 401 for an account that was valid moments ago (or whose egress
                # just changed) is worth one bounded read-only re-check.
                recheck = needs_rejection_recheck(account, fingerprint)
                candidates.append((account, cookie, recheck))
            except SecurityError as exc:
                self.log(f"{account_display_name(account)}: {safe_exception(exc)}", "error")
        moved = [
            account for account, _cookie, _recheck in candidates
            if network_changed_since_valid(account, fingerprint)
        ]
        # Probing many sessions from a brand-new address is exactly what can end
        # them at once. One account is an intentional action; a batch deserves a
        # default-No confirmation that explains the risk.
        prompt = (
            self.tr(
                "The network/IP changed since {count} session(s) were verified.",
                count=len(moved),
            ) + "\n\n"
            + self.tr(
                "Roblox can end a session the moment it is used from a new address. "
                "Checking now may end those sessions; Re-login is then required for each one.",
            ) + "\n\n"
            + self.tr("Check them anyway?")
        )
        # `askyesno` is only evaluated when both guards hold (short-circuit and).
        if (not silent and len(moved) > 1 and not messagebox.askyesno(
                "Network changed", prompt, default=messagebox.NO, parent=self,
        )):
            self.update_account_rows()
            return
        snapshots = []
        for account, cookie, recheck in candidates:
            snapshots.append((
                account["id"], account_display_name(account), cookie, recheck,
            ))
            self.busy_stages[account["id"]] = "checking"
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
            target=self._check_worker, args=(snapshots, generation, fingerprint),
            daemon=True, name=f"roblox-check-{generation}",
        )
        self.check_thread.start()

    def _check_worker(self, snapshots: list, generation: int,
                      fingerprint: str = "") -> None:
        try:
            for account_id, name, cookie, recheck in snapshots:
                if self.check_cancel.is_set():
                    self.post_event(self._on_check_cancelled, account_id, generation)
                    continue
                try:
                    with self.network_lock:
                        result = validate_latest_cookie(self.api, cookie)
                except Exception as exc:
                    result = ValidationResult("unknown", error=safe_exception(exc))
                if recheck and result.status == "expired" and not result.cookie_ambiguous:
                    # GET identity probes are read-only and idempotent, so a
                    # transient 401 can be ruled out before a row says "Expired".
                    try:
                        result = recheck_rejection(
                            self.api, cookie, result, lock=self.network_lock,
                        )
                    except Exception:  # noqa: S110
                        # Keep the authoritative rejection if the re-check fails.
                        pass
                self.post_event(
                    self._on_check_result, account_id, name, result, generation, fingerprint,
                )
                self.check_cancel.wait(0.25)
        finally:
            self.post_event(self._on_check_worker_done, generation)

    def _on_check_cancelled(self, account_id: str, generation: int | None = None) -> None:
        if generation is not None and generation != self.check_generation:
            return
        if self.busy_stages.get(account_id) == "checking":
            self.busy_stages.pop(account_id, None)
        self.update_account_rows()

    def _on_check_result(self, account_id: str, name: str, result: ValidationResult,
                         generation: int | None = None,
                         fingerprint: str = "") -> None:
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
                # replacement is deliberately not persisted.
                clear_cookie_metadata(account)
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
        if validated:
            account["status"] = "valid"
            account["last_error"] = ""
            if result.user:
                self._set_identity_metadata(account, result.user)
            self._record_session_success(account, fingerprint)
            self.log(f"{name}: cookie valid")
        elif confirmed_expired:
            account["status"] = "expired"
            error = redact_text(result.error or "Reauthentication required", 500)
            if unsaved_rotation:
                error = redact_text(error + "; rejected replacement was not saved", 500)
            account["last_error"] = error
            diagnosis = self._diagnose(account, result, fingerprint)
            detail = f" — {diagnosis.title}" if diagnosis else ""
            self.log(
                f"{name}: stored cookie received authoritative rejection/invalidation{detail}",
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
            try:
                record_session_failure(account, unverified_rotation_diagnosis())
            except Exception:  # noqa: S110
                pass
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
            self._diagnose(account, result, fingerprint)
            self.log(f"{name}: check inconclusive: {account['last_error']}", "warning")
        if not self._save_accounts():
            self.accounts = snapshot
            self.rebuild_account_rows()
            self.update_stats()
            self.update_details()
            return
        self.update_account_row(account_id)

    def _on_check_worker_done(self, generation: int) -> None:
        if generation != self.check_generation:
            return  # callback cũ không được bật UI hoặc xoá worker thế hệ mới
        self.check_thread = None
        self.check_all_btn.configure(state="normal")
        self.update_account_rows()

    def _maintenance_timer(self) -> None:
        if self._closing:
            return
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
        fingerprint = self.network_fingerprint(force=True)
        for account in list(self.accounts):
            if account["id"] in self.busy_stages:
                continue
            try:
                cookie = normalize_cookie(self.crypto.decrypt(account.get("cookie_enc", "")))
            except (SecurityError, CookieError) as exc:
                self.log(f"{account_display_name(account)}: {safe_exception(exc)}", "error")
                continue
            # A session-replacing /v1 refresh from a new egress is exactly the
            # request that can finish off a session Roblox is about to revoke
            # because the IP moved. Pause automatic refresh instead of guessing.
            allowed, reason = automatic_probe_allowed(account, fingerprint)
            if not allowed:
                if reason == "network_changed":
                    key = (account["id"], fingerprint)
                    if self._paused_network_fingerprint != fingerprint:
                        self._paused_network_log.clear()
                        self._paused_network_fingerprint = fingerprint
                    if key not in self._paused_network_log:
                        self._paused_network_log.add(key)
                        self.log(
                            f"{account_display_name(account)}: automatic session refresh "
                            "paused — network changed since the last verified session",
                            "warning",
                        )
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
            for account_id, name, cookie in snapshots:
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
                self.maintenance_cancel.wait(1.0)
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
        confirmed_expired = bool(result.status == "expired" and result.auth_error)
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
                clear_cookie_metadata(account)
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
            self._record_session_success(account)
        elif confirmed_expired:
            account["status"] = "expired"
            account["last_error"] = redact_text(result.error or "Reauthentication required", 500)
            self._diagnose(
                account,
                ValidationResult("expired", result.http_status, None, result.error),
            )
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

        outcome_status = "valid" if is_valid else "expired" if confirmed_expired else "unknown"
        if is_valid and result.maintained:
            self.log(f"{name}: rotation maintenance complete; validated cookie saved")
        elif is_valid:
            self.log(f"{name}: session valid; rotation maintenance unconfirmed", "warning")
        elif confirmed_expired:
            self.log(f"{name}: identity endpoint confirmed reauthentication is required", "warning")
        else:
            self.log(f"{name}: maintenance inconclusive: {account['last_error']}", "warning")
        self.update_account_row(account_id)
        return {
            "status": outcome_status,
            "cookie": stored_cookie,
            "validated": is_valid,
            "maintained": bool(result.maintained and is_valid and not unsaved_rotation),
            "auth_error": confirmed_expired,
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
                clear_cookie_metadata(account)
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
            self._record_session_success(account)
        else:
            error = ((validation.error if validation else "") or
                     (refreshed.error if refreshed else "") or "Refresh failed")
            if validation and validation.ok:
                error = "Cookie rotated; the replacement still needs validation."
            if unsaved_rotation:
                error += "; replacement cookie was not saved because it was not validated"
            account["last_error"] = redact_text(error, 500)
            if confirmed_expired:
                account["status"] = "expired"
                self._diagnose(account, validation)
            elif cookie_changed:
                account["status"] = "unknown"
            # No replacement + network/inconclusive response preserves last-known
            # status. A refresh 401 alone is never authoritative expiration.

        if not self._save_accounts():
            restore_snapshot()
            return
        self.update_account_row(account_id)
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
        multi_required = bool(self.settings.get("multi_instance", True))
        if multi_required and not self.multi.active:
            self.retry_multi()
            if not self.multi.active:
                messagebox.showerror("Multi-instance blocked", self.multi.last_error, parent=self)
                return
        self._batch_expired_prompts = 0
        summary = launch_summary(accounts)
        if summary["total"]:
            self.log(
                f"Launch: {summary['total']} selected — {summary['ready']} ready, "
                f"{summary['expired']} expired, {summary['unchecked']} unchecked"
            )
        # A row Roblox already rejected cannot mint a ticket. Asking for a fresh
        # Web login is the only path that works, so offer it instead of a
        # guaranteed failure that looks like a bug.
        expired = [a for a in accounts if a.get("status") == "expired"]
        if expired:
            names = ", ".join(account_display_name(a) for a in expired[:3])
            if len(expired) > 3:
                names += f" +{len(expired) - 3}"
            if len(expired) == len(accounts):
                if messagebox.askyesno(
                    "Session ended",
                    self.tr("Roblox already ended the session for: {names}.", names=names)
                    + "\n\n"
                    + self.tr("Sign in again now? Alias, description and settings are kept.")
                    + "\n"
                    + self.tr("A cookie cannot be revived from another network/IP.")
                    + "\n\n"
                    + self.tr("The game launches automatically after you sign in."),
                    default=messagebox.YES, parent=self,
                ):
                    self.relogin_expired(expired, launch_after=True)
                return
            self.log(f"Skipped {len(expired)} expired session(s): {names}", "warning")
            accounts = [a for a in accounts if a.get("status") != "expired"]
            if not accounts:
                return
        fingerprint = self.network_fingerprint(force=True)
        # A VPN that reconnected to another server, or a network switch between
        # sign-in and now, is the exact moment Roblox ends a session. Ask before
        # spending it, and offer the sign-in that actually works.
        moved = [
            account for account in accounts
            if network_changed_since_valid(account, fingerprint)
        ]
        if moved:
            names = ", ".join(account_display_name(account) for account in moved[:3])
            if len(moved) > 3:
                names += f" +{len(moved) - 3}"
            choice = messagebox.askyesnocancel(
                "Network changed",
                self.tr(
                    "These sessions were verified on a different network: {names}.",
                    names=names,
                ) + "\n\n"
                + self.tr(
                    "Roblox usually ended them when the IP changed, so a launch now may "
                    "fail with 401.",
                ) + "\n\n"
                + self.tr(
                    "Yes — sign in again first (recommended; the game opens afterwards)\n"
                    "No — launch anyway\n"
                    "Cancel — do nothing",
                ),
                icon="warning", default=messagebox.YES, parent=self,
            )
            if choice is None:
                self.log("Launch cancelled: the network changed since these sessions were verified", "warning")
                self.update_account_rows()
                return
            if choice:
                self._queue_relogin(moved, launch_after=True, force=True)
                moved_ids = {account["id"] for account in moved}
                accounts = [a for a in accounts if a["id"] not in moved_ids]
                if not accounts:
                    return
            else:
                self.log(f"Launching on a changed network anyway: {names}", "warning")
        queued = 0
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
                and automatic_probe_allowed(account, fingerprint)[0]
            )
            self.launch_queue.put({
                "request": request,
                "auto_refresh": self.settings.get("auto_refresh", "ask"),
                "multi_required": multi_required,
                "maintenance_due": due_for_maintenance,
                "delay": float(self.settings.get("launch_delay", 2.0)),
            })
            self.busy_stages[account_id] = "queued"
            self.launch_ids.add(account_id)
            queued += 1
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
                    if (outcome.get("status") != "valid"
                            or not outcome.get("validated") or not outcome.get("cookie")):
                        confirmed = bool(outcome.get("auth_error"))
                        result = LaunchResult(
                            False, request.account_id, "maintenance",
                            outcome.get("error") or "Session maintenance did not validate the cookie",
                            "relogin_required" if confirmed else "maintenance_failed",
                            auth_error=confirmed, http_status=outcome.get("http_status", 0),
                        )
                        self.post_event(self._on_launch_result, request.account_id, result, generation)
                        continue
                    # The main thread has already DPAPI-saved this exact validated
                    # credential; only now may the ticket flow use it.
                    request = replace(request, cookie=outcome["cookie"])
                result = self._launch_with_retry(request, job, progress, decider)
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

    def _launch_with_retry(self, request, job: dict, progress, decider):
        """Run one launch, retrying a transient failure exactly once.

        Roblox rejections (401/expired, ambiguous cookies, a rotated-but-
        unvalidated credential) are never retried: a second identical request
        cannot revive a session and only spends the user's rate limit.
        """
        attempt = 1
        while True:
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
                result = LaunchResult(
                    False, request.account_id, "worker", safe_exception(exc), "worker_error",
                )
            delay = launch_retry_delay(result, attempt)
            if delay is None or self.launch_cancel.is_set():
                return result
            progress(
                "retrying",
                f"{request.account_name}: transient failure ({result.error_code or result.stage}); "
                f"retrying in {delay:.0f}s",
            )
            if self.launch_cancel.wait(delay):
                return result
            attempt += 1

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
                clear_cookie_metadata(account)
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
            self._record_session_success(account)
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
            if confirmed_expired:
                account["status"] = "expired"
                self._diagnose(
                    account,
                    ValidationResult("expired", result.http_status, None, result.error),
                )
                self.toast(self.tr("Session ended — sign in again to continue"), "error")
                self._offer_relogin_after_failed_launch(account)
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
        if not self._save_accounts():
            self.accounts = snapshot
            self.rebuild_account_rows()
            self.update_stats()
            self.update_details()
        else:
            self.update_account_row(account_id)
        self._update_cancel_button()

    def _offer_relogin_after_failed_launch(self, account: dict) -> None:
        """A session can end between the check and the ticket request.

        Offer the only action that works, remember the launch intent, and keep it
        to one prompt per batch so a multi-account launch cannot turn into a
        stack of modals.
        """
        if self._closing or self.store.read_only:
            return
        if self._batch_expired_prompts >= 1:
            self.log(
                f"{account_display_name(account)}: session ended during launch — "
                "use Re-login for the remaining accounts",
                "warning",
            )
            return
        self._batch_expired_prompts += 1
        if messagebox.askyesno(
            "Session ended",
            self.tr(
                "Roblox ended the session for {name} while launching.",
                name=account_display_name(account),
            ) + "\n\n"
            + self.tr("Sign in again now? The game launches automatically afterwards.")
            + "\n"
            + self.tr("A cookie cannot be revived from another network/IP."),
            default=messagebox.YES, parent=self,
        ):
            self.relogin_expired([account], launch_after=True)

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
        if self.relogin_active and not self._closing:
            # Record what this window left behind before moving on: the summary
            # at the end of the run must reflect reality, not "it opened".
            account_id = self.relogin_progress.current
            if account_id is not None:
                account = self._find_account(account_id)
                outcome = self.relogin_progress.finish_current(account)
                if outcome and outcome != OUTCOME_SIGNED_IN:
                    self.log(
                        f"{account_display_name(account) if account else account_id}: "
                        "login window closed without a valid session",
                        "warning",
                    )
            self.after(300, self._start_next_relogin)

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

    def open_session_doctor(self):
        return self._open_managed_dialog("doctor", SessionDoctorDialog)

    def relogin_expired(self, accounts: list | None = None,
                        launch_after: bool = False) -> None:
        """Queue one isolated Web login per expired account, preserving entries."""
        source = self.accounts if accounts is None else accounts
        pool = [account for account in source if account.get("status") == "expired"]
        if not pool:
            self.toast(self.tr("No expired account needs a new sign-in"))
            return
        self._queue_relogin(pool, launch_after=launch_after)

    def _queue_relogin(self, pool: list, *, launch_after: bool = False,
                       force: bool = False) -> None:
        """Queue the given accounts, one isolated Web login each.

        ``launch_after`` remembers the user's original intent (they clicked
        Launch): the accounts that sign in successfully are launched once the
        queue drains, so "Launch → session ended → sign in" finishes the job.
        ``force`` re-opens rows that still say valid but were verified on another
        network — the VPN case, where skipping them would hide the only fix.
        """
        ids = [account["id"] for account in pool if account["id"] not in self.busy_stages]
        if not ids:
            self.toast(self.tr("No expired account needs a new sign-in"))
            return
        added = self.relogin_progress.enqueue(ids, force=ids if force else ())
        if launch_after:
            self.pending_launch_ids.update(ids)
        elif added == 0 and self.relogin_progress.current is not None:
            return  # already working through exactly these accounts
        self.log(f"Re-login queue: {len(self.relogin_queue)} account(s) waiting")
        self._start_next_relogin()

    def _start_next_relogin(self) -> None:
        if self._closing:
            return
        while True:
            account_id = self.relogin_progress.take_next(
                self._find_account, self.busy_stages,
            )
            if account_id is None:
                break
            account = self._find_account(account_id)
            reason = relogin_skip_reason(account, self.busy_stages)
            if reason:  # the row changed between take and open
                self.relogin_progress.finish_current(account)
                self.log(f"Re-login skipped {account_id}: {reason}", "warning")
                continue
            dialog = self.open_web_login("relink", account, auto_open=True)
            # open_web_login can return the *other* open dialog (it focuses it
            # instead of stacking windows); only a real login window counts.
            if isinstance(dialog, WebLoginDialog):
                return
            self.relogin_progress.queue.insert(0, account_id)
            self.relogin_progress.current = None
            self.log("Re-login waits for the open dialog to close", "warning")
            return
        self._finish_relogin()

    def _finish_relogin(self) -> None:
        """Report the run honestly, then honour a pending launch intent."""
        summary = self.relogin_progress.summary()
        self.last_relogin_summary = dict(summary)
        self.relogin_progress = ReloginQueue()
        ready = [
            account for account in self.accounts
            if account["id"] in self.pending_launch_ids
            and account.get("status") == "valid"
        ]
        pending = self.pending_launch_ids
        self.pending_launch_ids = set()
        still_expired = [account for account in self.accounts if account.get("status") == "expired"]
        if summary["finished"]:
            self.log(
                f"Re-login finished: {summary['signed_in']} signed in, "
                f"{summary['open']} not signed in, {summary['skipped']} skipped "
                f"(of {summary['total']} queued)"
            )
            if summary["signed_in"] and not summary["open"] and not summary["skipped"]:
                self.toast(
                    self.tr("Signed in again: {count} account(s)", count=summary["signed_in"]),
                    "success",
                )
            elif summary["signed_in"]:
                self.toast(
                    self.tr(
                        "Signed in {signed} of {total} — the rest still need a sign-in",
                        signed=summary["signed_in"], total=summary["total"],
                    ),
                    "warning",
                )
            else:
                self.toast(self.tr("No account was signed in again"), "warning")
        if still_expired:
            self.log(
                f"{len(still_expired)} session(s) are still expired; Session Doctor "
                "explains why and offers another attempt",
                "warning",
            )
        if ready:
            names = ", ".join(account_display_name(account) for account in ready[:3])
            if len(ready) > 3:
                names += f" +{len(ready) - 3}"
            self.log(f"Signed in — launching now for: {names}")
            self.launch_accounts(ready)
        elif pending:
            self.log(
                "No account signed in, so the queued launch was not attempted", "warning",
            )

    def open_import_dialog(self):
        return self._open_managed_dialog("import", ImportDialog)

    def open_settings(self):
        return self._open_managed_dialog("settings", SettingsDialog)

    def retry_multi(self) -> None:
        if self.settings.get("multi_instance", True):
            self.multi.enable()
        self.update_multi_status()
        self.update_account_rows()

    def update_multi_status(self) -> None:
        if not hasattr(self, "multi_pill"):
            return
        c = self.theme.colors
        if not self.settings.get("multi_instance", True):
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
        self.launch_cancel.set()
        self.check_cancel.set()
        self.maintenance_cancel.set()
        self.browser.cancel()
        self.multi.disable()
        self.cookie_lock.disable()
        if not self.store.read_only:
            try:
                self.store.save_accounts(self.accounts)
            except Exception as exc:
                self.log(safe_exception(exc), "error")
        self.destroy()
