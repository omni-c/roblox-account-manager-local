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
import socket
import time
import urllib.request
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

# An authoritative identity rejection is only treated as proof of expiry when
# it repeats in an independent probe at least this long after the first one.
# A single 401 inside one network window (e.g. the user just toggled a VPN off
# and the exit IP changed mid-check) is recorded as a "strike" and rechecked
# automatically instead of marking the account expired.
EXPIRY_PROBE_MIN_INTERVAL = timedelta(minutes=2)
EXPIRY_PROBES_REQUIRED = 2

# Network-context suspects (rejected from a network the cookie never
# validated on) are rechecked on this cadence until the validated
# network returns or a probe succeeds there.
NETWORK_RECHECK_INTERVAL = timedelta(seconds=60)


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


def _read_raw_payload(crypto, account: dict) -> dict:
    """Decrypt the stored metadata payload without fingerprint filtering."""
    try:
        stored = account.get("cookie_meta_enc", "")
        if not stored:
            return {}
        payload = json.loads(crypto.decrypt(stored))
        if not isinstance(payload, dict) or payload.get("version") != METADATA_VERSION:
            return {}
        return payload
    except Exception:
        return {}


def _validated_expiry_evidence(payload: dict) -> tuple[int, str]:
    strikes = payload.get("expiry_strikes")
    if not isinstance(strikes, int) or isinstance(strikes, bool) or not (0 < strikes <= 99):
        return 0, ""
    first_seen = payload.get("expiry_first_seen")
    if not isinstance(first_seen, str) or _parse_time(first_seen) is None:
        return 0, ""
    return strikes, first_seen


def write_cookie_metadata(crypto, account: dict, cookie: str, *, maintained_at: str = "",
                          expires_at: str = "", retry_after: str = "",
                          expiry_strikes: int = -1, expiry_first_seen: str = "",
                          net_ctx: str | None = None,
                          net_probe_at: str | None = None) -> None:
    """Encrypt schedule metadata and bind it to the exact cookie fingerprint.

    The fingerprint is inside the DPAPI payload as well; accounts.json contains
    neither the cookie nor a plaintext credential-derived identifier.

    ``expiry_strikes=-1`` (the default for routine schedule writes) preserves
    any expiry evidence already bound to this exact credential; ``0`` clears
    it and a positive value replaces it. ``net_ctx``/``net_probe_at`` follow
    the same pattern via ``None`` = preserve, ``""`` = clear, value = set.
    """
    payload = {"version": METADATA_VERSION, "cookie_sha256": _fingerprint(cookie)}
    for field, value in (("maintained_at", maintained_at), ("expires_at", expires_at),
                         ("retry_after", retry_after)):
        if value and _parse_time(value) is not None:
            payload[field] = value
    old = _read_raw_payload(crypto, account)
    old_fingerprint = old.get("cookie_sha256")
    same_credential = isinstance(old_fingerprint, str) and hmac.compare_digest(
        old_fingerprint, payload["cookie_sha256"],
    )
    if expiry_strikes > 0:
        payload["expiry_strikes"] = int(expiry_strikes)
        if _parse_time(expiry_first_seen) is not None:
            payload["expiry_first_seen"] = expiry_first_seen
    elif expiry_strikes < 0 and same_credential:
        strikes, first_seen = _validated_expiry_evidence(old)
        if strikes:
            payload["expiry_strikes"] = strikes
            payload["expiry_first_seen"] = first_seen
    final_net_ctx = net_ctx
    if final_net_ctx is None and same_credential:
        final_net_ctx = old.get("net_ctx") if isinstance(old.get("net_ctx"), str) else ""
    if isinstance(final_net_ctx, str) and 8 <= len(final_net_ctx) <= 64:
        payload["net_ctx"] = final_net_ctx
    final_net_probe_at = net_probe_at
    if final_net_probe_at is None and same_credential:
        final_net_probe_at = (
            old.get("net_probe_at") if isinstance(old.get("net_probe_at"), str) else ""
        )
    if isinstance(final_net_probe_at, str) and _parse_time(final_net_probe_at) is not None:
        payload["net_probe_at"] = final_net_probe_at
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
        result = {
            field: payload[field]
            for field in _METADATA_FIELDS
            if isinstance(payload.get(field), str) and payload[field]
        }
        strikes, first_seen = _validated_expiry_evidence(payload)
        if strikes:
            result["expiry_strikes"] = strikes
            result["expiry_first_seen"] = first_seen
        net_ctx = payload.get("net_ctx")
        if isinstance(net_ctx, str) and 8 <= len(net_ctx) <= 64:
            result["net_ctx"] = net_ctx
        net_probe_at = payload.get("net_probe_at")
        if isinstance(net_probe_at, str) and _parse_time(net_probe_at) is not None:
            result["net_probe_at"] = net_probe_at
        return result
    except Exception:
        return {}


def clear_cookie_metadata(account: dict) -> None:
    account["cookie_meta_enc"] = ""


