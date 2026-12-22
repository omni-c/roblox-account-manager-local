"""Session diagnosis, egress fingerprint and rejection re-check regressions."""
from __future__ import annotations

import unittest
from datetime import UTC, datetime, timedelta
from unittest import mock

from ram_app import session_health as health
from ram_app.core import ValidationResult

USER = {"id": 123, "name": "builderman", "displayName": "Builderman"}
NOW = datetime(2026, 12, 22, 12, 0, tzinfo=UTC)


class FakeClock:
    def __init__(self, start: float = 1000.0):
        self.now = start

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


class FakeSocket:
    """Minimal stand-in for the routing lookup used by the real probe."""

    def __init__(self, address: str = "", error: Exception | None = None):
        self.address = address
        self.error = error
        self.connected_to = None
        self.closed = False

    def settimeout(self, _value) -> None:
        pass

    def connect(self, target) -> None:
        self.connected_to = target
        if self.error is not None:
            raise self.error

    def getsockname(self):
        return (self.address, 0)

    def close(self) -> None:
        self.closed = True


def socket_factory(address: str = "", error: Exception | None = None):
    created = []

    def factory(_family, _kind):
        sock = FakeSocket(address, error)
        created.append(sock)
        return sock

    factory.created = created
    return factory


class EgressFingerprintTests(unittest.TestCase):
    def fingerprint(self, address: str, error=None) -> str:
        with mock.patch.object(health.socket, "socket", socket_factory(address, error)):
            return health.egress_fingerprint()

    def test_fingerprint_is_short_hash_of_local_address_not_the_address(self):
        first = self.fingerprint("192.168.1.50")
        second = self.fingerprint("192.168.1.50")
        other = self.fingerprint("10.8.0.6")
        self.assertEqual(first, second)
        self.assertNotEqual(first, other)
        self.assertEqual(len(first), health.FINGERPRINT_LENGTH)
        self.assertNotIn("192.168", first)
        self.assertNotIn("10.8", other)

    def test_unknown_answers_are_empty_not_a_change(self):
        for address in ("", "127.0.0.1", "0.0.0.0"):
            with self.subTest(address=address):
                self.assertEqual(self.fingerprint(address), "")

    def test_probe_failure_is_unknown_and_closes_the_socket(self):
        factory = socket_factory(error=OSError("routing table unavailable"))
        with mock.patch.object(health.socket, "socket", factory):
            self.assertEqual(health.egress_fingerprint(), "")
        self.assertTrue(factory.created[0].closed)

    def test_probe_does_not_send_packets(self):
        factory = socket_factory("172.16.4.9")
        with mock.patch.object(health.socket, "socket", factory):
            health.egress_fingerprint()
        # A UDP connect only asks the OS for the route; no payload is sent.
        self.assertEqual(factory.created[0].connected_to, ("1.1.1.1", 53))
        self.assertTrue(factory.created[0].closed)


class EgressTrackerTests(unittest.TestCase):
    def test_cached_value_is_reused_until_ttl_expires(self):
        clock = FakeClock()
        values = iter(["aaaa", "bbbb"])
        tracker = health.EgressTracker(ttl=30, probe=lambda: next(values), clock=clock)
        self.assertEqual(tracker.current(), "aaaa")
        clock.advance(10)
        self.assertEqual(tracker.current(), "aaaa")
        clock.advance(30)
        self.assertEqual(tracker.current(), "bbbb")
        tracker.invalidate()
        # invalidate forces the next call to probe again (iterator is exhausted),
        # and a failing probe degrades to "unknown" instead of raising.
        self.assertEqual(tracker.current(), "")

    def test_probe_error_is_unknown(self):
        def bad():
            raise RuntimeError("socket closed")

        self.assertEqual(health.EgressTracker(probe=bad, clock=FakeClock()).current(), "")


