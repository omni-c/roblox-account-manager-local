# Thread harness intentionally captures unexpected failures for test reporting.
# ruff: noqa: BLE001
import base64
import gc
import json
import tempfile
import threading
import time
import unittest
import urllib.parse
from pathlib import Path

from ram_app.core import (
    AUTH_TICKET_URL,
    CLIENT_ASSERTION_URL,
    IDENTITY_URL,
    LEGACY_VALIDATION_URL,
    REFERER_URL,
    REFRESH_SESSION_URL,
    AccountStore,
    ApiResult,
    CookieError,
    HttpResult,
    LaunchError,
    LaunchOutcome,
    LaunchRequest,
    LaunchTarget,
    MultiInstanceController,
    NamedMutex,
    RobloxAPI,
    RobloxCookieLock,
    RobloxLauncher,
    SecurityError,
    StorageError,
    ValidationResult,
    _host_allowed,
    build_direct_args,
    build_place_launcher_url,
    build_protocol_url,
    canonical_user,
    find_roblox_exe,
    launch_rejects_cookie,
    normalize_cookie,
    parse_place_input,
    perform_launch,
    redact_text,
    validate_job_id,
    validation_covers_cookie,
    validation_rejects_cookie,
)

COOKIE_OLD = "_|WARNING:-DO-NOT-SHARE-THIS.--old-cookie_abcdefghijklmnopqrstuvwxyz0123456789"
COOKIE_NEW = "_|WARNING:-DO-NOT-SHARE-THIS.--new-cookie_abcdefghijklmnopqrstuvwxyz9876543210"
COOKIE_NEWER = "_|WARNING:-DO-NOT-SHARE-THIS.--newer-cookie_abcdefghijklmnopqrstuvwxyz1234567890"
USER = {"id": 123, "name": "builderman", "displayName": "Builderman"}


def http(status=200, headers=None, body=b"", error=""):
    return HttpResult(status=status, headers=headers or [], body=body, error=error)


def json_http(value, status=200, headers=None):
    return http(status, headers, json.dumps(value).encode("utf-8"))


def _cleanup_temp_dir(temp) -> None:
    # Windows may keep just-closed app/Tk files briefly locked; retry cleanup.
    for attempt in range(15):
        try:
            temp.cleanup()
            return
        except OSError:
            if attempt == 14:
                raise
            gc.collect()
            time.sleep(0.2)


class FakeCrypto:
    use_dpapi = True

    def encrypt(self, plaintext):
        return "dpapi:fake-" + base64.b64encode(plaintext.encode()).decode()

    def decrypt(self, stored):
        if stored.startswith("dpapi:fake-"):
            return base64.b64decode(stored[len("dpapi:fake-"):]).decode()
        if stored.startswith("b64:"):
            return base64.b64decode(stored[4:]).decode()
        if stored.startswith("dpapi:"):
            raise ValueError("unknown dpapi")
        return stored

    @staticmethod
    def needs_migration(stored):
        return bool(stored) and not stored.startswith("dpapi:")


class CookieTests(unittest.TestCase):
    def test_normalize_raw_header_and_new_format(self):
        self.assertEqual(normalize_cookie(COOKIE_OLD), COOKIE_OLD)
        self.assertEqual(normalize_cookie(f"Cookie: .ROBLOSECURITY={COOKIE_OLD}; other=x"), COOKIE_OLD)
        new_format = "new-rob-cookie-format_" + "A" * 80
        self.assertEqual(normalize_cookie(new_format), new_format)

    def test_reject_multiple_lines_and_cookie_splitting(self):
        with self.assertRaises(CookieError):
            normalize_cookie(COOKIE_OLD + "\n" + COOKIE_NEW)
        with self.assertRaises(CookieError):
            normalize_cookie(COOKIE_OLD + "; other=x")
        with self.assertRaises(CookieError):
            normalize_cookie("short")

    def test_redaction_removes_secrets(self):
        text = (
            f".ROBLOSECURITY={COOKIE_OLD} x-csrf-token: csrfsecret "
            "rbx-authentication-ticket=ticketsecret gameinfo:ticketsecret+launchtime:1 "
            '{\"clientAssertion\":\"assertion-secret\"}'
        )
        cleaned = redact_text(text)
        self.assertNotIn(COOKIE_OLD, cleaned)
        self.assertNotIn("csrfsecret", cleaned)
        self.assertNotIn("ticketsecret", cleaned)
        self.assertNotIn("assertion-secret", cleaned)

    def test_redaction_removes_raw_cookie_formats_without_warning_prefix(self):
        cookies = (
            "new-rob-cookie-format_" + "A" * 80,
            "GgIQAQ." + "0123456789ABCDEF" * 8,
            "0123456789ABCDEF" * 8,
        )
        for cookie in cookies:
            contexts = (
                f"cookie={cookie}",
                f"Cookie: .ROBLOSECURITY={cookie}; other=x",
                json.dumps({"cookie": cookie}),
                json.dumps({"cookie_enc": cookie}),
                json.dumps({"nested": {"cookie_meta_enc": cookie}}),
            )
            if not cookie.startswith("new-rob-cookie-format_"):
                # Unknown future formats are only guaranteed redaction in an
                # explicitly named cookie field, not in arbitrary free prose.
                contexts += (f"opaque credential: {cookie}",)
            for text in contexts:
                with self.subTest(cookie=cookie[:24], context=text[:32]):
                    cleaned = redact_text(text)
                    self.assertNotIn(cookie, cleaned)
                    self.assertNotIn("GgIQAQ.", cleaned)
                    self.assertIn("<redacted-cookie>", cleaned)

    def test_redaction_covers_named_short_values_but_preserves_ordinary_prose(self):
        self.assertEqual(redact_text("cookie=short-secret"), "cookie=<redacted-cookie>")
        self.assertEqual(
            redact_text('{"cookie_enc":"dpapi:ciphertext"}'),
            '{"cookie_enc":"<redacted-cookie>"}',
        )
        self.assertEqual(
            redact_text("Cookie: .ROBLOSECURITY = short-secret; other=x"),
            "Cookie: .ROBLOSECURITY = <redacted-cookie>; other=x",
        )
        self.assertEqual(
            redact_text(".ROBLOSECURITY: short-secret"),
            ".ROBLOSECURITY: <redacted-cookie>",
        )
        prose = "Cookie policy retains short identifiers such as abc and user_123."
        self.assertEqual(redact_text(prose), prose)

    def test_redaction_removes_assertion_in_header_and_json_forms(self):
        for text in (
            "clientAssertion=header-secret",
            '{"clientAssertion":"json-secret"}',
            "clientAssertion: 'quoted-secret'",
        ):
            with self.subTest(text=text):
                cleaned = redact_text(text)
                self.assertNotIn("header-secret", cleaned)
                self.assertNotIn("json-secret", cleaned)
                self.assertNotIn("quoted-secret", cleaned)

    def test_redaction_covers_quoted_assertion_spaces_and_escapes(self):
        cases = {
            '{"clientAssertion":"secret with spaces"}': '{"clientAssertion":"<redacted>"}',
            "clientAssertion='single secret'": "clientAssertion='<redacted>'",
            '{"clientAssertion":"escaped\\\"secret"}': '{"clientAssertion":"<redacted>"}',
        }
        for text, expected in cases.items():
            with self.subTest(text=text):
                self.assertEqual(redact_text(text), expected)

    def test_canonical_user_supports_both_roblox_formats(self):
        self.assertEqual(canonical_user(USER)["id"], 123)
        converted = canonical_user({"UserId": 456, "Name": "name", "DisplayName": "Display"})
        self.assertEqual((converted["id"], converted["name"], converted["displayName"]), (456, "name", "Display"))
        with self.assertRaises(ValueError):
            canonical_user({"name": "missing-id"})


class StorageTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.store = AccountStore(self.root, FakeCrypto())

    def tearDown(self):
        _cleanup_temp_dir(self.temp)

    def test_atomic_save_backup_and_legacy_migration(self):
        acc = {"id": "a", "cookie_enc": "b64:" + base64.b64encode(COOKIE_OLD.encode()).decode()}
        self.store.save_accounts([acc])
        raw = json.loads(self.store.accounts_path.read_text())
        self.assertTrue(raw[0]["cookie_enc"].startswith("dpapi:"))
        self.assertEqual(self.store.crypto.decrypt(raw[0]["cookie_enc"]), COOKIE_OLD)
        acc["cookie_enc"] = raw[0]["cookie_enc"]
        acc["username"] = "changed"
        self.store.save_accounts([acc])
        self.assertTrue(self.store.backup_path.exists())
        backup = json.loads(self.store.backup_path.read_text())[0]
        self.assertEqual(backup["username"], "")
        self.assertEqual(backup["id"], "a")
        self.assertEqual(self.store.crypto.decrypt(backup["cookie_enc"]), COOKIE_OLD)

    def test_legacy_main_is_encrypted_before_it_becomes_backup(self):
        for legacy in (
            COOKIE_OLD,
            "b64:" + base64.b64encode(COOKIE_OLD.encode()).decode(),
        ):
            with self.subTest(legacy=legacy[:12]):
                self.store.accounts_path.write_text(json.dumps([{
                    "id": "legacy", "cookie_enc": legacy, "username": "before",
                }]), encoding="utf-8")
                if self.store.backup_path.exists():
                    self.store.backup_path.unlink()
                accounts = self.store.load_accounts()
                self.store.save_accounts(accounts)
                main = json.loads(self.store.accounts_path.read_text(encoding="utf-8"))[0]
                backup_text = self.store.backup_path.read_text(encoding="utf-8")
                backup = json.loads(backup_text)[0]
                self.assertTrue(main["cookie_enc"].startswith("dpapi:"))
                self.assertTrue(backup["cookie_enc"].startswith("dpapi:"))
                self.assertNotIn(COOKIE_OLD, backup_text)
                self.assertNotIn("b64:", backup_text)
                self.assertEqual(self.store.crypto.decrypt(backup["cookie_enc"]), COOKIE_OLD)
                self.assertEqual(backup["username"], "before")

    def test_invalid_main_never_replaces_known_good_backup(self):
        for corrupt in ("{broken", '{"id":"broken"}', '[{"id":"broken"},"bad"]'):
            with self.subTest(corrupt=corrupt), tempfile.TemporaryDirectory() as temp:
                store = AccountStore(Path(temp), FakeCrypto())
                store.save_accounts([{"id": "good", "cookie_enc": "", "username": "first"}])
                store.save_accounts([{"id": "good", "cookie_enc": "", "username": "second"}])
                known_good = store.backup_path.read_bytes()
                store.accounts_path.write_text(corrupt, encoding="utf-8")

                store.save_accounts([{"id": "replacement", "cookie_enc": ""}])

                self.assertEqual(store.backup_path.read_bytes(), known_good)
                self.assertEqual(
                    json.loads(store.accounts_path.read_text(encoding="utf-8"))[0]["id"],
                    "replacement",
                )

    def test_valid_main_protection_failure_preserves_main_and_backup(self):
        self.store.save_accounts([{"id": "good", "cookie_enc": "", "username": "first"}])
        self.store.save_accounts([{"id": "good", "cookie_enc": "", "username": "second"}])
        known_good = self.store.backup_path.read_bytes()
        self.store.accounts_path.write_text(json.dumps([{
            "id": "legacy", "cookie_enc": COOKIE_OLD,
        }]), encoding="utf-8")
        previous_main = self.store.accounts_path.read_bytes()

        class FailingCrypto(FakeCrypto):
            def encrypt(self, _plaintext):
                raise SecurityError("synthetic DPAPI failure")

        self.store.crypto = FailingCrypto()
        with self.assertRaises(StorageError):
            self.store.save_accounts([{"id": "new", "cookie_enc": ""}])
        self.assertEqual(self.store.accounts_path.read_bytes(), previous_main)
        self.assertEqual(self.store.backup_path.read_bytes(), known_good)

    def test_valid_main_migration_failure_never_falls_back_to_older_backup(self):
        self.store.save_accounts([{"id": "good", "cookie_enc": "", "username": "older-backup"}])
        self.store.save_accounts([{"id": "good", "cookie_enc": "", "username": "newer-main"}])
        known_good_backup = self.store.backup_path.read_bytes()
        self.store.accounts_path.write_text(json.dumps([{
            "id": "good", "cookie_enc": COOKIE_NEW, "username": "valid-main",
        }]), encoding="utf-8")
        previous_main = self.store.accounts_path.read_bytes()

        class FailingCrypto(FakeCrypto):
            def encrypt(self, _plaintext):
                raise SecurityError("synthetic DPAPI migration failure")

        self.store.crypto = FailingCrypto()
        accounts = self.store.load_accounts()

        self.assertEqual(accounts, [])
        self.assertTrue(self.store.read_only)
        self.assertEqual(self.store.accounts_path.read_bytes(), previous_main)
        self.assertEqual(self.store.backup_path.read_bytes(), known_good_backup)
        self.assertEqual(list(self.root.glob("accounts.corrupt-*.json")), [])
        with self.assertRaises(StorageError):
            self.store.save_accounts([{"id": "replacement", "cookie_enc": ""}])

    def test_unknown_account_fields_round_trip_through_main_and_backup(self):
        future = {"nested": [1, True, None, {"name": "future"}]}
        self.store.save_accounts([{
            "id": "future", "cookie_enc": "", "future_field": future,
        }])
        current = json.loads(self.store.accounts_path.read_text(encoding="utf-8"))[0]
        current["username"] = "changed"
        self.store.save_accounts([current])
        backup = json.loads(self.store.backup_path.read_text(encoding="utf-8"))[0]
        main = json.loads(self.store.accounts_path.read_text(encoding="utf-8"))[0]
        self.assertEqual(backup["future_field"], future)
        self.assertEqual(main["future_field"], future)

    def test_legacy_cookie_metadata_is_encrypted_on_save(self):
        metadata = '{"version":1,"cookie_sha256":"synthetic"}'
        legacy = "b64:" + base64.b64encode(metadata.encode()).decode()
        self.store.save_accounts([{"id": "meta", "cookie_enc": "", "cookie_meta_enc": legacy}])
        stored = json.loads(self.store.accounts_path.read_text(encoding="utf-8"))[0]
        self.assertTrue(stored["cookie_meta_enc"].startswith("dpapi:"))
        self.assertEqual(self.store.crypto.decrypt(stored["cookie_meta_enc"]), metadata)

    def test_recovered_legacy_backup_is_encrypted_during_load(self):
        metadata = '{"version":1,"cookie_sha256":"synthetic"}'
        legacy_metadata = "b64:" + base64.b64encode(metadata.encode()).decode()
        self.store.accounts_path.write_text("{broken", encoding="utf-8")
        self.store.backup_path.write_text(json.dumps([{
            "id": "legacy", "cookie_enc": COOKIE_OLD, "cookie_meta_enc": legacy_metadata,
        }]), encoding="utf-8")

        accounts = self.store.load_accounts()

        self.assertFalse(self.store.read_only)
        self.assertEqual(accounts[0]["id"], "legacy")
        backup_text = self.store.backup_path.read_text(encoding="utf-8")
        backup = json.loads(backup_text)[0]
        self.assertNotIn(COOKIE_OLD, backup_text)
        self.assertNotIn("b64:", backup_text)
        self.assertTrue(backup["cookie_enc"].startswith("dpapi:"))
        self.assertTrue(backup["cookie_meta_enc"].startswith("dpapi:"))
        self.assertEqual(self.store.crypto.decrypt(backup["cookie_enc"]), COOKIE_OLD)
        self.assertEqual(self.store.crypto.decrypt(backup["cookie_meta_enc"]), metadata)

    def test_corrupt_main_recovers_backup_without_deleting_evidence(self):
        self.store.save_accounts([{"id": "good", "cookie_enc": ""}])
        self.store.save_accounts([{"id": "good", "cookie_enc": "", "username": "backup"}])
        self.store.accounts_path.write_text("{broken", encoding="utf-8")
        store = AccountStore(self.root, FakeCrypto())
        accounts = store.load_accounts()
        self.assertEqual(accounts[0]["id"], "good")
        self.assertEqual(accounts[0]["username"], "")  # backup là save đầu, không phải main mới
        self.assertIn("restored from backup", store.warning)
        evidence = list(self.root.glob("accounts.corrupt-*.json"))
        self.assertEqual(len(evidence), 1)
        self.assertEqual(evidence[0].read_text(encoding="utf-8"), "{broken")

    def test_missing_main_recovers_existing_backup(self):
        self.store.save_accounts([{"id": "good", "cookie_enc": "", "username": "first"}])
        self.store.save_accounts([{"id": "good", "cookie_enc": "", "username": "second"}])
        self.store.accounts_path.unlink()
        store = AccountStore(self.root, FakeCrypto())
        accounts = store.load_accounts()
        self.assertEqual(accounts[0]["username"], "first")
        self.assertFalse(store.read_only)
        self.assertIn("missing", store.warning)

    def test_unrecoverable_file_is_read_only(self):
        self.store.accounts_path.write_text("{broken", encoding="utf-8")
        store = AccountStore(self.root, FakeCrypto())
        self.assertEqual(store.load_accounts(), [])
        self.assertTrue(store.read_only)
        with self.assertRaises(StorageError):
            store.save_accounts([])

    def test_773_fix_defaults_off(self):
        # v1.3.2: the exclusive RobloxCookies.dat lock is opt-in — new and
        # migrated-default installs must not hold it unless the user enables
        # the setting explicitly.
        from ram_app.core import DEFAULT_SETTINGS

        self.assertFalse(DEFAULT_SETTINGS["apply_773_fix"])
        settings = self.store.load_settings()
        self.assertFalse(settings["apply_773_fix"])

    def test_multi_instance_and_webhook_default_off_but_explicit_choice_kept(self):
        # v1.3.3 (learned from ic3w0lf22 RAM + RoALT): multi-instance and
        # Discord alerts are opt-in on new installs, but an explicit saved
        # choice is always respected.
        from ram_app.core import DEFAULT_SETTINGS

        self.assertFalse(DEFAULT_SETTINGS["multi_instance"])
        self.assertFalse(DEFAULT_SETTINGS["webhook_enabled"])
        self.assertEqual(DEFAULT_SETTINGS["webhook"], "")
        self.store.settings_path.write_text(json.dumps({"multi_instance": True, "webhook_enabled": True, "webhook": "https://discord.com/api/webhooks/1/x"}))
        settings = self.store.load_settings()
        self.assertTrue(settings["multi_instance"])
        self.assertTrue(settings["webhook_enabled"])
        self.assertIn("discord.com", settings["webhook"])

    def test_vault_backup_roundtrip_merge_and_dpapi_gate(self):
        from ram_app.core import (
            VaultBackupError,
            build_vault_backup,
            merge_backup_accounts,
            read_vault_backup,
        )

        crypto = FakeCrypto()
        accounts = [
            {"id": "a1", "username": "Builderman", "user_id": 123, "cookie_enc": "dpapi:fake-eA==", "is_main": True},
            {"id": "a2", "username": "AltOne", "user_id": 456, "cookie_enc": "dpapi:fake-eQ=="},
        ]
        payload = build_vault_backup(crypto, accounts)
        self.assertEqual(payload["format"], "ram-vault-backup")
        self.assertNotIn("Builderman", payload["data"])  # encrypted at rest
        restored = read_vault_backup(crypto, payload)
        self.assertEqual([a["username"] for a in restored], ["Builderman", "AltOne"])
        self.assertTrue(restored[0]["is_main"])

        store = [dict(a) for a in accounts]
        imported = [
            {"id": "other", "username": "builderman", "user_id": 999},  # dup username (case-insensitive)
            {"id": "a2", "username": "Renamed", "user_id": 456},          # dup user id
            {"id": "a3", "username": "NewAlt", "user_id": 789},           # genuinely new
        ]
        self.assertEqual(merge_backup_accounts(store, imported), 1)
        self.assertEqual(len(store), 3)

        class NoDpapi:
            use_dpapi = False
        with self.assertRaises(VaultBackupError):
            build_vault_backup(NoDpapi(), accounts)  # type: ignore[arg-type]
        with self.assertRaises(VaultBackupError):
            read_vault_backup(crypto, {"format": "nope", "data": "x"})

    def test_settings_are_validated_and_bool_refresh_migrates_to_ask(self):
        self.store.settings_path.write_text(json.dumps({"launch_delay": -4, "auto_refresh": True}))
        settings = self.store.load_settings()
        self.assertEqual(settings["launch_delay"], 0.0)
        self.assertEqual(settings["auto_refresh"], "ask")
        self.store.settings_path.write_text(json.dumps({"launch_delay": "bad", "launch_mode": "bad"}))
        settings = self.store.load_settings()
        self.assertEqual(settings["launch_delay"], 2.0)
        self.assertEqual(settings["launch_mode"], "auto")
        self.store.settings_path.write_text(json.dumps({
            "multi_instance": "false", "check_on_startup": "true", "sidebar_visible": "false",
            "animations": "false", "theme": "invalid",
        }))
        settings = self.store.load_settings()
        self.assertFalse(settings["multi_instance"])
        self.assertTrue(settings["check_on_startup"])
        self.assertFalse(settings["sidebar_visible"])
        self.assertFalse(settings["animations"])
        self.assertEqual(settings["theme"], "midnight")


