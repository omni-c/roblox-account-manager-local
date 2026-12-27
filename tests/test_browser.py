import base64
import gc
import json
import tempfile
import threading
import time
import unittest
from http.cookies import SimpleCookie
from pathlib import Path
from unittest import mock

import web_login_helper
from ram_app.browser_login import BrowserLoginManager
from ram_app.core import SimpleCrypto

COOKIE = "_|WARNING:-DO-NOT-SHARE-THIS.--browser-cookie_abcdefghijklmnopqrstuvwxyz0123456789"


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


class PageWatchdogTests(unittest.TestCase):
    def test_watchdog_reloads_then_reports_stalled(self):
        window = mock.Mock()
        loaded = threading.Event()
        stop = threading.Event()
        states = []
        web_login_helper._watch_page_loading(
            window, loaded, stop, states.append,
            first_wait=0.01, max_reloads=2)
        self.assertEqual(window.load_url.call_count, 2)
        self.assertEqual(states, ["loading", "loading", "stalled"])

    def test_watchdog_stops_after_first_load(self):
        window = mock.Mock()
        loaded = threading.Event()
        loaded.set()
        stop = threading.Event()
        states = []
        web_login_helper._watch_page_loading(
            window, loaded, stop, states.append, first_wait=0.01)
        window.load_url.assert_not_called()
        self.assertEqual(states, ["loaded"])

    def test_watchdog_waits_for_app_ready_after_document_load(self):
        window = mock.Mock()
        loaded = threading.Event()
        loaded.set()
        stop = threading.Event()
        states = []
        web_login_helper._watch_page_loading(
            window, loaded, stop, states.append, first_wait=0.01,
            ready_wait=1.0, ready_poll=0.01, is_ready=lambda: True)
        window.load_url.assert_not_called()
        self.assertEqual(states, ["loaded"])

    def test_watchdog_reloads_when_document_loads_but_form_never_appears(self):
        window = mock.Mock()
        loaded = threading.Event()
        loaded.set()
        stop = threading.Event()
        states = []
        web_login_helper._watch_page_loading(
            window, loaded, stop, states.append, first_wait=0.01,
            max_reloads=1, ready_wait=0.03, ready_poll=0.01,
            is_ready=lambda: False)
        self.assertEqual(window.load_url.call_count, 1)
        self.assertEqual(states, ["loading", "stalled"])

    def test_watchdog_falls_back_to_document_when_js_unavailable(self):
        window = mock.Mock()
        loaded = threading.Event()
        loaded.set()
        stop = threading.Event()
        states = []

        def broken_js():
            raise RuntimeError("js bridge down")

        web_login_helper._watch_page_loading(
            window, loaded, stop, states.append, first_wait=0.01,
            ready_wait=5.0, ready_poll=0.001, is_ready=broken_js)
        window.load_url.assert_not_called()
        self.assertEqual(states, ["loaded"])

    def test_watchdog_fast_reloads_error_page_then_ready(self):
        window = mock.Mock()
        loaded = threading.Event()
        loaded.set()
        stop = threading.Event()
        states = []
        window.load_url.side_effect = lambda _url: loaded.set()
        errors = iter([True, True, False])
        web_login_helper._watch_page_loading(
            window, loaded, stop, states.append, first_wait=0.01,
            ready_wait=5.0, ready_poll=0.001,
            is_ready=lambda: True, is_error=lambda: next(errors))
        self.assertEqual(window.load_url.call_count, 2)
        self.assertEqual(states, ["loading", "loading", "loaded"])

    def test_watchdog_error_page_never_reports_loaded_and_stalls(self):
        window = mock.Mock()
        loaded = threading.Event()
        loaded.set()
        stop = threading.Event()
        states = []
        window.load_url.side_effect = lambda _url: loaded.set()
        web_login_helper._watch_page_loading(
            window, loaded, stop, states.append, first_wait=0.01,
            ready_wait=5.0, ready_poll=0.001, max_error_reloads=2,
            is_ready=lambda: False, is_error=lambda: True)
        self.assertEqual(window.load_url.call_count, 2)
        self.assertEqual(states, ["loading", "loading", "stalled"])
        self.assertNotIn("loaded", states)

    def test_watchdog_dead_js_from_start_reloads_instead_of_loaded(self):
        window = mock.Mock()
        loaded = threading.Event()
        loaded.set()
        stop = threading.Event()
        states = []
        window.load_url.side_effect = lambda _url: loaded.set()

        def broken():
            raise RuntimeError("js bridge down")

        web_login_helper._watch_page_loading(
            window, loaded, stop, states.append, first_wait=0.01,
            ready_wait=5.0, ready_poll=0.001, max_error_reloads=1,
            is_ready=broken, is_error=broken)
        self.assertEqual(window.load_url.call_count, 1)
        self.assertEqual(states, ["loading", "stalled"])
        self.assertNotIn("loaded", states)

    def test_watchdog_error_reload_delay_escalates(self):
        window = mock.Mock()
        loaded = threading.Event()
        loaded.set()
        stop = mock.Mock()
        stop.is_set.return_value = False
        waits = []

        def _wait(delay=0):
            waits.append(delay)
            return False

        stop.wait.side_effect = _wait
        states = []
        window.load_url.side_effect = lambda _url: loaded.set()
        web_login_helper._watch_page_loading(
            window, loaded, stop, states.append, first_wait=0.01,
            ready_wait=5.0, ready_poll=0.001, max_error_reloads=3,
            error_reload_delay=0.01,
            is_ready=lambda: False, is_error=lambda: True)
        self.assertEqual(waits, [0.01, 0.02, 0.04])
        self.assertEqual(states, ["loading", "loading", "loading", "stalled"])

    def test_watchdog_error_budget_defaults_to_twelve_reloads(self):
        window = mock.Mock()
        loaded = threading.Event()
        loaded.set()
        stop = threading.Event()
        states = []
        window.load_url.side_effect = lambda _url: loaded.set()
        web_login_helper._watch_page_loading(
            window, loaded, stop, states.append, first_wait=0.01,
            ready_wait=5.0, ready_poll=0.001,
            is_ready=lambda: False, is_error=lambda: True)
        self.assertEqual(window.load_url.call_count, 12)
        self.assertEqual(states, ["loading"] * 12 + ["stalled"])
        self.assertNotIn("loaded", states)

    def test_manager_page_state_reads_helper_file(self):
        with tempfile.TemporaryDirectory() as temp:
            manager = BrowserLoginManager(Path(temp), FakeCrypto())
            self.assertEqual(manager.page_state(), "")
            manager.page_state_path = Path(temp) / "web-login-x.page-state.txt"
            manager.page_state_path.write_text("loaded\n", encoding="utf-8")
            self.assertEqual(manager.page_state(), "loaded")
            manager.page_state_path.write_text("bogus", encoding="utf-8")
            self.assertEqual(manager.page_state(), "")


