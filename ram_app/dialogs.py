# Dialog/worker boundaries intentionally contain and sanitize unexpected failures.
# ruff: noqa: BLE001
from __future__ import annotations

import threading
import tkinter as tk
from datetime import datetime
from tkinter import filedialog, messagebox, ttk

from .account_row import format_timestamp
from .core import (
    VERSION,
    CookieError,
    ValidationResult,
    account_display_name,
    normalize_cookie,
    redact_text,
    safe_exception,
    validate_latest_cookie,
    validation_covers_cookie,
    validation_rejects_cookie,
)
from .session_health import (
    build_report,
    describe_account,
    network_changed_since_valid,
)
from .widgets import Dialog

REFRESH_LABELS = {
    "ask": "ask — ask before current-session refresh",
    "always": "always — automatically renew current session",
    "never": "never — require Web login",
}
REFRESH_MODES = {label: mode for mode, label in REFRESH_LABELS.items()}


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
        self.label(info, True).pack(fill="x", pady=6)
        self.label("Alias / display label (optional)").pack(fill="x", pady=(8, 0))
        self.alias_var = tk.StringVar(value=(account or {}).get("label", ""))
        self.entry(self.alias_var).pack(fill="x", pady=(3, 8))
        self.result_var = tk.StringVar(value=self.tr("The login window has not been opened."))
        self.result_label = tk.Label(
            self.body, textvariable=self.result_var, bg=self.colors["bg"],
            fg=self.colors["muted"], justify="left", font=("Segoe UI", 9),
        )
        self.result_label._ram_i18n_skip = True  # raw errors/account data stay verbatim
        self.track_wrap(self.result_label).pack(fill="x", pady=10)
        footer = self.footer
        self.manual_btn = self.button(footer, "Use cookie manually", self._manual, "ghost", True)
        self.manual_btn.pack(side="left")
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

    def _open(self) -> None:
        if self.busy:
            return
        try:
            self.app.browser.start()
            self.owns_browser = True
            self.busy = True
            self.open_btn.configure(state="disabled")
            self._set_result(self.tr("Opening WebView2... Complete login and 2FA in the new window."), "muted")
            self._poll_job = self.app.after(100, self._poll)
        except Exception as exc:
            self._set_result(safe_exception(exc), "red")

    def _poll(self) -> None:
        self._poll_job = None
        if self.closed or not self.exists() or not self.owns_browser:
            return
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
        for attribute in ("_auto_open_job", "_poll_job"):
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





