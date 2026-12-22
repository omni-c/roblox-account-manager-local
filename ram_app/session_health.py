# Local probing/classification intentionally contains unexpected OS failures.
# ruff: noqa: BLE001
"""Session health: egress fingerprint, failure diagnosis and safe re-checks.

Roblox binds a ``.ROBLOSECURITY`` login session to the network address it was
created from. When the egress address changes (VPN off/on, Wi-Fi/hotspot switch,
ISP re-numbering) Roblox can end that session server-side. No client can revive
such a session; the honest options are to stop provoking the revocation, to
explain it accurately, and to make signing in again one click.

This module therefore:

* derives a *local* egress fingerprint without contacting any third party
  (a UDP ``connect`` never sends a packet, it only asks the OS which local
  address the default route would use);
* records which fingerprint validated an account and when;
* blocks *automatic* session-replacing probes (``/v1`` maintenance) when the
  egress changed, because a refresh from a new address is exactly the request
  that can finish a session off;
* classifies validation results into actionable diagnoses;
* re-probes a rejection a bounded number of times, read-only, so a transient
  401 is not reported to the user as a dead account.

Everything here is pure logic plus one best-effort local socket probe, so it is
testable without Tk, Windows or the network.
"""
from __future__ import annotations

import hashlib
import socket
import time
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from .core import (
    ValidationResult,
    account_display_name,
    redact_text,
    validate_latest_cookie,
)

# A local address is not a secret, but it is user-network data: store a short
# hash instead of the address itself.
FINGERPRINT_LENGTH = 12
_RECENT_VALID_WINDOW = timedelta(days=7)
_SUSPICIOUS_VALID_WINDOW = timedelta(days=3)

KIND_VALID = "valid"
KIND_EXPIRED = "expired"
KIND_EXPIRED_NETWORK = "expired_network"
KIND_EXPIRED_RECENT = "expired_recent"
KIND_NETWORK = "network"
KIND_RATE_LIMIT = "rate_limit"
KIND_CHALLENGE = "challenge"
KIND_AMBIGUOUS = "ambiguous"
KIND_UNVERIFIED_ROTATION = "unverified_rotation"
KIND_UNKNOWN = "unknown"
KIND_NETWORK_CHANGED = "network_changed"

# Source strings double as i18n catalog keys (see ram_app/i18n.py).
TITLE_VALID = "Session valid"
TITLE_EXPIRED = "Session ended — sign in again"
TITLE_EXPIRED_NETWORK = "Session ended after a network change"
TITLE_EXPIRED_RECENT = "Session ended shortly after it worked"
TITLE_NETWORK = "Network problem — try again"
TITLE_RATE_LIMIT = "Roblox rate limit — try again later"
TITLE_CHALLENGE = "Roblox asked for a challenge — try again"
TITLE_AMBIGUOUS = "Ambiguous cookie response — nothing was changed"
TITLE_UNVERIFIED_ROTATION = "Cookie rotated; the new value is unverified"
TITLE_UNKNOWN = "Session state is inconclusive"
TITLE_NETWORK_CHANGED = "Network changed since this session was verified"

ADVICE_NETWORK = (
    "Roblox ties a login session to the IP address that created it. Turning a "
    "VPN/proxy off or on, switching Wi-Fi/hotspot, or a new ISP address changes "
    "that IP and can end the session. Keep one network while using the app, or "
    "sign in again on the network you will keep using."
)
ADVICE_RELOGIN = "Sign in again with Re-login; the account entry, alias and description are kept."
ADVICE_SHARED_COOKIE = (
    "Do not use the same cookie in a browser at the same time: Roblox rotates the "
    "newest value and can sign out the older copy."
)
ADVICE_RETRY = (
    "Roblox did not answer clearly (network, 429, 5xx or a CSRF challenge). This is "
    "not proof that the cookie expired. Try again later."
)
ADVICE_ROTATED = (
    "Roblox rotated the cookie, but the newest value was not validated, so it was "
    "not saved. Check again before launching."
)
ADVICE_AMBIGUOUS = (
    "Roblox returned conflicting session-cookie headers. Nothing was saved or "
    "marked expired; try again."
)
ADVICE_VALID = "No action needed."
ADVICE_NETWORK_CHANGED = (
    "This session was verified on a different egress address than the current one. "
    "Roblox may end the session when it is used from the new address, so automatic "
    "session refresh stays paused. Sign in again after you settle on one network "
    "to pin the session to that address."
)


