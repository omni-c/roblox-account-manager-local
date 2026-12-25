# Network/crypto boundaries intentionally contain and sanitize unexpected failures.
# ruff: noqa: BLE001
"""Periodic .ROBLOSECURITY rotation maintenance and exact-cookie metadata.

Roblox staff recommended POST /v1/session/refresh as the periodic workaround for
endpoints that do not emit rotation headers. This module never treats a transport
failure or a non-identity 401 as proof of expiration.
"""
from __future__ import annotations

import hashlib
import hmac
import json
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from .core import (
    ApiResult,
    CookieError,
    RobloxAPI,
    ValidationResult,
    normalize_cookie,
    redact_text,
    safe_exception,
    validate_latest_cookie,
    validation_covers_cookie,
    validation_rejects_cookie,
)

MAINTENANCE_INTERVAL = timedelta(hours=6)
MAINTENANCE_RETRY_DELAY = timedelta(minutes=15)
MAINTENANCE_RETRY_DELAY_TRANSPORT = timedelta(minutes=30)
MAINTENANCE_RETRY_DELAY_RATE_LIMIT = timedelta(minutes=45)
MAINTENANCE_EXPIRY_SKEW = timedelta(minutes=5)
METADATA_VERSION = 1
_METADATA_FIELDS = ("maintained_at", "expires_at", "retry_after")


@dataclass
class MaintenanceResult:
    status: str  # valid | expired | unknown
    cookie: str | None = None
    user: dict | None = None
    error: str = ""
    http_status: int = 0
    cookie_expires_at: str = ""
    maintained: bool = False
    validated: bool = False
    auth_error: bool = False


def _utc(moment: datetime) -> datetime:
    if moment.tzinfo is None:
        return moment.replace(tzinfo=UTC)
    return moment.astimezone(UTC)


def _iso(moment: datetime) -> str:
    return _utc(moment).isoformat(timespec="seconds")


def _parse_time(value: object) -> datetime | None:
    if not isinstance(value, str) or not value or len(value) > 100:
        return None
    try:
        return _utc(datetime.fromisoformat(value))
    except (TypeError, ValueError, OverflowError):
        return None


def _fingerprint(cookie: str) -> str:
    normalized = normalize_cookie(cookie)
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def _same_cookie(left: str | None, right: str | None) -> bool:
    if not left or not right:
        return False
    try:
        return hmac.compare_digest(normalize_cookie(left), normalize_cookie(right))
    except CookieError:
        return False


def write_cookie_metadata(crypto, account: dict, cookie: str, *, maintained_at: str = "",
                          expires_at: str = "", retry_after: str = "") -> None:
    """Encrypt schedule metadata and bind it to the exact cookie fingerprint.

    The fingerprint is inside the DPAPI payload as well; accounts.json contains
    neither the cookie nor a plaintext credential-derived identifier.
    """
    payload = {"version": METADATA_VERSION, "cookie_sha256": _fingerprint(cookie)}
    for field, value in (("maintained_at", maintained_at), ("expires_at", expires_at),
                         ("retry_after", retry_after)):
        if value and _parse_time(value) is not None:
            payload[field] = value
    encoded = json.dumps(payload, separators=(",", ":"), sort_keys=True)
    account["cookie_meta_enc"] = crypto.encrypt(encoded)


def read_cookie_metadata(crypto, account: dict, cookie: str) -> dict:
    """Return metadata only when it decrypts and matches this exact cookie."""
    try:
        stored = account.get("cookie_meta_enc", "")
        if not stored:
            return {}
        payload = json.loads(crypto.decrypt(stored))
        if not isinstance(payload, dict) or payload.get("version") != METADATA_VERSION:
            return {}
        fingerprint = payload.get("cookie_sha256")
        if not isinstance(fingerprint, str) or not hmac.compare_digest(
            fingerprint, _fingerprint(cookie),
        ):
            return {}
        return {
            field: payload[field]
            for field in _METADATA_FIELDS
            if isinstance(payload.get(field), str) and payload[field]
        }
    except Exception:
        return {}