class SessionHealthStateTests(unittest.TestCase):
    def account(self, **extra):
        account = {"id": "a1", "status": "unknown", "last_error": ""}
        account.update(extra)
        return account

    def test_network_change_requires_a_known_stored_fingerprint(self):
        self.assertFalse(health.network_changed_since_valid(self.account(), "abc"))
        self.assertFalse(health.network_changed_since_valid(
            self.account(valid_network="abc"), "",
        ))
        self.assertFalse(health.network_changed_since_valid(
            self.account(valid_network="abc"), "abc",
        ))
        self.assertTrue(health.network_changed_since_valid(
            self.account(valid_network="abc"), "def",
        ))

    def test_success_records_stamp_and_clears_note(self):
        account = self.account(session_note="expired", session_note_at="old")
        health.record_session_success(account, "abc", now=NOW)
        self.assertEqual(account["valid_network"], "abc")
        self.assertEqual(account["last_valid_at"], NOW.isoformat(timespec="seconds"))
        self.assertEqual(account["session_note"], health.KIND_VALID)

    def test_success_without_fingerprint_keeps_previous_network(self):
        account = self.account(valid_network="abc")
        health.record_session_success(account, "", now=NOW)
        self.assertEqual(account["valid_network"], "abc")
        self.assertTrue(account["last_valid_at"])

    def test_failure_note_never_rewrites_last_valid_at(self):
        account = self.account(last_valid_at="2026-12-20T00:00:00+00:00")
        diagnosis = health.SessionDiagnosis(
            health.KIND_EXPIRED_NETWORK, "error", health.TITLE_EXPIRED_NETWORK, "x",
            relogin=True,
        )
        health.record_session_failure(account, diagnosis, now=NOW)
        self.assertEqual(account["session_note"], health.KIND_EXPIRED_NETWORK)
        self.assertEqual(account["session_note_at"], NOW.isoformat(timespec="seconds"))
        self.assertEqual(account["last_valid_at"], "2026-12-20T00:00:00+00:00")

    def test_recent_valid_window(self):
        fresh = self.account(last_valid_at=(NOW - timedelta(hours=2)).isoformat())
        old = self.account(last_valid_at=(NOW - timedelta(days=30)).isoformat())
        self.assertTrue(health.is_recently_valid(fresh, NOW))
        self.assertFalse(health.is_recently_valid(old, NOW))
        self.assertFalse(health.is_recently_valid(self.account(), NOW))
        self.assertFalse(health.is_recently_valid(
            self.account(last_valid_at="not-a-date"), NOW,
        ))

    def test_automatic_probe_is_blocked_by_expiry_and_network_change(self):
        self.assertEqual(
            health.automatic_probe_allowed(self.account(status="expired"), "abc")[0], False,
        )
        allowed, reason = health.automatic_probe_allowed(
            self.account(valid_network="abc"), "def",
        )
        self.assertFalse(allowed)
        self.assertEqual(reason, "network_changed")
        self.assertTrue(health.automatic_probe_allowed(
            self.account(valid_network="abc"), "abc",
        )[0])
        self.assertTrue(health.automatic_probe_allowed(self.account(), "abc")[0])
        self.assertFalse(health.automatic_probe_allowed(None, "abc")[0])


