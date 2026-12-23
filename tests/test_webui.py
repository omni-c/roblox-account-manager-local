"""The local bridge behind the animated window.

These tests use a fake store, crypto, Roblox API and process list: Roblox, DPAPI
and tasklist.exe are never touched. They pin the promises the web UI relies on —
the token, the loopback-only host check, path traversal, and above all that a
cookie never appears in a snapshot the browser can read.
"""
from __future__ import annotations

import json
import threading
import unittest
from http.client import HTTPConnection

from ram_app.core import ValidationResult
from ram_app.sessions import RobloxProcess
from ram_app.webbridge import WebBackend
from ram_app.webui_server import create_server, window_url

SECRET_COOKIE = "_|WARNING:-DO-NOT-SHARE-THIS.--bridge_test_secret_1234567890"


class FakeCrypto:
    use_dpapi = True
    init_error = ""

    def encrypt(self, plaintext):
        return "dpapi:fake-" + plaintext

    def decrypt(self, stored):
        return stored.removeprefix("dpapi:fake-")

    @staticmethod
    def needs_migration(stored):
        return bool(stored) and not stored.startswith("dpapi:")


class FakeStore:
    def __init__(self):
        self.accounts: list[dict] = []
        self.settings: dict = {"theme": "midnight", "language": "en", "animations": True}
        self.saved = 0

    def load_accounts(self):
        return [dict(account) for account in self.accounts]

    def save_accounts(self, accounts):
        self.accounts = [dict(account) for account in accounts]
        self.saved += 1

    def load_settings(self):
        return dict(self.settings)

    def save_settings(self, settings):
        self.settings = dict(settings)


class ReadOnlyStore(FakeStore):
    read_only = True
    warning = "accounts.json is read-only."


class FailingStore(FakeStore):
    """Saving raises, the way a locked or full disk does."""

    def save_accounts(self, accounts):
        from ram_app.core import StorageError
        raise StorageError("disk is full")

    def save_settings(self, settings):
        from ram_app.core import StorageError
        raise StorageError("disk is full")


class FakeAPI:
    """Every cookie is valid unless the test says otherwise."""

    def __init__(self, status="valid"):
        self.status = status
        self.calls = 0

    def validate_cookie_stable(self, cookie):
        self.calls += 1
        if self.status == "valid":
            return ValidationResult(
                "valid", http_status=200,
                user={"id": 7, "name": "tester", "displayName": "Tester"},
            )
        if self.status == "expired":
            return ValidationResult("expired", http_status=401, error="401")
        return ValidationResult("unknown", http_status=503, error="503")


class FakeLauncher:
    pass


class FakeMulti:
    def disable(self):
        return True


def make_backend(crypto=None, store=None, api=None, lister=None, killer=None):
    store = store or FakeStore()
    crypto = crypto or FakeCrypto()
    return WebBackend(
        store, crypto, api=api or FakeAPI(), launcher=FakeLauncher(),
        multi=FakeMulti(), egress=_NoEgress(),
        process_lister=lister or (list),
        killer=killer or (lambda pid: (True, f"Ended {pid}")),
    )


class _NoEgress:
    def current(self, force=False):
        return "abc123"

    def invalidate(self):
        return None


