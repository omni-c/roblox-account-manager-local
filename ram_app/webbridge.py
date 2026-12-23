# Web UI bridge: every boundary here contains and sanitizes unexpected failures.
# ruff: noqa: BLE001
"""Backend behind the web UI.

The browser never receives a cookie: it addresses accounts by id, and every
Roblox/DPAPI operation happens in this process. Long operations run on daemon
threads and publish results into a snapshot that ``state()`` returns.

Safety subset, on purpose: this bridge never persists a rotated cookie. A check
that would have rotated the credential is reported as ``inconclusive`` with a note
instead of silently storing a replacement, because the Tk path (session_health +
workflow) is where that decision is verified. Rotation handling moves here only
once it has the same tests.
"""
from __future__ import annotations

import copy
import threading

from .core import (
    VERSION,
    CookieError,
    CoreError,
    LaunchError,
    LaunchRequest,
    LaunchTarget,
    MultiInstanceController,
    RobloxAPI,
    RobloxLauncher,
    SecurityError,
    StorageError,
    account_display_name,
    new_account,
    normalize_cookie,
    parse_place_input,
    perform_launch,
    redact_text,
    safe_exception,
    utc_now_iso,
    validate_job_id,
    validate_latest_cookie,
)
from .session_health import (
    EgressTracker,
    diagnose_validation,
    needs_rejection_recheck,
    network_changed_since_valid,
    recheck_rejection,
    record_session_failure,
    record_session_success,
)
from .sessions import list_roblox_processes, match_processes, terminate

CONFIRM_YES = "yes"


def _now_stamp() -> str:
    return utc_now_iso()


