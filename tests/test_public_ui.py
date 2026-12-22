# Tk teardown intentionally contains unexpected cleanup failures.
# ruff: noqa: BLE001
import base64
import faulthandler
import gc
import json
import os
import sys
import tempfile
import tkinter as tk
import unittest
from pathlib import Path
from unittest import mock

from ram_app.core import SecurityError

COOKIE = "_|WARNING:-DO-NOT-SHARE-THIS.--public-ui_abcdefghijklmnopqrstuvwxyz0123456789"
PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAIAAAACCAYAAABytg0kAAAAFElEQVR4nGMU0bD5z8DAwMDEAAUAFYABe3P1OxMAAAAASUVORK5CYII=",
)


TEST_TIMEOUT_SECONDS = 90


def silent_modals():
    """No test may block on a modal dialog.

    A real messagebox on a Windows CI runner waits for a click that never comes,
    which used to hang the job until its 6-hour timeout. Individual tests still
    override these with their own patches when they assert the answer.
    """
    return [
        mock.patch("ram_app.ui.messagebox.askyesno", return_value=False),
        mock.patch("ram_app.ui.messagebox.askyesnocancel", return_value=None),
        mock.patch("ram_app.ui.messagebox.showinfo"),
        mock.patch("ram_app.ui.messagebox.showwarning"),
        mock.patch("ram_app.ui.messagebox.showerror"),
    ]

class FakeCrypto:
    use_dpapi = True
    init_error = ""

    def encrypt(self, plaintext):
        return "dpapi:fake-" + base64.b64encode(plaintext.encode()).decode()

    def decrypt(self, stored):
        if stored.startswith("dpapi:fake-"):
            return base64.b64decode(stored[len("dpapi:fake-"):]).decode()
        if stored.startswith("dev-only:"):
            return base64.b64decode(stored[len("dev-only:"):]).decode()
        if stored.startswith("dpapi:"):
            raise SecurityError("unknown dpapi")
        return stored

    @staticmethod
    def needs_migration(stored):
        return bool(stored) and not stored.startswith("dpapi:")