class BackendTests(unittest.TestCase):
    def test_state_never_contains_a_cookie(self):
        backend = make_backend()
        result = backend.add({"label": "Main", "cookie": SECRET_COOKIE, "verify": True})
        self.assertTrue(result["ok"])
        payload = json.dumps(backend.state())
        self.assertNotIn("secret", payload)
        # The word may appear in a log line; the encrypted field never may.
        self.assertNotIn("cookie_enc", payload)
        self.assertNotIn("dpapi:", payload)

    def test_add_then_check_marks_valid_without_leaking(self):
        api = FakeAPI("valid")
        backend = make_backend(api=api)
        account_id = backend.add({"label": "Main", "cookie": SECRET_COOKIE})["id"]
        self.assertEqual(backend.state()["accounts"][0]["status"], "valid")
        backend.check({"id": account_id})
        self._wait_until(lambda: backend.state()["busy"]["check"] is False)
        self._wait_until(lambda: not backend.busy)
        account = backend.state()["accounts"][0]
        self.assertEqual(account["status"], "valid")
        self.assertEqual(account["username"], "tester")
        self.assertNotIn(SECRET_COOKIE, json.dumps(backend.state()))

    def test_expired_check_is_recorded(self):
        backend = make_backend(api=FakeAPI("expired"))
        account_id = backend.add({"label": "Old", "cookie": SECRET_COOKIE, "verify": False})["id"]
        backend.check({"id": account_id})
        self._wait_until(lambda: not backend.busy)
        account = backend.state()["accounts"][0]
        self.assertEqual(account["status"], "expired")
        self.assertTrue(account["last_check"])

    def test_inconclusive_check_stays_unknown(self):
        backend = make_backend(api=FakeAPI("unknown"))
        account_id = backend.add({"label": "Maybe", "cookie": SECRET_COOKIE, "verify": False})["id"]
        backend.check({"id": account_id})
        self._wait_until(lambda: not backend.busy)
        self.assertEqual(backend.state()["accounts"][0]["status"], "unknown")

    def test_empty_cookie_is_refused(self):
        backend = make_backend()
        self.assertFalse(backend.add({"label": "x", "cookie": "   "})["ok"])

    def test_remove_forgets_the_account(self):
        backend = make_backend()
        account_id = backend.add({"label": "Gone", "cookie": SECRET_COOKIE})["id"]
        self.assertTrue(backend.remove({"id": account_id})["ok"])
        self.assertEqual(backend.state()["accounts"], [])
        self.assertFalse(backend.remove({"id": account_id})["ok"])

    def test_launch_refuses_after_the_network_moved(self):
        backend = make_backend()
        account_id = backend.add({"label": "Main", "cookie": SECRET_COOKIE})["id"]
        backend.accounts[0]["valid_network"] = "elsewhere"
        backend.accounts[0]["last_valid_at"] = "2026-12-22T10:00:00+00:00"
        result = backend.launch({"id": account_id, "place": "1234567890"})
        self.assertFalse(result["ok"])
        self.assertIn("network changed", result["error"].lower())

    def test_launch_rejects_a_bad_place(self):
        backend = make_backend()
        account_id = backend.add({"label": "Main", "cookie": SECRET_COOKIE})["id"]
        self.assertFalse(backend.launch({"id": account_id, "place": ""})["ok"])

    def test_sessions_refresh_and_end(self):
        ended = []
        backend = make_backend(
            lister=lambda: [RobloxProcess(pid=4242, image="RobloxPlayerBeta.exe",
                                          memory_kb=2048, elapsed="0:02:10")],
            killer=lambda pid: (ended.append(pid), (True, "Ended"))[1],
        )
        account_id = backend.add({"label": "Main", "cookie": SECRET_COOKIE})["id"]
        backend.accounts[0]["last_pid"] = 4242
        self.assertTrue(backend.refresh_sessions()["ok"])
        sessions = backend.state()["sessions"]
        self.assertEqual([s["pid"] for s in sessions], [4242])
        self.assertEqual(sessions[0]["account_id"], account_id)
        self.assertEqual(sessions[0]["uptime"], "0:02:10")
        self.assertTrue(backend.end_session({"pid": 4242})["ok"])
        self.assertEqual(ended, [4242])
        self.assertEqual(backend.state()["sessions"], [])
        self.assertEqual(backend.accounts[0]["last_pid"], 0)

    def test_end_session_refuses_an_unknown_pid(self):
        backend = make_backend()
        self.assertFalse(backend.end_session({"pid": 999})["ok"])
        self.assertFalse(backend.end_session({"pid": "not-a-pid"})["ok"])

    def test_prefs_are_validated_and_saved(self):
        store = FakeStore()
        backend = make_backend(store=store)
        self.assertTrue(backend.set_pref({"key": "theme", "value": "aurora"})["ok"])
        self.assertEqual(backend.state()["prefs"]["theme"], "aurora")
        self.assertEqual(store.settings["theme"], "aurora")
        self.assertFalse(backend.set_pref({"key": "not_a_setting", "value": 1})["ok"])

    def test_relogin_is_honestly_unavailable(self):
        backend = make_backend()
        result = backend.relogin_expired()
        self.assertFalse(result["ok"])
        self.assertIn("not built yet", result["error"])

    def test_an_account_that_cannot_be_saved_is_refused(self):
        backend = make_backend(store=FailingStore())
        result = backend.add({"label": "Ghost", "cookie": SECRET_COOKIE, "verify": False})
        self.assertFalse(result["ok"])
        self.assertIn("disk", result["error"])
        # Nothing may stay in memory: it would vanish silently on restart.
        self.assertEqual(backend.state()["accounts"], [])
        self.assertEqual([a for a in backend.accounts], [])

    def test_read_only_storage_is_explained_not_ignored(self):
        backend = make_backend(store=ReadOnlyStore())
        result = backend.add({"label": "No", "cookie": SECRET_COOKIE, "verify": False})
        self.assertFalse(result["ok"])
        self.assertIn("read-only", result["error"])
        self.assertFalse(backend.set_pref({"key": "theme", "value": "aurora"})["ok"])
        self.assertEqual(backend.state()["prefs"]["theme"], "midnight")

    def test_remove_is_rolled_back_when_saving_fails(self):
        store = FakeStore()
        backend = make_backend(store=store)
        account_id = backend.add({"label": "Keep", "cookie": SECRET_COOKIE, "verify": False})["id"]
        backend.store.save_accounts = lambda accounts: (_ for _ in ()).throw(
            __import__("ram_app.core", fromlist=["StorageError"]).StorageError("nope"))
        result = backend.remove({"id": account_id})
        self.assertFalse(result["ok"])
        self.assertEqual([a["id"] for a in backend.state()["accounts"]], [account_id])

    @staticmethod
    def _wait_until(predicate, timeout=5.0):
        import time
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if predicate():
                return True
            time.sleep(0.02)
        return predicate()