def clear_cookie_metadata(account: dict) -> None:
    account["cookie_meta_enc"] = ""


def _account_spread_seconds(account: dict, modulo: int) -> int:
    """Deterministic per-account offset in [0, modulo) seconds.

    Derived from the stable account id (never the rotating cookie), so the
    spread survives cookie rotation and restarts without stored state.
    Accounts without an id spread to 0 (due immediately, legacy behavior).
    """
    raw = str(account.get("id") or "")
    if not raw or modulo <= 0:
        return 0
    digest = hashlib.sha256(raw.encode("utf-8")).digest()
    return int.from_bytes(digest[:4], "big") % modulo


def maintenance_due(account: dict, cookie: str, now: datetime | None = None,
                    crypto=None) -> bool:
    """Whether rotation maintenance is due for this exact account credential.

    UI callers pass their DPAPI ``crypto`` explicitly. Without it, encrypted
    schedule metadata cannot be read and the fail-safe answer is due (subject to
    the account not already being confirmed expired).
    """
    if account.get("status") == "expired":
        return False
    try:
        normalize_cookie(cookie)
    except CookieError:
        return False
    moment = _utc(now or datetime.now(UTC))
    metadata = read_cookie_metadata(crypto, account, cookie) if crypto is not None else {}
    retry_after = _parse_time(metadata.get("retry_after"))
    if retry_after and moment < retry_after:
        return False
    expires_at = _parse_time(metadata.get("expires_at"))
    if expires_at and expires_at <= moment + MAINTENANCE_EXPIRY_SKEW:
        return True
    maintained_at = _parse_time(metadata.get("maintained_at"))
    interval_s = int(MAINTENANCE_INTERVAL.total_seconds())
    if maintained_at is None:
        # First-ever maintenance for this account: spread deterministically
        # across the current interval window (epoch-aligned). Enabling
        # maintenance — or importing many accounts — therefore never fires
        # every account at startup; each becomes due at its own offset.
        epoch = int(moment.timestamp())
        window_start = epoch - (epoch % interval_s)
        return epoch >= window_start + _account_spread_seconds(account, interval_s)
    # Recurring cadence plus a stable per-account offset (0-30 min) so a
    # cohort maintained together does not become due together again.
    offset = timedelta(seconds=_account_spread_seconds(account, 1800))
    return maintained_at + MAINTENANCE_INTERVAL + offset <= moment


def _retry_delay_for(result: MaintenanceResult) -> timedelta:
    """Backoff before the next maintenance attempt, by failure kind.

    Rate limiting gets the longest pause (retrying into a 429 only extends
    it), transport failures a medium one, everything else the base delay.
    """
    if result.http_status == 429:
        return MAINTENANCE_RETRY_DELAY_RATE_LIMIT
    if result.http_status == 0:
        return MAINTENANCE_RETRY_DELAY_TRANSPORT
    return MAINTENANCE_RETRY_DELAY


def write_maintenance_result_metadata(crypto, account: dict, cookie: str,
                                      result: MaintenanceResult,
                                      now: datetime | None = None) -> None:
    moment = _utc(now or datetime.now(UTC))
    same_cookie = _same_cookie(result.cookie, cookie)
    maintained = bool(
        same_cookie and result.maintained and result.validated and result.status == "valid"
    )
    write_cookie_metadata(
        crypto, account, cookie,
        maintained_at=_iso(moment) if maintained else "",
        expires_at=result.cookie_expires_at if same_cookie else "",
        retry_after="" if maintained else _iso(moment + _retry_delay_for(result)),
    )


def _error_text(*values: object) -> str:
    parts = []
    for value in values:
        text = redact_text(value, 240).strip()
        if text and text not in parts:
            parts.append(text)
    return " | ".join(parts)[:500]


