"""Regressions for Roblox's 2026 cookie-rotation maintenance contract."""
from __future__ import annotations

import base64
import json
import unittest
from datetime import UTC, datetime, timedelta
from unittest import mock

import web_login_helper
from ram_app import core
from ram_app.core import ApiResult, HttpResult, RobloxAPI, ValidationResult

COOKIE_OLD = "_|WARNING:-DO-NOT-SHARE-THIS.--maintenance-old_abcdefghijklmnopqrstuvwxyz0123456789"
COOKIE_NEW = "_|WARNING:-DO-NOT-SHARE-THIS.--maintenance-new_abcdefghijklmnopqrstuvwxyz9876543210"
COOKIE_NEWER = "_|WARNING:-DO-NOT-SHARE-THIS.--maintenance-newer_abcdefghijklmnopqrstuvwxyz1234567890"
USER = {"id": 123, "name": "builderman", "displayName": "Builderman"}
NOW = datetime(2026, 12, 21, 12, 0, tzinfo=UTC)
FUTURE = (datetime.now(UTC) + timedelta(days=3650)).strftime("%a, %d %b %Y %H:%M:%S GMT")


def http(status=200, headers=None, body=b"", error=""):
    return HttpResult(status=status, headers=headers or [], body=body, error=error)


def identity(cookie_headers=None, status=200):
    body = json.dumps(USER).encode() if status == 200 else b""
    return http(status, cookie_headers, body)


class SequenceAPI(RobloxAPI):
    def __init__(self, responses):
        super().__init__(attempts=1, sleep=lambda _seconds: None)
        self.responses = list(responses)
        self.calls = []

    def _request(self, method, url, cookie=None, headers=None, data=None, extra_hosts=()):
        self.calls.append({
            "method": method, "url": url, "cookie": cookie,
            "headers": dict(headers or {}), "data": data,
        })
        if not self.responses:
            raise AssertionError(f"unexpected request: {method} {url}")
        result = self.responses.pop(0)
        result.url = url  # Match production HttpResult scope/provenance context.
        return result


class FakeCrypto:
    use_dpapi = True

    def encrypt(self, plaintext):
        return "dpapi:fake-" + base64.b64encode(plaintext.encode()).decode()

    def decrypt(self, stored):
        if stored.startswith("dpapi:fake-"):
            return base64.b64decode(stored[len("dpapi:fake-"):]).decode()
        raise ValueError("unknown DPAPI payload")

    @staticmethod
    def needs_migration(stored):
        return bool(stored) and not stored.startswith("dpapi:")


