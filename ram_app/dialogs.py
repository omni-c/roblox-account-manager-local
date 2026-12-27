# Dialog/worker boundaries intentionally contain and sanitize unexpected failures.
# ruff: noqa: BLE001
from __future__ import annotations

import threading
import tkinter as tk
from datetime import datetime
from tkinter import messagebox, ttk

from .core import (
    CookieError,
    ValidationResult,
    normalize_cookie,
    redact_text,
    safe_exception,
    validate_latest_cookie,
    validation_covers_cookie,
    validation_rejects_cookie,
)
from .network_route import redact_proxy_url
from .widgets import Dialog

REFRESH_LABELS = {
    "ask": "ask — ask before current-session refresh",
    "always": "always — automatically renew current session",
    "never": "never — require Web login",
}
REFRESH_MODES = {label: mode for mode, label in REFRESH_LABELS.items()}
_ROUTE_SPIN_FRAMES = ("⠋", "⠙", "⠹", "⠸", "⠼", "⠴", "⠦", "⠧", "⠇", "⠏")


def _validation_text(result: ValidationResult, translate=None) -> tuple[str, str]:
    tr = translate or (lambda text, **values: text)
    effective_cookie = result.rotated_cookie or result.validated_cookie
    if validation_covers_cookie(result, effective_cookie) and result.user:
        return (
            tr("Valid: {name} (ID {user_id})", name=result.user.get("name"),
               user_id=result.user.get("id")),
            "green",
        )
    if result.ok:
        return tr("Cookie rotated; the replacement still needs validation."), "amber"
    if result.status == "expired":
        return tr("Expired: User is not authenticated. Use Web login to sign in again."), "red"
    return result.error or tr("Could not verify the cookie because of network/rate-limiting."), "amber"


