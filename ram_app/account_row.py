# Display fallback intentionally contains unexpected value/format failures.
# ruff: noqa: BLE001
from __future__ import annotations

import tkinter as tk
from datetime import UTC, datetime

from .core import account_display_name
from .widgets import Card, ModernButton, StatusPill


def format_timestamp(value: str) -> str:
    if not value:
        return "Never"
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))  # noqa: FURB162
        return parsed.astimezone().strftime("%d/%m/%y %H:%M")
    except Exception:
        return value[:16]


def _parse_ts(value: object) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))  # noqa: FURB162
    except ValueError:
        return None
    return parsed.replace(tzinfo=UTC) if parsed.tzinfo is None else parsed


def unused_days(account: dict, now: datetime | None = None) -> int | None:
    """Whole days since the account last launched/checked/was added (ic3 RAM age dot)."""
    latest = None
    for key in ("last_launch", "last_check", "added_at"):
        parsed = _parse_ts(account.get(key))
        if parsed and (latest is None or parsed > latest):
            latest = parsed
    if latest is None:
        return None
    moment = now or datetime.now(UTC)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    return max(0, (moment - latest).days)


class AccountRow(Card):
    def __init__(self, parent, app, account: dict):
        self.app = app
        self.account = account
        self.colors = app.theme.colors
        super().__init__(parent, self.colors)
        self.pack(fill="x", padx=2, pady=3)
        self.stripe = tk.Frame(self, bg=self.colors["panel"], width=3)
        self.stripe.pack(side="left", fill="y")
        self.check_var = tk.BooleanVar(value=account["id"] in app.selected_ids)
        self.check = tk.Checkbutton(
            self, variable=self.check_var, command=self._toggle,
            bg=self.colors["panel"], activebackground=self.colors["panel"],
            selectcolor=self.colors["input"], fg=self.colors["text"],
            highlightthickness=0, borderwidth=0, cursor="hand2",
        )
        self.check.pack(side="left", padx=(5, 1), pady=6)
        self.avatar = tk.Label(
            self, text=self._initials(account), width=3, height=1,
            bg=self.colors["panel_alt"], fg=self.colors["accent"],
            font=("Segoe UI", 11, "bold"),
        )
        self.avatar.pack(side="left", padx=6, pady=6)
        info = tk.Frame(self, bg=self.colors["panel"])
        info.pack(side="left", fill="x", expand=True, padx=2)
        self.info = info
        self.name_label = tk.Label(info, bg=self.colors["panel"], fg=self.colors["text"],
                                   font=("Segoe UI", 9, "bold"), anchor="w")
        self.name_label.pack(fill="x", pady=(5, 0))
        self.sub_label = tk.Label(info, bg=self.colors["panel"], fg=self.colors["muted"],
                                  font=("Segoe UI", 8), anchor="w")
        self.sub_label.pack(fill="x", pady=(1, 5))
        right = tk.Frame(self, bg=self.colors["panel"])
        right.pack(side="right", padx=6)
        self.right = right
        self.status = StatusPill(right, self.colors)
        self.status.pack(anchor="e", pady=(4, 0))
        self.last_label = tk.Label(right, bg=self.colors["panel"], fg=self.colors["muted"],
                                   font=("Segoe UI", 8), anchor="e")
        self.last_label.pack(anchor="e")
        buttons = tk.Frame(right, bg=self.colors["panel"])
        buttons.pack(anchor="e", pady=(2, 4))
        self.buttons = buttons
        self.launch_btn = ModernButton(buttons, "Launch", lambda: app.launch_accounts([self.account]),
                                       self.colors, "success", True)
        self.launch_btn.pack(side="left", padx=(0, 5))
        self.relogin_btn = ModernButton(
            buttons, "Re-login",
            lambda: app.open_web_login("relink", self.account, auto_open=True),
            self.colors, "primary", True,
        )
        self.relogin_btn.pack(side="left", padx=(0, 5))
        self.menu_btn = ModernButton(buttons, "...", self.show_menu, self.colors, "panel", True)
        self.menu_btn.pack(side="left")
        # Account names, IDs, initials and timestamps are data, not catalog keys.
        # Static fragments such as "No username"/"Never" are translated in update().
        for widget in (self.avatar, self.name_label, self.sub_label, self.last_label):
            widget._ram_i18n_skip = True
        for widget in (self, self.avatar, info, self.name_label, self.sub_label,
                       self.status, self.last_label):
            widget.bind("<Button-1>", self._focus, add="+")
        self.update(account)

    @staticmethod
    def _initials(account: dict) -> str:
        name = account.get("username") or account_display_name(account) or "?"
        parts = [part for part in name.replace("_", " ").split() if part]
        return "".join(part[0] for part in parts[:2]).upper() or "?"

    def _focus(self, _event=None) -> None:
        self.app.focus_account(self.account["id"])

    def _toggle(self) -> None:
        self.app.focus_account(self.account["id"])
        self.app.toggle_select(self.account["id"], self.check_var.get())

    def show_menu(self) -> None:
        self.app.focus_account(self.account["id"])
        menu = tk.Menu(self, tearoff=0, bg=self.colors["panel"], fg=self.colors["text"],
                       activebackground=self.colors["accent"],
                       activeforeground=self.colors["on_accent"], borderwidth=1,
                       relief="flat", font=("Segoe UI", 9))
        menu.add_command(label=self.app.tr("Check session"), command=lambda: self.app.check_accounts([self.account]))
        menu.add_command(label=self.app.tr("Launch"), command=lambda: self.app.launch_accounts([self.account]))
        menu.add_separator()
        menu.add_command(label=self.app.tr("Relink with Web login"), command=lambda: self.app.open_web_login("relink", self.account))
        menu.add_command(label=self.app.tr("Paste new cookie"), command=lambda: self.app.open_add_dialog("relink", self.account))
        menu.add_command(label=self.app.tr("Renew current session"), command=lambda: self.app.refresh_account(self.account))
        menu.add_command(label=self.app.tr("Copy user ID"), command=lambda: self.app.copy_to_clipboard(str(self.account.get("user_id") or "")))
        menu.add_separator()
        menu.add_command(label=self.app.tr("Remove account"), command=lambda: self.app.delete_account(self.account))
        try:
            menu.tk_popup(self.winfo_pointerx(), self.winfo_pointery())
        finally:
            menu.grab_release()

    def update(self, account: dict) -> None:
        self.account = account
        account_id = account["id"]
        self.check_var.set(account_id in self.app.selected_ids)
        name = account_display_name(account)
        if account.get("is_main"):
            name = f"{name} ★ MAIN"
        self.name_label.configure(text=name)
        username = account.get("username") or self.app.tr("No username")
        uid = account.get("user_id") or "?"
        sub_text = f"@{username}   •   ID {uid}"
        age_days = unused_days(account)
        if age_days is not None and age_days >= 20:
            sub_text += "   •   ● " + self.app.tr("unused {days}d", days=age_days)
        self.sub_label.configure(text=sub_text)
        if age_days is not None and age_days >= 40:
            self.stripe.configure(bg=self.colors.get("red", self.colors["panel"]))
        elif age_days is not None and age_days >= 20:
            self.stripe.configure(bg=self.colors.get("amber", self.colors["panel"]))
        else:
            self.stripe.configure(bg=self.colors["panel"])
        stage = self.app.busy_stages.get(account_id)
        status = account.get("status", "unknown")
        error = account.get("last_error", "")
        if stage:
            labels = {
                "queued": ("Queued", "muted"), "checking": ("Checking", "accent"),
                "validating": ("Validating", "accent"), "refreshing": ("Refreshing", "purple"),
                "refresh_validate": ("Validating renewal", "accent"),
                "ticket": ("Getting ticket", "accent"), "launching": ("Launching", "green"),
            }
            text, color = labels.get(stage, (stage.title(), "accent"))
        elif status == "valid":
            text, color = ("Valid", "green")
            if account_id in getattr(self.app, "expiry_suspects", ()):
                text, color = ("Valid · rechecking", "amber")
            elif error:
                text, color = ("Valid · last known", "amber")
        elif status == "expired":
            text, color = ("Expired", "red")
        else:
            text, color = ("Not checked", "muted")
            if error:
                text, color = ("Check failed", "amber")
        self.status.set(text, self.colors.get(color, self.colors["muted"]))
        last_check = account.get("last_check", "")
        checked_text = format_timestamp(last_check) if last_check else self.app.tr("Never")
        self.last_label.configure(
            text=self.app.tr("Last check: {value}", value=checked_text),
        )
        busy = account_id in self.app.busy_stages or self.app.store.read_only
        self.launch_btn.configure(state="disabled" if busy else "normal")
        self.relogin_btn.configure(state="disabled" if busy else "normal")
        # A confirmed rejection needs reauthentication, not another blind launch.
        # Keep the same action visible while busy so the row does not jump around.
        if status == "expired":
            self.launch_btn.pack_forget()
            if not self.relogin_btn.winfo_manager():
                self.relogin_btn.pack(side="left", padx=(0, 5), before=self.menu_btn)
        else:
            self.relogin_btn.pack_forget()
            if not self.launch_btn.winfo_manager():
                self.launch_btn.pack(side="left", padx=(0, 5), before=self.menu_btn)
        focused = self.app.focused_id == account_id
        selected = account_id in self.app.selected_ids
        self.configure(highlightbackground=self.colors["accent"] if focused else self.colors["border"])
        self.stripe.configure(bg=self.colors["accent"] if selected or focused else self.colors["panel"])
        photo = self.app.avatar_photo(account)
        if photo is not None:
            self.avatar.configure(image=photo, text="", width=0, height=0)
        else:
            self.avatar.configure(image="", text=self._initials(account), width=3, height=1)
        self.app.localize_tree(self)

    def destroy(self) -> None:
        # App.rows can outlive the Tk root during teardown. Release the BooleanVar
        # while its interpreter is alive; otherwise __del__ runs against a dead root.
        self.check_var = None
        super().destroy()

    def set_colors(self, colors: dict, border: str | None = None) -> None:
        self.colors = colors
        super().set_colors(colors, border)
        for widget in (self.stripe, self.info, self.right, self.buttons):
            widget.configure(bg=colors["panel"])
        self.check.configure(bg=colors["panel"], activebackground=colors["panel"],
                             selectcolor=colors["input"], fg=colors["text"])
        self.avatar.configure(bg=colors["panel_alt"], fg=colors["accent"])
        self.name_label.configure(bg=colors["panel"], fg=colors["text"])
        self.sub_label.configure(bg=colors["panel"], fg=colors["muted"])
        self.last_label.configure(bg=colors["panel"], fg=colors["muted"])
        self.status.set_colors(colors)
        self.launch_btn.set_colors(colors)
        self.relogin_btn.set_colors(colors)
        self.menu_btn.set_colors(colors)
        self.update(self.account)