def clear_schedule_preserving_expiry(crypto, account: dict, cookie: str) -> None:
    """Drop schedule metadata after an observed-but-unsaved rotation.

    Expiry strikes and the validated-network context are bound to the cookie
    actually stored in DPAPI, which does not change when a rejected/
    unvalidated replacement is discarded — so that evidence must survive the
    schedule reset. (When the replacement IS saved, callers use plain
    ``clear_cookie_metadata`` instead; the new credential's fingerprint makes
    old evidence inert anyway.)
    """
    strikes, first_seen = expiry_probe_state(crypto, account, cookie)
    metadata = read_cookie_metadata(crypto, account, cookie)
    net_ctx = str(metadata.get("net_ctx") or "")
    net_probe_at = str(metadata.get("net_probe_at") or "")
    clear_cookie_metadata(account)
    if strikes and first_seen is not None:
        write_cookie_metadata(
            crypto, account, cookie,
            expiry_strikes=strikes, expiry_first_seen=first_seen.isoformat(),
            net_ctx=net_ctx, net_probe_at=net_probe_at,
        )
    elif net_ctx or net_probe_at:
        write_cookie_metadata(
            crypto, account, cookie,
            expiry_strikes=0, net_ctx=net_ctx, net_probe_at=net_probe_at,
        )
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
    valid_ctx = str(metadata.get("net_ctx") or "")
    if valid_ctx:
        ctx = network_context()
        if ctx and ctx != valid_ctx:
            # Cookie last validated on another network (VPN on/off, different
            # ISP/country): do not burn maintenance probes from here — they
            # can only come back inconclusive. Due again once the validated
            # network context is back (seen on the next timer pass).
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


def expiry_probe_state(crypto, account: dict, cookie: str) -> tuple[int, datetime | None]:
    """Return (strikes, first_seen) expiry evidence bound to this exact cookie."""
    if crypto is None:
        return 0, None
    metadata = read_cookie_metadata(crypto, account, cookie)
    strikes = metadata.get("expiry_strikes") or 0
    return int(strikes), _parse_time(metadata.get("expiry_first_seen"))


def validated_network_state(crypto, account: dict, cookie: str,
                            current_context: str | None = None) -> tuple[str, str]:
    """Compare this cookie's last validated network with the current one.

    Returns ``("match" | "different" | "unknown", net_probe_at_iso)``. The
    VPN-toggle scenario (validated on VPN exit A, checked from home/VPN-off
    exit B) reports "different": a rejection from here is inconclusive by
    design, never expiry evidence — the details panel shows this so users
    stop relogging into the flip-flop that kills sessions server-side.
    """
    if crypto is None:
        return "unknown", ""
    metadata = read_cookie_metadata(crypto, account, cookie)
    valid_ctx = str(metadata.get("net_ctx") or "")
    probe_at = str(metadata.get("net_probe_at") or "")
    ctx = current_context if current_context is not None else network_context()
    if not valid_ctx or not ctx:
        return "unknown", probe_at
    return ("match" if ctx == valid_ctx else "different"), probe_at


def expiry_recheck_due(crypto, account: dict, cookie: str,
                       now: datetime | None = None) -> bool:
    """Whether a suspect account is due for its independent confirmation probe.

    The caller is responsible for skipping accounts already confirmed expired
    or busy with another operation.
    """
    moment = _utc(now or datetime.now(UTC))
    strikes, first_seen = expiry_probe_state(crypto, account, cookie)
    if (strikes >= 1 and first_seen is not None
            and moment - first_seen >= EXPIRY_PROBE_MIN_INTERVAL):
        return True
    metadata = read_cookie_metadata(crypto, account, cookie)
    net_probe_at = _parse_time(metadata.get("net_probe_at"))
    return (
        net_probe_at is not None
        and moment - net_probe_at >= NETWORK_RECHECK_INTERVAL
    )
def _write_metadata_preserving_schedule(crypto, account: dict, cookie: str,
                                        metadata: dict, **overrides) -> None:
    write_cookie_metadata(
        crypto, account, cookie,
        maintained_at=overrides.get("maintained_at", metadata.get("maintained_at", "")),
        expires_at=overrides.get("expires_at", metadata.get("expires_at", "")),
        retry_after=overrides.get("retry_after", metadata.get("retry_after", "")),
        expiry_strikes=overrides.get("expiry_strikes", -1),
        expiry_first_seen=overrides.get("expiry_first_seen", ""),
        net_ctx=overrides.get("net_ctx", None),
        net_probe_at=overrides.get("net_probe_at", None),
    )