class AddAccountDialog(Dialog):
    def __init__(self, app, mode: str = "add", account: dict | None = None):
        self.mode = mode
        self.account = account
        self.closed = False
        self.busy = False
        self.validated_cookie = ""
        self.validated_user = None
        self.validated_rotated = ""
        self.validated_credential = ""
        title = "Add account" if mode == "add" else "Relink account"
        super().__init__(app, title, 540, 400, scroll=True)
        self.header(title, "The cookie is checked with Roblox before saving and encrypted with DPAPI on Windows.")

        self.label("Alias / display label (optional)").pack(fill="x")
        self.alias_var = tk.StringVar(value=(account or {}).get("label", ""))
        self.alias_entry = self.entry(self.alias_var)
        self.alias_entry.pack(fill="x", pady=(3, 8))

        self.label(".ROBLOSECURITY cookie value").pack(fill="x")
        self.cookie_text = tk.Text(
            self.body, height=4, wrap="word", relief="flat",
            bg=self.colors["input"], fg=self.colors["text"],
            insertbackground=self.colors["text"], highlightthickness=1,
            highlightbackground=self.colors["border"], font=("Consolas", 8),
        )
        self.cookie_text.pack(fill="x", pady=(3, 6))
        self.cookie_text.bind("<KeyRelease>", self._on_cookie_changed)
        self.cookie_text.bind("<<Paste>>", self._on_cookie_changed)

        self.label("A cookie is like a password. Never share it or paste it into chat/logs. Web login can read it for you.", True).pack(fill="x")
        self.result_var = tk.StringVar(value="")
        self.result_label = tk.Label(
            self.body, textvariable=self.result_var, bg=self.colors["bg"],
            fg=self.colors["muted"], justify="left", font=("Segoe UI", 9),
        )
        self.result_label._ram_i18n_skip = True  # raw errors/account data stay verbatim
        self.track_wrap(self.result_label).pack(fill="x", pady=8)

        footer = self.footer
        self.web_btn = self.button(footer, "Web login", self._open_web, "panel", True)
        self.web_btn.pack(side="left")
        self.cancel_btn = self.button(footer, "Cancel", self.close, "ghost", True)
        self.cancel_btn.pack(side="right", padx=(6, 0))
        self.save_btn = self.button(footer, "Save account", self._save, "success", True)
        self.save_btn.pack(side="right", padx=(6, 0))
        self.check_btn = self.button(footer, "Check cookie", self._check, "secondary", True)
        self.check_btn.pack(side="right")
        self.localize()

    def _on_cookie_changed(self, _event=None) -> None:
        self.validated_cookie = ""
        self.validated_user = None
        self.validated_rotated = ""
        self.validated_credential = ""

    def _raw_cookie(self) -> str:
        return self.cookie_text.get("1.0", "end").strip()

    def _current_normalized(self) -> str:
        return normalize_cookie(self._raw_cookie())

    def _set_result(self, text: str, color: str = "muted") -> None:
        self.result_var.set(text)
        self.result_label.configure(fg=self.colors.get(color, self.colors["muted"]))
        self.localize()

    def _set_busy(self, busy: bool, message: str = "") -> None:
        self.busy = busy
        for button in (self.save_btn, self.check_btn, self.web_btn):
            button.configure(state="disabled" if busy else "normal")
        if message:
            self._set_result(self.tr(message), "muted")

    def _check(self, save_after: bool = False) -> None:
        if self.busy:
            return
        try:
            cookie = self._current_normalized()
        except CookieError as exc:
            self._set_result(str(exc), "amber")
            return
        self._set_busy(True, "Checking cookie with Roblox...")
        self.app.validate_async(cookie, lambda result: self._on_validation(cookie, result, save_after))

    def _on_validation(self, cookie: str, result: ValidationResult, save_after: bool) -> None:
        if self.closed or not self.exists():
            return
        self._set_busy(False)
        try:
            if self._current_normalized() != cookie:
                self._set_result(self.tr("The cookie changed; please check it again."), "amber")
                return
        except CookieError:
            return
        if result.ok:
            self.validated_cookie = cookie
            self.validated_user = result.user
            self.validated_rotated = result.rotated_cookie or ""
            self.validated_credential = result.validated_cookie or ""
        else:
            self.validated_cookie = ""
            self.validated_user = None
            self.validated_rotated = ""
            self.validated_credential = ""
        if save_after:
            self._save_with_result(cookie, result)
        else:
            text, color = _validation_text(result, self.tr)
            self._set_result(text, color)

    def _save(self) -> None:
        if self.busy:
            return
        try:
            cookie = self._current_normalized()
        except CookieError as exc:
            self._set_result(str(exc), "amber")
            return
        if cookie == self.validated_cookie and self.validated_user:
            result = ValidationResult(
                "valid", 200, self.validated_user,
                rotated_cookie=self.validated_rotated or None,
                validated_cookie=self.validated_credential or None,
            )
            self._save_with_result(cookie, result)
        else:
            self._check(save_after=True)

    def _save_with_result(self, cookie: str, result: ValidationResult) -> None:
        effective_cookie = result.rotated_cookie or cookie
        validated = validation_covers_cookie(result, effective_cookie)
        if (result.status == "expired"
                or (not validated and validation_rejects_cookie(result, effective_cookie))):
            if result.status == "expired":
                text, color = _validation_text(result, self.tr)
            else:
                text, color = self.tr("Roblox rejected/invalidated this cookie; it will not be saved."), "red"
            self._set_result(text, color)
            return
        user = result.user if validated else None
        if not validated:
            save = messagebox.askyesno(
                "Save unverified account?",
                f"{result.error or 'Cookie rotated or could not be validated; the newest cookie is not confirmed.'}\n\n"
                "This may be a network/429 error or a recent rotation, not a dead cookie. "
                "Save temporarily with Not checked status?",
                default=messagebox.NO, parent=self,
            )
            if not save:
                self._set_result(self.tr("Cancelled; the cookie was not saved."), "muted")
                return
        outcome = self.app.save_account_from_dialog(
            self.mode, self.account, effective_cookie, user, self.alias_var.get(),
            duplicate_policy="ask", check_attempted=True,
        )
        if outcome in ("added", "updated"):
            self.close()
        elif outcome == "duplicate":
            self._set_result(self.tr("This account already exists; no duplicate was created."), "amber")
        elif outcome == "error":
            self._set_result(self.tr("Could not save the file. See Activity for details."), "red")

    def _open_web(self) -> None:
        mode, account = self.mode, self.account
        self.close()
        self.app.open_web_login(mode, account)

    def close(self) -> None:
        self.closed = True
        super().close()