class DiagnosisTests(unittest.TestCase):
    def test_valid_result(self):
        diagnosis = health.diagnose_validation(
            ValidationResult("valid", 200, USER, validated_cookie="c"), now=NOW,
        )
        self.assertEqual(diagnosis.kind, health.KIND_VALID)
        self.assertEqual(diagnosis.severity, "ok")
        self.assertFalse(diagnosis.relogin)

    def test_expired_after_network_change_explains_the_ip_binding(self):
        result = ValidationResult("expired", 401, error="not authenticated")
        diagnosis = health.diagnose_validation(
            result, network_changed=True, now=NOW,
        )
        self.assertEqual(diagnosis.kind, health.KIND_EXPIRED_NETWORK)
        self.assertTrue(diagnosis.relogin)
        self.assertIn("IP address", diagnosis.advice)

    def test_expired_shortly_after_success_mentions_shared_cookie(self):
        result = ValidationResult("expired", 401, error="not authenticated")
        diagnosis = health.diagnose_validation(
            result, last_valid_at=(NOW - timedelta(hours=5)).isoformat(), now=NOW,
        )
        self.assertEqual(diagnosis.kind, health.KIND_EXPIRED_RECENT)
        self.assertIn("browser", diagnosis.advice)

    def test_plain_expired_asks_for_relogin(self):
        diagnosis = health.diagnose_validation(
            ValidationResult("expired", 401, error="not authenticated"),
            last_valid_at=(NOW - timedelta(days=200)).isoformat(), now=NOW,
        )
        self.assertEqual(diagnosis.kind, health.KIND_EXPIRED)
        self.assertTrue(diagnosis.relogin)

    def test_inconclusive_results_are_never_reported_as_expiry(self):
        cases = {
            429: health.KIND_RATE_LIMIT,
            0: health.KIND_NETWORK,
            503: health.KIND_NETWORK,
            403: health.KIND_CHALLENGE,
            418: health.KIND_UNKNOWN,
        }
        for status, kind in cases.items():
            with self.subTest(status=status):
                diagnosis = health.diagnose_validation(
                    ValidationResult("unknown", status, error="boom"), now=NOW,
                )
                self.assertEqual(diagnosis.kind, kind)
                self.assertFalse(diagnosis.relogin)
                self.assertTrue(diagnosis.retry)

    def test_ambiguous_cookie_scope_has_its_own_diagnosis(self):
        diagnosis = health.diagnose_validation(
            ValidationResult("unknown", 200, error="ambiguous", cookie_ambiguous=True),
            now=NOW,
        )
        self.assertEqual(diagnosis.kind, health.KIND_AMBIGUOUS)
        self.assertIn("Nothing was saved", diagnosis.advice)

    def test_unvalidated_rotation_is_flagged(self):
        diagnosis = health.diagnose_validation(
            ValidationResult("unknown", 200, rotated_cookie="new"), now=NOW,
        )
        self.assertEqual(diagnosis.kind, health.KIND_UNVERIFIED_ROTATION)

    def test_describe_account_prefers_stored_evidence(self):
        expired_network = health.describe_account(
            {"status": "expired", "valid_network": "abc", "session_note": "expired"},
            "def", NOW,
        )
        self.assertEqual(expired_network.kind, health.KIND_EXPIRED_NETWORK)

        valid_moved = health.describe_account(
            {"status": "valid", "valid_network": "abc"}, "def", NOW,
        )
        self.assertEqual(valid_moved.kind, health.KIND_NETWORK_CHANGED)
        self.assertFalse(valid_moved.relogin)

        valid_same = health.describe_account(
            {"status": "valid", "valid_network": "abc"}, "abc", NOW,
        )
        self.assertEqual(valid_same.kind, health.KIND_VALID)

        untouched = health.describe_account(
            {"status": "unknown", "session_note": ""}, "", NOW,
        )
        self.assertEqual(untouched.kind, health.KIND_UNKNOWN)

    def test_describe_account_handles_missing_account(self):
        self.assertEqual(health.describe_account(None).kind, health.KIND_UNKNOWN)


class SequenceAPI:
    def __init__(self, results):
        self.results = list(results)
        self.calls = 0

    def validate_cookie_stable(self, _cookie):
        self.calls += 1
        if not self.results:
            raise AssertionError("unexpected validation")
        result = self.results.pop(0)
        if isinstance(result, Exception):
            raise result
        return result


class RecheckTests(unittest.TestCase):
    def test_later_success_replaces_the_rejection(self):
        api = SequenceAPI([ValidationResult("valid", 200, USER, validated_cookie="c")])
        rejected = ValidationResult("expired", 401, error="first 401")
        result = health.recheck_rejection(api, "c", rejected, sleep=lambda _s: None)
        self.assertTrue(result.ok)
        self.assertEqual(api.calls, 1)

    def test_repeated_rejection_is_returned_unchanged_with_provenance(self):
        api = SequenceAPI([
            ValidationResult("expired", 401, error="again", rejected_cookies=("c",)),
            ValidationResult("expired", 401, error="again"),
        ])
        rejected = ValidationResult(
            "expired", 401, error="first", rejected_cookies=("c",),
        )
        result = health.recheck_rejection(api, "c", rejected, sleep=lambda _s: None)
        self.assertIs(result, rejected)
        self.assertEqual(result.rejected_cookies, ("c",))
        self.assertEqual(api.calls, 2)

    def test_network_errors_during_recheck_keep_the_rejection(self):
        api = SequenceAPI([OSError("timeout"), ValidationResult("unknown", 0, error="x")])
        rejected = ValidationResult("expired", 401, error="first")
        result = health.recheck_rejection(api, "c", rejected, sleep=lambda _s: None)
        self.assertIs(result, rejected)

    def test_ambiguous_or_valid_input_is_not_rechecked(self):
        ambiguous = ValidationResult("unknown", 200, cookie_ambiguous=True)
        self.assertIs(
            health.recheck_rejection(SequenceAPI([]), "c", ambiguous), ambiguous,
        )
        valid = ValidationResult("valid", 200, USER)
        self.assertIs(health.recheck_rejection(SequenceAPI([]), "c", valid), valid)

    def test_attempt_bound_is_respected(self):
        api = SequenceAPI([ValidationResult("expired", 401), ValidationResult("expired", 401)])
        rejected = ValidationResult("expired", 401, error="first")
        health.recheck_rejection(api, "c", rejected, attempts=2, sleep=lambda _s: None)
        self.assertEqual(api.calls, 2)


