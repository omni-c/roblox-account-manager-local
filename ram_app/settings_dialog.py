# Settings validation/UI boundaries intentionally contain unexpected failures.
from __future__ import annotations

import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from .core import find_roblox_exe, normalize_roblox_exe, safe_exception
from .customization import (
    clean_animation_speed,
    clean_button_padding,
    clean_button_style,
    clean_color,
    clean_font_family,
    clean_font_size,
    resolve_png,
)
from .i18n import LANGUAGE_LABELS, language_code, language_values
from .network_route import ProxyConfigError, parse_proxy_url, test_proxy_route
from .widgets import Dialog

REFRESH_LABELS = {
    "ask": "ask — ask before current-session refresh",
    "always": "always — automatically renew current session",
    "never": "never — require Web login",
}
REFRESH_MODES = {label: mode for mode, label in REFRESH_LABELS.items()}
MODE_LABELS = {
    "auto": "auto — protocol then direct fallback",
    "protocol": "protocol — roblox-player URL",
    "direct": "direct — RobloxPlayerBeta.exe",
}
MODE_VALUES = {label: mode for mode, label in MODE_LABELS.items()}
SG_MODE_LABELS = {
    "custom": "My own proxy URL below",
    "auto": "Auto — built-in Singapore list (always updated)",
}
SG_MODE_VALUES = {label: mode for mode, label in SG_MODE_LABELS.items()}