class WebLoginDialog(Dialog):
    def __init__(self, app, mode: str = "add", account: dict | None = None,
                 auto_open: bool = False):
        self.mode = mode
        self.account = account
        self.closed = False
        self.owns_browser = False
        self.busy = False
        self._auto_open_job = None
        self._poll_job = None
        super().__init__(app, "Roblox Web login", 540, 440, scroll=True)
        self.header(
            "Sign in with Roblox",
            "An isolated WebView2 window opens Roblox. After login/2FA, the app reads .ROBLOSECURITY and removes the temporary profile.",
        )
        info = (
            "• Sign in only to your own account.\n"
            "• Do not click Log out before the app reads the cookie.\n"
            "• Microsoft Edge WebView2 Runtime and .NET Framework 4.7.2+ are required.\n"
            "• The cookie is exchanged with DPAPI, never through command line/logs."
        )
        if app.settings.get("sg_route_enabled") and app.settings.get("sg_proxy_url"):
            info += (
                "\n• Network route: Singapore proxy "
                f"({redact_proxy_url(app.settings.get('sg_proxy_url', ''))}) "
                "for this WebView window and API checks."
            )
        if app.settings.get("sg_route_enabled"):
            info += (
                "\n• Only use the Singapore route if you are in Vietnam and "
                "Roblox blocks your IP address; it is not for switching your "
                "account country/region or bypassing age verification."
            )
        self.label(info, True).pack(fill="x", pady=6)
        self.label("Alias / display label (optional)").pack(fill="x", pady=(8, 0))
        self.alias_var = tk.StringVar(value=(account or {}).get("label", ""))
        self.entry(self.alias_var).pack(fill="x", pady=(3, 8))
        self._discovery_poll_job = None
        self._route_open_fallback_job = None
        self._sg_stalled_refreshed = False
        self._browser_started_without_proxy = False
        self.result_var = tk.StringVar(value=self.tr("The login window has not been opened."))
        self.result_label = tk.Label(
            self.body, textvariable=self.result_var, bg=self.colors["bg"],
            fg=self.colors["muted"], justify="left", font=("Segoe UI", 9),
        )
        self.result_label._ram_i18n_skip = True  # raw errors/account data stay verbatim
        self.track_wrap(self.result_label).pack(fill="x", pady=10)
        # Live Singapore-route status, always visible under the WebView2
        # login controls and refreshed while this dialog is open.
        self.route_var = tk.StringVar(value="")
        self.route_label = tk.Label(
            self.body, textvariable=self.route_var, bg=self.colors["bg"],
            fg=self.colors["muted"], justify="left", anchor="w",
            font=("Segoe UI", 8),
        )
        self.route_label._ram_i18n_skip = True  # values (IP/ms/time) are raw data
        self.track_wrap(self.route_label).pack(fill="x", pady=(0, 10))
        self._refresh_route_status()
        footer = self.footer
        self.manual_btn = self.button(footer, "Use cookie manually", self._manual, "ghost", True)
        self.manual_btn.pack(side="left")
        self.direct_btn = self.button(
            footer, "Open without SG route", self._open_without_route, "ghost", True)
        self.direct_btn.pack(side="left", padx=(6, 0))
        self.direct_btn.configure(state="disabled")
        self.cancel_btn = self.button(footer, "Cancel", self.close, "secondary", True)
        self.cancel_btn.pack(side="right", padx=(6, 0))
        self.open_btn = self.button(footer, "Open secure Roblox login", self._open, "primary", True)
        self.open_btn.pack(side="right")
        self.localize()
        if auto_open:
            # The explicit Re-login click is consent to open the isolated browser.
            # Defer until the dialog is registered; never auto-start on app launch.
            self._auto_open_job = self.app.after(0, self._auto_open)

    def _auto_open(self) -> None:
        self._auto_open_job = None
        self._open()

    def _set_result(self, text: str, color: str = "muted") -> None:
        self.result_var.set(text)
        self.result_label.configure(fg=self.colors.get(color, self.colors["muted"]))
        self.localize()

    def _with_route_spinner(self, text: str) -> str:
        """Thêm khung spinner quay vào dòng trạng thái đang dò proxy, tôn
        trọng cài đặt tắt animation của người dùng."""
        settings = getattr(self.app, "settings", None) or {}
        try:
            animations_on = bool(settings.get("animations", True))
        except AttributeError:
            animations_on = True
        if not animations_on:
            return text
        index = int(getattr(self, "_route_spin_index", 0)) + 1
        self._route_spin_index = index
        frame = _ROUTE_SPIN_FRAMES[index % len(_ROUTE_SPIN_FRAMES)]
        return f"{frame} {text}"

    def _browser_page_state(self) -> str:
        if not getattr(self, "owns_browser", False):
            return ""
        getter = getattr(self.app, "webview_page_state", None)
        if not callable(getter):
            return ""
        try:
            return str(getter() or "")
        except Exception:
            return ""

    def _refresh_route_status(self) -> None:
        """Cập nhật dòng trạng thái route Singapore ngay dưới hộp login."""
        getter = getattr(self.app, "sg_route_status", None)
        if not callable(getter):
            return
        try:
            status = getter()
        except Exception:
            return
        # Trạng thái trang thật thắng spinner dò proxy: discovery nền chạy
        # hàng chục giây (và có thể lặp lại) không được che mất việc trang
        # đã tải xong — hay việc nó kẹt hẳn và cần cứu.
        page_state = self._browser_page_state()
        if page_state != "stalled":
            self._sg_stalled_refreshed = False
        if (self.owns_browser and page_state in ("loading", "stalled")
                and int(status.get("fail_streak", 0) or 0) >= 1
                and not status.get("fallback")):
            # Trang đang tải/kẹt mà bridge liên tục hỏng: khởi động fallback
            # ngay (đã có throttle/active guard bên trong) thay vì chờ
            # watchdog hết lượt tải lại mới bắt đầu tìm pool.
            begin_fallback = getattr(self.app, "_begin_sg_custom_fallback", None)
            if callable(begin_fallback):
                try:
                    begin_fallback()
                except Exception:  # noqa: S110 - làm mới nền là best-effort
                    pass
        if page_state == "loaded":
            text = self.tr(
                "Roblox page loaded. Sign in and finish 2FA in the "
                "WebView2 window.")
            color = "green"
        elif page_state == "stalled":
            text = self.tr(
                "The page seems stuck and is reloading automatically...")
            color = "amber"
            if not self._sg_stalled_refreshed:
                # Trang kẹt hẳn: validate lại pool cache trước (nhanh, vài
                # giây) thay vì dò toàn bộ; pool chết thật thì discovery
                # toàn bộ tự chạy ở nền qua tick có backoff.
                self._sg_stalled_refreshed = True
                ensure = getattr(self.app, "ensure_sg_route_async", None)
                if callable(ensure):
                    try:
                        ensure()
                    except Exception:  # noqa: S110 - làm mới nền là best-effort
                        pass
                # Custom mode: ensure ở trên là no-op theo mode — trang kẹt
                # nghĩa là proxy custom đang chết, khởi động tìm pool dự
                # phòng tự động ngay thay vì chờ mỗi streak của bridge.
                begin_fallback = getattr(
                    self.app, "_begin_sg_custom_fallback", None)
                if callable(begin_fallback):
                    try:
                        begin_fallback()
                    except Exception:  # noqa: S110 - làm mới nền là best-effort
                        pass
        elif status.get("fallback"):
            text = self._with_route_spinner(
                self.tr(
                    "Your custom proxy is unreachable — using the automatic "
                    "Singapore pool for this login instead..."))
            color = "amber"
        elif page_state == "loading" and self.owns_browser and status.get("enabled"):
            # Trang đang tải thật qua route: đừng hiện "đang đo tốc độ" của
            # discovery nền nữa — người dùng tưởng web chưa chạy.
            text = self._with_route_spinner(
                self.tr("Roblox is loading through the Singapore route..."))
            color = "amber"
        elif not status.get("enabled"):
            text = self.tr(
                "Singapore route is OFF. Only turn it on if you are in "
                "Vietnam and Roblox blocks your IP.")
            color = "muted"
        elif status.get("state") == "searching":
            stage = str(status.get("detail_stage") or "")
            count = int(status.get("detail_count", 0) or 0)
            stage_texts = {
                "lists": "Loading public proxy lists...",
                "probing": "Probing {n} proxy candidates...",
                "geo": "{n} proxies alive. Checking Singapore exits...",
                "measuring": "{n} Singapore candidates. Measuring roblox.com speed...",
                "verifying": "Verifying the fastest Singapore exits...",
            }
            template = stage_texts.get(stage)
            text = (self.tr(template, n=count) if template
                    else self.tr("Searching for a Singapore proxy..."))
            text = self._with_route_spinner(text)
            color = "amber"
        elif status.get("state") == "ready" and status.get("proxy_url"):
            updated = float(status.get("updated_at", 0) or 0)
            when = (datetime.fromtimestamp(updated).strftime("%H:%M:%S")
                    if updated > 0 else "--:--:--")
            text = self.tr(
                "Network route: Singapore proxy via {proxy} — exit {ip} "
                "({country}), {ms} ms, updated {time}",
                proxy=redact_proxy_url(status.get("proxy_url", "")),
                ip=status.get("exit_ip") or "?",
                country=status.get("country_code") or "SG",
                ms=int(status.get("latency_ms", 0) or 0),
                time=when,
            )
            color = "green"
            if page_state == "loading":
                text += " " + self.tr(
                    "Roblox is loading through the Singapore route...")
        elif status.get("state") == "error":
            text = self.tr(
                "Singapore route error. Open Settings, then Test route.")
            color = "red"
        else:
            text = self._with_route_spinner(self.tr("Searching for a Singapore proxy..."))
            color = "amber"
        if self.route_var.get() != text:
            self.route_var.set(text)
            try:
                self.route_label.configure(fg=self.colors.get(color, self.colors["muted"]))
            except tk.TclError:
                pass
        direct_btn = getattr(self, "direct_btn", None)
        if direct_btn is not None:
            try:
                direct_btn.configure(
                    state="normal" if (self.busy and not self.owns_browser) else "disabled")
            except tk.TclError:
                pass
    def _schedule_route_refresh(self) -> None:
        """Lặp refresh dòng route trong lúc chờ dò/validate proxy."""
        if getattr(self, "_discovery_poll_job", None) is not None:
            return
        self._discovery_poll_job = self.app.after(120, self._route_refresh_tick)

    def _route_refresh_tick(self) -> None:
        self._discovery_poll_job = None
        if self.closed or not self.exists():
            return
        self._refresh_route_status()
        if self.busy and not self.owns_browser:
            self._schedule_route_refresh()

    def _cancel_route_refresh(self) -> None:
        job = getattr(self, "_discovery_poll_job", None)
        if job is not None:
            try:
                self.app.after_cancel(job)
            except tk.TclError:
                pass
            self._discovery_poll_job = None

    def _open(self) -> None:
        if self.busy:
            return
        needs = getattr(self.app, "sg_route_needs_discovery", None)
        ensure = getattr(self.app, "ensure_sg_route_async", None)
        if callable(needs) and callable(ensure) and needs():
            # Auto mode chưa có proxy đủ mới: dò đường nhanh nhất trước khi
            # mở WebView, trạng thái hiển thị ngay dưới hộp này.
            self.busy = True
            self.open_btn.configure(state="disabled")
            self._set_result(self.tr("Finding the fastest Singapore proxy..."), "muted")
            ensure(self._open_after_route)
            self._cancel_route_open_fallback()
            # Validate cache/dò đầy đủ có thể mất hàng chục giây: quá 5 giây
            # thì mở WebView2 ngay bằng pool hiện tại — bridge đua pool,
            # watchdog tải lại trang lỗi, discovery nền vẫn bổ sung pool
            # tại chỗ. Người dùng không phải nhìn spinner chờ cả vòng dò.
            self._route_open_fallback_job = self.app.after(
                5000, self._open_browser_after_wait)
            self._refresh_route_status()
            self._schedule_route_refresh()
            return
        self._open_browser()

    def _cancel_route_open_fallback(self) -> None:
        job = getattr(self, "_route_open_fallback_job", None)
        self._route_open_fallback_job = None
        if job is not None:
            try:
                self.app.after_cancel(job)
            except tk.TclError:
                pass

    def _open_without_route(self) -> None:
        """Người dùng chủ động chọn mở thẳng khi SG route dò quá lâu: cửa sổ
        đi đường trực tiếp (helper nhận proxy muộn sẽ khởi động lại một lần
        khi route sẵn sàng — logic cũ trong _open_after_route)."""
        if self.closed or not self.exists() or self.owns_browser:
            return
        self._cancel_route_open_fallback()
        self._cancel_route_refresh()
        self.busy = False
        self._open_browser()

    def _open_browser_after_wait(self) -> None:
        """Hết 5 giây chờ validate mà discovery chưa xong: mở WebView2 ngay
        bằng pool bridge hiện có; callback sau đó chỉ làm tươi trạng thái."""
        self._route_open_fallback_job = None
        if self.closed or not self.exists() or self.owns_browser:
            return
        needs = getattr(self.app, "sg_route_needs_discovery", None)
        if callable(needs) and needs() and not getattr(
                self.app.browser, "proxy_url", ""):
            # Chưa có bridge/proxy nào cả: mở cửa sổ bây giờ sẽ đi thẳng ra
            # mạng (bị chặn) và helper không nhận proxy muộn được vì env
            # chốt lúc spawn. Chờ callback route xong rồi mở bằng bridge thật.
            self._route_open_fallback_job = self.app.after(
                5000, self._open_browser_after_wait)
            return
        self.busy = False
        self._open_browser()

    def _open_after_route(self, ok: bool, message: str) -> None:
        if self.closed or not self.exists():
            return
        self._cancel_route_open_fallback()
        self._cancel_route_refresh()
        if self.owns_browser:
            if ok and getattr(self, "_browser_started_without_proxy", False) \
                    and getattr(self.app.browser, "proxy_url", ""):
                # Cửa sổ đã mở đi đường thẳng khi chưa có proxy (fallback):
                # helper không tự nhận proxy muộn được nên khởi động lại
                # một lần bằng bridge hiện tại.
                self._browser_started_without_proxy = False
                try:
                    self.app.browser.cancel()
                except Exception:  # noqa: S110 - khởi động lại là best-effort
                    pass
                self.owns_browser = False
                self.busy = False
                self._open_browser()
                return
            # Fallback đã mở cửa sổ bằng pool cũ: không mở thêm cửa sổ nữa,
            # chỉ làm tươi dòng trạng thái route.
            self._refresh_route_status()
            return
        self.busy = False
        self.open_btn.configure(state="normal")
        self._refresh_route_status()
        if ok:
            self._open_browser()
        else:
            self._set_result(
                message or self.tr("Web login did not return a cookie."), "red")

    def _open_browser(self) -> None:
        if self.busy:
            return
        try:
            self._browser_started_without_proxy = not bool(
                getattr(self.app.browser, "proxy_url", ""))
            self.app.browser.start()
            self.owns_browser = True
            self.busy = True
            self.open_btn.configure(state="disabled")
            self._set_result(self.tr("Opening WebView2... Complete login and 2FA in the new window."), "muted")
            self._refresh_route_status()
            self._poll_job = self.app.after(100, self._poll)
        except Exception as exc:
            self._set_result(safe_exception(exc), "red")

    def _poll(self) -> None:
        self._poll_job = None
        if self.closed or not self.exists() or not self.owns_browser:
            return
        self._refresh_route_status()
        result = self.app.browser.poll()
        if result is None:
            # Local result-file polling only; Roblox validation keeps its own backoff.
            self._poll_job = self.app.after(250, self._poll)
            return
        self.owns_browser = False
        self.busy = False
        self.open_btn.configure(state="normal")
        if result.get("ok") and result.get("cookie"):
            cookie = result["cookie"]
            self._set_result(self.tr("Cookie captured. Checking it with Roblox..."), "muted")
            self.app.validate_async(cookie, lambda validation: self._on_validated(cookie, validation))
        else:
            color = "muted" if result.get("cancelled") else "red"
            self._set_result(result.get("error") or self.tr("Web login did not return a cookie."), color)

    def _on_validated(self, cookie: str, result: ValidationResult) -> None:
        if self.closed or not self.exists():
            return
        if result.status == "expired":
            text, color = _validation_text(result, self.tr)
            self._set_result(text, color)
            return
        effective_cookie = result.rotated_cookie or cookie
        validated = validation_covers_cookie(result, effective_cookie)
        user = result.user if validated else None
        if not validated:
            self._set_result(
                redact_text(
                    result.error or "Cookie rotated; the newest replacement is not validated.",
                    300,
                ) + "\n" + self.tr("The cookie was NOT saved. Reopen Web login to try again."),
                "red",
            )
            return
        outcome = self.app.save_account_from_dialog(
            self.mode, self.account, effective_cookie, user, self.alias_var.get(),
            duplicate_policy="ask", check_attempted=True,
        )
        if outcome in ("added", "updated"):
            self.close()
        else:
            self._set_result(self.tr("The account was not saved. See Activity for details."), "red")

    def _manual(self) -> None:
        mode, account = self.mode, self.account
        self.close()
        self.app.open_add_dialog(mode, account)

    def close(self) -> None:
        self.closed = True
        # Tk after callbacks retain the dialog and its StringVars. Cancel them
        # explicitly so teardown cannot run Variable.__del__ after root destroy.
        for attribute in ("_auto_open_job", "_poll_job", "_discovery_poll_job",
                            "_route_open_fallback_job"):
            job = getattr(self, attribute)
            if job is not None:
                try:
                    self.app.after_cancel(job)
                except tk.TclError:
                    pass
                setattr(self, attribute, None)
        if self.owns_browser:
            self.app.browser.cancel()
            self.owns_browser = False
        super().close()