def _primary_egress_ip() -> str:
    """Local IP of the default-route interface (UDP connect sends nothing)."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.connect(("8.8.8.8", 80))
            return str(sock.getsockname()[0])
    except OSError:
        return ""


_public_ip_cache: tuple[float, str] = (0.0, "")


def _public_ip() -> str:
    """Best-effort public egress IP, cached briefly; "" when unavailable."""
    global _public_ip_cache
    now = time.monotonic()
    stamp, cached = _public_ip_cache
    if cached and now - stamp < 60:
        return cached
    if not cached and now - stamp < 20:
        return ""
    value = ""
    try:
        request = urllib.request.Request(
            "https://api.ipify.org?format=json",
            headers={"User-Agent": "RobloxAccountManager network context"},
        )
        with urllib.request.urlopen(request, timeout=3) as response:
            payload = json.loads(response.read(256).decode("utf-8", "ignore"))
        candidate = str(payload.get("ip") or "").strip().lower()
        if candidate and all(ch in "0123456789abcdef:." for ch in candidate):
            value = candidate
    except Exception:
        value = ""
    _public_ip_cache = (now, value)
    return value


_context_extra = ""


def set_network_context_extra(value: str) -> None:
    """Fold an app-level egress identity (e.g. the active route proxy) into
    ``network_context``. The UI sets this while the Singapore route handles
    Roblox traffic: local interfaces and the direct public IP cannot see a
    proxy exit change, but Roblox sessions react to it — a winner/proxy
    switch must look like a network change, not like repeated rejections
    on the validated network. In-memory only; "" restores direct context.
    """
    global _context_extra
    _context_extra = str(value or "")[:256]


def network_context() -> str:
    """Fingerprint of the current network path (interfaces + public egress).

    Dependency-light and best-effort: toggling a full-tunnel VPN, switching
    ISP/network, or moving to another VPN exit country changes the
    fingerprint, while ordinary browsing does not. Returns "" when nothing
    can be determined; callers then fall back to the plain two-strike gate.
    """
    parts = [_primary_egress_ip(), _public_ip(), _context_extra]
    try:
        infos = socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)
        parts.extend(sorted({str(info[4][0]) for info in infos}))
    except OSError:
        pass
    parts = [part for part in parts if part]
    if not parts:
        return ""
    digest = hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()
    return digest[:24]


def record_expiry_probe(crypto, account: dict, cookie: str, rejected: bool,
                        now: datetime | None = None,
                        context: str | None = None) -> str:
    """Gate an authoritative identity rejection behind an independent repeat.

    ``rejected=True`` means the identity endpoint authoritatively rejected
    *this exact cookie* (see ``validation_rejects_cookie``). One such probe is
    never enough to call the account expired: transient 401s (IP changed
    mid-check, proxy failover, server-side propagation lag) are common, and a
    false "expired" persisted from a single bad moment is exactly the bug
    users report after toggling a VPN. Returns:

    - ``"confirmed"``: this rejection repeats an earlier strike from at least
      ``EXPIRY_PROBE_MIN_INTERVAL`` ago — expiry may be persisted now.
    - ``"suspect"``: first strike (or a repeat inside the same window, which
      does not count twice and does not extend the window). Keep the last
      known status; ``expiry_recheck_due`` will schedule an automatic recheck.
    - ``"network"``: rejected, but from a network context this cookie never
      validated on (the fingerprint in the metadata's ``net_ctx``). Session
      validity is partly IP-bound, so this proves nothing about the cookie
      itself: no strike is recorded, only a recheck timestamp. Users who
      must toggle a VPN between web login and gameplay hit this constantly.
    - ``"cleared"``: a probe validated the cookie; strikes were wiped and
      ``net_ctx`` now records the network it validated on.

    Evidence is stored inside the DPAPI cookie metadata, so it is bound to the
    exact credential fingerprint: rotating or replacing the cookie resets it.
    Without a usable crypto/cookie the legacy single-probe verdict is kept
    (``"confirmed"`` for a rejection) so callers never lose the expired path.
    """
    moment = _utc(now or datetime.now(UTC))
    fallback = "confirmed" if rejected else "cleared"
    if crypto is None:
        return fallback
    try:
        normalize_cookie(cookie)
    except CookieError:
        return fallback
    try:
        metadata = read_cookie_metadata(crypto, account, cookie)
        strikes = int(metadata.get("expiry_strikes") or 0)
        first_seen = _parse_time(metadata.get("expiry_first_seen"))
        ctx = context if context is not None else network_context()
        valid_ctx = str(metadata.get("net_ctx") or "")
        if not rejected:
            if (strikes or first_seen or metadata.get("net_probe_at")
                    or (ctx and ctx != valid_ctx)):
                _write_metadata_preserving_schedule(
                    crypto, account, cookie, metadata,
                    expiry_strikes=0, net_ctx=ctx, net_probe_at="",
                )
            return "cleared"
        if ctx and valid_ctx and ctx != valid_ctx:
            _write_metadata_preserving_schedule(
                crypto, account, cookie, metadata,
                net_probe_at=_iso(moment),
            )
            return "network"
        if strikes >= 1 and first_seen is not None:
            if moment - first_seen >= EXPIRY_PROBE_MIN_INTERVAL:
                return "confirmed"
            return "suspect"
        _write_metadata_preserving_schedule(
            crypto, account, cookie, metadata,
            expiry_strikes=1, expiry_first_seen=_iso(moment),
        )
        return "suspect"
    except Exception:
        return fallback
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