def _outcome(validation: ValidationResult, fallback_cookie: str,
             refresh: ApiResult, refresh_succeeded: bool,
             original_cookie: str) -> MaintenanceResult:
    if getattr(validation, "cookie_ambiguous", False):
        return MaintenanceResult(
            "unknown", cookie=None,
            error=_error_text(validation.error, refresh.error, "Ambiguous cookie scope; validation stopped."),
            http_status=validation.http_status or refresh.status,
        )
    raw_candidate = validation.rotated_cookie or validation.validated_cookie or fallback_cookie
    malformed_candidate = False
    try:
        candidate = normalize_cookie(raw_candidate)
    except CookieError:
        candidate = fallback_cookie
        malformed_candidate = True
    covered = validation_covers_cookie(validation, candidate)
    http_status = validation.http_status or refresh.status

    # Expiry from validation belongs to its newest rotation. Only fall back to
    # the refresh expiry when that exact credential is still the candidate.
    expiry = "" if malformed_candidate else validation.cookie_expires_at
    if (
        not expiry and not malformed_candidate
        and (_same_cookie(candidate, refresh.value)
             or _same_cookie(candidate, refresh.rotated_cookie))
    ):
        expiry = refresh.cookie_expires_at

    if validation.status == "expired":
        # Do not overwrite the stored credential with a rejected replacement.
        # Mark the stored original expired only when the authoritative identity
        # chain actually rejected/invalidated that exact value; rejection of only
        # a replacement remains inconclusive for the older credential on disk.
        legacy_probe = original_cookie if _same_cookie(fallback_cookie, original_cookie) else None
        confirmed = validation_rejects_cookie(
            validation, original_cookie, legacy_cookie=legacy_probe,
        )
        if confirmed:
            return MaintenanceResult(
                "expired", cookie=None, error=_error_text(validation.error, refresh.error),
                http_status=http_status, auth_error=True,
            )
        notice = (
            "The replacement was rejected; the stored cookie was not confirmed "
            "expired and no replacement was saved."
        )
        return MaintenanceResult(
            "unknown", cookie=None,
            error=_error_text(validation.error, refresh.error, notice),
            http_status=http_status, auth_error=False,
        )
    if validation.ok and covered:
        maintained = bool(refresh_succeeded and refresh.ok)
        return MaintenanceResult(
            "valid", cookie=candidate, user=validation.user,
            error="" if maintained else _error_text(refresh.error, validation.error),
            http_status=http_status, cookie_expires_at=expiry,
            maintained=maintained, validated=True,
        )
    notice = "The newest replacement still needs validation." if validation.ok else ""
    return MaintenanceResult(
        "unknown", cookie=candidate,
        error=_error_text(validation.error, refresh.error, notice),
        http_status=http_status, cookie_expires_at=expiry,
        maintained=False, validated=False, auth_error=False,
    )


def maintain_session(api: RobloxAPI, cookie: str) -> MaintenanceResult:
    """Refresh rotation through v1, then validate the exact newest credential."""
    try:
        original = normalize_cookie(cookie)
    except CookieError as exc:
        return MaintenanceResult("unknown", error=str(exc))
    try:
        refreshed = api.refresh_rotation(original)
    except Exception as exc:
        refreshed = ApiResult(False, error=safe_exception(exc))

    if getattr(refreshed, "cookie_ambiguous", False):
        return MaintenanceResult(
            "unknown", cookie=None,
            error=_error_text(refreshed.error, "Ambiguous cookie scope; maintenance stopped."),
            http_status=refreshed.status,
        )
    candidate = (refreshed.value if refreshed.ok and refreshed.value else "") or refreshed.rotated_cookie
    probe_cookie = candidate or original
    try:
        validation = validate_latest_cookie(api, probe_cookie)
    except Exception as exc:
        validation = ValidationResult("unknown", error=safe_exception(exc))
    return _outcome(validation, probe_cookie, refreshed, bool(candidate), original)