class SettingsDialog(Dialog):
    """Validated public-build settings, including data-only customization."""

    def __init__(self, app):
        super().__init__(app, "Settings", 680, 720, scroll=True)
        self.settings_scroll = self.scroll
        self.header(
            "Settings",
            "Changes are validated before saving. Data stays in the local app data folder.",
        )
        settings = app.settings
        form = self.body

        self._section("Language & appearance")
        self.label("Interface language").pack(fill="x")
        self.language_var = tk.StringVar(
            value=LANGUAGE_LABELS.get(settings.get("language", "en"), "English"),
        )
        ttk.Combobox(
            form, textvariable=self.language_var, state="readonly",
            values=language_values(), width=24,
        ).pack(anchor="w", pady=(4, 10))

        self.label("Theme").pack(fill="x")
        self.theme_var = tk.StringVar(value=settings.get("theme", "midnight"))
        self.theme_box = ttk.Combobox(
            form, textvariable=self.theme_var, state="readonly", width=28,
            values=tuple(app.theme.available_themes()),
        )
        self.theme_box.pack(anchor="w", pady=(4, 4))
        theme_row = tk.Frame(form, bg=self.colors["bg"])
        theme_row.pack(fill="x", pady=(0, 8))
        self.button(theme_row, "Open themes folder", app.open_themes_folder, "ghost", True).pack(side="left")
        self.button(theme_row, "Reload themes", self._reload_themes, "ghost", True).pack(side="left", padx=(6, 0))
        self.label(
            "Theme JSON is data only; Python files are never executed.",
            True,
        ).pack(fill="x", pady=(0, 8))

        self.label("Accent color (optional #RRGGBB)").pack(fill="x")
        self.accent_var = tk.StringVar(value=settings.get("accent_color", ""))
        self.entry(self.accent_var).pack(fill="x", pady=(3, 10))

        font_row = tk.Frame(form, bg=self.colors["bg"])
        font_row.pack(fill="x", pady=(0, 8))
        self.label("Font family").pack(fill="x")
        self.font_family_var = tk.StringVar(value=settings.get("font_family", "Segoe UI"))
        self.entry(self.font_family_var).pack(fill="x", pady=(3, 6))
        self.label("Font size (7–20)").pack(fill="x")
        self.font_size_var = tk.StringVar(value=str(settings.get("font_size", 9)))
        ttk.Spinbox(form, from_=7, to=20, textvariable=self.font_size_var, width=8).pack(anchor="w", pady=(3, 10))

        self.label("Button style").pack(fill="x")
        self.button_style_var = tk.StringVar(value=settings.get("button_style", "flat"))
        ttk.Combobox(
            form, textvariable=self.button_style_var, state="readonly",
            values=("flat", "outlined"), width=16,
        ).pack(anchor="w", pady=(3, 6))
        self.label("Button padding (1–16)").pack(fill="x")
        self.button_padding_var = tk.StringVar(value=str(settings.get("button_padding", 5)))
        ttk.Spinbox(form, from_=1, to=16, textvariable=self.button_padding_var, width=8).pack(anchor="w", pady=(3, 10))

        self.animations_var = tk.BooleanVar(value=bool(settings.get("animations", True)))
        ttk.Checkbutton(
            form, text="Interface animations (short hover and toast transitions)",
            variable=self.animations_var,
        ).pack(anchor="w")
        self.label("Animation speed (0.25–3.0)").pack(fill="x")
        self.animation_speed_var = tk.StringVar(value=str(settings.get("animation_speed", 1.0)))
        ttk.Spinbox(
            form, from_=0.25, to=3.0, increment=0.25,
            textvariable=self.animation_speed_var, width=8,
        ).pack(anchor="w", pady=(3, 10))

        self._section("PNG assets (optional, local only)")
        self.label("PNG images are optional and stay on this device.", True).pack(fill="x", pady=(0, 6))
        self.logo_var = tk.StringVar(value=settings.get("logo_png", ""))
        self.header_var = tk.StringVar(value=settings.get("header_png", ""))
        self._png_row("Logo PNG (optional)", self.logo_var)
        self._png_row("Header PNG (optional)", self.header_var)

        self._section("Roblox launch")
        self.label("RobloxPlayerBeta.exe or install/version folder").pack(fill="x")
        path_row = tk.Frame(form, bg=self.colors["bg"])
        path_row.pack(fill="x", pady=(4, 10))
        self.exe_var = tk.StringVar(value=settings.get("roblox_exe", ""))
        self.exe_entry = ttk.Entry(path_row, textvariable=self.exe_var)
        self.exe_entry.pack(side="left", fill="x", expand=True)
        self.button(path_row, "Browse", self._browse, "panel", True).pack(side="left", padx=(6, 0))
        self.button(path_row, "Auto-detect", self._detect, "ghost", True).pack(side="left", padx=(6, 0))

        self.label("Launch delay between accounts (0–60 seconds)").pack(fill="x")
        self.delay_var = tk.StringVar(value=str(settings.get("launch_delay", 2.0)))
        ttk.Spinbox(
            form, from_=0, to=60, increment=0.5,
            textvariable=self.delay_var, width=10,
        ).pack(anchor="w", pady=(4, 10))

        self.label("Launch method").pack(fill="x")
        self.mode_var = tk.StringVar(
            value=MODE_LABELS.get(settings.get("launch_mode", "auto"), MODE_LABELS["auto"]),
        )
        ttk.Combobox(
            form, textvariable=self.mode_var, state="readonly", width=38,
            values=tuple(MODE_LABELS.values()),
        ).pack(anchor="w", pady=(4, 10))

        self._section("Session safety")
        self.label("When the identity endpoint confirms the session is invalid").pack(fill="x")
        self.refresh_var = tk.StringVar(
            value=REFRESH_LABELS.get(settings.get("auto_refresh", "ask"), REFRESH_LABELS["ask"]),
        )
        ttk.Combobox(
            form, textvariable=self.refresh_var, state="readonly", width=48,
            values=tuple(REFRESH_LABELS.values()),
        ).pack(anchor="w", pady=(4, 4))
        self.label(
            "Refresh replaces the current session and may sign out the browser/tool using the same cookie. "
            "It does not call logout-from-all-sessions. Ask mode is recommended.",
            True,
        ).pack(fill="x", pady=(0, 10))

        self.maintenance_var = tk.BooleanVar(value=bool(settings.get("session_maintenance", False)))
        ttk.Checkbutton(
            form,
            text="Automatically maintain cookie rotation (OPT-IN; every 6 hours and before launch when due)",
            variable=self.maintenance_var,
        ).pack(anchor="w", pady=(6, 2))
        self.label(
            "Automatic maintenance is OFF by default. /v1/session/refresh may sign out a browser/tool "
            "using the same cookie. Enable only if you accept that risk; network errors remain unknown. "
            "Opt-out stops new periodic/queued calls; a request already in flight may finish.",
            True,
        ).pack(fill="x", pady=(0, 10))

        self._section("Discord alerts (optional)")
        self.webhook_enabled_var = tk.BooleanVar(value=bool(settings.get("webhook_enabled", False)))
        ttk.Checkbutton(
            form,
            text="Send session-expired and launch-failure alerts to my Discord webhook",
            variable=self.webhook_enabled_var,
        ).pack(anchor="w", pady=(2, 4))
        self.label("Discord webhook URL").pack(fill="x")
        self.webhook_var = tk.StringVar(value=str(settings.get("webhook", "")))
        ttk.Entry(form, textvariable=self.webhook_var, width=64, show="*").pack(anchor="w", fill="x", pady=(3, 4))
        self.label(
            "Opt-in and OFF by default. The URL stays in this app's encrypted settings on this PC; "
            "only the event title and account name are sent — never cookies.",
            True,
        ).pack(fill="x", pady=(0, 10))

        self._section("Network route — Singapore proxy")
        self.label(
            "Only use this if you are in Vietnam and Roblox blocks your IP, "
            "or your ISP blocks roblox.com. Do not use it to change your "
            "account country/region or bypass age verification.",
        ).pack(fill="x", pady=(0, 6))
        self.label(
            "Vietnam tip: with this route ON, leave your system VPN OFF and log in through RAM "
            "('Roblox Web login') instead of Chrome. Toggling a system VPN between login and checks "
            "changes your exit IP — that flip-flop is what causes most false \"Session Expired\" errors. "
            "One stable network context per cookie is the fix.",
            True,
        ).pack(fill="x", pady=(0, 6))
        self.sg_route_var = tk.BooleanVar(value=bool(settings.get("sg_route_enabled", False)))
        ttk.Checkbutton(
            form,
            text="Route Roblox Web login and API checks through my Singapore proxy",
            variable=self.sg_route_var,
        ).pack(anchor="w", pady=(2, 4))
        self.label("Route mode").pack(fill="x")
        self.sg_mode_var = tk.StringVar(
            value=SG_MODE_LABELS.get(
                settings.get("sg_route_mode", "custom"), SG_MODE_LABELS["custom"]),
        )
        self.sg_mode_box = ttk.Combobox(
            form, textvariable=self.sg_mode_var, state="readonly",
            values=tuple(SG_MODE_LABELS.values()), width=44,
        )
        self.sg_mode_box.pack(anchor="w", pady=(3, 6))
        self.sg_mode_box.bind("<<ComboboxSelected>>", self._sync_sg_mode_controls)
        self.label("Singapore proxy URL (http://host:port or socks5://user:pass@host:port)").pack(fill="x")
        self.sg_proxy_var = tk.StringVar(value=settings.get("sg_proxy_url", ""))
        self.sg_proxy_entry = self.entry(self.sg_proxy_var, show="•")
        self.sg_proxy_entry.pack(fill="x", pady=(3, 4))
        self.label(
            "RAM has no Singapore server of its own: paste YOUR proxy/VPS in Singapore. "
            "When ON, the WebView2 login window and every API check/launch ticket go "
            "through it; the Roblox game client itself still connects directly. "
            "The proxy password is stored only in settings.json on this PC — never "
            "share it, and only use a proxy you trust.",
            True,
        ).pack(fill="x", pady=(0, 4))
        self.label(
            "Shared or datacenter proxy exits can link every account that uses them. Prefer a stable Singapore exit you control (your own VPS or a reputable VPN server) and never toggle it mid-session.",
            True,
        ).pack(fill="x", pady=(0, 4))
        route_row = tk.Frame(form, bg=self.colors["bg"])
        route_row.pack(fill="x", pady=(0, 4))
        self.sg_test_btn = self.button(
            route_row, "Test route", self._test_sg_route, "ghost", True)
        self.sg_test_btn.pack(side="left")
        self.sg_test_var = tk.StringVar(value="")
        self.sg_test_label = tk.Label(
            route_row, textvariable=self.sg_test_var, bg=self.colors["bg"],
            fg=self.colors["muted"], justify="left", anchor="w",
            font=("Segoe UI", 8),
        )
        self.sg_test_label._ram_i18n_skip = True  # exit IP/country are raw data
        self.sg_test_label.pack(side="left", fill="x", expand=True, padx=(8, 0))
        self._sg_test_busy = False
        self._sync_sg_mode_controls()

        self._section("Advanced")
        self.multi_var = tk.BooleanVar(value=bool(settings.get("multi_instance", False)))
        ttk.Checkbutton(
            form, text="Enable multi-instance (hold ROBLOX_singletonMutex while app is open)",
            variable=self.multi_var,
        ).pack(anchor="w")
        self.label(
            "Risk warning: Roblox may terminate any account launched while multi-instance is enabled. Leave OFF for accounts you care about.",
            True,
        ).pack(fill="x", pady=(0, 2))
        self.fix773_var = tk.BooleanVar(value=bool(settings.get("apply_773_fix", False)))
        ttk.Checkbutton(
            form, text="Apply RAM 773 fix (exclusive lock on RobloxCookies.dat)",
            variable=self.fix773_var,
        ).pack(anchor="w")
        self.label(
            "773 fix holds an exclusive lock on RobloxCookies.dat without changing its contents. Off by default; enable only if multi-launch fails with error 773.",
            True,
        ).pack(fill="x", pady=(2, 6))
        self.button(form, "Apply safe settings", self._apply_safe_settings, "success", True).pack(anchor="w", pady=(0, 2))
        self.label(
            "One click turns OFF multi-instance, anti-AFK, input mirroring and the 773 fix, and resets CPU priority to normal. Your Singapore route is left unchanged — Vietnam still needs a stable non-Vietnam exit.",
            True,
        ).pack(fill="x", pady=(2, 6))
        self.startup_var = tk.BooleanVar(value=bool(settings.get("check_on_startup", False)))
        ttk.Checkbutton(
            form, text="Check saved cookies on startup (can increase Roblox rate-limit usage)",
            variable=self.startup_var,
        ).pack(anchor="w")
        self.sidebar_var = tk.BooleanVar(value=bool(settings.get("sidebar_visible", True)))
        ttk.Checkbutton(form, text="Show account details panel", variable=self.sidebar_var).pack(anchor="w")

        footer = self.footer
        self.button(footer, "Open data folder", app.open_data_folder, "ghost", True).pack(side="left")
        self.button(footer, "Cancel", self.close, "secondary", True).pack(side="right", padx=(6, 0))
        self.button(footer, "Save settings", self._save, "success", True).pack(side="right")
        self.localize()

    def _section(self, text: str) -> None:
        tk.Frame(self.body, bg=self.colors["border"], height=1).pack(fill="x", pady=(8, 8))
        self.label(text).pack(fill="x", pady=(0, 5))

    def _png_row(self, label: str, variable: tk.StringVar) -> None:
        self.label(label).pack(fill="x")
        row = tk.Frame(self.body, bg=self.colors["bg"])
        row.pack(fill="x", pady=(3, 9))
        ttk.Entry(row, textvariable=variable).pack(side="left", fill="x", expand=True)
        self.button(row, "Browse", lambda: self._browse_png(variable), "panel", True).pack(side="left", padx=(6, 0))

    def _reload_themes(self) -> None:
        warnings = self.app.reload_custom_themes()
        values = tuple(self.app.theme.available_themes())
        self.theme_box.configure(values=values)
        if self.theme_var.get() not in values:
            self.theme_var.set("midnight")
        for warning in warnings:
            self.app.log(warning, "warning")

    def _browse(self) -> None:
        path = filedialog.askopenfilename(
            parent=self, title="Choose RobloxPlayerBeta.exe",
            filetypes=(("Roblox client", "RobloxPlayerBeta.exe"), ("Executable", "*.exe")),
        )
        if path:
            self.exe_var.set(path)

    def _browse_png(self, variable: tk.StringVar) -> None:
        path = filedialog.askopenfilename(
            parent=self, title="Choose a PNG image",
            filetypes=(("PNG image", "*.png"),),
        )
        if not path:
            return
        try:
            variable.set(self.app.import_png_asset(path))
        except ValueError as exc:
            messagebox.showerror("Invalid PNG", safe_exception(exc), parent=self)

    def _detect(self) -> None:
        exe = find_roblox_exe("")
        if exe:
            self.exe_var.set(exe)
        else:
            messagebox.showinfo(
                "Roblox not found",
                "Run Roblox once or choose its version folder manually.",
                parent=self,
            )

    def _sync_sg_mode_controls(self, _event=None) -> None:
        mode = SG_MODE_VALUES.get(self.sg_mode_var.get(), "custom")
        try:
            self.sg_proxy_entry.configure(
                state="disabled" if mode == "auto" else "normal")
        except tk.TclError:
            pass

    def _test_sg_route(self) -> None:
        if self._sg_test_busy:
            return
        if SG_MODE_VALUES.get(self.sg_mode_var.get(), "custom") == "auto":
            ensure = getattr(self.app, "ensure_sg_route_async", None)
            if ensure is None:
                self.sg_test_var.set(safe_exception(
                    RuntimeError("Auto route is unavailable in this app build.")))
                self.sg_test_label.configure(fg=self.colors["red"])
                return
            self._sg_test_busy = True
            self.sg_test_btn.configure(state="disabled")
            self.sg_test_var.set(self.tr("Finding the fastest Singapore proxy..."))
            self.sg_test_label.configure(fg=self.colors["muted"])
            # force=True: "luôn cập nhật" — bỏ qua cache, dò mới ngay bây giờ.
            ensure(self._show_sg_route_test, force=True)
            return
        try:
            proxy_url = parse_proxy_url(self.sg_proxy_var.get()).url
        except ProxyConfigError as exc:
            self.sg_test_var.set(safe_exception(exc))
            self.sg_test_label.configure(fg=self.colors["red"])
            return
        self._sg_test_busy = True
        self.sg_test_btn.configure(state="disabled")
        self.sg_test_var.set(self.tr("Testing Singapore route..."))
        self.sg_test_label.configure(fg=self.colors["muted"])

        def worker() -> None:
            try:
                result = test_proxy_route(proxy_url)
            except Exception as exc:  # noqa: BLE001 - reported in the dialog
                self.post(self._show_sg_route_test, False, safe_exception(exc))
                return
            self.post(self._show_sg_route_test, bool(result.ok), result.message)

        threading.Thread(target=worker, name="ram-sg-route-test", daemon=True).start()

    def _show_sg_route_test(self, ok: bool, message: str) -> None:
        self._sg_test_busy = False
        try:
            if self.exists():
                self.sg_test_btn.configure(state="normal")
                self.sg_test_var.set(message)
                self.sg_test_label.configure(
                    fg=self.colors["green" if ok else "red"])
        except tk.TclError:
            pass
        if ok:
            self.app.log(message, "success")
        else:
            self.app.log(message, "warning")

    def _apply_safe_settings(self) -> None:
        if self.app.apply_safe_configuration():
            self.multi_var.set(bool(self.app.settings.get("multi_instance", False)))
            self.fix773_var.set(bool(self.app.settings.get("apply_773_fix", False)))

    def _save(self) -> None:
        try:
            delay = float(self.delay_var.get())
            if not 0 <= delay <= 60:
                raise ValueError
            font_size = clean_font_size(self.font_size_var.get())
            if not 7 <= float(self.font_size_var.get()) <= 20:
                raise ValueError
            padding = clean_button_padding(self.button_padding_var.get())
            if not 1 <= float(self.button_padding_var.get()) <= 16:
                raise ValueError
            speed = clean_animation_speed(self.animation_speed_var.get())
            if not 0.25 <= float(self.animation_speed_var.get()) <= 3.0:
                raise ValueError
        except (TypeError, ValueError):
            messagebox.showerror(
                "Invalid settings",
                "Check delay, font size, button padding and animation speed ranges.",
                parent=self,
            )
            return
        custom = self.exe_var.get().strip()
        if custom and not normalize_roblox_exe(custom):
            messagebox.showerror(
                "Invalid Roblox path",
                "Choose RobloxPlayerBeta.exe or a valid install/version folder.",
                parent=self,
            )
            return
        mode = MODE_VALUES.get(self.mode_var.get(), self.mode_var.get())
        refresh = REFRESH_MODES.get(self.refresh_var.get(), self.refresh_var.get())
        if mode not in MODE_LABELS or refresh not in REFRESH_LABELS:
            messagebox.showerror(
                "Invalid settings", "Choose a launch method and refresh policy from the list.", parent=self,
            )
            return
        sg_proxy_raw = self.sg_proxy_var.get().strip()
        sg_proxy_url = ""
        if sg_proxy_raw:
            try:
                sg_proxy_url = parse_proxy_url(sg_proxy_raw).url
            except ProxyConfigError as exc:
                messagebox.showerror(
                    "Invalid proxy URL", safe_exception(exc), parent=self,
                )
                return
        sg_mode = SG_MODE_VALUES.get(self.sg_mode_var.get(), "custom")
        if sg_mode not in SG_MODE_LABELS:
            messagebox.showerror(
                "Invalid settings", "Choose a network route mode from the list.",
                parent=self,
            )
            return
        if self.sg_route_var.get() and sg_mode == "custom" and not sg_proxy_url:
            messagebox.showerror(
                "Invalid settings",
                "Enter your Singapore proxy URL first, or turn the route off.",
                parent=self,
            )
            return
        theme = self.theme_var.get()
        if theme not in self.app.theme.available_themes():
            messagebox.showerror("Invalid settings", "Choose a theme from the list.", parent=self)
            return
        accent = clean_color(self.accent_var.get(), "")
        if self.accent_var.get().strip() and not accent:
            messagebox.showerror("Invalid settings", "Accent color must use #RRGGBB.", parent=self)
            return
        for key, variable in (("logo_png", self.logo_var), ("header_png", self.header_var)):
            value = variable.get().strip()
            if value and resolve_png(value, self.app.assets_dir) is None:
                messagebox.showerror(
                    "Invalid PNG", "Import the PNG with Browse before saving; arbitrary paths are not allowed.", parent=self,
                )
                return
        if self.app.launch_ids and self.app.settings.get("multi_instance", False) and not self.multi_var.get():
            messagebox.showerror(
                "Launch is running",
                "Cancel and wait for the launch queue to stop before disabling multi-instance.",
                parent=self,
            )
            return
        new_settings = dict(self.app.settings)
        new_settings.update({
            "roblox_exe": normalize_roblox_exe(custom) if custom else "",
            "launch_delay": delay,
            "launch_mode": mode,
            "auto_refresh": refresh,
            "multi_instance": self.multi_var.get(),
            "apply_773_fix": self.fix773_var.get(),
            "check_on_startup": self.startup_var.get(),
            "session_maintenance": self.maintenance_var.get(),
            "sg_route_enabled": bool(
                self.sg_route_var.get() and (sg_mode == "auto" or sg_proxy_url)),
            "sg_proxy_url": sg_proxy_url,
            "sg_route_mode": sg_mode,
            "webhook": self.webhook_var.get().strip()[:512],
            "webhook_enabled": self.webhook_enabled_var.get(),
            "sidebar_visible": self.sidebar_var.get(),
            "animations": self.animations_var.get(),
            "theme": theme,
            "language": language_code(self.language_var.get()),
            "font_family": clean_font_family(self.font_family_var.get()),
            "font_size": font_size,
            "button_style": clean_button_style(self.button_style_var.get()),
            "button_padding": padding,
            "animation_speed": speed,
            "accent_color": accent,
            "logo_png": self.logo_var.get().strip(),
            "header_png": self.header_var.get().strip(),
        })
        if self.app.save_settings(new_settings):
            self.app.apply_settings()
            self.close()