class CookieReplacementTests(unittest.TestCase):
    @staticmethod
    def result(headers, url=IDENTITY_URL):
        return HttpResult(
            status=200,
            headers=[("Set-Cookie", value) for value in headers],
            url=url,
        )

    def test_conflicting_duplicate_headers_are_ambiguous_in_both_orders(self):
        new = f".ROBLOSECURITY={COOKIE_NEW}; Domain=.roblox.com; Path=/"
        old = f".ROBLOSECURITY={COOKIE_OLD}; Domain=.roblox.com; Path=/"
        delete = ".ROBLOSECURITY=; Max-Age=0; Domain=.roblox.com; Path=/"
        for first, second in ((new, delete), (delete, new), (new, old), (old, new)):
            with self.subTest(first=first[:45], second=second[:45]):
                result = self.result([first, second])
                self.assertTrue(getattr(result, "response_cookie_ambiguous", False))
                self.assertIsNone(result.response_rotated_cookie)
                self.assertFalse(result.response_cookie_invalidated)

    def test_identical_duplicate_headers_are_not_ambiguous(self):
        header = f".ROBLOSECURITY={COOKIE_NEW}; Domain=.roblox.com; Path=/"
        result = self.result([header, header])
        self.assertFalse(getattr(result, "response_cookie_ambiguous", False))
        self.assertEqual(result.response_rotated_cookie, COOKIE_NEW)
        self.assertFalse(result.response_cookie_invalidated)

    def test_unrelated_domain_is_ignored_in_both_orders(self):
        unrelated = f".ROBLOSECURITY={COOKIE_NEW}; Domain=example.com; Path=/"
        valid = f".ROBLOSECURITY={COOKIE_NEWER}; Domain=.roblox.com; Path=/"
        for headers in ([unrelated, valid], [valid, unrelated]):
            with self.subTest(headers=headers):
                result = self.result(headers)
                self.assertFalse(getattr(result, "response_cookie_ambiguous", False))
                self.assertEqual(result.response_rotated_cookie, COOKIE_NEWER)
                self.assertFalse(result.response_cookie_invalidated)

    def test_out_of_scope_path_is_ignored_in_both_orders(self):
        unrelated = f".ROBLOSECURITY={COOKIE_NEW}; Domain=.roblox.com; Path=/other"
        valid = f".ROBLOSECURITY={COOKIE_NEWER}; Domain=.roblox.com; Path=/v1"
        for headers in ([unrelated, valid], [valid, unrelated]):
            with self.subTest(headers=headers):
                result = self.result(headers)
                self.assertFalse(getattr(result, "response_cookie_ambiguous", False))
                self.assertEqual(result.response_rotated_cookie, COOKIE_NEWER)

    def test_distinct_applicable_scopes_fail_closed_in_both_orders(self):
        broad = f".ROBLOSECURITY={COOKIE_NEW}; Domain=.roblox.com; Path=/"
        narrow = f".ROBLOSECURITY={COOKIE_NEWER}; Domain=users.roblox.com; Path=/v1"
        for headers in ([broad, narrow], [narrow, broad]):
            with self.subTest(headers=headers):
                result = self.result(headers)
                self.assertTrue(getattr(result, "response_cookie_ambiguous", False))
                self.assertIsNone(result.response_rotated_cookie)
                self.assertFalse(result.response_cookie_invalidated)

    def test_missing_request_url_and_malformed_value_fail_closed(self):
        valid = f".ROBLOSECURITY={COOKIE_NEW}; Domain=.roblox.com; Path=/"
        for result in (
            self.result([valid], url=""),
            self.result([".ROBLOSECURITY=short; Domain=.roblox.com; Path=/"]),
        ):
            with self.subTest(url=result.url, headers=result.headers):
                self.assertTrue(getattr(result, "response_cookie_ambiguous", False))
                self.assertIsNone(result.response_rotated_cookie)
                self.assertFalse(result.response_cookie_invalidated)

    def test_malformed_and_duplicate_attributes_fail_closed_in_both_orders(self):
        prefix = f".ROBLOSECURITY={COOKIE_NEW}; Domain=.roblox.com"
        headers = (
            f"{prefix}; Path=/; Max-Age=garbage",
            f"{prefix}; Path=/; Expires=garbage",
            f"{prefix}; Path=/other; Path=/",
            f"{prefix}; Path=/; Path=/other",
            f"{prefix}; Path=/; Max-Age=100; Max-Age=0",
            f"{prefix}; Path=/; Max-Age=0; Max-Age=100",
            f".ROBLOSECURITY={COOKIE_NEW},.ROBLOSECURITY={COOKIE_OLD}; Domain=.roblox.com; Path=/",
        )
        for header in headers:
            with self.subTest(header=header):
                result = self.result([header])
                self.assertTrue(result.response_cookie_ambiguous)
                self.assertIsNone(result.response_rotated_cookie)
                self.assertFalse(result.response_cookie_invalidated)


class SequenceAPI(RobloxAPI):
    def __init__(self, responses):
        super().__init__(attempts=3, sleep=lambda _: None)
        self.responses = list(responses)
        self.calls = []

    def _request(self, method, url, cookie=None, headers=None, data=None, extra_hosts=()):
        self.calls.append((method, url, cookie, dict(headers or {}), data))
        result = self.responses.pop(0)
        result.url = url  # Match production HttpResult scope/provenance context.
        return result