@dataclass(frozen=True)
class SessionDiagnosis:
    """Actionable interpretation of one observed session result."""

    kind: str
    severity: str  # ok | warn | error | muted
    title: str
    advice: str
    relogin: bool = False
    retry: bool = False

    @property
    def needs_relogin(self) -> bool:
        return self.relogin


def _utc(moment: datetime) -> datetime:
    return moment.replace(tzinfo=UTC) if moment.tzinfo is None else moment.astimezone(UTC)


def parse_timestamp(value: object) -> datetime | None:
    """Parse one ISO timestamp without trusting stored file content."""
    if not isinstance(value, str) or not value or len(value) > 64:
        return None
    try:
        return _utc(datetime.fromisoformat(value.replace("Z", "+00:00")))  # noqa: FURB162
    except (TypeError, ValueError, OverflowError):
        return None


def _local_egress_ip() -> str:
    """Return the local address the default route uses, without sending data."""
    sock = None
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.settimeout(0.25)
        # UDP connect only resolves the route/interface; no packet is emitted.
        sock.connect(("1.1.1.1", 53))
        return str(sock.getsockname()[0] or "")
    except Exception:
        return ""
    finally:
        if sock is not None:
            try:
                sock.close()
            except Exception:  # noqa: S110
                pass


def egress_fingerprint() -> str:
    """Short, non-reversible fingerprint of the current egress interface.

    Returns ``""`` when the OS cannot answer; callers must treat that as
    "unknown" rather than "changed"/"unchanged". A loopback or wildcard answer
    is also unknown, because it carries no routing information.
    """
    address = _local_egress_ip()
    if not address or address.startswith("127.") or address == "0.0.0.0":
        return ""
    return hashlib.sha256(address.encode("utf-8")).hexdigest()[:FINGERPRINT_LENGTH]


class EgressTracker:
    """Cache the local fingerprint briefly so UI refreshes stay cheap.

    The probe is a local routing lookup (no packets, no third-party service).
    A short TTL keeps a VPN toggle visible within a minute without touching the
    network on every row repaint.
    """

    def __init__(self, ttl: float = 45.0, probe=egress_fingerprint,
                 clock=time.monotonic):
        self.ttl = max(0.0, float(ttl))
        self._probe = probe
        self._clock = clock
        self._value = ""
        self._stamp: float | None = None

    def current(self, force: bool = False) -> str:
        moment = self._clock()
        if (not force and self._stamp is not None
                and moment - self._stamp < self.ttl):
            return self._value
        try:
            value = self._probe()
        except Exception:
            value = ""
        self._value = value if isinstance(value, str) else ""
        self._stamp = moment
        return self._value

    def invalidate(self) -> None:
        self._stamp = None
        self._value = ""


def network_changed_since_valid(account: dict, fingerprint: str) -> bool:
    """Whether the egress differs from the one that last validated this account.

    Unknown fingerprints are never reported as a change; the stored value is
    only compared with a real, current one.
    """
    if not fingerprint or not isinstance(account, dict):
        return False
    stored = account.get("valid_network")
    if not isinstance(stored, str) or not stored:
        return False
    return stored != fingerprint


def is_recently_valid(account: dict, now: datetime | None = None,
                      window: timedelta = _SUSPICIOUS_VALID_WINDOW) -> bool:
    moment = _utc(now or datetime.now(UTC))
    seen = parse_timestamp(account.get("last_valid_at")) if isinstance(account, dict) else None
    if seen is None:
        return False
    return timedelta(0) <= moment - seen <= window


def record_session_success(account: dict, fingerprint: str,
                           now: datetime | None = None) -> None:
    """Remember that this account was validated on this egress and when."""
    if not isinstance(account, dict):
        return
    moment = _utc(now or datetime.now(UTC)).isoformat(timespec="seconds")
    account["last_valid_at"] = moment
    if fingerprint:
        account["valid_network"] = fingerprint
    account["session_note"] = KIND_VALID
    account["session_note_at"] = moment


def record_session_failure(account: dict, diagnosis: SessionDiagnosis,
                           now: datetime | None = None) -> None:
    if not isinstance(account, dict) or not isinstance(diagnosis, SessionDiagnosis):
        return
    account["session_note"] = diagnosis.kind
    account["session_note_at"] = _utc(
        now or datetime.now(UTC),
    ).isoformat(timespec="seconds")