class RotationMaintenanceTests(unittest.TestCase):
    def setUp(self):
        try:
            import ram_app.session_maintenance as maintenance
        except ImportError:
            maintenance = None
        self.maintenance = maintenance

    def require_maintenance(self):
        self.assertIsNotNone(self.maintenance, "ram_app.session_maintenance is not implemented")
        return self.maintenance

    def test_v1_rotation_refresh_is_empty_post_and_accepts_current_value(self):
        self.assertTrue(hasattr(RobloxAPI, "refresh_rotation"), "refresh_rotation is missing")
        self.assertTrue(hasattr(core, "ROTATION_REFRESH_URL"), "v1 rotation URL is missing")
        api = SequenceAPI([http(200, [(
            "Set-Cookie", f".ROBLOSECURITY={COOKIE_OLD}; Expires={FUTURE}; Path=/; HttpOnly",
        )])])
        result = api.refresh_rotation(COOKIE_OLD)
        self.assertTrue(result.ok, result.error)
        self.assertEqual(result.value, COOKIE_OLD)
        self.assertTrue(result.cookie_expires_at)
        self.assertEqual(api.calls[0]["method"], "POST")
        self.assertEqual(api.calls[0]["url"], core.ROTATION_REFRESH_URL)
        self.assertIn("/v1/session/refresh", api.calls[0]["url"])
        self.assertEqual(api.calls[0]["data"], b"")

    def test_v1_and_v2_same_value_response_remain_distinct(self):
        def response_api():
            return SequenceAPI([http(200, [(
                "Set-Cookie", f".ROBLOSECURITY={COOKIE_OLD}; Expires={FUTURE}; Path=/; HttpOnly",
            )])])

        rotated = response_api().refresh_rotation(COOKIE_OLD)
        renewed = response_api().refresh_session(COOKIE_OLD)
        self.assertTrue(rotated.ok, rotated.error)
        self.assertEqual(rotated.value, COOKIE_OLD)
        self.assertFalse(renewed.ok)
        self.assertIn("newer", renewed.error)
        self.assertNotEqual(core.ROTATION_REFRESH_URL, core.REFRESH_SESSION_URL)
        self.assertIn("/v1/session/refresh", core.ROTATION_REFRESH_URL)
        self.assertIn("/v2/session/refresh", core.REFRESH_SESSION_URL)

    def test_stable_validation_rechecks_final_response_rotation(self):
        self.assertTrue(hasattr(RobloxAPI, "validate_cookie_stable"), "stable validation is missing")
        api = SequenceAPI([
            identity([("Set-Cookie", f".ROBLOSECURITY={COOKIE_NEW}; Path=/")]),
            identity(),
        ])
        result = api.validate_cookie_stable(COOKIE_OLD)
        self.assertTrue(result.ok, result.error)
        self.assertEqual(result.validated_cookie, COOKIE_NEW)
        self.assertEqual(result.rotated_cookie, COOKIE_NEW)
        self.assertTrue(core.validation_covers_cookie(result, COOKIE_NEW))
        self.assertEqual([call["cookie"] for call in api.calls], [COOKIE_OLD, COOKIE_NEW])

    def test_stable_validation_rotation_limit_is_inconclusive(self):
        api = SequenceAPI([
            identity([("Set-Cookie", f".ROBLOSECURITY={COOKIE_NEW}; Path=/")]),
            identity([("Set-Cookie", f".ROBLOSECURITY={COOKIE_NEWER}; Path=/")]),
        ])
        result = api.validate_cookie_stable(COOKIE_OLD, max_rounds=2)
        self.assertEqual(result.status, "unknown")
        self.assertFalse(result.ok)
        self.assertFalse(core.validation_covers_cookie(result, COOKIE_NEWER))
        self.assertIn("still needs validation", result.error)

    def test_expired_validation_records_exact_rejected_cookies(self):
        api = SequenceAPI([
            http(401, [("Set-Cookie", f".ROBLOSECURITY={COOKIE_NEW}; Path=/")]),
            http(401),
        ])
        result = api.validate_cookie(COOKIE_OLD)
        self.assertEqual(result.status, "expired")
        self.assertEqual(result.rejected_cookies, (COOKIE_OLD, COOKIE_NEW))
        self.assertTrue(core.validation_rejects_cookie(result, COOKIE_OLD))
        self.assertTrue(core.validation_rejects_cookie(result, COOKIE_NEW))

    def test_maintenance_uses_v1_then_validates_exact_replacement(self):
        maintenance = self.require_maintenance()
        api = SequenceAPI([
            http(200, [(
                "Set-Cookie", f".ROBLOSECURITY={COOKIE_NEW}; Expires={FUTURE}; Path=/; HttpOnly",
            )]),
            identity(),
        ])
        result = maintenance.maintain_session(api, COOKIE_OLD)
        self.assertEqual(result.status, "valid", result.error)
        self.assertTrue(result.validated)
        self.assertTrue(result.maintained)
        self.assertFalse(result.auth_error)
        self.assertEqual(result.cookie, COOKIE_NEW)
        self.assertEqual(result.user["id"], USER["id"])
        self.assertEqual(result.user["name"], USER["name"])
        self.assertTrue(result.cookie_expires_at)
        self.assertEqual([call["url"] for call in api.calls], [
            core.ROTATION_REFRESH_URL, core.IDENTITY_URL,
        ])
        self.assertEqual(api.calls[0]["data"], b"")

    def test_maintenance_transport_failures_are_inconclusive_not_expired(self):
        maintenance = self.require_maintenance()
        api = SequenceAPI([
            http(0, error="timeout"), http(0, error="identity timeout"), http(0, error="legacy timeout"),
        ])
        result = maintenance.maintain_session(api, COOKIE_OLD)
        self.assertEqual(result.status, "unknown")
        self.assertFalse(result.auth_error)
        self.assertFalse(result.maintained)
        self.assertIn("timeout", result.error)

    def test_ambiguous_refresh_stops_before_identity_probe_or_candidate_use(self):
        maintenance = self.require_maintenance()
        new = f".ROBLOSECURITY={COOKIE_NEW}; Domain=.roblox.com; Path=/"
        delete = ".ROBLOSECURITY=; Max-Age=0; Domain=.roblox.com; Path=/"
        api = SequenceAPI([http(200, [
            ("Set-Cookie", new), ("Set-Cookie", delete),
        ])])

        result = maintenance.maintain_session(api, COOKIE_OLD)

        self.assertEqual(result.status, "unknown")
        self.assertFalse(result.auth_error)
        self.assertFalse(result.maintained)
        self.assertFalse(result.validated)
        self.assertIsNone(result.cookie)
        self.assertIn("ambiguous", result.error)
        self.assertEqual(len(api.calls), 1)

    def test_maintenance_401_requires_authoritative_identity_probe(self):
        maintenance = self.require_maintenance()
        api = SequenceAPI([http(401), identity(status=401)])
        result = maintenance.maintain_session(api, COOKIE_OLD)
        self.assertEqual(result.status, "expired")
        self.assertTrue(result.auth_error)
        self.assertEqual([call["url"] for call in api.calls], [
            core.ROTATION_REFRESH_URL, core.IDENTITY_URL,
        ])

    def test_rejected_replacement_does_not_expire_unprobed_original(self):
        maintenance = self.require_maintenance()
        api = SequenceAPI([
            http(200, [("Set-Cookie", f".ROBLOSECURITY={COOKIE_NEW}; Path=/")]),
            identity(status=401),
        ])
        result = maintenance.maintain_session(api, COOKIE_OLD)
        self.assertEqual(result.status, "unknown")
        self.assertFalse(result.auth_error)
        self.assertIsNone(result.cookie)
        self.assertIn("stored cookie", result.error)

    def test_malformed_rotation_cannot_donate_expiry_to_original(self):
        maintenance = self.require_maintenance()

        class MalformedRotationAPI:
            def refresh_rotation(self, _cookie):
                return ApiResult(False, status=0, error="timeout")

            def validate_cookie_stable(self, _cookie):
                return ValidationResult(
                    "unknown", 0, error="malformed rotation", rotated_cookie="bad",
                    cookie_expires_at=(NOW + timedelta(days=2)).isoformat(timespec="seconds"),
                )

        result = maintenance.maintain_session(MalformedRotationAPI(), COOKIE_OLD)
        self.assertEqual(result.status, "unknown")
        self.assertEqual(result.cookie, COOKIE_OLD)
        self.assertEqual(result.cookie_expires_at, "")

    def test_metadata_is_encrypted_and_bound_to_exact_cookie(self):
        maintenance = self.require_maintenance()
        crypto = FakeCrypto()
        account = {"cookie_meta_enc": ""}
        maintained = NOW.isoformat(timespec="seconds")
        maintenance.write_cookie_metadata(
            crypto, account, COOKIE_OLD, maintained_at=maintained,
            expires_at=(NOW + timedelta(days=2)).isoformat(timespec="seconds"),
        )
        self.assertTrue(account["cookie_meta_enc"].startswith("dpapi:"))
        serialized = json.dumps(account)
        self.assertNotIn(COOKIE_OLD, serialized)
        metadata = maintenance.read_cookie_metadata(crypto, account, COOKIE_OLD)
        self.assertEqual(metadata.get("maintained_at"), maintained)
        self.assertEqual(maintenance.read_cookie_metadata(crypto, account, COOKIE_NEW), {})

    def test_result_metadata_never_borrows_another_cookies_expiry_or_success(self):
        maintenance = self.require_maintenance()
        crypto = FakeCrypto()
        account = {"cookie_meta_enc": ""}
        result = maintenance.MaintenanceResult(
            "valid", cookie=COOKIE_NEW, user=USER, validated=True, maintained=True,
            cookie_expires_at=(NOW + timedelta(days=2)).isoformat(timespec="seconds"),
        )
        maintenance.write_maintenance_result_metadata(
            crypto, account, COOKIE_OLD, result, now=NOW,
        )
        metadata = maintenance.read_cookie_metadata(crypto, account, COOKIE_OLD)
        self.assertNotIn("maintained_at", metadata)
        self.assertNotIn("expires_at", metadata)
        self.assertIn("retry_after", metadata)

    def test_due_schedule_honors_interval_expiry_retry_and_expired_state(self):
        maintenance = self.require_maintenance()
        crypto = FakeCrypto()
        account = {"status": "valid", "cookie_meta_enc": ""}
        maintenance.write_cookie_metadata(
            crypto, account, COOKIE_OLD,
            maintained_at=NOW.isoformat(timespec="seconds"),
        )
        self.assertFalse(maintenance.maintenance_due(
            account, COOKIE_OLD, crypto=crypto, now=NOW + timedelta(hours=1),
        ))
        self.assertTrue(maintenance.maintenance_due(
            account, COOKIE_OLD, crypto=crypto, now=NOW + timedelta(hours=7),
        ))

        maintenance.write_cookie_metadata(
            crypto, account, COOKIE_OLD,
            maintained_at=NOW.isoformat(timespec="seconds"),
            expires_at=(NOW + timedelta(minutes=1)).isoformat(timespec="seconds"),
        )
        self.assertTrue(maintenance.maintenance_due(account, COOKIE_OLD, crypto=crypto, now=NOW))

        maintenance.write_cookie_metadata(
            crypto, account, COOKIE_OLD,
            retry_after=(NOW + timedelta(hours=1)).isoformat(timespec="seconds"),
        )
        self.assertFalse(maintenance.maintenance_due(
            account, COOKIE_OLD, crypto=crypto, now=NOW + timedelta(minutes=30),
        ))
        self.assertTrue(maintenance.maintenance_due(
            account, COOKIE_OLD, crypto=crypto, now=NOW + timedelta(hours=2),
        ))
        account["status"] = "expired"
        self.assertFalse(maintenance.maintenance_due(
            account, COOKIE_OLD, crypto=crypto, now=NOW + timedelta(days=2),
        ))

    def test_account_spread_is_deterministic_bounded_and_id_based(self):
        maintenance = self.require_maintenance()
        for account_id in ("acc-1", "acc-2", "acc-3", "zzz", "12345"):
            first = maintenance._account_spread_seconds({"id": account_id}, 21600)
            second = maintenance._account_spread_seconds({"id": account_id}, 21600)
            self.assertEqual(first, second)
            self.assertGreaterEqual(first, 0)
            self.assertLess(first, 21600)
        # No id / degenerate modulo: legacy immediate behavior preserved.
        self.assertEqual(maintenance._account_spread_seconds({}, 21600), 0)
        self.assertEqual(maintenance._account_spread_seconds({"id": "x"}, 0), 0)
        self.assertEqual(maintenance._account_spread_seconds({"id": ""}, 21600), 0)

    def test_first_maintenance_staggers_accounts_across_window(self):
        maintenance = self.require_maintenance()
        crypto = FakeCrypto()
        ids = [f"account-{i}" for i in range(12)]
        interval = int(maintenance.MAINTENANCE_INTERVAL.total_seconds())
        epoch = int(NOW.timestamp())
        window_start = epoch - (epoch % interval)
        start = datetime.fromtimestamp(window_start, tz=UTC)
        due_at = {}
        for account_id in ids:
            account = {"id": account_id, "status": "valid", "cookie_meta_enc": ""}
            moment = start
            for _ in range(25):
                if maintenance.maintenance_due(account, COOKIE_OLD, crypto=crypto, now=moment):
                    due_at[account_id] = moment
                    break
                moment += timedelta(minutes=15)
            self.assertIn(account_id, due_at)
        # Not a thundering herd: distinct due instants across the cohort.
        self.assertGreater(len(set(due_at.values())), 4)
        # Legacy accounts without an id are due right at window start.
        legacy = {"status": "valid", "cookie_meta_enc": ""}
        self.assertTrue(maintenance.maintenance_due(
            legacy, COOKIE_OLD, crypto=crypto, now=start))

    def test_failed_maintenance_backoff_scales_with_http_status(self):
        maintenance = self.require_maintenance()
        crypto = FakeCrypto()
        expectations = {
            429: maintenance.MAINTENANCE_RETRY_DELAY_RATE_LIMIT,
            0: maintenance.MAINTENANCE_RETRY_DELAY_TRANSPORT,
            500: maintenance.MAINTENANCE_RETRY_DELAY,
        }
        for status, delay in expectations.items():
            account = {"cookie_meta_enc": ""}
            result = maintenance.MaintenanceResult(
                "unknown", cookie=COOKIE_OLD, http_status=status,
                error="boom", maintained=False,
            )
            maintenance.write_maintenance_result_metadata(
                crypto, account, COOKIE_OLD, result, now=NOW)
            metadata = maintenance.read_cookie_metadata(crypto, account, COOKIE_OLD)
            self.assertEqual(
                metadata.get("retry_after"),
                (NOW + delay).isoformat(timespec="seconds"),
                f"http_status={status}",
            )

    def test_expiry_gate_requires_independent_repeat_after_interval(self):
        maintenance = self.require_maintenance()
        crypto = FakeCrypto()
        account = {"cookie_meta_enc": ""}
        # First authoritative rejection: suspect only, never expiry proof.
        verdict = maintenance.record_expiry_probe(crypto, account, COOKIE_OLD, True, now=NOW)
        self.assertEqual(verdict, "suspect")
        strikes, first_seen = maintenance.expiry_probe_state(crypto, account, COOKIE_OLD)
        self.assertEqual(strikes, 1)
        self.assertIsNotNone(first_seen)
        # A repeat inside the same window neither counts twice nor moves it.
        verdict = maintenance.record_expiry_probe(
            crypto, account, COOKIE_OLD, True, now=NOW + timedelta(seconds=30))
        self.assertEqual(verdict, "suspect")
        _, first_seen_after = maintenance.expiry_probe_state(crypto, account, COOKIE_OLD)
        self.assertEqual(first_seen_after, first_seen)
        self.assertFalse(maintenance.expiry_recheck_due(
            crypto, account, COOKIE_OLD, now=NOW + timedelta(seconds=30)))
        self.assertTrue(maintenance.expiry_recheck_due(
            crypto, account, COOKIE_OLD, now=NOW + timedelta(minutes=3)))
        # An independent repeat after the interval confirms expiry.
        verdict = maintenance.record_expiry_probe(
            crypto, account, COOKIE_OLD, True, now=NOW + timedelta(minutes=3))
        self.assertEqual(verdict, "confirmed")

    def test_expiry_gate_valid_probe_clears_strikes_and_keeps_schedule(self):
        maintenance = self.require_maintenance()
        crypto = FakeCrypto()
        account = {"cookie_meta_enc": ""}
        maintained_at = (NOW - timedelta(hours=1)).isoformat(timespec="seconds")
        retry_after = (NOW + timedelta(minutes=10)).isoformat(timespec="seconds")
        maintenance.write_cookie_metadata(
            crypto, account, COOKIE_OLD,
            maintained_at=maintained_at, retry_after=retry_after,
        )
        self.assertEqual(maintenance.record_expiry_probe(
            crypto, account, COOKIE_OLD, True, now=NOW), "suspect")
        metadata = maintenance.read_cookie_metadata(crypto, account, COOKIE_OLD)
        # Recording a strike must not wipe the maintenance schedule.
        self.assertEqual(metadata.get("maintained_at"), maintained_at)
        self.assertEqual(metadata.get("retry_after"), retry_after)
        # A validated probe clears the strike; the schedule stays intact.
        self.assertEqual(maintenance.record_expiry_probe(
            crypto, account, COOKIE_OLD, False, now=NOW), "cleared")
        self.assertEqual(
            maintenance.expiry_probe_state(crypto, account, COOKIE_OLD), (0, None))
        metadata = maintenance.read_cookie_metadata(crypto, account, COOKIE_OLD)
        self.assertEqual(metadata.get("maintained_at"), maintained_at)
        self.assertEqual(metadata.get("retry_after"), retry_after)

    def test_expiry_evidence_bound_to_exact_cookie_and_survives_schedule_writes(self):
        maintenance = self.require_maintenance()
        crypto = FakeCrypto()
        account = {"cookie_meta_enc": ""}
        self.assertEqual(maintenance.record_expiry_probe(
            crypto, account, COOKIE_OLD, True, now=NOW), "suspect")
        # Routine maintenance metadata writes preserve the strike.
        result = maintenance.MaintenanceResult(
            "unknown", cookie=COOKIE_OLD, http_status=0, error="boom")
        maintenance.write_maintenance_result_metadata(
            crypto, account, COOKIE_OLD, result, now=NOW)
        strikes, _ = maintenance.expiry_probe_state(crypto, account, COOKIE_OLD)
        self.assertEqual(strikes, 1)
        # Evidence never leaks onto a different credential.
        self.assertEqual(
            maintenance.expiry_probe_state(crypto, account, COOKIE_NEW), (0, None))
        self.assertEqual(
            maintenance.read_cookie_metadata(crypto, account, COOKIE_NEW), {})


    def test_validated_probe_records_network_context(self):
        maintenance = self.require_maintenance()
        crypto = FakeCrypto()
        account = {"cookie_meta_enc": ""}
        ctx = "vpnctx0000000000000001"
        self.assertEqual(maintenance.record_expiry_probe(
            crypto, account, COOKIE_OLD, False, now=NOW, context=ctx), "cleared")
        metadata = maintenance.read_cookie_metadata(crypto, account, COOKIE_OLD)
        self.assertEqual(metadata.get("net_ctx"), ctx)

    def test_rejection_from_other_network_is_inconclusive_not_a_strike(self):
        # The VPN-toggle scenario: cookie validated on the VPN network, then
        # rejected while the VPN is off (different exit IP). That must never
        # count toward expiry — only schedule a recheck.
        maintenance = self.require_maintenance()
        crypto = FakeCrypto()
        account = {"cookie_meta_enc": ""}
        vpn_ctx, home_ctx = "vpnctx0000000000000001", "homectx000000000000002"
        maintenance.record_expiry_probe(
            crypto, account, COOKIE_OLD, False, now=NOW, context=vpn_ctx)
        verdict = maintenance.record_expiry_probe(
            crypto, account, COOKIE_OLD, True,
            now=NOW + timedelta(minutes=1), context=home_ctx)
        self.assertEqual(verdict, "network")
        self.assertEqual(
            maintenance.expiry_probe_state(crypto, account, COOKIE_OLD), (0, None))
        metadata = maintenance.read_cookie_metadata(crypto, account, COOKIE_OLD)
        self.assertTrue(metadata.get("net_probe_at"))
        self.assertEqual(metadata.get("net_ctx"), vpn_ctx)
        # Repeated rejections from the wrong network still never strike.
        verdict = maintenance.record_expiry_probe(
            crypto, account, COOKIE_OLD, True,
            now=NOW + timedelta(hours=2), context=home_ctx)
        self.assertEqual(verdict, "network")
        self.assertEqual(
            maintenance.expiry_probe_state(crypto, account, COOKIE_OLD), (0, None))
        # Recheck becomes due on the short cadence after the last probe.
        self.assertFalse(maintenance.expiry_recheck_due(
            crypto, account, COOKIE_OLD, now=NOW + timedelta(hours=2, seconds=30)))
        self.assertTrue(maintenance.expiry_recheck_due(
            crypto, account, COOKIE_OLD, now=NOW + timedelta(hours=2, minutes=1, seconds=5)))

    def test_rejection_on_validated_network_still_confirms_expiry(self):
        maintenance = self.require_maintenance()
        crypto = FakeCrypto()
        account = {"cookie_meta_enc": ""}
        ctx = "vpnctx0000000000000001"
        maintenance.record_expiry_probe(
            crypto, account, COOKIE_OLD, False, now=NOW, context=ctx)
        self.assertEqual(maintenance.record_expiry_probe(
            crypto, account, COOKIE_OLD, True, now=NOW, context=ctx), "suspect")
        self.assertEqual(maintenance.record_expiry_probe(
            crypto, account, COOKIE_OLD, True,
            now=NOW + timedelta(minutes=10), context=ctx), "confirmed")

    def test_validation_on_new_network_moves_the_context(self):
        maintenance = self.require_maintenance()
        crypto = FakeCrypto()
        account = {"cookie_meta_enc": ""}
        vpn_ctx, home_ctx = "vpnctx0000000000000001", "homectx000000000000002"
        maintenance.record_expiry_probe(
            crypto, account, COOKIE_OLD, False, now=NOW, context=vpn_ctx)
        # Cookie validates from the home network: that becomes home now.
        self.assertEqual(maintenance.record_expiry_probe(
            crypto, account, COOKIE_OLD, False,
            now=NOW + timedelta(minutes=5), context=home_ctx), "cleared")
        metadata = maintenance.read_cookie_metadata(crypto, account, COOKIE_OLD)
        self.assertEqual(metadata.get("net_ctx"), home_ctx)
        self.assertNotIn("net_probe_at", metadata)
        # ...and the old VPN network is now the inconclusive one.
        self.assertEqual(maintenance.record_expiry_probe(
            crypto, account, COOKIE_OLD, True,
            now=NOW + timedelta(minutes=6), context=vpn_ctx), "network")

    def test_routine_metadata_writes_preserve_network_context(self):
        maintenance = self.require_maintenance()
        crypto = FakeCrypto()
        account = {"cookie_meta_enc": ""}
        ctx = "vpnctx0000000000000001"
        maintenance.record_expiry_probe(
            crypto, account, COOKIE_OLD, False, now=NOW, context=ctx)
        maintenance.write_cookie_metadata(
            crypto, account, COOKIE_OLD, maintained_at=NOW.isoformat())
        metadata = maintenance.read_cookie_metadata(crypto, account, COOKIE_OLD)
        self.assertEqual(metadata.get("net_ctx"), ctx)
        self.assertEqual(metadata.get("maintained_at"), NOW.isoformat())

    def test_validated_network_state_match_difference_unknown(self):
        # v1.3.5: the details panel must distinguish "validated here" from
        # "validated on another network (VPN toggled)" — the latter is
        # inconclusive country, never expiry evidence.
        maintenance = self.require_maintenance()
        crypto = FakeCrypto()
        account = {"cookie_meta_enc": ""}
        vpn_ctx, home_ctx = "vpnctx0000000000000001", "homectx000000000000002"
        self.assertEqual(
            maintenance.validated_network_state(
                crypto, account, COOKIE_OLD, current_context=vpn_ctx),
            ("unknown", ""))
        maintenance.record_expiry_probe(
            crypto, account, COOKIE_OLD, False, now=NOW, context=vpn_ctx)
        state, _probe = maintenance.validated_network_state(
            crypto, account, COOKIE_OLD, current_context=vpn_ctx)
        self.assertEqual(state, "match")
        state, _probe = maintenance.validated_network_state(
            crypto, account, COOKIE_OLD, current_context=home_ctx)
        self.assertEqual(state, "different")
        state, _probe = maintenance.validated_network_state(
            crypto, account, COOKIE_OLD, current_context="")
        self.assertEqual(state, "unknown")
        state, _probe = maintenance.validated_network_state(
            None, account, COOKIE_OLD, current_context=vpn_ctx)
        self.assertEqual(state, "unknown")

    def test_network_context_extra_changes_fingerprint(self):
        # Proxy gánh traffic Roblox: đổi winner = đổi mạng dù interface nhà
        # không đổi. Extra nằm trong RAM, reset về "" là ngữ cảnh trực tiếp.
        maintenance = self.require_maintenance()
        with mock.patch.object(
                maintenance, "_public_ip", return_value="203.0.113.7"), \
             mock.patch.object(
                maintenance, "_primary_egress_ip", return_value="192.0.2.10"):
            maintenance.set_network_context_extra("")
            direct = maintenance.network_context()
            maintenance.set_network_context_extra("socks5://198.51.100.9:1080")
            try:
                proxied = maintenance.network_context()
            finally:
                maintenance.set_network_context_extra("")
            self.assertTrue(direct)
            self.assertNotEqual(direct, proxied)
            self.assertEqual(maintenance.network_context(), direct)

    def test_maintenance_due_defers_on_other_network(self):
        maintenance = self.require_maintenance()
        crypto = FakeCrypto()
        account = {"id": "net-ctx-account", "cookie_meta_enc": ""}
        vpn_ctx, home_ctx = "vpnctx0000000000000001", "homectx000000000000002"
        maintenance.record_expiry_probe(
            crypto, account, COOKIE_OLD, False, now=NOW, context=vpn_ctx)
        maintenance.write_cookie_metadata(
            crypto, account, COOKIE_OLD,
            maintained_at=(NOW - timedelta(days=8)).isoformat())
        with mock.patch(
                "ram_app.session_maintenance.network_context",
                return_value=home_ctx):
            self.assertFalse(maintenance.maintenance_due(
                account, COOKIE_OLD, now=NOW, crypto=crypto))
        with mock.patch(
                "ram_app.session_maintenance.network_context",
                return_value=vpn_ctx):
            self.assertTrue(maintenance.maintenance_due(
                account, COOKIE_OLD, now=NOW, crypto=crypto))