class ApiTests(unittest.TestCase):
    def test_retry_delay_honors_http_date_retry_after(self):
        import email.utils
        from datetime import UTC, datetime, timedelta

        soon = email.utils.format_datetime(
            datetime.now(UTC) + timedelta(seconds=10), usegmt=True)
        delay = RobloxAPI._retry_delay(http(429, [("Retry-After", soon)]), 0)
        self.assertGreaterEqual(delay, 8.0)
        self.assertLessEqual(delay, 15.0)
        # Numeric Retry-After is capped at 15s; malformed falls back to backoff.
        self.assertEqual(
            RobloxAPI._retry_delay(http(429, [("Retry-After", "90")]), 0), 15)
        self.assertEqual(
            RobloxAPI._retry_delay(http(503, [("Retry-After", "soon")]), 0), 0.4)

    def test_ticket_flow_sends_assertion_body_headers_and_csrf_retry(self):
        api = SequenceAPI([
            json_http({"clientAssertion": "assertion-secret"}),
            http(403, [("x-csrf-token", "csrf-one")],
                 body=b'{"errors":[{"message":"Token Validation Failed"}]}'),
            http(200, [("rbx-authentication-ticket", "ticket-value")]),
        ])
        result = api.get_auth_ticket(COOKIE_OLD)
        self.assertTrue(result.ok, result.error)
        self.assertEqual(result.value, "ticket-value")
        self.assertFalse(result.auth_error)
        self.assertFalse(result.auth_rejected)
        self.assertEqual(len(api.calls), 3)

        assertion_call, challenge_call, retry_call = api.calls
        self.assertEqual(assertion_call[:2], ("GET", CLIENT_ASSERTION_URL))
        self.assertEqual(assertion_call[3]["Referer"], REFERER_URL)
        for call in (challenge_call, retry_call):
            self.assertEqual(call[:2], ("POST", AUTH_TICKET_URL))
            self.assertEqual(call[2], COOKIE_OLD)
            self.assertEqual(call[3]["Referer"], REFERER_URL)
            self.assertEqual(call[3]["RBXAuthenticationNegotiation"], "1")
            self.assertEqual(call[3]["Content-Type"], "application/json")
            self.assertEqual(json.loads(call[4]), {"clientAssertion": "assertion-secret"})
        self.assertNotIn("X-CSRF-TOKEN", challenge_call[3])
        self.assertEqual(retry_call[3]["X-CSRF-TOKEN"], "csrf-one")

    def test_csrf_token_validation_failed_without_header_is_not_auth_rejection(self):
        api = SequenceAPI([
            json_http({"clientAssertion": "assertion"}),
            http(403, body=b'{"errors":[{"message":"Token Validation Failed"}]}'),
        ])
        api.attempts = 1
        result = api.get_auth_ticket(COOKIE_OLD)
        self.assertFalse(result.ok)
        self.assertFalse(result.auth_error)
        self.assertFalse(result.auth_rejected)
        self.assertEqual(len(api.calls), 2)

    def test_csrf_challenge_header_is_not_retried_as_a_token_challenge(self):
        api = SequenceAPI([
            json_http({"clientAssertion": "assertion"}),
            http(403, [("x-csrf-token", "csrf"), ("Rblx-Challenge-Type", "interactive")]),
        ])
        result = api.get_auth_ticket(COOKIE_OLD)
        self.assertFalse(result.ok)
        self.assertFalse(result.auth_rejected)
        self.assertEqual(len(api.calls), 2)

    def test_csrf_retry_is_bounded_to_one_even_with_a_second_token(self):
        api = SequenceAPI([
            json_http({"clientAssertion": "assertion"}),
            http(403, [("x-csrf-token", "csrf-one")]),
            http(403, [("x-csrf-token", "csrf-two")]),
        ])
        result = api.get_auth_ticket(COOKIE_OLD)
        self.assertFalse(result.ok)
        self.assertEqual(len(api.calls), 3)
        self.assertEqual(api.calls[2][3]["X-CSRF-TOKEN"], "csrf-one")

    def test_non_idempotent_ticket_post_is_not_retried_on_500(self):
        api = SequenceAPI([
            json_http({"clientAssertion": "assertion"}),
            http(500),
            http(200, [("rbx-authentication-ticket", "must-not-be-used")]),
        ])
        result = api.get_auth_ticket(COOKIE_OLD)
        self.assertFalse(result.ok)
        self.assertEqual(len(api.calls), 2)

    def test_safe_get_retry_uses_explicit_status_set(self):
        rejected = SequenceAPI([http(501), json_http({"clientAssertion": "unused"})])
        result = rejected.get_client_assertion(COOKIE_OLD)
        self.assertFalse(result.ok)
        self.assertEqual(len(rejected.calls), 1)

        retried = SequenceAPI([http(502), json_http({"clientAssertion": "assertion"})])
        result = retried.get_client_assertion(COOKIE_OLD)
        self.assertTrue(result.ok, result.error)
        self.assertEqual(len(retried.calls), 2)

    def test_assertion_failure_falls_back_to_empty_json_with_warning(self):
        api = SequenceAPI([
            http(500, body=b"temporary"),
            http(200, [("rbx-authentication-ticket", "ticket-fallback")]),
        ])
        api.attempts = 1
        result = api.get_auth_ticket(COOKIE_OLD)
        self.assertTrue(result.ok, result.error)
        self.assertEqual(result.value, "ticket-fallback")
        self.assertEqual(json.loads(api.calls[1][4]), {})
        self.assertTrue(result.warnings)
        self.assertIn("without assertion", result.warnings[0])
        self.assertFalse(result.auth_rejected)

    def test_assertion_401_fallback_is_flagged_but_not_confirmed(self):
        api = SequenceAPI([
            http(401, body=b'{"errors":[{"message":"Authorization has been denied"}]}'),
            http(200, [("rbx-authentication-ticket", "ticket-fallback")]),
        ])
        api.attempts = 1
        result = api.get_auth_ticket(COOKIE_OLD)
        self.assertTrue(result.ok, result.error)
        self.assertTrue(result.auth_rejected)
        self.assertFalse(result.auth_error)
        self.assertEqual(json.loads(api.calls[1][4]), {})

    def test_ticket_401_is_a_hint_not_confirmed_auth_error(self):
        api = SequenceAPI([
            json_http({"clientAssertion": "assertion"}),
            http(401, body=b'{"errors":[{"message":"Authorization has been denied"}]}'),
        ])
        api.attempts = 1
        result = api.get_auth_ticket(COOKIE_OLD)
        self.assertFalse(result.ok)
        self.assertTrue(result.auth_rejected)
        self.assertFalse(result.auth_error)
        self.assertEqual(len(api.calls), 2)

    def test_refresh_uses_current_session_v2_and_retries_csrf(self):
        api = SequenceAPI([
            http(403, [("x-csrf-token", "csrf")],
                 body=b'{"errors":[{"message":"Token Validation Failed"}]}'),
            http(200, [("Set-Cookie", "other=x; Path=/"),
                       ("Set-Cookie", f".ROBLOSECURITY={COOKIE_NEW}; Path=/; HttpOnly")]),
        ])
        result = api.refresh_session(COOKIE_OLD)
        self.assertTrue(result.ok, result.error)
        self.assertEqual(result.value, COOKIE_NEW)
        self.assertEqual([call[1] for call in api.calls], [REFRESH_SESSION_URL, REFRESH_SESSION_URL])
        self.assertNotIn("logoutfromallsessions", api.calls[0][1])
        self.assertEqual(api.calls[0][4], b"")
        self.assertEqual(api.calls[0][3]["Referer"], REFERER_URL)
        self.assertNotIn("X-CSRF-TOKEN", api.calls[0][3])
        self.assertEqual(api.calls[1][3]["X-CSRF-TOKEN"], "csrf")

    def test_refresh_does_not_mistake_csrf_rotation_for_new_session_cookie(self):
        api = SequenceAPI([
            http(403, [("x-csrf-token", "csrf"),
                       ("Set-Cookie", f".ROBLOSECURITY={COOKIE_NEW}; Path=/")]),
            http(200),
        ])
        result = api.refresh_session(COOKIE_OLD)
        self.assertFalse(result.ok)
        self.assertEqual(result.value, "")
        self.assertEqual(result.rotated_cookie, COOKIE_NEW)
        self.assertEqual([call[2] for call in api.calls], [COOKIE_OLD, COOKIE_NEW])

    def test_refresh_rejects_same_cookie_as_renewal(self):
        api = SequenceAPI([
            http(200, [("Set-Cookie", f".ROBLOSECURITY={COOKIE_OLD}; Path=/")]),
        ])
        result = api.refresh_session(COOKIE_OLD)
        self.assertFalse(result.ok)
        self.assertIn("newer", result.error)

    def test_refresh_401_is_not_confirmed_by_non_identity_endpoint(self):
        api = SequenceAPI([http(401, body=b'{"errors":[{"message":"Authorization denied"}]}')])
        api.attempts = 1
        result = api.refresh_session(COOKIE_OLD)
        self.assertFalse(result.ok)
        self.assertTrue(result.auth_rejected)
        self.assertFalse(result.auth_error)

    def test_validation_uses_modern_identity_endpoint_and_401_is_expired(self):
        api = SequenceAPI([
            http(401, body=b'{"errors":[{"code":9002,"message":"Authentication token is missing"}]}'),
        ])
        result = api.validate_cookie(COOKIE_OLD)
        self.assertEqual(result.status, "expired")
        self.assertEqual([call[1] for call in api.calls], [IDENTITY_URL])

    def test_validation_legacy_login_redirect_is_inconclusive_not_confirmed_expiry(self):
        api = SequenceAPI([
            http(404),
            http(302, [("Location", "https://www.roblox.com/NewLogin?ReturnUrl=%2Fmy%2Faccount%2Fjson")]),
        ])
        result = api.validate_cookie(COOKIE_OLD)
        self.assertEqual(result.status, "unknown")
        self.assertEqual([call[1] for call in api.calls], [IDENTITY_URL, LEGACY_VALIDATION_URL])

    def test_validation_identity_login_redirect_is_inconclusive(self):
        api = SequenceAPI([
            http(302, [("Location", "https://www.roblox.com/NewLogin")]),
        ])
        result = api.validate_cookie(COOKIE_OLD)
        self.assertEqual(result.status, "unknown")
        self.assertEqual(len(api.calls), 1)

    def test_validation_csrf_challenge_does_not_fallback_to_login_redirect(self):
        api = SequenceAPI([
            http(403, [("x-csrf-token", "csrf")],
                 body=b'{"errors":[{"message":"Token Validation Failed"}]}'),
        ])
        result = api.validate_cookie(COOKIE_OLD)
        self.assertEqual(result.status, "unknown")
        self.assertEqual(len(api.calls), 1)
        self.assertEqual(api.calls[0][1], IDENTITY_URL)

    def test_validation_429_is_unknown(self):
        api = SequenceAPI([http(429) for _ in range(6)])
        result = api.validate_cookie(COOKIE_OLD)
        self.assertEqual(result.status, "unknown")
        self.assertNotEqual(result.status, "valid")

    def test_validation_fallback_can_confirm_valid_user(self):
        api = SequenceAPI([
            http(500), http(500), http(500),
            json_http(USER),
        ])
        result = api.validate_cookie(COOKIE_OLD)
        self.assertTrue(result.ok, result.error)
        self.assertEqual(result.user["name"], "builderman")
        self.assertEqual([call[1] for call in api.calls], [IDENTITY_URL] * 3 + [LEGACY_VALIDATION_URL])

    def test_ambiguous_retry_response_stops_after_one_request(self):
        new = f".ROBLOSECURITY={COOKIE_NEW}; Domain=.roblox.com; Path=/"
        delete = ".ROBLOSECURITY=; Max-Age=0; Domain=.roblox.com; Path=/"
        api = SequenceAPI([http(429, [("Set-Cookie", new), ("Set-Cookie", delete)])])
        result = api._retry("GET", IDENTITY_URL, cookie=COOKIE_OLD)
        self.assertTrue(result.response_cookie_ambiguous)
        self.assertEqual(len(api.calls), 1)

    def test_ambiguous_assertion_stops_before_ticket_fallback(self):
        new = f".ROBLOSECURITY={COOKIE_NEW}; Domain=.roblox.com; Path=/"
        delete = ".ROBLOSECURITY=; Max-Age=0; Domain=.roblox.com; Path=/"
        api = SequenceAPI([json_http(
            {"clientAssertion": "assertion"},
            headers=[("Set-Cookie", new), ("Set-Cookie", delete)],
        )])
        result = api.get_auth_ticket(COOKIE_OLD)
        self.assertFalse(result.ok)
        self.assertTrue(result.cookie_ambiguous)
        self.assertFalse(result.auth_rejected)
        self.assertFalse(result.cookie_invalidated)
        self.assertEqual(len(api.calls), 1)

    def test_ambiguous_refresh_is_inconclusive_for_v1_and_v2(self):
        new = f".ROBLOSECURITY={COOKIE_NEW}; Domain=.roblox.com; Path=/"
        delete = ".ROBLOSECURITY=; Max-Age=0; Domain=.roblox.com; Path=/"
        for method_name in ("refresh_rotation", "refresh_session"):
            for headers in ([new, delete], [delete, new]):
                with self.subTest(method=method_name, headers=headers):
                    api = SequenceAPI([http(200, [
                        ("Set-Cookie", value) for value in headers
                    ])])
                    result = getattr(api, method_name)(COOKIE_OLD)
                    self.assertFalse(result.ok)
                    self.assertTrue(result.cookie_ambiguous)
                    self.assertFalse(result.auth_rejected)
                    self.assertFalse(result.cookie_invalidated)
                    self.assertEqual(len(api.calls), 1)

    def test_validation_ambiguous_duplicate_cookie_is_inconclusive_in_both_orders(self):
        new = f".ROBLOSECURITY={COOKIE_NEW}; Domain=.roblox.com; Path=/"
        delete = ".ROBLOSECURITY=; Max-Age=0; Domain=.roblox.com; Path=/"
        for headers in ([new, delete], [delete, new]):
            with self.subTest(headers=headers):
                response = json_http(USER, headers=[
                    ("Set-Cookie", value) for value in headers
                ])
                response.url = IDENTITY_URL
                api = SequenceAPI([response])
                result = api.validate_cookie(COOKIE_OLD)
                self.assertEqual(result.status, "unknown")
                self.assertFalse(result.ok)
                self.assertIsNone(result.rotated_cookie)

    def test_stable_validation_stops_when_a_later_retry_is_ambiguous(self):
        new = f".ROBLOSECURITY={COOKIE_NEW}; Domain=.roblox.com; Path=/"
        delete = ".ROBLOSECURITY=; Max-Age=0; Domain=.roblox.com; Path=/"
        api = SequenceAPI([
            http(429, [("Set-Cookie", new)]),
            http(429, [("Set-Cookie", new), ("Set-Cookie", delete)]),
            json_http(USER),  # Must remain unused after the ambiguous response.
        ])

        result = api.validate_cookie_stable(COOKIE_OLD)

        self.assertEqual(result.status, "unknown")
        self.assertTrue(getattr(result, "cookie_ambiguous", False))
        self.assertIsNone(result.rotated_cookie)
        self.assertEqual(len(api.calls), 2)

    def test_validation_fallback_ambiguity_is_explicit_and_carries_no_candidate(self):
        new = f".ROBLOSECURITY={COOKIE_NEW}; Domain=.roblox.com; Path=/"
        delete = ".ROBLOSECURITY=; Max-Age=0; Domain=.roblox.com; Path=/"
        api = SequenceAPI([
            http(500),
            json_http(USER, headers=[("Set-Cookie", new), ("Set-Cookie", delete)]),
        ])
        api.attempts = 1

        result = api.validate_cookie(COOKIE_OLD)

        self.assertEqual(result.status, "unknown")
        self.assertTrue(getattr(result, "cookie_ambiguous", False))
        self.assertIsNone(result.rotated_cookie)
        self.assertEqual([call[1] for call in api.calls], [IDENTITY_URL, LEGACY_VALIDATION_URL])

    def test_validation_deleted_replacement_is_expired_even_with_identity_body(self):
        api = SequenceAPI([
            json_http(USER, headers=[
                ("Set-Cookie", ".ROBLOSECURITY=; Max-Age=0; Path=/; HttpOnly"),
            ]),
        ])
        result = api.validate_cookie(COOKIE_OLD)
        self.assertEqual(result.status, "expired")
        self.assertIsNone(result.rotated_cookie)
        self.assertEqual(len(api.calls), 1)

    def test_validation_past_expiry_replacement_is_expired(self):
        api = SequenceAPI([
            json_http(USER, headers=[
                ("Set-Cookie", f".ROBLOSECURITY={COOKIE_NEW}; Expires=Thu, 01 Jan 1970 00:00:00 GMT; Path=/"),
            ]),
        ])
        result = api.validate_cookie(COOKIE_OLD)
        self.assertEqual(result.status, "expired")
        self.assertIsNone(result.rotated_cookie)
        self.assertEqual(len(api.calls), 1)

    def test_assertion_deletion_stops_before_ticket_fallback(self):
        api = SequenceAPI([
            json_http({"clientAssertion": "assertion"}, headers=[
                ("Set-Cookie", ".ROBLOSECURITY=deleted; Max-Age=0; Path=/"),
            ]),
        ])
        result = api.get_auth_ticket(COOKIE_OLD)
        self.assertFalse(result.ok)
        self.assertTrue(result.auth_rejected)
        self.assertTrue(result.cookie_invalidated)
        self.assertIsNone(result.rotated_cookie)
        self.assertEqual(len(api.calls), 1)
        self.assertEqual(api.calls[0][1], CLIENT_ASSERTION_URL)

    def test_refresh_final_deletion_preserves_rotation_but_not_renewal(self):
        api = SequenceAPI([
            http(403, [("x-csrf-token", "csrf"),
                       ("Set-Cookie", f".ROBLOSECURITY={COOKIE_NEW}; Path=/")]),
            http(200, [("Set-Cookie", ".ROBLOSECURITY=; Max-Age=0; Path=/")]),
        ])
        result = api.refresh_session(COOKIE_OLD)
        self.assertFalse(result.ok)
        self.assertTrue(result.cookie_invalidated)
        self.assertEqual(result.value, "")
        self.assertEqual(result.rotated_cookie, COOKIE_NEW)
        self.assertEqual([call[2] for call in api.calls], [COOKIE_OLD, COOKIE_NEW])

    def test_cookie_never_sent_to_non_roblox_url(self):
        api = RobloxAPI()
        result = api._request("GET", "https://example.com/steal", cookie=COOKIE_OLD)
        self.assertEqual(result.status, 0)
        self.assertIn("URL blocked", result.error)

    def test_credential_allowlist_is_exact_and_excludes_legacy_assetgame(self):
        self.assertTrue(_host_allowed(IDENTITY_URL, COOKIE_OLD))
        self.assertTrue(_host_allowed(AUTH_TICKET_URL, COOKIE_OLD))
        self.assertTrue(_host_allowed(LEGACY_VALIDATION_URL, COOKIE_OLD))
        self.assertFalse(_host_allowed(
            "https://assetgame.roblox.com/game/PlaceLauncher.ashx", COOKIE_OLD,
        ))
        self.assertFalse(_host_allowed("https://users.roblox.com.evil.example", COOKIE_OLD))
        self.assertFalse(_host_allowed("http://users.roblox.com/v1/users/authenticated", COOKIE_OLD))
        self.assertTrue(_host_allowed("https://tr.rbxcdn.com/avatar.png", None, {"rbxcdn.com"}))

    def test_retry_uses_and_preserves_rotated_cookie(self):
        api = SequenceAPI([
            http(429, [("Set-Cookie", f".ROBLOSECURITY={COOKIE_NEW}; Path=/")]),
            json_http(USER),
        ])
        result = api.validate_cookie(COOKIE_OLD)
        self.assertTrue(result.ok, result.error)
        self.assertEqual(result.rotated_cookie, COOKIE_NEW)
        self.assertEqual(result.validated_cookie, COOKIE_NEW)
        self.assertTrue(validation_covers_cookie(result, COOKIE_NEW))
        self.assertEqual([call[2] for call in api.calls], [COOKIE_OLD, COOKIE_NEW])
        self.assertEqual([call[1] for call in api.calls], [IDENTITY_URL, IDENTITY_URL])

    def test_retry_final_deletion_preserves_carried_rotation_for_probe(self):
        api = SequenceAPI([
            http(429, [("Set-Cookie", f".ROBLOSECURITY={COOKIE_NEW}; Path=/")]),
            http(200, [("Set-Cookie", ".ROBLOSECURITY=; Max-Age=0; Path=/")]),
        ])
        result = api.validate_cookie(COOKIE_OLD)
        self.assertEqual(result.status, "expired")
        self.assertEqual(result.rotated_cookie, COOKIE_NEW)
        self.assertIsNone(result.validated_cookie)
        self.assertEqual(result.rejected_cookies, (COOKIE_NEW,))
        self.assertFalse(validation_rejects_cookie(result, COOKIE_OLD))
        self.assertTrue(validation_rejects_cookie(result, COOKIE_NEW))
        self.assertEqual([call[2] for call in api.calls], [COOKIE_OLD, COOKIE_NEW])

    def test_ticket_csrf_rotation_is_carried_into_successful_retry(self):
        api = SequenceAPI([
            json_http({"clientAssertion": "assertion"}),
            http(403, [("x-csrf-token", "csrf"),
                       ("Set-Cookie", f".ROBLOSECURITY={COOKIE_NEW}; Path=/")]),
            http(200, [("rbx-authentication-ticket", "ticket-value")]),
        ])
        result = api.get_auth_ticket(COOKIE_OLD)
        self.assertTrue(result.ok, result.error)
        self.assertEqual(result.rotated_cookie, COOKIE_NEW)
        self.assertEqual([call[2] for call in api.calls], [COOKIE_OLD, COOKIE_OLD, COOKIE_NEW])

    def test_refresh_final_rotation_supersedes_earlier_csrf_rotation(self):
        api = SequenceAPI([
            http(403, [("x-csrf-token", "csrf"),
                       ("Set-Cookie", f".ROBLOSECURITY={COOKIE_NEW}; Path=/")]),
            http(200, [("Set-Cookie", f".ROBLOSECURITY={COOKIE_NEWER}; Path=/")]),
        ])
        result = api.refresh_session(COOKIE_OLD)
        self.assertTrue(result.ok, result.error)
        self.assertEqual(result.value, COOKIE_NEWER)
        self.assertEqual(result.rotated_cookie, COOKIE_NEWER)
        self.assertEqual([call[2] for call in api.calls], [COOKIE_OLD, COOKIE_NEW])

    def test_retry_then_final_rotation_keeps_distinct_validation_provenance(self):
        api = SequenceAPI([
            http(429, [("Set-Cookie", f".ROBLOSECURITY={COOKIE_NEW}; Path=/")]),
            json_http(USER, headers=[
                ("Set-Cookie", f".ROBLOSECURITY={COOKIE_NEWER}; Path=/"),
            ]),
        ])
        result = api.validate_cookie(COOKIE_OLD)
        self.assertTrue(result.ok, result.error)
        self.assertEqual(result.validated_cookie, COOKIE_NEW)
        self.assertEqual(result.rotated_cookie, COOKIE_NEWER)
        self.assertTrue(validation_covers_cookie(result, COOKIE_NEW))
        self.assertFalse(validation_covers_cookie(result, COOKIE_NEWER))
        self.assertEqual([call[2] for call in api.calls], [COOKIE_OLD, COOKIE_NEW])

    def test_validation_final_response_rotation_is_not_covered_by_old_identity(self):
        api = SequenceAPI([
            json_http(USER, headers=[(
                "Set-Cookie",
                f".ROBLOSECURITY={COOKIE_NEW}; Expires=Wed, 01 Jan 2100 00:00:00 GMT; Path=/",
            )]),
        ])
        result = api.validate_cookie(COOKIE_OLD)
        self.assertTrue(result.ok, result.error)
        self.assertEqual(result.rotated_cookie, COOKIE_NEW)
        self.assertEqual(result.validated_cookie, COOKIE_OLD)
        self.assertTrue(validation_covers_cookie(result, COOKIE_OLD))
        self.assertFalse(validation_covers_cookie(result, COOKIE_NEW))

    def test_validation_401_with_rotation_validates_replacement(self):
        api = SequenceAPI([
            http(401, [("Set-Cookie", f".ROBLOSECURITY={COOKIE_NEW}; Path=/")],
                 body=b'{"errors":[{"message":"User is not authenticated"}]}'),
            json_http(USER),
        ])
        result = api.validate_cookie(COOKIE_OLD)
        self.assertTrue(result.ok, result.error)
        self.assertEqual(result.rotated_cookie, COOKIE_NEW)
        self.assertEqual(result.validated_cookie, COOKIE_NEW)
        self.assertTrue(validation_covers_cookie(result, COOKIE_NEW))
        self.assertEqual([call[2] for call in api.calls], [COOKIE_OLD, COOKIE_NEW])
        self.assertEqual([call[1] for call in api.calls], [IDENTITY_URL, IDENTITY_URL])

    def test_validation_401_with_rejected_replacement_is_expired(self):
        api = SequenceAPI([
            http(401, [("Set-Cookie", f".ROBLOSECURITY={COOKIE_NEW}; Path=/")]),
            http(401),
        ])
        result = api.validate_cookie(COOKIE_OLD)
        self.assertEqual(result.status, "expired")
        self.assertEqual([call[2] for call in api.calls], [COOKIE_OLD, COOKIE_NEW])

    def test_auth_error_with_replacement_cookie_requires_validation(self):
        api = SequenceAPI([
            http(401, [("Set-Cookie", f".ROBLOSECURITY={COOKIE_NEW}; Path=/")],
                 body=b'{"errors":[{"message":"User is not authenticated"}]}'),
        ])
        api.attempts = 1
        result = api.get_csrf_token(COOKIE_OLD)
        self.assertFalse(result.ok)
        self.assertFalse(result.auth_error)
        self.assertTrue(result.auth_rejected)
        self.assertEqual(result.rotated_cookie, COOKIE_NEW)

    def test_concurrent_ticket_requests_keep_cookie_assertion_and_csrf_isolated(self):
        barrier = threading.Barrier(2)
        calls = []
        calls_lock = threading.Lock()
        expected = {
            COOKIE_OLD: ("assertion-old", "csrf-old", "ticket-old"),
            COOKIE_NEW: ("assertion-new", "csrf-new", "ticket-new"),
        }

        class ConcurrentAPI(RobloxAPI):
            def _request(self, method, url, cookie=None, headers=None, data=None, extra_hosts=()):
                headers = headers or {}
                assertion, csrf_expected, ticket = expected[cookie]
                if method == "GET" and url == CLIENT_ASSERTION_URL:
                    return json_http({"clientAssertion": assertion})
                csrf = headers.get("X-CSRF-TOKEN", "")
                if not csrf:
                    return http(403, [("x-csrf-token", csrf_expected)])
                barrier.wait(timeout=3)
                with calls_lock:
                    calls.append((cookie, csrf, data))
                if csrf != csrf_expected:
                    return http(403)
                if json.loads(data) != {"clientAssertion": assertion}:
                    raise AssertionError("client assertion crossed account contexts")
                return http(200, [("rbx-authentication-ticket", ticket)])

        api = ConcurrentAPI(attempts=1)
        results = {}
        errors = []

        def run(cookie):
            try:
                results[cookie] = api.get_auth_ticket(cookie)
            except Exception as exc:  # pragma: no cover - assertion reports thread failure below
                errors.append(exc)

        threads = [threading.Thread(target=run, args=(cookie,)) for cookie in expected]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=5)
        self.assertFalse(any(thread.is_alive() for thread in threads))
        self.assertEqual(errors, [])
        self.assertEqual({(cookie, csrf) for cookie, csrf, _data in calls},
                         {(COOKIE_OLD, "csrf-old"), (COOKIE_NEW, "csrf-new")})
        for cookie, (_assertion, _csrf, ticket) in expected.items():
            self.assertTrue(results[cookie].ok, results[cookie].error)
            self.assertEqual(results[cookie].value, ticket)