def clear_session_note(account: dict) -> None:
    if isinstance(account, dict):
        account["session_note"] = ""


def automatic_probe_allowed(account: dict, fingerprint: str) -> tuple[bool, str]:
    """Whether a background/session-replacing probe is safe to send now.

    Only automatic callers use this. An account already confirmed expired is not
    probed again, and a changed egress blocks automatic refresh: that POST
    replaces the live session and can finish off a session Roblox is about to
    revoke because the address moved.
    """
    if not isinstance(account, dict):
        return False, "invalid_account"
    if account.get("status") == "expired":
        return False, "already_expired"
    if network_changed_since_valid(account, fingerprint):
        return False, "network_changed"
    return True, ""


def unverified_rotation_diagnosis() -> SessionDiagnosis:
    """Diagnosis for a rotation that was seen but could not be validated/saved."""
    return SessionDiagnosis(
        KIND_UNVERIFIED_ROTATION, "warn", TITLE_UNVERIFIED_ROTATION, ADVICE_ROTATED,
        retry=True,
    )


def _diagnose_http_unknown(result: ValidationResult) -> SessionDiagnosis:
    status = result.http_status
    if status == 429:
        return SessionDiagnosis(KIND_RATE_LIMIT, "warn", TITLE_RATE_LIMIT, ADVICE_RETRY, retry=True)
    if status == 0 or status >= 500:
        return SessionDiagnosis(KIND_NETWORK, "warn", TITLE_NETWORK, ADVICE_RETRY, retry=True)
    if status in (401, 403):
        return SessionDiagnosis(KIND_CHALLENGE, "warn", TITLE_CHALLENGE, ADVICE_RETRY, retry=True)
    if result.rotated_cookie and not result.validated_cookie:
        return unverified_rotation_diagnosis()
    return SessionDiagnosis(KIND_UNKNOWN, "warn", TITLE_UNKNOWN, ADVICE_RETRY, retry=True)


def diagnose_validation(result: ValidationResult, *, network_changed: bool = False,
                        last_valid_at: object = "", now: datetime | None = None,
                        ) -> SessionDiagnosis:
    """Classify one identity check into a user-facing, actionable diagnosis."""
    if result is None or not isinstance(result, ValidationResult):
        return SessionDiagnosis(KIND_UNKNOWN, "warn", TITLE_UNKNOWN, ADVICE_RETRY, retry=True)
    if result.cookie_ambiguous:
        return SessionDiagnosis(
            KIND_AMBIGUOUS, "warn", TITLE_AMBIGUOUS, ADVICE_AMBIGUOUS, retry=True,
        )
    if result.ok:
        return SessionDiagnosis(KIND_VALID, "ok", TITLE_VALID, ADVICE_VALID)
    if result.status == "expired":
        if network_changed:
            return SessionDiagnosis(
                KIND_EXPIRED_NETWORK, "error", TITLE_EXPIRED_NETWORK,
                f"{ADVICE_NETWORK} {ADVICE_RELOGIN}", relogin=True,
            )
        seen = parse_timestamp(last_valid_at)
        moment = _utc(now or datetime.now(UTC))
        if seen is not None and timedelta(0) <= moment - seen <= _RECENT_VALID_WINDOW:
            return SessionDiagnosis(
                KIND_EXPIRED_RECENT, "error", TITLE_EXPIRED_RECENT,
                f"{ADVICE_RELOGIN} {ADVICE_NETWORK} {ADVICE_SHARED_COOKIE}", relogin=True,
            )
        return SessionDiagnosis(
            KIND_EXPIRED, "error", TITLE_EXPIRED, f"{ADVICE_RELOGIN} {ADVICE_SHARED_COOKIE}",
            relogin=True,
        )
    return _diagnose_http_unknown(result)