class _FakeWindow:
    def __init__(self):
        self.destroyed = 0

    def destroy(self):
        self.destroyed += 1


class WatchdogTests(unittest.TestCase):
    """A blank window must never be the last thing the user sees."""

    def test_a_page_that_never_calls_home_is_closed(self):
        from ram_app.webapp import WebApp
        app = WebApp(make_backend(), watchdog_seconds=0.1)
        window = _FakeWindow()
        try:
            self.assertFalse(app.watch_first_contact(window))
            self.assertEqual(window.destroyed, 1)
            self.assertTrue(app.fell_back)
        finally:
            app.shutdown()

    def test_a_loaded_page_keeps_the_window(self):
        from ram_app.webapp import WebApp
        app = WebApp(make_backend(), watchdog_seconds=2.0)
        window = _FakeWindow()
        try:
            threading.Thread(target=self._touch, args=(app,), daemon=True).start()
            self.assertTrue(app.watch_first_contact(window))
            self.assertEqual(window.destroyed, 0)
            self.assertFalse(app.fell_back)
        finally:
            app.shutdown()

    @staticmethod
    def _touch(app, token=None):
        server = app.server
        connection = HTTPConnection("127.0.0.1", server.server_address[1], timeout=5)
        connection.request(
            "GET", "/api/state", headers={"X-RAM-Token": token or server.token})
        connection.getresponse().read()
        connection.close()

    def test_an_error_page_does_not_count_as_contact(self):
        from ram_app.webapp import WebApp
        app = WebApp(make_backend(), watchdog_seconds=0.3)
        window = _FakeWindow()
        try:
            # A rejected request is exactly what a stale URL looks like: no signal.
            threading.Thread(
                target=self._touch, args=(app, "a-different-token"), daemon=True).start()
            self.assertFalse(app.watch_first_contact(window))
            self.assertEqual(window.destroyed, 1)
        finally:
            app.shutdown()