class FakeLaunchAPI:
    def __init__(self, validation=None, ticket=None, refresh=None):
        self.validation = validation or {}
        self.ticket = ticket or {}
        self.refresh = refresh or {}
        self.validate_calls = []
        self.ticket_calls = []
        self.refresh_calls = []
        self.events = []
        self.sleeps = []

    def sleep(self, seconds):
        self.sleeps.append(seconds)

    @staticmethod
    def _value(mapping, cookie, default):
        value = mapping.get(cookie, default)
        # A list is a convenient ordered sequence for repeated probes of one cookie.
        if isinstance(value, list):
            return value.pop(0)
        return value

    def validate_cookie(self, cookie):
        self.validate_calls.append(cookie)
        self.events.append(("validate", cookie))
        return self._value(
            self.validation, cookie, ValidationResult("unknown", error="unexpected cookie"),
        )

    def get_auth_ticket(self, cookie):
        self.ticket_calls.append(cookie)
        self.events.append(("ticket", cookie))
        return self._value(
            self.ticket, cookie, ApiResult(False, status=400, error="unexpected cookie"),
        )

    def refresh_session(self, cookie):
        self.refresh_calls.append(cookie)
        self.events.append(("refresh", cookie))
        return self._value(
            self.refresh, cookie,
            ApiResult(False, status=401, error="refresh failed", auth_rejected=True),
        )