class WebBackend:
    """State + actions for the web UI. One instance per window."""

    LOG_LIMIT = 200

    def __init__(self, store, crypto, api: RobloxAPI | None = None,
                 launcher: RobloxLauncher | None = None,
                 multi: MultiInstanceController | None = None,
                 egress: EgressTracker | None = None,
                 process_lister=list_roblox_processes,
                 killer=terminate) -> None:
        self.store = store
        self.crypto = crypto
        self.api = api or RobloxAPI()
        self.launcher = launcher or RobloxLauncher()
        self.multi = multi or MultiInstanceController()
        self.egress = egress or EgressTracker()
        self._process_lister = process_lister
        self._killer = killer
        self._lock = threading.RLock()
        self._network_lock = threading.Lock()
        self.accounts: list[dict] = []
        self.settings: dict = {}
        self.logs: list[dict] = []
        self.busy: dict[str, str] = {}
        self.sessions: list = []
        self._checking = False
        self._load()

    # -- lifecycle -----------------------------------------------------
    def _load(self) -> None:
        try:
            self.accounts = self.store.load_accounts()
        except (StorageError, CoreError) as exc:
            self.accounts = []
            self.log(f"Could not load accounts: {safe_exception(exc)}", "error")
        try:
            self.settings = self.store.load_settings()
        except (StorageError, CoreError) as exc:
            self.settings = {}
            self.log(f"Could not load settings: {safe_exception(exc)}", "error")

    def log(self, message: str, level: str = "info") -> None:
        entry = {
            "stamp": _now_stamp(),
            "level": level if level in {"error", "warning", "success", "info"} else "info",
            "text": redact_text(message, 400),
        }
        with self._lock:
            self.logs.append(entry)
            del self.logs[:-self.LOG_LIMIT]

    # -- snapshot ------------------------------------------------------
    def fingerprint(self, force: bool = False) -> str:
        try:
            return self.egress.current(force=force)
        except Exception:
            return ""

    def _account_view(self, account: dict) -> dict:
        """Everything the UI may know about an account — never the cookie."""
        return {
            "id": account.get("id", ""),
            "label": account_display_name(account),
            "username": account.get("username") or "",
            "description": account.get("description") or "",
            "status": account.get("status") or "unknown",
            "last_check": account.get("last_check") or "",
            "last_launch": account.get("last_launch") or "",
            "last_pid": int(account.get("last_pid") or 0),
            "busy": self.busy.get(account.get("id", ""), ""),
        }

    def _session_view(self, row) -> dict:
        return {
            "pid": row.process.pid,
            "image": row.process.image,
            "memory_kb": row.process.memory_kb,
            "uptime": getattr(row.process, "elapsed", "") or "",
            "account_id": row.account_id or "",
            "account_label": row.name or "",
        }

    def state(self) -> dict:
        with self._lock:
            accounts = [self._account_view(a) for a in self.accounts]
            sessions = [self._session_view(row) for row in self.sessions]
            logs = list(self.logs[-80:])
            settings = dict(self.settings)
        fingerprint = self.fingerprint()
        changed = [
            a for a in self.accounts
            if network_changed_since_valid(a, fingerprint)
        ]
        return {
            "version": VERSION,
            "net": fingerprint,
            "network_changed": bool(changed),
            "accounts": accounts,
            "sessions": sessions,
            "log": logs,
            "busy": {"check": self._checking},
            "prefs": {
                "theme": str(settings.get("theme", "midnight")),
                "language": str(settings.get("language", "en")),
                "animations": bool(settings.get("animations", True)),
            },
        }

    # -- helpers -------------------------------------------------------
    def _find(self, account_id: str) -> dict | None:
        for account in self.accounts:
            if account.get("id") == account_id:
                return account
        return None

    def _save_accounts(self) -> str:
        """Persist the list; return an empty string on success or a reason."""
        if getattr(self.store, "read_only", False):
            reason = getattr(self.store, "warning", "") or "Storage is read-only."
            self.log(reason, "error")
            return reason
        try:
            snapshot = copy.deepcopy(self.accounts)
            self.store.save_accounts(snapshot)
        except (StorageError, CoreError) as exc:
            reason = f"Could not save accounts: {safe_exception(exc)}"
            self.log(reason, "error")
            return reason
        return ""

    def _save_settings(self) -> str:
        if getattr(self.store, "read_only", False):
            reason = getattr(self.store, "warning", "") or "Storage is read-only."
            self.log(reason, "error")
            return reason
        try:
            self.store.save_settings(dict(self.settings))
        except (StorageError, CoreError) as exc:
            reason = f"Could not save settings: {safe_exception(exc)}"
            self.log(reason, "error")
            return reason
        return ""

    # -- actions -------------------------------------------------------
    def add(self, payload: dict) -> dict:
        label = str(payload.get("label") or "").strip()[:80]
        try:
            cookie = normalize_cookie(str(payload.get("cookie") or ""))
        except CookieError as exc:
            return {"ok": False, "error": safe_exception(exc)}
        verify = bool(payload.get("verify", True))
        user = None
        status = "unknown"
        if verify:
            try:
                with self._network_lock:
                    result = validate_latest_cookie(self.api, cookie)
            except Exception as exc:
                result = None
                self.log(f"Could not verify the new cookie: {safe_exception(exc)}", "error")
            if result is not None:
                if result.status == "valid" and result.user:
                    user = result.user
                    status = "valid"
                elif result.status == "expired":
                    self.log("That cookie was rejected by Roblox; saving it unverified.", "warning")
        try:
            encrypted = self.crypto.encrypt(cookie)
        except (SecurityError, CookieError) as exc:
            return {"ok": False, "error": safe_exception(exc)}
        account = new_account(label or (user or {}).get("name", "") or "Account", encrypted, user)
        account["status"] = status
        account["last_check"] = _now_stamp() if status == "valid" else ""
        if status == "valid":
            record_session_success(account, self.fingerprint(force=True))
        with self._lock:
            self.accounts.append(account)
        failure = self._save_accounts()
        if failure:
            # An account that only lives in RAM would be gone after a restart,
            # so refuse the add instead of pretending it worked.
            with self._lock:
                self.accounts = [a for a in self.accounts if a.get("id") != account.get("id")]
            return {"ok": False, "error": failure}
        self.log(f"Added {account_display_name(account)}", "success")
        return {"ok": True, "id": account["id"], "status": status}

    def remove(self, payload: dict) -> dict:
        account = self._find(str(payload.get("id") or ""))
        if account is None:
            return {"ok": False, "error": "That account is gone."}
        name = account_display_name(account)
        with self._lock:
            previous = list(self.accounts)
            self.accounts = [a for a in self.accounts if a.get("id") != account.get("id")]
            self.busy.pop(account.get("id", ""), None)
        failure = self._save_accounts()
        if failure:
            with self._lock:
                self.accounts = previous
            return {"ok": False, "error": failure}
        self.log(f"Removed {name}", "warning")
        return {"ok": True, "message": f"Removed {name}"}

    def _cookie_of(self, account: dict) -> str:
        return normalize_cookie(self.crypto.decrypt(account.get("cookie_enc", "")))

    def check(self, payload: dict) -> dict:
        account_id = str(payload.get("id") or "")
        account = self._find(account_id)
        if account is None:
            return {"ok": False, "error": "That account is gone."}
        if account_id in self.busy:
            return {"ok": True, "queued": False, "message": "That account is already working."}
        try:
            cookie = self._cookie_of(account)
        except (SecurityError, CookieError) as exc:
            return {"ok": False, "error": safe_exception(exc)}
        fingerprint = self.fingerprint(force=True)
        recheck = needs_rejection_recheck(account, fingerprint)
        self.busy[account_id] = "checking"
        threading.Thread(
            target=self._check_worker, daemon=True,
            args=([(account_id, cookie, recheck)], fingerprint),
            name="webui-check",
        ).start()
        return {"ok": True, "queued": True}

    def check_all(self, payload: dict | None = None) -> dict:
        if self._checking:
            return {"ok": True, "queued": False, "message": "A cookie check is already running."}
        fingerprint = self.fingerprint(force=True)
        batch = []
        for account in list(self.accounts):
            if account.get("id") in self.busy:
                continue
            try:
                cookie = self._cookie_of(account)
            except (SecurityError, CookieError) as exc:
                self.log(f"{account_display_name(account)}: {safe_exception(exc)}", "error")
                continue
            batch.append((account["id"], cookie, needs_rejection_recheck(account, fingerprint)))
        if not batch:
            return {"ok": True, "queued": False, "message": "No account available to check."}
        for account_id, _cookie, _recheck in batch:
            self.busy[account_id] = "checking"
        self._checking = True
        threading.Thread(
            target=self._check_worker, daemon=True, args=(batch, fingerprint),
            name="webui-check-all",
        ).start()
        return {"ok": True, "queued": True, "count": len(batch)}

    def _check_worker(self, batch, fingerprint: str) -> None:
        try:
            for account_id, cookie, recheck in batch:
                try:
                    with self._network_lock:
                        result = validate_latest_cookie(self.api, cookie)
                except Exception as exc:
                    from .core import ValidationResult
                    result = ValidationResult("unknown", error=safe_exception(exc))
                if recheck and result.status == "expired" and not result.cookie_ambiguous:
                    try:
                        result = recheck_rejection(
                            self.api, cookie, result, lock=self._network_lock,
                        )
                    except Exception:
                        self.log("Re-check failed; keeping the rejection", "warning")
                self._apply_result(account_id, result, fingerprint)
        finally:
            self._checking = False
            for account_id, _cookie, _recheck in batch:
                if self.busy.get(account_id) == "checking":
                    self.busy.pop(account_id, None)

    def _apply_result(self, account_id: str, result, fingerprint: str) -> None:
        with self._lock:
            account = self._find(account_id)
            if account is None:
                return
            self.busy.pop(account_id, None)
            name = account_display_name(account)
            if result.status == "valid":
                account["status"] = "valid"
                account["last_check"] = _now_stamp()
                if result.user:
                    account["user_id"] = result.user.get("id")
                    account["username"] = result.user.get("name", "")
                    account["display_name"] = result.user.get("displayName", "")
                record_session_success(account, fingerprint)
                if result.rotated_cookie or result.validated_cookie:
                    self.log(f"{name}: valid (a rotated cookie was not stored here)", "warning")
                else:
                    self.log(f"{name}: valid", "success")
            elif result.status == "expired":
                account["status"] = "expired"
                account["last_check"] = _now_stamp()
                diagnosis = diagnose_validation(
                    result, network_changed=network_changed_since_valid(account, fingerprint),
                    last_valid_at=account.get("last_valid_at", ""),
                )
                record_session_failure(account, diagnosis)
                self.log(f"{name}: expired — {diagnosis.advice}", "error")
            else:
                account["status"] = "unknown"
                account["last_check"] = _now_stamp()
                self.log(f"{name}: inconclusive ({result.error or 'no authoritative answer'})", "warning")
            self._save_accounts()

    def launch(self, payload: dict) -> dict:
        account = self._find(str(payload.get("id") or ""))
        if account is None:
            return {"ok": False, "error": "That account is gone."}
        try:
            place_id = parse_place_input(str(payload.get("place") or ""))
            job_id = validate_job_id(str(payload.get("job") or ""))
            launch_data = str(payload.get("data") or "").strip()
            if len(launch_data) > 2048 or any(ord(ch) < 32 for ch in launch_data):
                raise LaunchError("Launch data is too long or contains control characters")
        except (LaunchError, ValueError) as exc:
            return {"ok": False, "error": str(exc) if isinstance(exc, LaunchError) else safe_exception(exc)}
        if not place_id:
            return {"ok": False, "error": "Enter a place ID or a Roblox game URL."}
        try:
            cookie = self._cookie_of(account)
        except (SecurityError, CookieError) as exc:
            return {"ok": False, "error": safe_exception(exc)}
        fingerprint = self.fingerprint(force=True)
        if network_changed_since_valid(account, fingerprint):
            return {
                "ok": False,
                "error": (
                    "The network changed since this session was verified. Roblox can end the "
                    "session when it is used from a new address — sign in again on the network "
                    "you will keep using, then launch."
                ),
            }
        target = LaunchTarget(
            place_id=place_id, job_id=job_id, launch_data=launch_data,
            browser_tracker_id=account.get("browser_tracker_id") or "",
        )
        request = LaunchRequest(
            account_id=account["id"], account_name=account_display_name(account),
            cookie=cookie, target=target, mode=str(self.settings.get("launch_mode", "auto")),
            custom_exe=str(self.settings.get("roblox_exe", "")),
        )
        with self._lock:
            self.busy[account["id"]] = "launching"
        threading.Thread(
            target=self._launch_worker, daemon=True, args=(request, fingerprint),
            name="webui-launch",
        ).start()
        return {"ok": True, "queued": True}

    def _launch_worker(self, request: LaunchRequest, fingerprint: str) -> None:
        account_id = request.account_id
        try:
            with self._network_lock:
                result = perform_launch(
                    request, self.api, self.launcher, auto_refresh="never",
                    multi_controller=self.multi, multi_required=False,
                )
        except Exception as exc:
            self.busy.pop(account_id, None)
            self.log(f"Launch failed: {safe_exception(exc)}", "error")
            return
        with self._lock:
            self.busy.pop(account_id, None)
            account = self._find(account_id)
            if account is not None and getattr(result, "ok", False):
                account["last_launch"] = _now_stamp()
                account["last_pid"] = int(getattr(result, "pid", 0) or 0)
                self._save_accounts()
            ok = bool(getattr(result, "ok", False))
            message = "Launch requested" if ok else (
                getattr(result, "error", "") or "Launch failed"
            )
        self.log(
            f"{request.account_name}: {redact_text(message, 200)}",
            "success" if ok else "error",
        )

    def refresh_sessions(self, payload: dict | None = None) -> dict:
        try:
            processes = self._process_lister()
        except Exception as exc:
            return {"ok": False, "error": safe_exception(exc)}
        rows = match_processes(processes, self.accounts)
        with self._lock:
            self.sessions = rows
        return {"ok": True, "count": len(rows)}

    def end_session(self, payload: dict) -> dict:
        try:
            pid = int(payload.get("pid") or 0)
        except (TypeError, ValueError):
            return {"ok": False, "error": "That PID is not a number."}
        row = next((r for r in self.sessions if r.process.pid == pid), None)
        if row is None:
            return {"ok": False, "error": "That client is no longer running."}
        ok, message = self._killer(pid)
        if ok:
            with self._lock:
                account = self._find(row.account_id or "")
                if account is not None:
                    account["last_pid"] = 0
                    self._save_accounts()
                self.sessions = [r for r in self.sessions if r.process.pid != pid]
            self.log(f"Ended pid {pid}", "warning")
            return {"ok": True, "message": f"Ended pid {pid}"}
        self.log(f"Could not end pid {pid}: {message}", "error")
        return {"ok": False, "error": message}

    def set_pref(self, payload: dict) -> dict:
        key = str(payload.get("key") or "")
        value = payload.get("value")
        allowed = {
            "theme": lambda v: str(v)[:40],
            "language": lambda v: str(v)[:8],
            "animations": lambda v: bool(v),
        }
        if key not in allowed:
            return {"ok": False, "error": "Unknown preference."}
        previous = self.settings.get(key)
        self.settings[key] = allowed[key](value)
        failure = self._save_settings()
        if failure:
            if previous is None:
                self.settings.pop(key, None)
            else:
                self.settings[key] = previous
            return {"ok": False, "error": failure}
        return {"ok": True}

    def set_prefs(self, payload: dict) -> dict:
        for key in ("theme", "language", "animations"):
            if key in payload:
                result = self.set_pref({"key": key, "value": payload[key]})
                if not result["ok"]:
                    return result
        return {"ok": True, "message": "Settings saved"}

    def relogin_expired(self, payload: dict | None = None) -> dict:
        return {
            "ok": False,
            "error": (
                "Re-login from this window is not built yet — use the desktop window "
                "(python main.py) for the Web login flow."
            ),
        }

    def snapshot_for_tests(self) -> dict:
        """Deep copy used by tests to prove no cookie survives in a snapshot."""
        return copy.deepcopy(self.state())
