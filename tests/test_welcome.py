# Tk teardown intentionally contains unexpected cleanup failures.
# ruff: noqa: BLE001
"""The "Introducing RAM" welcome card — the v1.4.0 reference shot, in Tk."""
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

TEST_TIMEOUT_SECONDS = 90

TkAvailable = unittest.skipUnless(
    os.environ.get("DISPLAY") or sys.platform.startswith("win"),
    "Tk smoke tests cần display/Xvfb",
)


def silent_modals():
    return [
        mock.patch("ram_app.ui.messagebox.askyesno", return_value=False),
        mock.patch("ram_app.ui.messagebox.askyesnocancel", return_value=None),
        mock.patch("ram_app.ui.messagebox.showinfo"),
        mock.patch("ram_app.ui.messagebox.showwarning"),
        mock.patch("ram_app.ui.messagebox.showerror"),
    ]


@TkAvailable
class WelcomeOverlayTests(unittest.TestCase):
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
        self.lister = mock.patch("ram_app.ui.list_roblox_processes", return_value=[])
        self.lister.start()
        from ram_app.ui import App
        self.app = App(allow_insecure_dev=True)
        self.app.settings["session_maintenance"] = False
        self.app.multi.disable()
        self.app.update()

    def tearDown(self):
        self.app._closing = True
        self.app.launch_cancel.set()
        self.app.check_cancel.set()
        self.app.maintenance_cancel.set()
        self.app.browser.cancel()
        self.app.multi.disable()
        self.app.cookie_lock.disable()
        for overlay in list(self.app.winfo_children()):
            if overlay is getattr(self.app, "welcome_overlay", None):
                try:
                    overlay.destroy()
                except Exception:  # noqa: S110 - teardown only
                    pass
        gc.collect()
        try:
            self.app.destroy()
        except Exception:  # noqa: S110 - teardown only
            pass
        for patcher in reversed(self.modal_patchers):
            patcher.stop()
        self.lister.stop()
        faulthandler.cancel_dump_traceback_later()
        self.config_patch.stop()
        self.temp.cleanup()

    def pump(self, predicate, timeout=3):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            self.app.update()
            if predicate():
                return True
            time.sleep(0.01)
        self.app.update()
        return bool(predicate())

    def open_overlay(self):
        self.app.show_welcome()
        overlay = self.app.welcome_overlay
        self.assertIsNotNone(overlay)
        self.assertTrue(self.pump(lambda: overlay.winfo_exists() and overlay.winfo_width() > 10))
        return overlay

    def test_card_matches_the_reference_composition(self):
        overlay = self.open_overlay()
        self.assertEqual(overlay.winfo_width(), 780)
        self.assertEqual(overlay.winfo_height(), 540)
        self.assertTrue(overlay.card.winfo_exists())
        self.assertEqual(overlay.card.cget("width"), 424)
        self.assertEqual(overlay.card.cget("height"), 470)
        self.assertEqual(overlay.title_label.cget("text"), "Introducing RAM")
        self.assertIn("Roblox", overlay.intro_label.cget("text"))
        self.assertEqual(overlay.close_label.cget("text"), "✕")
        # Micro labels are letter-spaced upper case, the raw text stays usable.
        self.assertEqual(overlay.start_button.cget("text"), "Get started")
        self.assertEqual(overlay.start_button._display_text(), "G E T   S T A R T E D")
        self.assertEqual(overlay.signin_button._display_text(), "S I G N   I N")

    def test_get_started_closes_the_card_and_reports_back(self):
        overlay = self.open_overlay()
        # The callback is captured when the card is built, so swap the stored one.
        overlay._on_start = mock.Mock()
        overlay.start_button.invoke()
        self.app.update()
        overlay._on_start.assert_called_once()
        self.assertIsNone(self.app.welcome_overlay)
        self.assertFalse(overlay.winfo_exists())

    def test_close_glyph_closes_without_starting(self):
        overlay = self.open_overlay()
        overlay._on_start = mock.Mock()
        overlay.close()
        self.app.update()
        overlay._on_start.assert_not_called()
        self.assertIsNone(self.app.welcome_overlay)

    def test_sign_in_opens_the_web_login_flow(self):
        overlay = self.open_overlay()
        overlay._on_signin = mock.Mock()
        overlay.signin_button.invoke()
        self.app.update()
        overlay._on_signin.assert_called_once()

    def test_overlay_follows_the_language(self):
        self.app.language_var.set("Tiếng Việt")
        self.app._language_changed()
        self.app.update()
        overlay = self.open_overlay()
        self.assertEqual(overlay.title_label.cget("text"), "Giới thiệu RAM")
        self.assertEqual(overlay.start_button.cget("text"), "Bắt đầu")
        self.assertEqual(overlay.start_button._display_text(), "B Ắ T   Đ Ầ U")
        self.assertEqual(overlay.signin_button.cget("text"), "Đăng nhập")

    def test_only_one_card_is_created_at_a_time(self):
        first = self.open_overlay()
        second = self.open_overlay()
        self.assertIs(first, second)


if __name__ == "__main__":
    unittest.main()