class FakeLauncher(RobloxLauncher):
    def __init__(self, fail_protocol=False):
        self.calls = []
        self.fail_protocol = fail_protocol

    def launch(self, ticket, target, mode="auto", custom_exe=""):
        self.calls.append((ticket, target, mode, custom_exe))
        return LaunchOutcome("direct", 4321, "fake launch")


def request(cookie=COOKIE_OLD):
    return LaunchRequest("acc1", "Account One", cookie, LaunchTarget(123, "job-1", "data", "tracker1"))


class LaunchWorkflowTests(unittest.TestCase):
    def test_successful_ticket_launch_does_not_prevalidate(self):
        api = FakeLaunchAPI(ticket={COOKIE_OLD: ApiResult(True, "ticket", 200)})
        launcher = FakeLauncher()
        result = perform_launch(request(), api, launcher, auto_refresh="never")
        self.assertTrue(result.ok, result.error)
        self.assertEqual(api.ticket_calls, [COOKIE_OLD])
        self.assertEqual(api.validate_calls, [])
        self.assertEqual(api.refresh_calls, [])
        self.assertEqual(launcher.calls[0][0], "ticket")
        self.assertFalse(result.cookie_validated)

    def test_ticket_401_with_valid_identity_probe_retries_then_fails_without_refresh(self):
        api = FakeLaunchAPI(
            validation={COOKIE_OLD: ValidationResult("valid", 200, USER)},
            ticket={COOKIE_OLD: ApiResult(False, status=401, error="ticket rejected", auth_rejected=True)},
        )
        launcher = FakeLauncher()
        result = perform_launch(request(), api, launcher, auto_refresh="always")
        self.assertFalse(result.ok)
        self.assertEqual(result.error_code, "ticket_failed")
        self.assertFalse(result.auth_error)
        # Initial attempt + two spaced retries, each re-confirmed against the
        # identity endpoint; never a refresh, never an expiry verdict.
        self.assertEqual(api.ticket_calls, [COOKIE_OLD, COOKIE_OLD, COOKIE_OLD])
        self.assertEqual(api.validate_calls, [COOKIE_OLD, COOKIE_OLD, COOKIE_OLD])
        self.assertEqual(api.sleeps, [2.0, 5.0])
        self.assertEqual(api.refresh_calls, [])
        self.assertEqual(launcher.calls, [])
        self.assertTrue(result.cookie_validated)
        self.assertEqual(result.user, USER)

    def test_ticket_retry_succeeds_after_transient_rejection(self):
        api = FakeLaunchAPI(
            validation={COOKIE_OLD: ValidationResult("valid", 200, USER)},
            ticket={COOKIE_OLD: [
                ApiResult(False, status=401, error="ticket rejected", auth_rejected=True),
                ApiResult(True, "ticket", 200),
            ]},
        )
        launcher = FakeLauncher()
        result = perform_launch(request(), api, launcher, auto_refresh="always")
        self.assertTrue(result.ok, result.error)
        self.assertFalse(result.auth_error)
        self.assertEqual(api.ticket_calls, [COOKIE_OLD, COOKIE_OLD])
        self.assertEqual(api.refresh_calls, [])
        self.assertEqual(api.sleeps, [2.0])
        self.assertEqual(launcher.calls[0][0], "ticket")

    def test_ticket_network_failure_retries_without_probe_or_refresh(self):
        # v1.4.0: proxy SG ăn mất ticket POST giữa chừng (UNEXPECTED_EOF,
        # status 0) — session vẫn sống, mint lại là an toàn, không probe
        # identity, không refresh.
        api = FakeLaunchAPI(
            ticket={COOKIE_OLD: [
                ApiResult(
                    False, status=0,
                    error="<urlopen error [SSL: UNEXPECTED_EOF_WHILE_READING] "
                          "EOF occurred in violation of protocol>"),
                ApiResult(True, "ticket", 200),
            ]},
        )
        launcher = FakeLauncher()
        result = perform_launch(request(), api, launcher, auto_refresh="always")
        self.assertTrue(result.ok, result.error)
        self.assertEqual(api.ticket_calls, [COOKIE_OLD, COOKIE_OLD])
        self.assertEqual(api.validate_calls, [])
        self.assertEqual(api.refresh_calls, [])
        self.assertEqual(api.sleeps, [2.0])
        self.assertEqual(launcher.calls[0][0], "ticket")

    def test_ticket_network_failure_exhausts_retries_as_ticket_failed(self):
        api = FakeLaunchAPI(
            ticket={COOKIE_OLD: ApiResult(
                False, status=0, error="connection reset by peer")},
        )
        launcher = FakeLauncher()
        result = perform_launch(request(), api, launcher, auto_refresh="always")
        self.assertFalse(result.ok)
        self.assertEqual(result.error_code, "ticket_failed")
        self.assertFalse(result.auth_error)
        self.assertEqual(len(api.ticket_calls), 3)
        self.assertEqual(api.sleeps, [2.0, 5.0])
        self.assertEqual(api.refresh_calls, [])
        self.assertEqual(launcher.calls, [])

    def test_ticket_401_with_unknown_identity_probe_is_inconclusive(self):
        api = FakeLaunchAPI(
            validation={COOKIE_OLD: ValidationResult("unknown", 0, error="timeout")},
            ticket={COOKIE_OLD: ApiResult(False, status=401, error="ticket rejected", auth_rejected=True)},
        )
        result = perform_launch(request(), api, FakeLauncher(), auto_refresh="always")
        self.assertFalse(result.ok)
        self.assertEqual(result.error_code, "validation_unknown")
        self.assertFalse(result.auth_error)
        self.assertEqual(api.refresh_calls, [])

    def test_confirmed_ticket_401_refreshes_and_retries_with_new_cookie(self):
        api = FakeLaunchAPI(
            validation={
                COOKIE_OLD: ValidationResult("expired", 401, error="old expired"),
                COOKIE_NEW: ValidationResult(
                    "valid", 200, USER, validated_cookie=COOKIE_NEW,
                ),
            },
            ticket={
                COOKIE_OLD: ApiResult(False, status=401, error="expired", auth_rejected=True),
                COOKIE_NEW: ApiResult(True, "new-ticket", 200),
            },
            refresh={COOKIE_OLD: ApiResult(True, COOKIE_NEW, 200)},
        )
        launcher = FakeLauncher()
        result = perform_launch(request(), api, launcher, auto_refresh="always")
        self.assertTrue(result.ok, result.error)
        self.assertEqual(api.ticket_calls, [COOKIE_OLD, COOKIE_NEW])
        self.assertEqual(api.validate_calls, [COOKIE_OLD, COOKIE_NEW])
        self.assertEqual(api.refresh_calls, [COOKIE_OLD])
        self.assertEqual(api.events, [
            ("ticket", COOKIE_OLD), ("validate", COOKIE_OLD),
            ("refresh", COOKIE_OLD), ("validate", COOKIE_NEW),
            ("ticket", COOKIE_NEW),
        ])
        self.assertEqual(launcher.calls[0][0], "new-ticket")
        self.assertEqual(result.cookie_update, COOKIE_NEW)
        self.assertTrue(result.cookie_validated)

    def test_confirmed_ticket_401_with_refresh_never_requires_relogin(self):
        api = FakeLaunchAPI(
            validation={COOKIE_OLD: ValidationResult("expired", 401, error="expired")},
            ticket={COOKIE_OLD: ApiResult(False, status=401, error="expired", auth_rejected=True)},
        )
        launcher = FakeLauncher()
        result = perform_launch(request(), api, launcher, auto_refresh="never")
        self.assertFalse(result.ok)
        self.assertEqual(result.error_code, "relogin_required")
        self.assertTrue(result.auth_error)
        self.assertEqual(api.refresh_calls, [])
        self.assertEqual(launcher.calls, [])

    def test_refresh_network_error_with_rotation_is_unknown_not_expired(self):
        api = FakeLaunchAPI(
            validation={COOKIE_OLD: ValidationResult("expired", 401, error="old expired")},
            ticket={COOKIE_OLD: ApiResult(False, status=401, error="expired", auth_rejected=True)},
            refresh={COOKIE_OLD: ApiResult(False, status=0, error="timeout",
                                           rotated_cookie=COOKIE_NEW, auth_rejected=False)},
        )
        result = perform_launch(request(), api, FakeLauncher(), auto_refresh="always")
        self.assertFalse(result.ok)
        self.assertEqual(result.error_code, "refresh_failed")
        self.assertFalse(result.auth_error)
        self.assertFalse(result.cookie_validated)
        self.assertEqual(result.cookie_update, COOKIE_NEW)

    def test_refresh_validation_rotation_blocks_ticket_with_unvalidated_newest_cookie(self):
        api = FakeLaunchAPI(
            validation={
                COOKIE_OLD: ValidationResult("expired", 401, error="old expired"),
                COOKIE_NEW: ValidationResult(
                    "valid", 200, USER, rotated_cookie=COOKIE_NEWER,
                    validated_cookie=COOKIE_NEW,
                ),
            },
            ticket={COOKIE_OLD: ApiResult(
                False, status=401, error="expired", auth_rejected=True,
            )},
            refresh={COOKIE_OLD: ApiResult(True, COOKIE_NEW, 200)},
        )
        launcher = FakeLauncher()
        result = perform_launch(request(), api, launcher, auto_refresh="always")
        self.assertFalse(result.ok)
        self.assertEqual(result.error_code, "refresh_failed")
        self.assertEqual(result.stage, "refresh_validate")
        self.assertEqual(result.cookie_update, COOKIE_NEWER)
        self.assertFalse(result.cookie_validated)
        self.assertFalse(result.auth_error)
        self.assertEqual(api.ticket_calls, [COOKIE_OLD])
        self.assertEqual(launcher.calls, [])

    def test_refresh_replacement_without_provenance_is_not_validated(self):
        api = FakeLaunchAPI(
            validation={
                COOKIE_OLD: ValidationResult("expired", 401, error="old expired"),
                COOKIE_NEW: ValidationResult("valid", 200, USER),
            },
            ticket={COOKIE_OLD: ApiResult(
                False, status=401, error="expired", auth_rejected=True,
            )},
            refresh={COOKIE_OLD: ApiResult(True, COOKIE_NEW, 200)},
        )
        launcher = FakeLauncher()
        result = perform_launch(request(), api, launcher, auto_refresh="always")
        self.assertFalse(result.ok)
        self.assertEqual(result.error_code, "refresh_failed")
        self.assertFalse(result.cookie_validated)
        self.assertEqual(result.cookie_update, COOKIE_NEW)
        self.assertEqual(api.ticket_calls, [COOKIE_OLD])
        self.assertEqual(launcher.calls, [])

    def test_refresh_401_is_confirmed_before_marking_expired(self):
        api = FakeLaunchAPI(
            validation={COOKIE_OLD: [
                ValidationResult("expired", 401, error="old expired"),
                ValidationResult("valid", 200, USER),
            ]},
            ticket={COOKIE_OLD: ApiResult(False, status=401, error="expired", auth_rejected=True)},
            refresh={COOKIE_OLD: ApiResult(False, status=401, error="refresh rejected", auth_rejected=True)},
        )
        result = perform_launch(request(), api, FakeLauncher(), auto_refresh="always")
        self.assertFalse(result.ok)
        self.assertEqual(result.error_code, "refresh_failed")
        self.assertFalse(result.auth_error)
        self.assertEqual(api.validate_calls, [COOKIE_OLD, COOKIE_OLD])
        self.assertTrue(result.cookie_validated)

    def test_ambiguous_ticket_stops_before_probe_candidate_or_launch(self):
        api = FakeLaunchAPI(ticket={COOKIE_OLD: ApiResult(
            False, status=200, error="ambiguous ticket cookie",
            rotated_cookie=COOKIE_NEW, cookie_ambiguous=True,
        )})
        launcher = FakeLauncher()

        result = perform_launch(request(), api, launcher, auto_refresh="always")

        self.assertFalse(result.ok)
        self.assertFalse(result.auth_error)
        self.assertIsNone(result.cookie_update)
        self.assertIn("ambiguous", result.error)
        self.assertEqual(api.ticket_calls, [COOKIE_OLD])
        self.assertEqual(api.validate_calls, [])
        self.assertEqual(api.refresh_calls, [])
        self.assertEqual(launcher.calls, [])

    def test_ambiguous_refresh_stops_before_new_cookie_probe(self):
        api = FakeLaunchAPI(
            validation={COOKIE_OLD: ValidationResult("expired", 401, error="old expired")},
            ticket={COOKIE_OLD: ApiResult(
                False, status=401, error="expired", auth_rejected=True,
            )},
            refresh={COOKIE_OLD: ApiResult(
                False, status=200, error="ambiguous refresh cookie",
                rotated_cookie=COOKIE_NEW, cookie_ambiguous=True,
            )},
        )
        launcher = FakeLauncher()

        result = perform_launch(request(), api, launcher, auto_refresh="always")

        self.assertFalse(result.ok)
        self.assertEqual(result.error_code, "refresh_failed")
        self.assertFalse(result.auth_error)
        self.assertIsNone(result.cookie_update)
        self.assertEqual(api.validate_calls, [COOKIE_OLD])
        self.assertEqual(api.refresh_calls, [COOKIE_OLD])
        self.assertEqual(api.ticket_calls, [COOKIE_OLD])
        self.assertEqual(launcher.calls, [])

    def test_ticket_rotation_is_not_relabelled_as_validated(self):
        api = FakeLaunchAPI(
            ticket={COOKIE_OLD: ApiResult(True, "ticket", 200, rotated_cookie=COOKIE_NEW)},
        )
        result = perform_launch(request(), api, FakeLauncher(), auto_refresh="never")
        self.assertTrue(result.ok, result.error)
        self.assertEqual(result.cookie_update, COOKIE_NEW)
        self.assertFalse(result.cookie_validated)
        self.assertEqual(api.validate_calls, [])

    def test_validation_retry_rotation_can_be_marked_validated(self):
        api = FakeLaunchAPI(
            validation={COOKIE_NEW: ValidationResult(
                "valid", 200, USER, rotated_cookie=COOKIE_NEW,
                validated_cookie=COOKIE_NEW,
            )},
            ticket={COOKIE_OLD: ApiResult(
                False, status=401, error="old rejected", auth_rejected=True,
                rotated_cookie=COOKIE_NEW,
            )},
        )
        result = perform_launch(request(), api, FakeLauncher(), auto_refresh="always")
        self.assertFalse(result.ok)
        self.assertEqual(result.error_code, "ticket_failed")
        self.assertEqual(result.cookie_update, COOKIE_NEW)
        self.assertTrue(result.cookie_validated)
        self.assertFalse(result.auth_error)
        self.assertEqual(api.validate_calls, [COOKIE_NEW])

    def test_final_validation_rotation_remains_unvalidated(self):
        api = FakeLaunchAPI(
            validation={COOKIE_OLD: ValidationResult(
                "valid", 200, USER, rotated_cookie=COOKIE_NEW,
                validated_cookie=COOKIE_OLD,
            )},
            ticket={COOKIE_OLD: ApiResult(
                False, status=401, error="request rejected", auth_rejected=True,
            )},
        )
        result = perform_launch(request(), api, FakeLauncher(), auto_refresh="always")
        self.assertFalse(result.ok)
        self.assertEqual(result.cookie_update, COOKIE_NEW)
        self.assertFalse(result.cookie_validated)
        self.assertFalse(result.auth_error)

    def test_assertion_rejection_flag_is_checked_even_when_ticket_succeeds(self):
        api = FakeLaunchAPI(
            validation={COOKIE_OLD: ValidationResult("valid", 200, USER)},
            ticket={COOKIE_OLD: ApiResult(True, "ticket", 200, auth_rejected=True)},
        )
        result = perform_launch(request(), api, FakeLauncher(), auto_refresh="never")
        self.assertTrue(result.ok, result.error)
        self.assertEqual(api.validate_calls, [COOKIE_OLD])
        self.assertFalse(result.auth_error)

    def test_deleted_assertion_cookie_confirms_without_refresh_or_launch(self):
        api = SequenceAPI([
            json_http({"clientAssertion": "assertion"}, headers=[
                ("Set-Cookie", ".ROBLOSECURITY=; Max-Age=0; Path=/"),
            ]),
            http(401, body=b'{"errors":[{"message":"User is not authenticated"}]}'),
        ])
        launcher = FakeLauncher()
        result = perform_launch(request(), api, launcher, auto_refresh="always")
        self.assertFalse(result.ok)
        self.assertEqual(result.error_code, "relogin_required")
        self.assertTrue(result.auth_error)
        self.assertEqual([call[1] for call in api.calls], [CLIENT_ASSERTION_URL, IDENTITY_URL])
        self.assertEqual(launcher.calls, [])

    def test_final_deletion_probes_the_rotated_cookie_not_the_old_one(self):
        api = SequenceAPI([
            json_http({"clientAssertion": "assertion"}),
            http(403, [("x-csrf-token", "csrf"),
                       ("Set-Cookie", f".ROBLOSECURITY={COOKIE_NEW}; Path=/")]),
            http(200, [("Set-Cookie", ".ROBLOSECURITY=; Max-Age=0; Path=/")]),
            http(401, body=b'{"errors":[{"message":"User is not authenticated"}]}'),
        ])
        launcher = FakeLauncher()
        result = perform_launch(request(), api, launcher, auto_refresh="always")
        self.assertFalse(result.ok)
        self.assertEqual(result.error_code, "relogin_required")
        self.assertEqual([call[2] for call in api.calls], [
            COOKIE_OLD, COOKIE_OLD, COOKIE_NEW, COOKIE_NEW,
        ])
        self.assertEqual(api.calls[-1][1], IDENTITY_URL)
        self.assertEqual(launcher.calls, [])

    def test_launch_rejection_provenance_distinguishes_stored_and_replacement(self):
        api = FakeLaunchAPI(
            validation={COOKIE_NEW: ValidationResult(
                "expired", 401, error="replacement rejected",
                rotated_cookie=COOKIE_NEW, rejected_cookies=(COOKIE_NEW,),
            )},
            ticket={COOKIE_OLD: ApiResult(
                False, status=401, error="ticket hint", auth_rejected=True,
                rotated_cookie=COOKIE_NEW,
            )},
        )
        result = perform_launch(
            request(), api, FakeLauncher(), auto_refresh="never",
        )
        self.assertFalse(result.ok)
        self.assertTrue(result.auth_error)
        self.assertEqual(result.rejected_cookies, (COOKIE_NEW,))
        self.assertFalse(launch_rejects_cookie(result, COOKIE_OLD))
        self.assertTrue(launch_rejects_cookie(result, COOKIE_NEW))

    def test_multi_instance_blocked_stops_before_network(self):
        controller = MultiInstanceController()
        api = FakeLaunchAPI()
        result = perform_launch(request(), api, FakeLauncher(), multi_controller=controller, multi_required=True)
        self.assertEqual(result.error_code, "multi_instance_blocked")
        self.assertEqual(api.validate_calls, [])
        self.assertEqual(api.ticket_calls, [])

    def test_ticket_network_error_is_not_an_auth_error(self):
        api = FakeLaunchAPI(
            ticket={COOKIE_OLD: ApiResult(False, status=0, error="timeout", auth_rejected=False)},
        )
        result = perform_launch(request(), api, FakeLauncher(), auto_refresh="never")
        self.assertEqual(result.error_code, "ticket_failed")
        self.assertFalse(result.auth_error)
        self.assertFalse(result.cookie_validated)
        self.assertEqual(api.validate_calls, [])

    def test_refresh_prompt_receives_redacted_stage_and_http_status(self):
        api = FakeLaunchAPI(
            validation={COOKIE_OLD: ValidationResult(
                "expired", 401, error=f"identity failed .ROBLOSECURITY={COOKIE_OLD}",
            )},
            ticket={COOKIE_OLD: ApiResult(False, status=401, error="ticket rejected", auth_rejected=True)},
        )
        seen = []

        def decider(name, reason):
            seen.append((name, reason))
            return False

        result = perform_launch(request(), api, FakeLauncher(), auto_refresh="ask", refresh_decider=decider)
        self.assertEqual(result.error_code, "relogin_required")
        self.assertEqual(len(seen), 1)
        self.assertEqual(seen[0][0], "Account One")
        self.assertIn("HTTP 401", seen[0][1])
        self.assertNotIn(COOKIE_OLD, seen[0][1])
        self.assertNotIn(COOKIE_OLD, result.error)