@unittest.skipUnless(os.environ.get("DISPLAY") or sys.platform.startswith("win"), "Tk smoke tests cần display/Xvfb")
class PublicUiTests(unittest.TestCase):
    def setUp(self):
        faulthandler.dump_traceback_later(TEST_TIMEOUT_SECONDS, exit=True)
        self.modal_patchers = silent_modals()
        for patcher in self.modal_patchers:
            patcher.start()
        self.temp = tempfile.TemporaryDirectory()
        self.config_patch = mock.patch("ram_app.ui.get_config_dir", return_value=Path(self.temp.name))
        self.config_patch.start()
        from ram_app.ui import App
        self.app = App(allow_insecure_dev=True)
        crypto = FakeCrypto()
        self.app.crypto = crypto
        self.app.store.crypto = crypto
        self.app.browser.crypto = crypto
        self.app.settings["session_maintenance"] = False
        self.app.settings["multi_instance"] = False
        self.app.multi.disable()
        self.app.cookie_lock.disable()
        self.app.update()

    def tearDown(self):
        self.app._closing = True
        self.app.launch_cancel.set()
        self.app.check_cancel.set()
        self.app.maintenance_cancel.set()
        self.app.browser.cancel()
        self.app.multi.disable()
        self.app.cookie_lock.disable()
        gc.collect()
        try:
            self.app.destroy()
        except Exception:  # noqa: S110
            pass
        for patcher in reversed(self.modal_patchers):
            patcher.stop()
        faulthandler.cancel_dump_traceback_later()
        self.config_patch.stop()
        self.temp.cleanup()

    def test_language_change_preserves_drafts_and_updates_dynamic_labels(self):
        self.app.search_var.set("draft-search")
        self.app.place_var.set("123456")
        self.app.update_stats()
        for native, code, title, total in (
            ("Tiếng Việt", "vi", "Tài khoản", "Tổng tài khoản"),
            ("日本語", "ja", "アカウント", "アカウント合計"),
            ("한국어", "ko", "계정", "전체 계정"),
            ("中文（简体）", "zh", "账户", "账户总数"),
            ("English", "en", "Accounts", "Total accounts"),
        ):
            with self.subTest(code=code):
                self.app.language_var.set(native)
                self.app._language_changed()
                self.app.update()
                self.assertEqual(self.app.page_title.cget("text"), title)
                self.assertIn(total, self.app.side_total.cget("text"))
                self.assertEqual(self.app.search_var.get(), "draft-search")
                self.assertEqual(self.app.place_var.get(), "123456")

    def test_account_data_and_raw_diagnostics_are_not_translated(self):
        user = {"id": 424242, "name": "Accounts", "displayName": "Accounts"}
        outcome = self.app.save_account_from_dialog("add", None, COOKIE, user, "Accounts")
        self.assertEqual(outcome, "added")
        account = self.app.accounts[0]
        self.app.focus_account(account["id"])
        self.app.update_details()
        self.app.details_alias_var.set("draft-alias")
        self.app.details_description_var.set("draft-description")
        self.app.language_var.set("Tiếng Việt")
        self.app._language_changed()
        self.app.update()

        row = self.app.rows[account["id"]]
        self.assertEqual(row.name_label.cget("text"), "Accounts")
        self.assertEqual(row.sub_label.cget("text"), "@Accounts   •   ID 424242")
        self.assertEqual(self.app.details_alias_var.get(), "draft-alias")
        self.assertEqual(self.app.details_description_var.get(), "draft-description")

        def widget_texts(root):
            texts = []
            try:
                text = root.cget("text")
                if isinstance(text, str) and text:
                    texts.append(text)
            except (tk.TclError, AttributeError, ValueError):
                pass
            try:
                children = list(root.winfo_children())
            except (tk.TclError, AttributeError, ValueError):
                children = []
            for child in children:
                texts.extend(widget_texts(child))
            return texts

        detail_texts = widget_texts(self.app.details)
        self.assertIn("Accounts", detail_texts)
        self.assertNotIn("Tài khoản", detail_texts)

        self.app.status_message.configure(text="Accounts")
        self.app.localize_tree(self.app.status_message)
        self.assertEqual(self.app.status_message.cget("text"), "Accounts")
        self.app.toast("Accounts")
        toast_texts = widget_texts(self.app.toast_win)
        self.assertIn("Accounts", toast_texts)
        self.assertNotIn("Tài khoản", toast_texts)

        from ram_app.dialogs import AddAccountDialog
        dialog = AddAccountDialog(self.app)
        dialog._set_busy(True, "Checking cookie with Roblox...")
        self.assertEqual(
            dialog.result_var.get(), self.app.tr("Checking cookie with Roblox..."),
        )
        dialog._set_busy(False)
        dialog._set_result("Accounts")
        self.assertEqual(dialog.result_var.get(), "Accounts")
        dialog.close()

    def test_dialog_title_uses_selected_language(self):
        from ram_app.dialogs import AddAccountDialog
        self.app.translator.set_language("ja")
        dialog = AddAccountDialog(self.app)
        self.assertEqual(dialog.title(), "アカウントを追加")
        dialog.close()

    def test_custom_theme_png_font_and_button_settings_apply(self):
        self.app.themes_dir.mkdir(parents=True, exist_ok=True)
        (self.app.themes_dir / "public.json").write_text(json.dumps({
            "name": "public",
            "label": "Public",
            "colors": {"accent": "#A1B2C3", "bg": "#010203"},
        }), encoding="utf-8")
        source = Path(self.temp.name) / "logo.png"
        source.write_bytes(PNG)
        imported = self.app.import_png_asset(str(source))
        self.app.settings.update({
            "theme": "custom:public",
            "logo_png": imported,
            "header_png": imported,
            "font_size": 12,
            "button_style": "outlined",
            "animation_speed": 2.0,
        })
        self.app.apply_settings()
        self.app.update()
        self.assertEqual(self.app.theme.name, "custom:public")
        self.assertEqual(self.app.theme.colors["accent"], "#a1b2c3")
        self.assertEqual(self.app.theme.font_size, 12)
        self.assertIsNotNone(self.app.logo_photo)
        self.assertIsNotNone(self.app.header_photo)
        self.assertEqual(str(self.app.sidebar_add.cget("relief")), "solid")
        code_key = self.app.register_theme("code-theme", {"colors": {"accent": "#123456"}})
        self.app.reload_custom_themes()
        self.assertIn(code_key, self.app.theme.available_themes())

    def test_truncated_png_import_is_rejected_and_copy_removed(self):
        source = Path(self.temp.name) / "truncated.png"
        source.write_bytes(PNG[:24])
        with self.assertRaises(ValueError):
            self.app.import_png_asset(str(source))
        self.assertEqual(list(self.app.assets_dir.glob("*.png")), [])

    def test_maintenance_timer_is_inert_when_opted_out(self):
        self.app.settings["session_maintenance"] = False
        with (
            mock.patch.object(self.app, "maintain_sessions") as maintain,
            mock.patch.object(self.app, "after") as after,
        ):
            self.app._maintenance_timer()
        maintain.assert_not_called()
        after.assert_called_once_with(15 * 60 * 1000, self.app._maintenance_timer)

    def test_new_settings_are_saved_as_canonical_values(self):
        from ram_app.dialogs import SettingsDialog
        dialog = SettingsDialog(self.app)
        dialog.language_var.set("한국어")
        dialog.font_size_var.set("12")
        dialog.button_style_var.set("outlined")
        dialog.button_padding_var.set("7")
        dialog.animation_speed_var.set("1.5")
        dialog.maintenance_var.set(True)
        with (
            mock.patch.object(self.app, "save_settings", return_value=True) as save,
            mock.patch.object(self.app, "apply_settings"),
            mock.patch.object(dialog, "close"),
        ):
            dialog._save()
        saved = save.call_args.args[0]
        self.assertEqual(saved["language"], "ko")
        self.assertEqual(saved["font_size"], 12)
        self.assertEqual(saved["button_style"], "outlined")
        self.assertEqual(saved["button_padding"], 7)
        self.assertEqual(saved["animation_speed"], 1.5)
        self.assertTrue(saved["session_maintenance"])
        dialog.destroy()


if __name__ == "__main__":
    unittest.main()