def describe_account(account: dict, fingerprint: str = "",
                     now: datetime | None = None) -> SessionDiagnosis:
    """Diagnosis from stored state only (used by the Session Doctor view)."""
    if not isinstance(account, dict):
        return SessionDiagnosis(KIND_UNKNOWN, "muted", TITLE_UNKNOWN, ADVICE_RETRY, retry=True)
    status = account.get("status")
    note = account.get("session_note")
    changed = network_changed_since_valid(account, fingerprint)
    if status == "expired":
        if changed or note == KIND_EXPIRED_NETWORK:
            return SessionDiagnosis(
                KIND_EXPIRED_NETWORK, "error", TITLE_EXPIRED_NETWORK,
                f"{ADVICE_NETWORK} {ADVICE_RELOGIN}", relogin=True,
            )
        if is_recently_valid(account, now, _RECENT_VALID_WINDOW):
            return SessionDiagnosis(
                KIND_EXPIRED_RECENT, "error", TITLE_EXPIRED_RECENT,
                f"{ADVICE_RELOGIN} {ADVICE_NETWORK} {ADVICE_SHARED_COOKIE}", relogin=True,
            )
        return SessionDiagnosis(
            KIND_EXPIRED, "error", TITLE_EXPIRED, f"{ADVICE_RELOGIN} {ADVICE_SHARED_COOKIE}",
            relogin=True,
        )
    if status == "valid":
        if changed:
            return SessionDiagnosis(
                KIND_NETWORK_CHANGED, "warn", TITLE_NETWORK_CHANGED,
                ADVICE_NETWORK_CHANGED,
            )
        return SessionDiagnosis(KIND_VALID, "ok", TITLE_VALID, ADVICE_VALID)
    if note == KIND_AMBIGUOUS:
        return SessionDiagnosis(
            KIND_AMBIGUOUS, "warn", TITLE_AMBIGUOUS, ADVICE_AMBIGUOUS, retry=True,
        )
    if note == KIND_UNVERIFIED_ROTATION:
        return SessionDiagnosis(
            KIND_UNVERIFIED_ROTATION, "warn", TITLE_UNVERIFIED_ROTATION, ADVICE_ROTATED,
            retry=True,
        )
    if note == KIND_RATE_LIMIT:
        return SessionDiagnosis(KIND_RATE_LIMIT, "warn", TITLE_RATE_LIMIT, ADVICE_RETRY, retry=True)
    if note == KIND_NETWORK:
        return SessionDiagnosis(KIND_NETWORK, "warn", TITLE_NETWORK, ADVICE_RETRY, retry=True)
    if note == KIND_CHALLENGE:
        return SessionDiagnosis(KIND_CHALLENGE, "warn", TITLE_CHALLENGE, ADVICE_RETRY, retry=True)
    if changed:
        return SessionDiagnosis(
            KIND_NETWORK_CHANGED, "warn", TITLE_NETWORK_CHANGED, ADVICE_NETWORK_CHANGED,
        )
    return SessionDiagnosis(KIND_UNKNOWN, "muted", TITLE_UNKNOWN, ADVICE_RETRY, retry=True)


REPORT_HEADER = "Roblox Account Manager — session diagnosis report"
REPORT_EXCLUSION_NOTE = (
    "Cookies, cookie values, e-mail addresses and local file paths are not "
    "included in this report."
)


_SAFE_ERROR_WORDS = frozenset({
    "http", "https", "status", "code", "error", "errors", "failed", "failure",
    "timeout", "timed", "out", "network", "unreachable", "dns", "tls", "ssl",
    "redirect", "challenge", "csrf", "token", "invalid", "not", "authenticated",
    "unauthorized", "forbidden", "unknown", "response", "empty", "cookie",
    "rate", "limit", "too", "many", "requests", "server", "client", "session",
    "expired", "missing", "denied", "connection", "reset", "refused", "aborted",
    "closed", "retry", "later", "json", "html", "unexpected", "no", "is", "the",
    "a", "an", "to", "of", "for", "and", "or", "after", "before", "while",
    "could", "cannot", "be", "was", "were", "has", "have", "had", "returned",
    "received", "redirected", "mismatch", "ambiguous", "rotation", "rejected",
    "login", "verification", "captcha", "browser", "tracker",
})
_REDACTED_LABELS = frozenset({"<redacted>", "<redacted-cookie>", "<redacted-token>"})


def sanitize_error(value: object, limit: int = 300) -> str:
    """Reduce a validation error to something safe to paste into a report.

    A support report leaves the machine, so free text is filtered by whitelist:
    HTTP numbers, status words and the diagnoses this app emits survive, while
    cookies, tokens, hashes and opaque identifiers are replaced. Redaction is
    applied first, then anything unrecognised becomes ``<redacted>``.
    """
    text = redact_text(_one_line(value, 400))
    kept = []
    for token in text.split():
        core = token.strip(".,;:()[]'\"")
        safe = (
            core in _REDACTED_LABELS
            or core.lower() in _SAFE_ERROR_WORDS
            or core.isdigit()
            or len(core) <= 2
        )
        kept.append(token if safe else "<redacted>")
    return _one_line(" ".join(kept), limit)