class WebCaptureValidationTests(unittest.TestCase):
    class Window:
        def __init__(self, cookie_sequence, stop):
            self.cookie_sequence = list(cookie_sequence)
            self.stop = stop
            self.destroy_calls = 0
            self.reads = 0

        def get_cookies(self):
            index = min(self.reads, len(self.cookie_sequence) - 1)
            self.reads += 1
            return self.cookie_sequence[index]

        def destroy(self):
            self.destroy_calls += 1
            self.stop.set()

    class API:
        def __init__(self, results):
            self.results = list(results)
            self.calls = []

        def validate_cookie(self, cookie):
            self.calls.append(cookie)
            return self.results.pop(0)

    @staticmethod
    def cookies(cookie):
        return [{"name": ".ROBLOSECURITY", "value": cookie, "domain": ".roblox.com"}]

    def test_webview_stays_open_until_identity_accepts_cookie(self):
        self.assertTrue(
            hasattr(web_login_helper, "capture_validated_cookie"),
            "validated WebView capture is missing",
        )
        import threading
        stop = threading.Event()
        window = self.Window([
            self.cookies(COOKIE_OLD), self.cookies(COOKIE_NEW),
        ], stop)
        api = self.API([
            ValidationResult("expired", 401, error="premature cookie"),
            ValidationResult("valid", 200, USER, validated_cookie=COOKIE_NEW),
        ])
        captured = web_login_helper.capture_validated_cookie(
            window, stop, api=api, poll_interval=0,
        )
        self.assertEqual(captured, COOKIE_NEW)
        self.assertEqual(api.calls, [COOKIE_OLD, COOKIE_NEW])
        self.assertEqual(window.destroy_calls, 1)
        self.assertEqual(window.reads, 2)


if __name__ == "__main__":
    unittest.main()