class LaunchFormatTests(unittest.TestCase):
    def test_parse_place_id_and_roblox_links(self):
        self.assertEqual(parse_place_input("12345"), 12345)
        self.assertEqual(parse_place_input("https://www.roblox.com/games/12345/my-game"), 12345)
        self.assertEqual(parse_place_input("https://www.roblox.com/games?placeId=67890"), 67890)
        self.assertIsNone(parse_place_input(""))
        for bad in ("https://example.com/games/123", "not a link", "https://www.roblox.com/games/abc"):
            with self.assertRaises(LaunchError):
                parse_place_input(bad)

    def test_job_id_rejects_url_injection(self):
        self.assertEqual(validate_job_id("abc-DEF_123"), "abc-DEF_123")
        with self.assertRaises(LaunchError):
            validate_job_id("abc&placeId=999")

    def test_place_launcher_and_direct_args(self):
        target = LaunchTarget(123, "job-1", "hello world", "tracker")
        url = build_place_launcher_url(target)
        parsed = urllib.parse.urlparse(url)
        self.assertEqual(parsed.scheme, "https")
        self.assertEqual(parsed.netloc, "www.roblox.com")
        self.assertEqual(parsed.path, "/Game/PlaceLauncher.ashx")
        self.assertNotIn("assetgame.roblox.com", url)
        query = urllib.parse.parse_qs(parsed.query)
        self.assertEqual(query["request"], ["RequestGameJob"])
        self.assertEqual(query["placeId"], ["123"])
        self.assertEqual(query["gameId"], ["job-1"])
        self.assertEqual(query["launchData"], ["hello world"])
        with tempfile.TemporaryDirectory() as temp:
            exe = Path(temp) / "RobloxPlayerBeta.exe"
            exe.write_bytes(b"MZ")
            args = build_direct_args(str(exe), "ticket", target)
        self.assertEqual(args[1:4], ["--app", "-t", "ticket"])
        self.assertEqual(args[4], "-j")
        self.assertEqual(args[5], url)

    def test_ticket_rejects_protocol_delimiter_and_controls(self):
        target = LaunchTarget(123, "", "", "tracker")
        for ticket in ("bad+ticket", "bad\nticket", "bad ticket", ""):
            with self.subTest(ticket=repr(ticket)), self.assertRaises(LaunchError):
                build_protocol_url(ticket, target)
        with tempfile.TemporaryDirectory() as temp:
            exe = Path(temp) / "RobloxPlayerBeta.exe"
            exe.write_bytes(b"MZ")
            with self.assertRaises(LaunchError):
                build_direct_args(str(exe), "bad+ticket", target)

    def test_protocol_url_contains_encoded_launcher_and_tracker(self):
        target = LaunchTarget(123, "", "", "tracker")
        url = build_protocol_url("ticket", target)
        self.assertIn("launchmode:play", url)
        self.assertIn("gameinfo:ticket", url)
        self.assertIn("browsertrackerid:tracker", url)
        encoded = url.split("+placelauncherurl:", 1)[1].split("+browsertrackerid:", 1)[0]
        decoded = urllib.parse.unquote(encoded)
        self.assertIn("PlaceLauncher.ashx", decoded)
        self.assertIn("placeId=123", decoded)
        app_url = build_protocol_url("ticket", LaunchTarget(None, "", "", "tracker"))
        self.assertIn("launchmode:app", app_url)
        self.assertNotIn("placelauncherurl", app_url)

    def test_auto_launch_falls_back_to_direct(self):
        class FallbackLauncher(RobloxLauncher):
            def __init__(self):
                self.direct = None
            def protocol_start(self, url):
                raise LaunchError("no handler")
            def direct_start(self, args):
                self.direct = args
                return 999
        launcher = FallbackLauncher()
        with tempfile.TemporaryDirectory() as temp:
            exe = Path(temp) / "RobloxPlayerBeta.exe"
            exe.write_bytes(b"MZ")
            outcome = launcher.launch("ticket", LaunchTarget(123, "", "", "tracker"), "auto", str(exe))
            self.assertEqual(outcome.method, "direct")
            self.assertEqual(outcome.pid, 999)
            self.assertIsNotNone(launcher.direct)

    def test_custom_install_folder_is_supported(self):
        with tempfile.TemporaryDirectory() as temp:
            version = Path(temp) / "Versions" / "version-abc"
            version.mkdir(parents=True)
            exe = version / "RobloxPlayerBeta.exe"
            exe.write_bytes(b"MZ")
            self.assertEqual(find_roblox_exe(temp), str(exe))