class FakeCrypto:
    def encrypt(self, plaintext):
        return "dpapi:fake-" + base64.b64encode(plaintext.encode()).decode()

    def decrypt(self, stored):
        return base64.b64decode(stored[len("dpapi:fake-"):]).decode()


class BrowserExtractionTests(unittest.TestCase):
    def test_extracts_simple_cookie_from_roblox_domain(self):
        jar = SimpleCookie()
        jar[".ROBLOSECURITY"] = COOKIE
        jar[".ROBLOSECURITY"]["domain"] = ".roblox.com"
        jar[".ROBLOSECURITY"]["path"] = "/"
        self.assertEqual(web_login_helper.extract_roblosecurity([jar]), COOKIE)

    def test_rejects_cookie_from_unrelated_domain(self):
        jar = SimpleCookie()
        jar[".ROBLOSECURITY"] = COOKIE
        jar[".ROBLOSECURITY"]["domain"] = "example.com"
        self.assertIsNone(web_login_helper.extract_roblosecurity([jar]))
        self.assertIsNone(web_login_helper.extract_roblosecurity([
            {"name": ".ROBLOSECURITY", "value": COOKIE, "domain": ""}
        ]))
        self.assertIsNone(web_login_helper.extract_roblosecurity([
            {"name": ".ROBLOSECURITY", "value": COOKIE, "domain": "roblox.com.example.com"}
        ]))

    def test_result_path_must_be_inside_app_config(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            with mock.patch("web_login_helper.get_config_dir", return_value=root):
                self.assertTrue(web_login_helper._inside_config(root / "web-login-a.json", "web-login-", ".json"))
                self.assertFalse(web_login_helper._inside_config(root / "other.json", "web-login-", ".json"))
                with self.assertRaises(ValueError):
                    web_login_helper.run(root / "other.json", root / "webview-a")

    def test_default_local_cookie_poll_is_subsecond_without_network(self):
        window = mock.Mock()
        window.get_cookies.return_value = []
        stop = mock.Mock()
        stop.is_set.side_effect = [False, True]
        result = web_login_helper.capture_validated_cookie(window, stop)
        self.assertIsNone(result)
        stop.wait.assert_called_once_with(0.5)
        window.get_cookies.assert_called_once_with()


class BrowserManagerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.manager = BrowserLoginManager(self.root, FakeCrypto(), timeout_seconds=30)

    def tearDown(self):
        self.manager.cancel()
        _cleanup_temp_dir(self.temp)

    @mock.patch("ram_app.browser_login.subprocess.Popen")
    def test_frozen_command_reinvokes_exe_with_helper_dispatch(self, popen):
        process = mock.Mock()
        process.poll.return_value = None
        popen.return_value = process
        with (
            mock.patch("ram_app.browser_login.sys.frozen", True, create=True),
            mock.patch("ram_app.browser_login.sys.executable", r"C:\RAM\RobloxAccountManager.exe"),
        ):
            self.manager.start()
        command = popen.call_args.args[0]
        self.assertEqual(command[:2], [r"C:\RAM\RobloxAccountManager.exe", "--web-login-helper"])
        self.assertIn("--result-path", command)
        self.assertIn("--profile-dir", command)

    @mock.patch("ram_app.browser_login.subprocess.Popen")
    def test_result_is_decrypted_and_deleted(self, popen):
        process = mock.Mock()
        process.poll.return_value = None
        popen.return_value = process
        self.manager.start()
        command = popen.call_args.args[0]
        self.assertNotIn(COOKIE, " ".join(command))
        self.manager.result_path.write_text(json.dumps({
            "ok": True,
            "cookie_enc": self.manager.crypto.encrypt(COOKIE),
        }))
        result = self.manager.poll()
        self.assertTrue(result["ok"])
        self.assertEqual(result["cookie"], COOKIE)
        self.assertFalse(self.manager.result_path.exists() if self.manager.result_path else False)
        process.wait.assert_called_once_with(timeout=4)

    @mock.patch("ram_app.browser_login.subprocess.Popen")
    def test_plaintext_or_unexpected_success_result_is_rejected(self, popen):
        process = mock.Mock()
        process.poll.return_value = None
        popen.return_value = process
        self.manager.start()
        self.manager.result_path.write_text(json.dumps({"ok": True, "cookie": COOKIE}))
        result = self.manager.poll()
        self.assertFalse(result["ok"])
        self.assertNotIn("cookie", result)
        self.assertIsNone(self.manager.process)
        self.assertIsNone(self.manager.result_path)

    def test_success_result_rejects_legacy_plaintext_with_production_crypto(self):
        crypto = SimpleCrypto(allow_insecure_dev=False)
        crypto.use_dpapi = False  # Exercise legacy decrypt without enabling dev encryption.
        manager = BrowserLoginManager(self.root, crypto)
        manager.result_path = self.root / "web-login-legacy.json"
        for stored in (
            COOKIE,
            "b64:" + base64.b64encode(COOKIE.encode()).decode(),
            "dev-only:" + base64.b64encode(COOKIE.encode()).decode(),
        ):
            with self.subTest(stored=stored[:12]):
                manager.result_path.write_text(json.dumps({"ok": True, "cookie_enc": stored}))
                result = manager._read_result()
                self.assertFalse(result["ok"])
                self.assertNotIn("cookie", result)

    @mock.patch("ram_app.browser_login.subprocess.Popen")
    def test_success_result_rejects_unexpected_fields(self, popen):
        process = mock.Mock()
        process.poll.return_value = None
        popen.return_value = process
        self.manager.start()
        self.manager.result_path.write_text(json.dumps({
            "ok": True,
            "cookie_enc": self.manager.crypto.encrypt(COOKIE),
            "unexpected": "not part of the login result contract",
        }))
        result = self.manager.poll()
        self.assertFalse(result["ok"])
        self.assertNotIn("cookie", result)
        self.assertIsNone(self.manager.process)

    @mock.patch("ram_app.browser_login.subprocess.Popen")
    def test_cancel_terminates_helper_and_cleans_files(self, popen):
        process = mock.Mock()
        process.poll.return_value = None
        popen.return_value = process
        self.manager.start()
        result_path = self.manager.result_path
        result_path.write_text("temporary")
        self.manager.cancel()
        process.terminate.assert_called_once()
        self.assertFalse(result_path.exists())
        self.assertIsNone(self.manager.process)



class StaleProfileSweepTests(unittest.TestCase):
    def test_sweep_removes_only_webview_profile_dirs(self):
        # v1.3.4: a crashed/killed login can leave its WebView2 profile (with
        # sign-in state) in RAM's folder. Startup sweep must remove exactly
        # those dirs and nothing else.
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            manager = BrowserLoginManager(root, SimpleCrypto(allow_insecure_dev=True))
            stale = root / "webview-deadbeef"
            (stale / "EBWebView").mkdir(parents=True)
            (stale / "EBWebView" / "state").write_text("x", encoding="utf-8")
            (root / "webview-empty").mkdir()
            keep_file = root / "webview-notes.txt"
            keep_file.write_text("keep", encoding="utf-8")
            (root / "avatars").mkdir()
            self.assertEqual(manager.sweep_stale_profiles(), 2)
            self.assertFalse(stale.exists())
            self.assertFalse((root / "webview-empty").exists())
            self.assertTrue(keep_file.exists())
            self.assertTrue((root / "avatars").is_dir())
            self.assertEqual(manager.sweep_stale_profiles(), 0)

if __name__ == "__main__":
    unittest.main()