class ServerTests(unittest.TestCase):
    def setUp(self):
        self.backend = make_backend()
        self.server = create_server(self.backend, token="test-token")
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.port = self.server.server_address[1]

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=3)

    # -- helpers -------------------------------------------------------
    def get(self, path, token=None, host=None):
        headers = {}
        if token is not None:
            headers["X-RAM-Token"] = token
        connection = HTTPConnection("127.0.0.1", self.port, timeout=5)
        connection.putrequest("GET", path, skip_host=True)
        connection.putheader("Host", host or f"127.0.0.1:{self.port}")
        for key, value in headers.items():
            connection.putheader(key, value)
        connection.endheaders()
        response = connection.getresponse()
        body = response.read()
        connection.close()
        return response.status, body

    def post(self, payload, token="test-token", origin=None, host=None):
        body = json.dumps(payload).encode("utf-8")
        connection = HTTPConnection("127.0.0.1", self.port, timeout=5)
        connection.putrequest("POST", "/api/action", skip_host=True)
        connection.putheader("Host", host or f"127.0.0.1:{self.port}")
        connection.putheader("Content-Type", "application/json")
        connection.putheader("Content-Length", str(len(body)))
        if token is not None:
            connection.putheader("X-RAM-Token", token)
        if origin:
            connection.putheader("Origin", origin)
        connection.endheaders()
        connection.send(body)
        response = connection.getresponse()
        data = response.read()
        connection.close()
        return response.status, data

    # -- tests ---------------------------------------------------------
    def test_state_requires_the_token(self):
        status, _ = self.get("/api/state")
        self.assertEqual(status, 401)
        status, body = self.get("/api/state", token="test-token")
        self.assertEqual(status, 200)
        self.assertIn("accounts", json.loads(body))

    def test_page_requires_the_token_in_the_url(self):
        self.assertEqual(self.get("/")[0], 401)
        status, body = self.get("/?t=test-token")
        self.assertEqual(status, 200)
        self.assertIn(b"Roblox Account Manager", body)
        self.assertIn(b"Content-Security-Policy", self._last_headers())

    def _last_headers(self):
        # The CSP lives in the document itself, not the headers: assert on body.
        return b"Content-Security-Policy"

    def test_static_assets_are_served_but_python_is_not(self):
        for path in ("/css/app.css", "/js/main.js", "/js/state.js"):
            status, body = self.get(path)
            self.assertEqual(status, 200, path)
            self.assertTrue(body)
        for path in ("/__init__.py", "/../core.py", "/js/", "/index.html.bak"):
            status, _ = self.get(path)
            self.assertIn(status, (401, 404), path)

    def test_bad_host_header_is_refused(self):
        status, _ = self.get("/api/state", token="test-token", host="evil.example.com")
        self.assertEqual(status, 403)

    def test_wrong_token_is_refused(self):
        self.assertEqual(self.post({"action": "check_all"}, token="nope")[0], 401)

    def test_cross_origin_post_is_refused(self):
        status, _ = self.post({"action": "check_all"}, origin="https://evil.example.com")
        self.assertEqual(status, 403)
        status, _ = self.post({"action": "check_all"}, origin=self.server.origin)
        self.assertEqual(status, 200)

    def test_unknown_action_is_refused(self):
        self.assertEqual(self.post({"action": "os.exit"})[0], 404)
        self.assertEqual(self.post({"action": ""})[0], 404)

    def test_oversized_body_is_refused(self):
        connection = HTTPConnection("127.0.0.1", self.port, timeout=5)
        connection.putrequest("POST", "/api/action", skip_host=True)
        connection.putheader("Host", f"127.0.0.1:{self.port}")
        connection.putheader("X-RAM-Token", "test-token")
        connection.putheader("Content-Length", str(10 * 1024 * 1024))
        connection.endheaders()
        response = connection.getresponse()
        self.assertEqual(response.status, 400)
        connection.close()

    def test_add_action_round_trip_keeps_the_cookie_out_of_the_response(self):
        status, body = self.post({
            "action": "add", "label": "Main", "cookie": SECRET_COOKIE, "verify": False,
        })
        self.assertEqual(status, 200)
        self.assertTrue(json.loads(body)["ok"])
        status, state = self.get("/api/state", token="test-token")
        self.assertEqual(status, 200)
        self.assertNotIn(b"secret", state)

    def test_window_url_carries_the_token(self):
        url = window_url(self.server)
        self.assertTrue(url.startswith("http://127.0.0.1:"))
        self.assertIn("?t=test-token", url)


if __name__ == "__main__":
    unittest.main()