def _one_line(value: object, limit: int = 400) -> str:
    text = " ".join(str(value if value is not None else "").split())
    return text[:limit]


def build_report(accounts, *, fingerprint: str = "", version: str = "",
                 now: datetime | None = None) -> str:
    """Plain-text diagnosis export, safe to share.

    Only derived facts are written: status, diagnosis, timestamps and the short
    egress hash. Cookie material, encrypted blobs, e-mail addresses and paths
    are deliberately excluded, and free text (``last_error``) is redacted.
    """
    moment = _utc(now or datetime.now(UTC))
    rows = list(accounts)
    valid = sum(1 for account in rows if account.get("status") == "valid")
    expired = sum(1 for account in rows if account.get("status") == "expired")
    unchecked = len(rows) - valid - expired
    lines = [
        REPORT_HEADER,
        f"Generated: {moment.isoformat(timespec='seconds')}",
        f"App version: {version or 'unknown'}",
        f"Network code (current run): {fingerprint or 'unavailable'}",
        (f"Accounts: {len(rows)} ({valid} valid, {expired} expired, "
         f"{unchecked} not checked)"),
        "",
    ]
    for index, account in enumerate(rows, start=1):
        diagnosis = describe_account(account, fingerprint)
        lines.append(f"[{index}] {_one_line(account_display_name(account), 120)}")
        lines.append(f"    Status: {_one_line(account.get('status') or 'unknown', 40)}")
        lines.append(f"    Diagnosis: {_one_line(diagnosis.title)} ({diagnosis.kind})")
        lines.append(f"    Severity: {diagnosis.severity}")
        lines.append(
            f"    Last verified: {_one_line(account.get('last_valid_at') or 'not recorded', 60)}"
        )
        lines.append(
            "    Verified on network: "
            + _one_line(account.get("valid_network") or "not recorded", 40)
        )
        note = account.get("session_note")
        if note:
            stamp = _one_line(account.get("session_note_at") or "", 60)
            lines.append(
                f"    Session note: {_one_line(note, 60)}" + (f" (at {stamp})" if stamp else "")
            )
        if account.get("last_error"):
            lines.append(f"    Last error (sanitized): {sanitize_error(account['last_error'])}")
        lines.append(f"    Advice: {_one_line(diagnosis.advice)}")
        lines.append("")
    lines.append(REPORT_EXCLUSION_NOTE)
    return "\n".join(lines) + "\n"


def needs_rejection_recheck(account: dict, fingerprint: str = "",
                            now: datetime | None = None) -> bool:
    """Whether a 401 deserves a bounded read-only re-check before being labelled.

    A cookie that was validated on this same egress very recently, or one whose
    egress just changed, is exactly where a stale/racing probe looks like an
    expiry. Dead accounts are cheap to rule out with one extra GET; a false
    "Expired" row costs the user a full manual login.
    """
    if not isinstance(account, dict):
        return False
    if network_changed_since_valid(account, fingerprint):
        return True
    return is_recently_valid(account, now)


def recheck_rejection(api, cookie: str, rejected: ValidationResult, *,
                      attempts: int = 2, delay: float = 0.9, sleep=time.sleep,
                      lock=None) -> ValidationResult:
    """Re-probe a known rejection; a later success wins, else keep the rejection.

    Only ``GET /v1/users/authenticated`` (idempotent, read-only) is repeated, so
    this cannot rotate, refresh or otherwise mutate the live session. When no
    re-check succeeds the original rejection is returned unchanged, preserving
    its exact-cookie provenance and error evidence.
    """
    if not isinstance(rejected, ValidationResult) or rejected.cookie_ambiguous:
        return rejected
    if rejected.ok:
        return rejected
    for index in range(max(0, int(attempts))):
        if delay > 0:
            try:
                sleep(delay * (index + 1))
            except Exception:  # noqa: S110
                pass
        try:
            if lock is not None:
                with lock:
                    probe = validate_latest_cookie(api, cookie)
            else:
                probe = validate_latest_cookie(api, cookie)
        except Exception:  # noqa: S112
            # A transport failure during a re-check must not upgrade or clear
            # the original authoritative rejection.
            continue
        if probe.ok:
            return probe
    return rejected
