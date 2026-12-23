# Tk teardown intentionally contains unexpected cleanup failures.
# ruff: noqa: BLE001
"""Tk coverage for the accounts toolbar and the Running sessions page.

Roblox itself is never contacted here: the process enumeration and the
``terminate`` helper are patched, so these tests also run on a CI box with no
Roblox install.
"""
from __future__ import annotations

import faulthandler
import gc
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from ram_app.sessions import RobloxProcess

TEST_TIMEOUT_SECONDS = 90
COOKIE = "_|WARNING:-DO-NOT-SHARE-THIS.--ui-sessions_abcdefghijklmnopqrstuvwxyz0123456789"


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


def silent_modals():
    return [
        mock.patch("ram_app.ui.messagebox.askyesno", return_value=False),
        mock.patch("ram_app.ui.messagebox.askyesnocancel", return_value=None),
        mock.patch("ram_app.ui.messagebox.showinfo"),
        mock.patch("ram_app.ui.messagebox.showwarning"),
        mock.patch("ram_app.ui.messagebox.showerror"),
    ]


@unittest.skipUnless(
    os.environ.get("DISPLAY") or sys.platform.startswith("win"),
    "Tk smoke tests cần display/Xvfb",
)
class RunningSessionsUiTests(unittest.TestCase):
    def setUp(self):
        faulthandler.dump_traceback_later(TEST_TIMEOUT_SECONDS, exit=True)
        self.modal_patchers = silent_modals()
        for patcher in self.modal_patchers:
            patcher.start()
        self.temp = tempfile.TemporaryDirectory()
        self.config_patch = mock.patch(
            "ram_app.ui.get_config_dir", return_value=Path(self.temp.name),
        )
        self.config_patch.start()
        # Never touch the real tasklist.exe/ps of the machine running the tests.
        # The patched value is also what a background refresh returns, so a scan
        # that finishes after a test injected rows cannot wipe them again.
        self.lister = mock.patch("ram_app.ui.list_roblox_processes", return_value=[])
        self.lister_mock = self.lister.start()
        self.terminate = mock.patch("ram_app.ui.terminate", return_value=(True, "Ended PID"))
        self.terminate_mock = self.terminate.start()
        from ram_app.ui import App
        self.app = App(allow_insecure_dev=True)
        crypto = FakeCrypto()
        self.app.crypto = crypto
        self.app.store.crypto = crypto
        self.app.browser.crypto = crypto
        self.app.settings["session_maintenance"] = False
        self.app.settings["multi_instance"] = False
        self.app.settings["launch_delay"] = 0
        self.app.multi.disable()
        # Background scans are disabled for the whole class: `show_page` starts
        # one, and a scan that lands after a test injected rows would wipe them
        # again. `test_refresh_runs_in_the_background` restores the real method.
        self.refresh_calls = []
        self.app.refresh_sessions = self._record_refresh
        self.app.update()

    def _record_refresh(self):
        self.refresh_calls.append(True)

    def tearDown(self):
        self.app._closing = True
        self.app._cancel_sessions_refresh()
        self.app.launch_cancel.set()
        self.app.check_cancel.set()
        self.app.maintenance_cancel.set()
        self.app.browser.cancel()
        self.app.multi.disable()
        self.app.cookie_lock.disable()
        gc.collect()
        try:
            self.app.destroy()
        except Exception:  # noqa: S110 - a torn-down Tk root must not fail the test
            pass
        for patcher in reversed(self.modal_patchers):
            patcher.stop()
        self.terminate.stop()
        self.lister.stop()
        faulthandler.cancel_dump_traceback_later()
        self.config_patch.stop()
        self.temp.cleanup()

    def add_account(self, label="Account", cookie=COOKIE):
        outcome = self.app.save_account_from_dialog("add", None, cookie, None, label)
        self.assertEqual(outcome, "added")
        return next(account for account in self.app.accounts if account.get("label") == label)

    def pump_until(self, predicate, timeout=4):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            self.app.update()
            if predicate():
                return True
            time.sleep(0.01)
        self.app.update()
        return bool(predicate())

    def set_processes(self, *pids):
        """Stage a scan result and apply it, so a late refresh agrees with it."""
        staged = self.processes(*pids)
        self.lister_mock.return_value = staged
        self.app._on_sessions_loaded(list(staged))

    @staticmethod
    def processes(*pids):
        return [RobloxProcess(pid=pid, image="RobloxPlayerBeta.exe", memory_kb=2048)
                for pid in pids]

    # -- page wiring ---------------------------------------------------
    def test_sidebar_opens_the_sessions_page(self):
        self.app.show_page("sessions")
        self.app.update()
        self.assertEqual(self.app.current_page, "sessions")
        self.assertEqual(self.app.page_title.cget("text"), "Running sessions")
        self.assertEqual(self.app.sessions_page.winfo_manager(), "pack")
        self.assertEqual(self.app.accounts_page.winfo_manager(), "")
        self.assertEqual(self.app.nav_sessions.kind, "primary")
        self.assertTrue(self.refresh_calls, "opening the page should scan once")
        self.assertEqual(self.app.nav_accounts.kind, "nav")
        # Nothing to show yet: the guided empty state is visible instead of blank.
        self.assertTrue(self.app.sessions_empty.winfo_exists())
        self.assertEqual(str(self.app.sessions_end_all_btn.cget("state")), "disabled")

    def test_accounts_page_keeps_its_plain_toolbar(self):
        # The glass hero card is gone on purpose: the page is the launch target,
        # one toolbar and the list, so nothing can overlap the way it did.
        self.app.show_page("accounts")
        self.app.update()
        self.assertFalse(hasattr(self.app, "hero_canvas"))
        self.assertTrue(self.app.accounts_toolbar.winfo_exists())
        for button in (self.app.check_all_btn, self.app.relogin_all_btn,
                       self.app.doctor_btn, self.app.select_visible_btn):
            self.assertEqual(str(button.cget("state")), "normal")
        self.assertEqual(self.app.check_all_btn.cget("text"), "Check all")
        self.assertEqual(self.app.relogin_all_btn.cget("text"), "Re-login expired")

    # -- rendering -----------------------------------------------------
    def test_rows_match_accounts_and_reuse_cards(self):
        account = self.add_account("Main")
        account["last_pid"] = 4242
        self.app.show_page("sessions")
        self.app.update()
        self.set_processes(4242, 777)
        self.app.update()

        # Matched clients are listed first: those are the rows the user can act on.
        self.assertEqual([row.process.pid for row in self.app.sessions_rows], [4242, 777])
        self.assertEqual(len(self.app.session_cards), 2)
        matched = next(row for row in self.app.sessions_rows if row.process.pid == 4242)
        self.assertEqual(matched.account_id, account["id"])
        self.assertEqual(matched.name, "Main")
        summary = self.app.sessions_summary.cget("text")
        self.assertIn("2", summary)
        self.assertIn("1", summary)
        self.assertEqual(str(self.app.sessions_end_all_btn.cget("state")), "normal")

        # A refresh that returns the same PIDs must not rebuild the whole list
        # (that would steal mouse hover and scroll position every four seconds).
        before = {pid: id(card) for pid, card in self.app.session_cards.items()}
        self.set_processes(4242, 777)
        self.app.update()
        after = {pid: id(card) for pid, card in self.app.session_cards.items()}
        self.assertEqual(before, after)

        # A closed client disappears on the next scan.
        self.set_processes(4242)
        self.app.update()
        self.assertEqual(list(self.app.session_cards), [4242])

    def test_refresh_runs_in_the_background(self):
        del self.app.refresh_sessions  # the real method, not the recorder
        self.lister_mock.return_value = self.processes(5150)
        self.app.show_page("sessions")
        self.assertTrue(self.pump_until(lambda: 5150 in self.app.session_cards))
        self.assertIn("1", self.app.sessions_summary.cget("text"))

    def test_no_widget_callback_errors_while_switching_pages(self):
        """A raising Tk callback only shows a dialog in the real app.

        An earlier build shipped `Canvas.lower()` (a canvas *item* command) inside the card
        redraw, which threw "wrong # args" on every <Configure> while the test
        suite stayed green because the error dialog was patched. This test fails
        instead of showing that dialog.
        """
        errors = []
        self.app.report_callback_exception = lambda exc, value, _tb: errors.append(str(value))
        self.app.show_page("accounts")
        self.app.update()
        self.app._rebuild_main_view()
        self.app.update()
        self.app.show_page("sessions")
        self.set_processes(4242)
        self.app.update()
        self.app._rebuild_main_view()
        self.app.update()
        self.assertEqual(errors, [])

    # -- ending clients ------------------------------------------------
    def test_end_process_asks_first_and_can_be_declined(self):
        with mock.patch("ram_app.ui.messagebox.askyesno", return_value=False) as ask:
            self.app.end_process(4242, "Main")
            self.app.update()
        ask.assert_called_once()
        self.assertIn("4242", ask.call_args[0][1])
        self.terminate_mock.assert_not_called()

    def test_end_process_success_clears_the_recorded_pid(self):
        account = self.add_account("Main")
        account["last_pid"] = 4242
        with mock.patch.object(self.app, "refresh_sessions") as refresh:
            self.app._after_end_process(4242, True, "Ended PID 4242")
        self.app.update()
        self.assertEqual(account["last_pid"], 0)
        refresh.assert_called_once()
        self.assertTrue(
            any("Ended PID 4242" in entry[2] for entry in self.app.logs), self.app.logs,
        )

    def test_end_process_failure_keeps_the_account_and_logs_an_error(self):
        account = self.add_account("Main")
        account["last_pid"] = 4242
        with mock.patch.object(self.app, "refresh_sessions"):
            self.app._after_end_process(4242, False, "Access is denied")
        self.app.update()
        self.assertEqual(account["last_pid"], 4242)
        self.assertTrue(
            any(level == "error" and "Access is denied" in text
                for _stamp, level, text in self.app.logs),
            self.app.logs,
        )

    def test_end_all_asks_once_for_every_client(self):
        self.add_account("Main")
        self.app.show_page("sessions")
        self.set_processes(11, 22)
        with mock.patch("ram_app.ui.messagebox.askyesno", return_value=True) as ask:
            self.app.end_all_sessions()
            self.assertTrue(self.pump_until(lambda: self.terminate_mock.call_count >= 2))
        ask.assert_called_once()
        self.assertIn("2", ask.call_args[0][1])

    # -- window chrome -------------------------------------------------
    def test_window_opens_compact(self):
        """The window has to fit above a taskbar and leave the game visible."""
        self.app.update()
        width, height = self.app.winfo_width(), self.app.winfo_height()
        self.assertLessEqual(width, 1000, f"window too wide: {width}")
        self.assertLessEqual(height, 640, f"window too tall: {height}")
        min_width, min_height = self.app.minsize()
        self.assertLessEqual(min_width, 800, f"minimum width too big: {min_width}")
        self.assertLessEqual(min_height, 520, f"minimum height too big: {min_height}")

    def test_theme_change_keeps_the_sessions_page_usable(self):
        self.set_processes(4242)
        self.app.show_page("sessions")
        self.app.update()
        self.assertEqual(list(self.app.session_cards), [4242])
        self.app.cycle_theme()
        self.app.update()
        # The rebuild drops the old widgets; the rows must come back at once
        # instead of an empty page until the next four-second scan.
        self.assertEqual(self.app.current_page, "sessions")
        self.assertEqual(list(self.app.session_cards), [4242])
        self.assertTrue(self.app.sessions_summary.cget("text"))

    # -- language ------------------------------------------------------
    def test_pill_buttons_follow_the_language(self):
        self.assertEqual(self.app.sessions_refresh_btn.cget("text"), "Refresh")
        self.app.language_var.set("Tiếng Việt")
        self.app._language_changed()
        self.app.update()
        self.assertEqual(self.app.page_title.cget("text"), "Tài khoản")
        self.app.show_page("sessions")
        self.app.update()
        self.assertEqual(self.app.sessions_refresh_btn.cget("text"), "Làm mới")
        self.assertEqual(self.app.nav_sessions.cget("text").strip(), "Phiên chạy")


if __name__ == "__main__":
    unittest.main()