class ImportDialog(Dialog):
    def __init__(self, app):
        self.closed = False
        self.busy = False
        self.cancel_event = threading.Event()
        self.total = 0
        self.processed = 0
        self.counts = {"added": 0, "expired": 0, "unverified": 0, "duplicate": 0,
                       "inconclusive": 0, "error": 0}
        super().__init__(app, "Import cookies", 580, 500, scroll=True)
        self.header("Import multiple cookies", "One cookie per line. Duplicates are skipped; expired cookies are not saved.")
        self.cookie_text = tk.Text(
            self.body, height=9, wrap="none", relief="flat",
            bg=self.colors["input"], fg=self.colors["text"],
            insertbackground=self.colors["text"], highlightthickness=1,
            highlightbackground=self.colors["border"], font=("Consolas", 8),
        )
        self.cookie_text.pack(fill="x", pady=6)
        self.unverified_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(
            self.body, text="Save accounts when validation is inconclusive (network/429)",
            variable=self.unverified_var,
        ).pack(anchor="w")
        self.result_var = tk.StringVar(value=self.tr("Import has not started."))
        self.result_label = tk.Label(
            self.body, textvariable=self.result_var, bg=self.colors["bg"],
            fg=self.colors["muted"], justify="left", font=("Segoe UI", 9),
        )
        self.result_label._ram_i18n_skip = True  # raw errors/account data stay verbatim
        self.track_wrap(self.result_label).pack(fill="x", pady=8)
        footer = self.footer
        self.cancel_btn = self.button(footer, "Close", self.close, "ghost", True)
        self.cancel_btn.pack(side="right")
        self.import_btn = self.button(footer, "Start import", self._start, "primary", True)
        self.import_btn.pack(side="right", padx=(0, 6))
        self.localize()

    def _start(self) -> None:
        if self.busy:
            self.cancel_event.set()
            self.result_var.set(self.tr("Cancelling after the current network operation..."))
            return
        cookies = []
        seen = set()
        invalid = 0
        for line in self.cookie_text.get("1.0", "end").splitlines():
            if not line.strip():
                continue
            try:
                cookie = normalize_cookie(line)
                if cookie not in seen:
                    seen.add(cookie)
                    cookies.append(cookie)
            except CookieError:
                invalid += 1
        if not cookies:
            self.result_var.set(self.tr("No valid cookies. {invalid} line(s) were skipped.", invalid=invalid))
            return
        self.items = cookies
        self.total = len(cookies)
        self.processed = 0
        self.counts = {"added": 0, "expired": 0, "unverified": 0, "duplicate": 0,
                       "inconclusive": 0, "error": 0}
        self.counts["error"] = invalid
        self.busy = True
        self.cancel_event.clear()
        self.import_btn.configure(text="Cancel import")
        self.result_var.set(self.tr("Importing {processed}/{total}...", processed=0, total=self.total))
        self.localize()
        threading.Thread(target=self._worker, daemon=True).start()

    def _worker(self) -> None:
        for index, cookie in enumerate(self.items):
            if self.cancel_event.is_set():
                break
            try:
                with self.app.network_lock:
                    result = validate_latest_cookie(self.app.api, cookie)
            except Exception as exc:
                result = ValidationResult("unknown", error=safe_exception(exc))
            self.post(self._on_result, index, cookie, result)
        self.post(self._on_done)

    def _on_result(self, index: int, cookie: str, result: ValidationResult) -> None:
        if self.closed or not self.exists() or index != self.processed:
            return
        self.processed += 1
        effective_cookie = result.rotated_cookie or cookie
        validated = validation_covers_cookie(result, effective_cookie)
        rejected = validation_rejects_cookie(result, effective_cookie)
        if validated:
            outcome = self.app.save_account_from_dialog(
                "add", None, effective_cookie, result.user, "", duplicate_policy="skip",
                check_attempted=True,
            )
            if outcome == "added":
                self.counts["added"] += 1
            elif outcome == "duplicate":
                self.counts["duplicate"] += 1
            else:
                self.counts["error"] += 1
        elif result.status == "expired" or rejected:
            self.counts["expired"] += 1
        elif self.unverified_var.get():
            outcome = self.app.save_account_from_dialog(
                "add", None, effective_cookie, None, "", duplicate_policy="skip",
                check_attempted=True,
            )
            if outcome == "added":
                self.counts["unverified"] += 1
            elif outcome == "duplicate":
                self.counts["duplicate"] += 1
            else:
                self.counts["error"] += 1
        else:
            self.counts["inconclusive"] += 1
        self.result_var.set(self.tr("Processed {processed}/{total}...", processed=self.processed, total=self.total))
        self.localize()

    def _on_done(self) -> None:
        if self.closed or not self.exists():
            return
        self.busy = False
        self.import_btn.configure(text="Start import", state="normal")
        c = self.counts
        summary = self.tr(
            "Finished {processed}/{total}. Added: {added}; unverified: {unverified}; "
            "expired skipped: {expired}; inconclusive skipped: {inconclusive}; "
            "duplicates: {duplicates}; errors/invalid: {errors}.",
            processed=self.processed, total=self.total, added=c["added"],
            unverified=c["unverified"], expired=c["expired"],
            inconclusive=c["inconclusive"], duplicates=c["duplicate"], errors=c["error"],
        )
        self.result_var.set(summary)
        self.localize()
        self.app.log(summary)
        self.app.toast(self.app.tr("Import finished"), "success" if c["added"] or c["unverified"] else "info")

    def close(self) -> None:
        self.closed = True
        self.cancel_event.set()
        super().close()




# Public settings live in a separate module to keep dialog workflows focused.
from .settings_dialog import SettingsDialog

__all__ = ["AddAccountDialog", "ImportDialog", "SettingsDialog", "WebLoginDialog"]