class FakeKernel:
    def __init__(self, wait_result):
        self.wait_result = wait_result
        self.created = []
        self.closed = []
        self.released = []

    def CreateMutexW(self, _security, _initial, name):
        self.created.append(name)
        return 77

    def WaitForSingleObject(self, handle, timeout):
        return self.wait_result

    def CloseHandle(self, handle):
        self.closed.append(handle)

    def ReleaseMutex(self, handle):
        self.released.append(handle)


class FakeCookieKernel:
    def __init__(self, handle=88):
        self.handle = handle
        self.calls = []
        self.closed = []

    def CreateFileW(self, *args):
        self.calls.append(args)
        return self.handle

    def CloseHandle(self, handle):
        self.closed.append(handle)
        return True


class MutexTests(unittest.TestCase):
    def test_mutex_must_be_acquired_and_released(self):
        controller = MultiInstanceController()
        kernel = FakeKernel(0)
        controller._kernel32 = kernel
        self.assertTrue(controller.enable())
        self.assertTrue(controller.active)
        self.assertEqual(kernel.created, ["ROBLOX_singletonMutex"])
        controller.disable()
        self.assertEqual(kernel.released, [77])
        self.assertEqual(kernel.closed, [77])
        self.assertFalse(controller.active)

    def test_existing_owner_blocks_and_closes_new_handle(self):
        controller = MultiInstanceController()
        kernel = FakeKernel(0x102)  # WAIT_TIMEOUT
        controller._kernel32 = kernel
        self.assertFalse(controller.enable())
        self.assertFalse(controller.active)
        self.assertEqual(kernel.closed, [77])
        self.assertIn("Roblox holds the single-instance mutex", controller.last_error)
        self.assertIn("Retry multi-instance", controller.last_error)

    def test_named_mutex_uses_custom_name_and_contention_message(self):
        controller = NamedMutex("RAM-Test", "Already running")
        kernel = FakeKernel(0x102)
        controller._kernel32 = kernel
        self.assertFalse(controller.enable())
        self.assertEqual(kernel.created, ["RAM-Test"])
        self.assertEqual(controller.last_error, "Already running")
        self.assertEqual(kernel.closed, [77])

    def test_773_fix_uses_exclusive_share_mode_and_closes_handle(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            cookies = root / "RobloxCookies.dat"
            cookies.write_bytes(b"do-not-modify")
            lock = RobloxCookieLock(cookies, root / "no773fix.txt")
            kernel = FakeCookieKernel()
            lock._kernel32 = kernel
            self.assertTrue(lock.enable())
            self.assertTrue(lock.active)
            self.assertEqual(len(kernel.calls), 1)
            args = kernel.calls[0]
            self.assertEqual(args[0], str(cookies))
            self.assertEqual(args[2], 0)  # dwShareMode = 0
            self.assertEqual(args[4], 3)  # OPEN_EXISTING
            lock.disable()
            self.assertEqual(kernel.closed, [88])
            self.assertEqual(cookies.read_bytes(), b"do-not-modify")

    def test_773_fix_override_and_missing_file_do_not_open_handle(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            cookies = root / "RobloxCookies.dat"
            cookies.write_bytes(b"x")
            override = root / "no773fix.txt"
            override.write_text("1")
            lock = RobloxCookieLock(cookies, override)
            kernel = FakeCookieKernel()
            lock._kernel32 = kernel
            self.assertFalse(lock.enable())
            self.assertIn("no773fix", lock.last_error)
            self.assertEqual(kernel.calls, [])
            lock = RobloxCookieLock(root / "missing.dat", root / "missing-override")
            lock._kernel32 = kernel
            self.assertFalse(lock.enable())
            self.assertEqual(kernel.calls, [])



class RiskySettingsTests(unittest.TestCase):
    """v1.3.9: defaults are safe; audit flags risky options; safe-apply keeps SG route."""

    def setUp(self):
        from ram_app.core import (
            DEFAULT_SETTINGS,
            apply_safe_settings,
            risky_settings_findings,
        )

        self.defaults = DEFAULT_SETTINGS
        self.apply_safe_settings = apply_safe_settings
        self.risky_settings_findings = risky_settings_findings

    def test_default_settings_have_no_risky_options_on(self):
        self.assertEqual(self.risky_settings_findings(dict(self.defaults)), [])
        self.assertFalse(self.defaults["multi_instance"])
        self.assertFalse(self.defaults["anti_afk_enabled"])
        self.assertFalse(self.defaults["apply_773_fix"])
        self.assertEqual(self.defaults["cpu_priority"], "normal")

    def test_findings_flag_each_risky_option(self):
        cases = (
            ({"multi_instance": True}, "multi_instance"),
            ({"anti_afk_enabled": True}, "anti_afk_enabled"),
            ({"input_mirror_enabled": True}, "input_mirror_enabled"),
            ({"apply_773_fix": True}, "apply_773_fix"),
            ({"cpu_priority": "above_normal"}, "cpu_priority_raised"),
            ({"cpu_priority": "high"}, "cpu_priority_raised"),
        )
        for update, code in cases:
            with self.subTest(code=code):
                self.assertIn(code, self.risky_settings_findings(update))

    def test_findings_ignore_safe_values(self):
        safe = {
            "multi_instance": False,
            "anti_afk_enabled": False,
            "input_mirror_enabled": False,
            "apply_773_fix": False,
            "cpu_priority": "below_normal",
        }
        self.assertEqual(self.risky_settings_findings(safe), [])
        self.assertEqual(self.risky_settings_findings({}), [])
        self.assertEqual(self.risky_settings_findings(None), [])

    def test_sg_custom_proxy_finding_only_for_active_custom_route(self):
        custom = {
            "sg_route_enabled": True,
            "sg_route_mode": "custom",
            "sg_proxy_url": "socks5://203.0.113.9:1080",
        }
        self.assertIn("sg_custom_proxy", self.risky_settings_findings(custom))
        auto = dict(custom, sg_route_mode="auto", sg_proxy_url="")
        self.assertNotIn("sg_custom_proxy", self.risky_settings_findings(auto))
        off = dict(custom, sg_route_enabled=False)
        self.assertNotIn("sg_custom_proxy", self.risky_settings_findings(off))
        no_url = dict(custom, sg_proxy_url="")
        self.assertNotIn("sg_custom_proxy", self.risky_settings_findings(no_url))

    def test_apply_safe_settings_turns_risky_off_and_keeps_sg_route(self):
        risky = {
            "multi_instance": True,
            "anti_afk_enabled": True,
            "input_mirror_enabled": True,
            "apply_773_fix": True,
            "cpu_priority": "high",
            "sg_route_enabled": True,
            "sg_route_mode": "custom",
            "sg_proxy_url": "socks5://203.0.113.9:1080",
            "theme": "light",
        }
        safe = self.apply_safe_settings(risky)
        self.assertFalse(safe["multi_instance"])
        self.assertFalse(safe["anti_afk_enabled"])
        self.assertFalse(safe["input_mirror_enabled"])
        self.assertFalse(safe["apply_773_fix"])
        self.assertEqual(safe["cpu_priority"], "normal")
        self.assertTrue(safe["sg_route_enabled"])
        self.assertEqual(safe["sg_proxy_url"], "socks5://203.0.113.9:1080")
        self.assertEqual(safe["theme"], "light")
        self.assertEqual(
            [c for c in self.risky_settings_findings(safe) if c != "sg_custom_proxy"],
            [],
        )

    def test_apply_safe_settings_does_not_mutate_input(self):
        risky = {"multi_instance": True, "cpu_priority": "above_normal"}
        self.apply_safe_settings(risky)
        self.assertTrue(risky["multi_instance"])
        self.assertEqual(risky["cpu_priority"], "above_normal")

if __name__ == "__main__":
    unittest.main()