class ReportTests(unittest.TestCase):
    NOW = datetime(2026, 12, 22, 10, 30, tzinfo=UTC)

    def test_report_counts_and_header(self):
        accounts = [
            {"id": "1", "alias": "Main", "status": "valid", "valid_network": "fp"},
            {"id": "2", "alias": "Alt", "status": "expired", "valid_network": "old"},
            {"id": "3", "alias": "Spare", "status": "unknown"},
        ]
        report = health.build_report(accounts, fingerprint="fp", version="1.1.0",
                                     now=self.NOW)
        self.assertIn("1.1.0", report)
        self.assertIn("Network code (current run): fp", report)
        self.assertIn("Accounts: 3 (1 valid, 1 expired, 1 not checked)", report)
        self.assertIn("[1] Main", report)
        self.assertIn(health.REPORT_EXCLUSION_NOTE, report)
        self.assertTrue(report.endswith("\n"))

    def test_report_never_carries_cookie_material(self):
        secret = "SECRET-COOKIE-VALUE-1234567890"
        accounts = [{
            "id": "1", "alias": "Main", "status": "expired",
            "cookie_enc": secret, "cookie": secret,
            "last_error": f"401 token={secret} .ROBLOSECURITY={secret}",
            "valid_network": "fp",
        }]
        report = health.build_report(accounts, fingerprint="fp", now=self.NOW)
        self.assertNotIn(secret, report)
        self.assertIn("Last error (sanitized):", report)

    def test_report_marks_missing_provenance(self):
        report = health.build_report([{"id": "1", "status": "unknown"}], now=self.NOW)
        self.assertIn("Last verified: not recorded", report)
        self.assertIn("Verified on network: not recorded", report)
        self.assertIn("Network code (current run): unavailable", report)

    def test_report_summarises_network_change(self):
        account = {
            "id": "1", "alias": "Main", "status": "expired",
            "last_valid_at": "2026-12-21T10:00:00+00:00", "valid_network": "aaaa",
            "session_note": health.KIND_EXPIRED_NETWORK,
        }
        report = health.build_report([account], fingerprint="bbbb", now=self.NOW)
        self.assertIn(health.TITLE_EXPIRED_NETWORK, report)
        self.assertIn("Session note: expired_network", report)


class SanitizeErrorTests(unittest.TestCase):
    def test_common_status_phrases_survive(self):
        for phrase in ("401 not authenticated", "HTTP 429 too many requests",
                       "HTTP 500 server error"):
            self.assertEqual(health.sanitize_error(phrase), phrase)

    def test_secrets_are_removed(self):
        probe = "token=c2VjcmV0LWNvb2tpZQ== Authorization: Bearer abcdef"
        for secret in ("c2VjcmV0LWNvb2tpZQ==", "abcdef"):
            self.assertNotIn(secret, health.sanitize_error(probe))

    def test_long_opaque_identifiers_are_removed(self):
        probe = ".ROBLOSECURITY=3f9a1c2b7d40aa11bb22cc33"
        self.assertNotIn("3f9a1c2b7d40aa11bb22cc33", health.sanitize_error(probe))

    def test_output_is_single_line_and_bounded(self):
        text = health.sanitize_error("line one\nline two " + "x" * 500, limit=40)
        self.assertNotIn("\n", text)
        self.assertLessEqual(len(text), 40)

    def test_empty_input_is_empty(self):
        self.assertEqual(health.sanitize_error(None), "")


if __name__ == "__main__":
    unittest.main()