class SessionDoctorDialog(Dialog):
    """Explain exactly why a session ended and offer the one action that helps.

    The dialog never claims it can revive a revoked cookie: it shows the stored
    evidence (when the session was last verified, on which egress), the concrete
    next step, and a one-click Re-login that keeps the account entry.
    """

    max_rows = 40

    def __init__(self, app):
        self.closed = False
        super().__init__(app, "Session Doctor", 700, 640, scroll=True)
        self.header(
            "Session Doctor",
            "Roblox ties every login session to the IP address that created it. "
            "Turning a VPN/proxy on or off, or switching network, changes that IP "
            "and can end the session. No app can revive it — signing in again on "
            "the network you will keep using is the fix. This list refreshes "
            "automatically as results arrive.",
        )
        self.network_var = tk.StringVar(value="")
        network_label = tk.Label(
            self.body, textvariable=self.network_var, bg=self.colors["bg"],
            fg=self.colors["muted"], font=("Segoe UI", 8), justify="left", anchor="w",
        )
        network_label._ram_i18n_skip = True
        self.track_wrap(network_label).pack(fill="x", pady=(0, 4))
        self.summary_var = tk.StringVar(value="")
        summary_label = tk.Label(
            self.body, textvariable=self.summary_var, bg=self.colors["bg"],
            fg=self.colors["text"], font=("Segoe UI", 9, "bold"), justify="left", anchor="w",
        )
        summary_label._ram_i18n_skip = True
        self.track_wrap(summary_label).pack(fill="x", pady=(0, 6))
        self.list_frame = tk.Frame(self.body, bg=self.colors["bg"])
        self.list_frame.pack(fill="x")
        self.result_var = tk.StringVar(value="")
        result_label = tk.Label(
            self.body, textvariable=self.result_var, bg=self.colors["bg"],
            fg=self.colors["muted"], font=("Segoe UI", 8), justify="left", anchor="w",
        )
        result_label._ram_i18n_skip = True
        self.track_wrap(result_label).pack(fill="x", pady=(8, 0))
        footer = self.footer
        self.button(footer, "Refresh", self.render, "ghost", True).pack(side="left")
        self.button(
            footer, "Export report", self.export_report, "ghost", True,
        ).pack(side="left", padx=(6, 0))
        self.button(
            footer, "Copy report", self.copy_report, "ghost", True,
        ).pack(side="left", padx=(6, 0))
        self.button(footer, "Close", self.close, "secondary", True).pack(side="right")
        self.relogin_all_btn = self.button(
            footer, "Re-login all expired", self._relogin_all, "primary", True,
        )
        self.relogin_all_btn.pack(side="right", padx=(6, 0))
        self.button(footer, "Re-check all", self._check_all, "panel", True).pack(
            side="right", padx=(6, 0),
        )
        self.localize()
        self.render()

    # ------------------------------------------------------------------
    # Rendering
    # ------------------------------------------------------------------
    def _network_text(self) -> str:
        fingerprint = ""
        try:
            fingerprint = self.app.network_fingerprint()
        except Exception:
            fingerprint = ""
        accounts = list(getattr(self.app, "accounts", []))
        recorded = [account for account in accounts if account.get("valid_network")]
        if not recorded:
            return self.tr("Network: not recorded yet — a verified session records it automatically.")
        if not fingerprint:
            return self.tr("Network: the local routing table is unreadable, so change detection is unavailable.")
        code = f" (code {fingerprint})" if fingerprint else ""
        if any(network_changed_since_valid(account, fingerprint) for account in recorded):
            return self.tr(
                "Network: changed since the last verified session (VPN or network switch)."
            ) + code
        return self.tr("Network: unchanged since the last verified session.") + code

    def _note(self, text: str, muted: bool = True) -> None:
        """Body note owned by ``list_frame`` so a re-render clears it.

        Notes packed into ``self.body`` would survive ``render()`` and pile up
        every time results arrive.
        """
        tk.Label(
            self.list_frame, text=self.tr(text),
            bg=self.colors["bg"], fg=self.colors["muted"] if muted else self.colors["text"],
            font=("Segoe UI", 8), justify="left", anchor="w",
            wraplength=max(200, self.text_wrap - 40),
        ).pack(fill="x", pady=2)

    def render(self) -> None:
        if self.closed or not self.exists():
            return
        for child in self.list_frame.winfo_children():
            child.destroy()
        accounts = list(getattr(self.app, "accounts", []))
        fingerprint = ""
        try:
            fingerprint = self.app.network_fingerprint()
        except Exception:
            fingerprint = ""
        self.network_var.set(self._network_text())
        valid = sum(account.get("status") == "valid" for account in accounts)
        expired = sum(account.get("status") == "expired" for account in accounts)
        self.summary_var.set(self.tr(
            "{valid} valid   •   {expired} expired   •   {checked} not checked",
            valid=valid, expired=expired, checked=len(accounts) - valid - expired,
        ))
        if not accounts:
            self._note("Nothing to show yet. Add an account first.")
            return
        for account in accounts[: self.max_rows]:
            try:
                self._render_account(account, fingerprint)
            except Exception as exc:
                self._note(redact_text(f"Could not render this row: {exc}", 200))
        if len(accounts) > self.max_rows:
            self._note(self.tr(
                "Showing the first {shown} of {total} accounts.",
                shown=self.max_rows, total=len(accounts),
            ))

    def _render_account(self, account: dict, fingerprint: str) -> None:
        diagnosis = describe_account(account, fingerprint)
        color = {
            "ok": self.colors["green"],
            "warn": self.colors["amber"],
            "error": self.colors["red"],
        }.get(diagnosis.severity, self.colors["muted"])
        card = tk.Frame(
            self.list_frame, bg=self.colors["panel"], highlightthickness=1,
            highlightbackground=self.colors["border"],
        )
        card.pack(fill="x", pady=3)
        inner = tk.Frame(card, bg=self.colors["panel"])
        inner.pack(fill="x", padx=10, pady=8)
        head = tk.Frame(inner, bg=self.colors["panel"])
        head.pack(fill="x")
        name = tk.Label(
            head, text=account_display_name(account), bg=self.colors["panel"],
            fg=self.colors["text"], font=("Segoe UI", 9, "bold"),
        )
        name._ram_i18n_skip = True
        name.pack(side="left")
        status_text = "Valid" if account.get("status") == "valid" else (
            "Expired" if account.get("status") == "expired" else "Not checked"
        )
        tk.Label(
            head, text=self.tr(status_text), bg=self.colors["panel"], fg=color,
            font=("Segoe UI", 8, "bold"),
        ).pack(side="right")
        tk.Label(
            inner, text=self.tr(diagnosis.title), bg=self.colors["panel"], fg=color,
            font=("Segoe UI", 8, "bold"), justify="left", anchor="w",
            wraplength=max(200, self.text_wrap - 40),
        ).pack(fill="x", pady=(4, 1))
        tk.Label(
            inner, text=self.tr(diagnosis.advice), bg=self.colors["panel"],
            fg=self.colors["muted"], font=("Segoe UI", 8), justify="left", anchor="w",
            wraplength=max(200, self.text_wrap - 40),
        ).pack(fill="x")
        details = []
        if account.get("last_valid_at"):
            details.append(self.tr(
                "Last verified: {value}",
                value=format_timestamp(account["last_valid_at"]),
            ))
        if account.get("last_error"):
            details.append(redact_text(account["last_error"], 160))
        if details:
            detail_label = tk.Label(
                inner, text="\n".join(details), bg=self.colors["panel"],
                fg=self.colors["muted"], font=("Segoe UI", 8), justify="left", anchor="w",
                wraplength=max(200, self.text_wrap - 40),
            )
            detail_label._ram_i18n_skip = True
            detail_label.pack(fill="x", pady=(3, 0))
        actions = tk.Frame(inner, bg=self.colors["panel"])
        actions.pack(fill="x", pady=(6, 0))
        self.button(
            actions, "Check session", lambda: self._check(account), "panel", True,
        ).pack(side="left")
        if diagnosis.relogin:
            self.button(
                actions, "Re-login", lambda: self._relogin(account), "primary", True,
            ).pack(side="left", padx=(4, 0))
        else:
            self.button(
                actions, "Relink with Web login",
                lambda: self._relogin(account), "panel", True,
            ).pack(side="left", padx=(4, 0))
        if account.get("status") != "expired":
            self.button(
                actions, "Renew current session", lambda: self._renew(account), "ghost", True,
            ).pack(side="left", padx=(4, 0))

    # ------------------------------------------------------------------
    # Actions (all run on the Tk main thread; the app owns workers)
    # ------------------------------------------------------------------
    def _check(self, account: dict) -> None:
        self.app.check_accounts([account])
        self.result_var.set(self.tr(
            "Checking… this list updates automatically when Roblox answers.",
        ))

    def _check_all(self) -> None:
        self.app.check_accounts()
        self.result_var.set(self.tr(
            "Checking every account… results appear here automatically.",
        ))

    def _report_text(self) -> tuple[str, int]:
        try:
            fingerprint = self.app.network_fingerprint()
        except Exception:
            fingerprint = ""
        accounts = list(getattr(self.app, "accounts", []))
        return build_report(accounts, fingerprint=fingerprint, version=VERSION), len(accounts)

    def copy_report(self) -> None:
        """Put the same cookie-free report on the clipboard (for chat/issues)."""
        text, count = self._report_text()
        try:
            self.clipboard_clear()
            self.clipboard_append(text)
        except tk.TclError as exc:
            self.result_var.set(redact_text(f"Clipboard unavailable: {exc}", 200))
            return
        self.result_var.set(
            self.tr("Copied the diagnosis report for {count} account(s) to the clipboard.",
                    count=count)
        )

    def export_report(self) -> None:
        """Write a diagnosis report that is safe to share (no cookies/secrets)."""
        text, count = self._report_text()
        default_name = f"session-diagnosis-{datetime.now().strftime('%Y%m%d-%H%M')}.txt"
        path = filedialog.asksaveasfilename(
            parent=self,
            title=self.tr("Export diagnosis report"),
            defaultextension=".txt",
            initialfile=default_name,
            filetypes=[(self.tr("Text file"), "*.txt"), ("*", "*.*")],
        )
        if not path:
            return
        try:
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(text)
        except OSError as exc:
            messagebox.showerror(
                "Export failed", redact_text(f"Could not write the report: {exc}", 300),
                parent=self,
            )
            return
        self.result_var.set(self.tr("Saved diagnosis report: {path}", path=path))
        try:
            self.app.log(
                f"Session diagnosis report saved ({count} account(s), no cookies)"
            )
        except Exception:  # noqa: S110 - logging must never break the export
            pass

    def _relogin(self, account: dict) -> None:
        account_id = account.get("id")
        self.close()

        def open_login() -> None:
            target = self.app._find_account(account_id)
            if target is not None and account_id not in self.app.busy_stages:
                self.app.open_web_login("relink", target, auto_open=True)

        self.app.after(120, open_login)

    def _renew(self, account: dict) -> None:
        account_id = account.get("id")
        self.close()

        def renew() -> None:
            target = self.app._find_account(account_id)
            if target is not None and account_id not in self.app.busy_stages:
                self.app.refresh_account(target)

        self.app.after(120, renew)

    def _relogin_all(self) -> None:
        self.close()
        self.app.after(120, self.app.relogin_expired)

    def close(self) -> None:
        self.closed = True
        super().close()


# Public settings live in a separate module to keep dialog workflows focused.
from .settings_dialog import SettingsDialog

__all__ = [
    "AddAccountDialog", "ImportDialog", "SessionDoctorDialog", "SettingsDialog",
    "WebLoginDialog",
]
