# Tk teardown intentionally contains unexpected cleanup failures.
# ruff: noqa: BLE001
import base64
import faulthandler
import gc
import os
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from ram_app.core import ApiResult, LaunchResult, SecurityError, ValidationResult

COOKIE_OLD = "_|WARNING:-DO-NOT-SHARE-THIS.--ui-old_abcdefghijklmnopqrstuvwxyz0123456789"
COOKIE_NEW = "_|WARNING:-DO-NOT-SHARE-THIS.--ui-new_abcdefghijklmnopqrstuvwxyz9876543210"
USER = {"id": 123, "name": "builderman", "displayName": "Builderman"}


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
class UiIntegrationTests(unittest.TestCase):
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
        self.maintenance_default = self.app.settings.get("session_maintenance")
        # Existing launch/check tests use transport fakes, not live maintenance.
        # Feature tests below opt in explicitly; public production defaults are off.
        self.app.settings["session_maintenance"] = False
        self.app.settings["multi_instance"] = False
        self.app.settings["launch_delay"] = 0
        self.app.multi.disable()
        self.app.update()

    def tearDown(self):
        self.app._closing = True
        self.app.launch_cancel.set()
        self.app.check_cancel.set()
        self.app.maintenance_cancel.set()
        self.app.browser.cancel()
        if self.app.maintenance_thread and self.app.maintenance_thread.is_alive():
            self.app.maintenance_thread.join(timeout=2)
        if self.app.launch_thread and self.app.launch_thread.is_alive():
            self.app.launch_thread.join(timeout=2)
        self.app.multi.disable()
        self.app.cookie_lock.disable()
        # Collect dialog/widget cycles while their Tk interpreter is still alive;
        # otherwise Variable.__del__ can run during a later test after root destroy.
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

    def add_account(self, label="Account", cookie=COOKIE_OLD):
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

    def test_details_update_preserves_draft_and_skips_selection_only_rebuild(self):
        account = self.add_account()
        self.app.focus_account(account["id"])
        self.app.geometry("1180x680+0+0")
        self.app.update()
        original_scroll = self.app.details_scroll
        self.app.details_alias_var.set("Unsaved alias")
        self.app.details_description_var.set("Unsaved description")
        self.app.toggle_select(account["id"], False)
        self.assertIs(self.app.details_scroll, original_scroll)
        self.assertEqual(self.app.details_alias_var.get(), "Unsaved alias")

        self.app.details_scroll.canvas.yview_moveto(1.0)
        self.app.update()
        old_position = self.app.details_scroll.canvas.yview()[0]
        self.app.busy_stages[account["id"]] = "checking"
        self.app.update_details()
        self.assertIsNot(self.app.details_scroll, original_scroll)
        self.assertEqual(self.app.details_alias_var.get(), "Unsaved alias")
        self.assertEqual(self.app.details_description_var.get(), "Unsaved description")
        self.assertTrue(self.pump_until(
            lambda: abs(self.app.details_scroll.canvas.yview()[0] - old_position) < 0.001
        ))
        self.app.busy_stages.clear()

    def test_stale_check_worker_done_cannot_finish_new_generation(self):
        new_worker = mock.Mock()
        new_worker.is_alive.return_value = False
        self.app.check_thread = new_worker
        self.app.check_generation = 2
        self.app.check_all_btn.configure(state="disabled")
        self.app._on_check_worker_done(1)
        self.assertIs(self.app.check_thread, new_worker)
        self.assertEqual(str(self.app.check_all_btn.cget("state")), "disabled")
        self.app._on_check_worker_done(2)
        self.assertIsNone(self.app.check_thread)
        self.assertEqual(str(self.app.check_all_btn.cget("state")), "normal")

    def test_stale_check_result_and_cancel_cannot_modify_new_generation(self):
        account = self.add_account()
        account["status"] = "valid"
        account["last_error"] = ""
        self.app.busy_stages[account["id"]] = "checking"
        self.app.check_generation = 2
        result = ValidationResult(
            "expired", 401, error="stale rejection", rejected_cookies=(COOKIE_OLD,),
        )

        self.app._on_check_result(account["id"], "Account", result, generation=1)
        self.app._on_check_cancelled(account["id"], generation=1)

        self.assertEqual(account["status"], "valid")
        self.assertEqual(account["last_error"], "")
        self.assertEqual(self.app.busy_stages.get(account["id"]), "checking")
        self.assertEqual(self.app.crypto.decrypt(account["cookie_enc"]), COOKIE_OLD)

    def test_stale_launch_result_cannot_finish_new_generation(self):
        account = self.add_account()
        account["status"] = "valid"
        account["last_error"] = ""
        self.app.launch_generation = 2
        self.app.launch_ids.add(account["id"])
        self.app.busy_stages[account["id"]] = "launching"
        result = LaunchResult(
            False, account["id"], "ticket", "stale rejection", "relogin_required",
            auth_error=True, rejected_cookies=(COOKIE_OLD,),
        )

        self.app._on_launch_result(account["id"], result, generation=1)
        self.app._on_cancel_queued(account["id"], generation=1)

        self.assertEqual(account["status"], "valid")
        self.assertEqual(account["last_error"], "")
        self.assertIn(account["id"], self.app.launch_ids)
        self.assertEqual(self.app.busy_stages.get(account["id"]), "launching")

    def test_stale_launch_progress_cannot_replace_current_status(self):
        account = self.add_account()
        self.app.launch_generation = 2
        self.app.busy_stages[account["id"]] = "queued"
        self.app.status_message.configure(text="current generation")

        self.app._on_launch_progress(account["id"], "launching", "stale progress", generation=1)

        self.assertEqual(self.app.busy_stages.get(account["id"]), "queued")
        self.assertEqual(self.app.status_message.cget("text"), "current generation")

    def test_stale_refresh_prompt_returns_no_without_opening_dialog(self):
        import queue

        response = queue.Queue(maxsize=1)
        self.app.launch_generation = 2
        with mock.patch("ram_app.ui.messagebox.askyesno") as ask:
            self.app._show_refresh_prompt(
                "account-id", "Account", "stale reason", response, generation=1,
            )
        self.assertFalse(response.get_nowait())
        ask.assert_not_called()

    def test_stale_launch_maintenance_result_is_not_applied(self):
        import queue

        from ram_app.session_maintenance import MaintenanceResult

        response = queue.Queue(maxsize=1)
        self.app.launch_generation = 2
        result = MaintenanceResult("valid", cookie=COOKIE_NEW, user=USER, validated=True)
        with mock.patch.object(self.app, "_apply_maintenance_result") as apply:
            self.app._on_launch_maintenance_result(
                "account-id", "Account", result, response, generation=1,
            )
        outcome = response.get_nowait()
        self.assertEqual(outcome["status"], "unknown")
        self.assertFalse(outcome["validated"])
        apply.assert_not_called()

    def test_unverified_save_without_check_does_not_invent_last_check(self):
        account = self.add_account()
        self.assertEqual(account["status"], "unknown")
        self.assertEqual(account.get("last_check", ""), "")

    def test_exact_cookie_duplicate_is_rejected_without_user_id(self):
        self.add_account("Original")
        with mock.patch("ram_app.ui.messagebox.askyesno", return_value=False):
            outcome = self.app.save_account_from_dialog("add", None, COOKIE_OLD, None, "Duplicate")
        self.assertEqual(outcome, "duplicate")
        outcome = self.app.save_account_from_dialog(
            "add", None, COOKIE_OLD, None, "Duplicate", duplicate_policy="skip",
        )
        self.assertEqual(outcome, "duplicate")
        self.assertEqual(len(self.app.accounts), 1)

    def test_duplicate_replacement_cannot_remove_busy_account(self):
        outcome = self.app.save_account_from_dialog("add", None, COOKIE_OLD, USER, "Original")
        self.assertEqual(outcome, "added")
        account = self.app.accounts[0]
        self.app.busy_stages[account["id"]] = "checking"
        with (
            mock.patch("ram_app.ui.messagebox.askyesno", return_value=True) as replace,
            mock.patch("ram_app.ui.messagebox.showinfo") as info,
        ):
            outcome = self.app.save_account_from_dialog("add", None, COOKIE_NEW, USER, "Replacement")
        self.assertEqual(outcome, "error")
        replace.assert_not_called()
        info.assert_called_once()
        self.assertEqual(len(self.app.accounts), 1)
        self.assertEqual(self.app.crypto.decrypt(account["cookie_enc"]), COOKIE_OLD)
        self.app.busy_stages.clear()

    def test_add_dialog_saves_rotated_cookie(self):
        from ram_app.dialogs import AddAccountDialog
        dialog = AddAccountDialog(self.app)
        result = ValidationResult(
            "valid", 200, USER, rotated_cookie=COOKIE_NEW,
            validated_cookie=COOKIE_NEW,
        )
        with mock.patch.object(self.app, "save_account_from_dialog", return_value="added") as save:
            dialog._save_with_result(COOKIE_OLD, result)
        self.assertEqual(save.call_args.args[2], COOKIE_NEW)
        self.assertEqual(save.call_args.args[3], USER)
        dialog.close()

    def test_add_dialog_does_not_inherit_validation_for_final_rotation(self):
        from ram_app.dialogs import AddAccountDialog
        dialog = AddAccountDialog(self.app)
        result = ValidationResult(
            "valid", 200, USER, rotated_cookie=COOKIE_NEW,
            validated_cookie=COOKIE_OLD,
        )
        with (
            mock.patch.object(self.app, "save_account_from_dialog") as save,
            mock.patch("ram_app.dialogs.messagebox.askyesno", return_value=False),
        ):
            dialog._save_with_result(COOKIE_OLD, result)
        save.assert_not_called()
        dialog.close()

    def test_import_saves_rotated_cookie(self):
        from ram_app.dialogs import ImportDialog
        dialog = ImportDialog(self.app)
        dialog.total = 1
        dialog.processed = 0
        result = ValidationResult(
            "valid", 200, USER, rotated_cookie=COOKIE_NEW,
            validated_cookie=COOKIE_NEW,
        )
        with mock.patch.object(self.app, "save_account_from_dialog", return_value="added") as save:
            dialog._on_result(0, COOKIE_OLD, result)
        self.assertEqual(save.call_args.args[2], COOKIE_NEW)
        self.assertEqual(save.call_args.args[3], USER)
        dialog.close()

    def test_import_final_rotation_is_inconclusive_without_unverified_opt_in(self):
        from ram_app.dialogs import ImportDialog
        dialog = ImportDialog(self.app)
        dialog.total = 1
        dialog.processed = 0
        dialog.unverified_var.set(False)
        result = ValidationResult(
            "valid", 200, USER, rotated_cookie=COOKIE_NEW,
            validated_cookie=COOKIE_OLD,
        )
        with mock.patch.object(self.app, "save_account_from_dialog") as save:
            dialog._on_result(0, COOKIE_OLD, result)
        save.assert_not_called()
        self.assertEqual(dialog.counts["inconclusive"], 1)
        dialog.close()

    def test_import_cancel_finishes_current_item_and_skips_remaining(self):
        from ram_app.dialogs import ImportDialog

        dialog = ImportDialog(self.app)
        dialog.items = [COOKIE_OLD, COOKIE_NEW]
        dialog.total = 2
        dialog.busy = True
        started = threading.Event()
        release = threading.Event()

        def fake_validate(_cookie):
            started.set()
            if not release.wait(2):
                raise TimeoutError("test release")
            return ValidationResult("valid", 200, USER)

        with mock.patch.object(self.app.api, "validate_cookie", side_effect=fake_validate) as validate:
            worker = threading.Thread(target=dialog._worker)
            worker.start()
            self.assertTrue(started.wait(1))
            dialog.cancel_event.set()
            release.set()
            self.assertTrue(self.pump_until(lambda: not worker.is_alive() and not dialog.busy))
            worker.join(timeout=1)
        self.assertEqual(validate.call_count, 1)
        self.assertEqual(dialog.processed, 1)
        self.assertEqual(len(self.app.accounts), 1)
        self.assertIn("Finished 1/2", dialog.result_var.get())
        dialog.close()

    def test_relink_unvalidated_replacement_clears_stale_identity(self):
        account = self.add_account()
        first_row = self.app.rows[account["id"]]
        outcome = self.app.save_account_from_dialog(
            "relink", account, COOKIE_OLD, USER, "Account",
        )
        self.assertEqual(outcome, "updated")
        self.assertIsNone(first_row.check_var)
        self.assertEqual(account["user_id"], USER["id"])
        outcome = self.app.save_account_from_dialog(
            "relink", account, COOKIE_NEW, None, "Account",
        )
        self.assertEqual(outcome, "updated")
        self.assertEqual(account["status"], "unknown")
        self.assertEqual(self.app.crypto.decrypt(account["cookie_enc"]), COOKIE_NEW)
        self.assertIsNone(account["user_id"])
        self.assertEqual(account["username"], "")
        self.assertEqual(account["display_name"], "")

    def test_add_dialog_unvalidated_relink_passes_no_identity(self):
        from ram_app.dialogs import AddAccountDialog
        account = self.add_account()
        dialog = AddAccountDialog(self.app, mode="relink", account=account)
        result = ValidationResult(
            "valid", 200, USER, rotated_cookie=COOKIE_NEW,
            validated_cookie=COOKIE_OLD,
        )
        with (
            mock.patch.object(self.app, "save_account_from_dialog", return_value="updated") as save,
            mock.patch("ram_app.dialogs.messagebox.askyesno", return_value=True),
        ):
            dialog._save_with_result(COOKIE_OLD, result)
        self.assertEqual(save.call_args.args[2], COOKIE_NEW)
        self.assertIsNone(save.call_args.args[3])
        dialog.close()

    def test_add_dialog_unverified_opt_in_cannot_save_rejected_rotation(self):
        from ram_app.dialogs import AddAccountDialog
        dialog = AddAccountDialog(self.app)
        result = ValidationResult(
            "unknown", 0, error="rotation chain inconclusive",
            rotated_cookie=COOKIE_NEW, rejected_cookies=(COOKIE_NEW,),
        )
        with (
            mock.patch.object(self.app, "save_account_from_dialog") as save,
            mock.patch("ram_app.dialogs.messagebox.askyesno", return_value=True) as ask,
        ):
            dialog._save_with_result(COOKIE_OLD, result)
        save.assert_not_called()
        ask.assert_not_called()
        dialog.close()

    def test_web_login_rejects_unvalidated_final_rotation(self):
        from ram_app.dialogs import WebLoginDialog
        account = self.add_account()
        dialog = WebLoginDialog(self.app, mode="relink", account=account)
        result = ValidationResult(
            "valid", 200, USER, rotated_cookie=COOKIE_NEW,
            validated_cookie=COOKIE_OLD,
        )
        with (
            mock.patch.object(self.app, "save_account_from_dialog", return_value="updated") as save,
            mock.patch("ram_app.dialogs.messagebox.askyesno", return_value=True),
        ):
            dialog._on_validated(COOKIE_OLD, result)
        save.assert_not_called()
        self.assertTrue(dialog.result_var.get())
        dialog.close()

    def test_import_unvalidated_rotation_opt_in_passes_no_identity(self):
        from ram_app.dialogs import ImportDialog
        dialog = ImportDialog(self.app)
        dialog.total = 1
        dialog.processed = 0
        dialog.unverified_var.set(True)
        result = ValidationResult(
            "valid", 200, USER, rotated_cookie=COOKIE_NEW,
            validated_cookie=COOKIE_OLD,
        )
        with mock.patch.object(self.app, "save_account_from_dialog", return_value="added") as save:
            dialog._on_result(0, COOKIE_OLD, result)
        self.assertEqual(save.call_args.args[2], COOKIE_NEW)
        self.assertIsNone(save.call_args.args[3])
        self.assertEqual(dialog.counts["unverified"], 1)
        dialog.close()

    def test_import_unverified_opt_in_cannot_save_rejected_rotation(self):
        from ram_app.dialogs import ImportDialog
        dialog = ImportDialog(self.app)
        dialog.total = 1
        dialog.processed = 0
        dialog.unverified_var.set(True)
        result = ValidationResult(
            "unknown", 0, error="rotation chain inconclusive",
            rotated_cookie=COOKIE_NEW, rejected_cookies=(COOKIE_NEW,),
        )
        with mock.patch.object(self.app, "save_account_from_dialog") as save:
            dialog._on_result(0, COOKIE_OLD, result)
        save.assert_not_called()
        self.assertEqual(dialog.counts["expired"], 1)
        self.assertEqual(dialog.counts["unverified"], 0)
        dialog.close()

    def test_launch_uses_combobox_mode_and_updates_pid(self):
        account = self.add_account()
        self.app.place_var.set("12345")
        self.app.mode_var.set("direct")
        calls = []

        def fake_launch(request, api, launcher, **kwargs):
            calls.append(request)
            return LaunchResult(True, request.account_id, method="direct", pid=4321,
                                user=USER, cookie_validated=True)

        with mock.patch("ram_app.ui.perform_launch", side_effect=fake_launch):
            self.app.launch_accounts([account])
            self.assertTrue(self.pump_until(lambda: not self.app.launch_ids and self.app.launch_thread is None))
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0].mode, "direct")
        self.assertEqual(account.get("last_pid"), 4321)
        self.assertEqual(account.get("status"), "valid")

    def test_cancel_drains_waiting_jobs_and_blocks_new_until_worker_done(self):
        first = self.add_account("First")
        second = self.add_account("Second", COOKIE_NEW)
        self.app.place_var.set("12345")
        started = threading.Event()
        release = threading.Event()
        calls = []

        def fake_launch(request, api, launcher, **kwargs):
            calls.append(request.account_id)
            started.set()
            release.wait(2)
            return LaunchResult(True, request.account_id, method="direct", pid=1,
                                user=USER, cookie_validated=True)

        with mock.patch("ram_app.ui.perform_launch", side_effect=fake_launch):
            self.app.launch_accounts([first, second])
            self.assertTrue(self.pump_until(lambda: started.is_set()))
            self.app.cancel_launch()
            self.assertNotIn(second["id"], self.app.launch_ids)
            self.assertTrue(self.app.launch_queue.empty())
            self.app.launch_accounts([second])
            self.assertEqual(calls, [first["id"]])
            release.set()
            self.assertTrue(self.pump_until(lambda: not self.app.launch_ids and self.app.launch_thread is None))
        self.assertEqual(calls, [first["id"]])
        self.assertNotIn(second["id"], self.app.busy_stages)

    def test_unknown_validation_with_rotation_does_not_save_new_cookie(self):
        account = self.add_account()
        account["status"] = "valid"
        self.app.busy_stages[account["id"]] = "checking"
        result = ValidationResult("unknown", 0, error="timeout", rotated_cookie=COOKIE_NEW)
        self.app._on_check_result(account["id"], "Account", result)
        self.assertEqual(account["status"], "unknown")
        self.assertEqual(self.app.crypto.decrypt(account["cookie_enc"]), COOKIE_OLD)
        self.assertIn("not saved", account["last_error"])

    def test_check_marks_carried_retry_rotation_valid_only_when_covered(self):
        account = self.add_account()
        account["status"] = "unknown"
        self.app.busy_stages[account["id"]] = "checking"
        result = ValidationResult(
            "valid", 200, USER, rotated_cookie=COOKIE_NEW,
            validated_cookie=COOKIE_NEW,
        )
        self.app._on_check_result(account["id"], "Account", result)
        self.assertEqual(account["status"], "valid")
        self.assertEqual(self.app.crypto.decrypt(account["cookie_enc"]), COOKIE_NEW)

    def test_check_does_not_save_unvalidated_final_response_rotation(self):
        account = self.add_account()
        self.app.save_account_from_dialog("relink", account, COOKIE_OLD, USER, "Account")
        self.app.busy_stages[account["id"]] = "checking"
        result = ValidationResult(
            "valid", 200, USER, rotated_cookie=COOKIE_NEW,
            validated_cookie=COOKIE_OLD,
        )
        self.app._on_check_result(account["id"], "Account", result)
        self.assertEqual(account["status"], "unknown")
        self.assertEqual(self.app.crypto.decrypt(account["cookie_enc"]), COOKIE_OLD)
        self.assertIn("not saved", account["last_error"])
        self.assertIsNone(account["user_id"])
        self.assertEqual(account["username"], "")
        self.assertEqual(account["display_name"], "")

    def test_check_rejected_replacement_does_not_expire_unprobed_original(self):
        account = self.add_account()
        self.app.save_account_from_dialog("relink", account, COOKIE_OLD, USER, "Account")
        self.app.busy_stages[account["id"]] = "checking"
        result = ValidationResult(
            "expired", 401, error="replacement rejected", rotated_cookie=COOKIE_NEW,
            rejected_cookies=(COOKIE_NEW,),
        )
        self.app._on_check_result(account["id"], "Account", result)
        self.assertEqual(account["status"], "unknown")
        self.assertEqual(self.app.crypto.decrypt(account["cookie_enc"]), COOKIE_OLD)
        self.assertIsNone(account["user_id"])

    def test_check_original_rejection_expires_without_saving_rejected_replacement(self):
        account = self.add_account()
        self.app.save_account_from_dialog("relink", account, COOKIE_OLD, USER, "Account")
        self.app.busy_stages[account["id"]] = "checking"
        result = ValidationResult(
            "expired", 401, error="both rejected", rotated_cookie=COOKIE_NEW,
            rejected_cookies=(COOKIE_OLD, COOKIE_NEW),
        )
        self.app._on_check_result(account["id"], "Account", result)
        self.assertEqual(account["status"], "expired")
        self.assertEqual(self.app.crypto.decrypt(account["cookie_enc"]), COOKIE_OLD)

    def test_check_same_cookie_inconclusive_preserves_last_known_identity(self):
        account = self.add_account()
        self.app.save_account_from_dialog("relink", account, COOKIE_OLD, USER, "Account")
        self.app.busy_stages[account["id"]] = "checking"
        result = ValidationResult("unknown", 0, error="timeout")
        self.app._on_check_result(account["id"], "Account", result)
        self.assertEqual(account["status"], "valid")
        self.assertEqual(account["user_id"], USER["id"])
        self.assertEqual(account["username"], USER["name"])
        self.assertEqual(self.app.crypto.decrypt(account["cookie_enc"]), COOKIE_OLD)

    def test_launch_cookie_protection_failure_never_marks_new_cookie_valid(self):
        account = self.add_account()
        self.app.launch_ids.add(account["id"])
        self.app.busy_stages[account["id"]] = "launching"
        result = LaunchResult(True, account["id"], method="direct", pid=99,
                              cookie_update=COOKIE_NEW, user=USER, cookie_validated=True)
        with mock.patch.object(self.app.crypto, "encrypt", side_effect=SecurityError("DPAPI failed")):
            self.app._on_launch_result(account["id"], result)
        self.assertEqual(account["status"], "unknown")
        self.assertTrue(account.get("last_launch"))
        self.assertEqual(self.app.crypto.decrypt(account["cookie_enc"]), COOKIE_OLD)
        self.assertIn("DPAPI failed", account["last_error"])

    def test_successful_launch_with_unvalidated_rotation_does_not_save_it(self):
        account = self.add_account()
        self.app.save_account_from_dialog("relink", account, COOKIE_OLD, USER, "Account")
        self.app.launch_ids.add(account["id"])
        self.app.busy_stages[account["id"]] = "launching"
        result = LaunchResult(
            True, account["id"], method="direct", pid=100,
            cookie_update=COOKIE_NEW, user=USER, cookie_validated=False,
        )
        self.app._on_launch_result(account["id"], result)
        self.assertEqual(account["status"], "unknown")
        self.assertEqual(self.app.crypto.decrypt(account["cookie_enc"]), COOKIE_OLD)
        self.assertEqual(account["last_pid"], 100)
        self.assertIn("not saved", account["last_error"])
        self.assertIsNone(account["user_id"])
        self.assertEqual(account["username"], "")
        self.assertEqual(account["display_name"], "")

    def test_launch_rejected_replacement_does_not_expire_unprobed_original(self):
        account = self.add_account()
        self.app.save_account_from_dialog("relink", account, COOKIE_OLD, USER, "Account")
        self.app.launch_ids.add(account["id"])
        self.app.busy_stages[account["id"]] = "launching"
        result = LaunchResult(
            False, account["id"], stage="ticket", error="replacement rejected",
            error_code="relogin_required", cookie_update=COOKIE_NEW,
            auth_error=True, rejected_cookies=(COOKIE_NEW,),
        )
        self.app._on_launch_result(account["id"], result)
        self.assertEqual(account["status"], "unknown")
        self.assertEqual(self.app.crypto.decrypt(account["cookie_enc"]), COOKIE_OLD)

    def test_manual_refresh_unconfirmed_401_preserves_last_known_status(self):
        account = self.add_account()
        account["status"] = "valid"
        self.app.busy_stages[account["id"]] = "refreshing"
        refreshed = ApiResult(False, status=401, error="refresh rejected", auth_rejected=True)
        validation = ValidationResult("unknown", 0, error="identity probe timeout")
        with mock.patch("ram_app.ui.messagebox.showerror"):
            self.app._on_refresh_account_result(account["id"], refreshed, validation)
        self.assertEqual(account["status"], "valid")
        self.assertEqual(self.app.crypto.decrypt(account["cookie_enc"]), COOKIE_OLD)
        self.assertNotEqual(account["status"], "expired")

    def test_manual_refresh_ambiguity_stops_probe_and_preserves_account_state(self):
        account = self.add_account()
        self.app.save_account_from_dialog("relink", account, COOKIE_OLD, USER, "Account")
        refreshed = ApiResult(
            False, status=200, error="ambiguous cookie scope",
            rotated_cookie=COOKIE_NEW, cookie_ambiguous=True,
        )
        with (
            mock.patch("ram_app.ui.messagebox.askyesno", return_value=True),
            mock.patch("ram_app.ui.messagebox.showerror"),
            mock.patch.object(self.app.api, "refresh_session", return_value=refreshed),
            mock.patch("ram_app.ui.validate_latest_cookie") as validate,
        ):
            self.app.refresh_account(account)
            self.assertTrue(self.pump_until(
                lambda: account["id"] not in self.app.busy_stages,
            ))

        validate.assert_not_called()
        self.assertEqual(account["status"], "valid")
        self.assertEqual(account["user_id"], USER["id"])
        self.assertEqual(account["username"], USER["name"])
        self.assertEqual(self.app.crypto.decrypt(account["cookie_enc"]), COOKIE_OLD)
        self.assertIn("ambiguous", account["last_error"])
        self.assertNotIn("not saved", account["last_error"])

    def test_manual_refresh_valid_identity_probe_remains_valid(self):
        account = self.add_account()
        account["status"] = "unknown"
        self.app.busy_stages[account["id"]] = "refreshing"
        refreshed = ApiResult(False, status=401, error="refresh rejected", auth_rejected=True)
        validation = ValidationResult(
            "valid", 200, USER, validated_cookie=COOKIE_OLD,
        )
        self.app._on_refresh_account_result(account["id"], refreshed, validation)
        self.assertEqual(account["status"], "valid")
        self.assertEqual(account["last_error"], "")
        self.assertEqual(self.app.crypto.decrypt(account["cookie_enc"]), COOKIE_OLD)

    def test_manual_refresh_confirmed_identity_401_marks_expired(self):
        account = self.add_account()
        account["status"] = "valid"
        self.app.busy_stages[account["id"]] = "refreshing"
        refreshed = ApiResult(False, status=401, error="refresh rejected", auth_rejected=True)
        validation = ValidationResult("expired", 401, error="identity rejected")
        with mock.patch("ram_app.ui.messagebox.showerror"):
            self.app._on_refresh_account_result(account["id"], refreshed, validation)
        self.assertEqual(account["status"], "expired")

    def test_manual_refresh_legacy_result_cannot_validate_changed_cookie(self):
        account = self.add_account()
        self.app.save_account_from_dialog("relink", account, COOKIE_OLD, USER, "Account")
        self.app.busy_stages[account["id"]] = "refreshing"
        refreshed = ApiResult(True, COOKIE_NEW, 200)
        validation = ValidationResult("valid", 200, USER)
        with mock.patch("ram_app.ui.messagebox.showerror"):
            self.app._on_refresh_account_result(account["id"], refreshed, validation)
        self.assertEqual(account["status"], "unknown")
        self.assertEqual(self.app.crypto.decrypt(account["cookie_enc"]), COOKIE_OLD)
        self.assertIn("not saved", account["last_error"])
        self.assertIsNone(account["user_id"])

    def test_manual_refresh_unvalidated_replacement_clears_stale_identity(self):
        account = self.add_account()
        self.app.save_account_from_dialog("relink", account, COOKIE_OLD, USER, "Account")
        self.app.busy_stages[account["id"]] = "refreshing"
        refreshed = ApiResult(
            False, status=200, error="renewal unconfirmed", rotated_cookie=COOKIE_NEW,
        )
        validation = ValidationResult(
            "valid", 200, USER, rotated_cookie=COOKIE_NEW,
            validated_cookie=COOKIE_OLD,
        )
        with mock.patch("ram_app.ui.messagebox.showerror"):
            self.app._on_refresh_account_result(account["id"], refreshed, validation)
        self.assertEqual(account["status"], "unknown")
        self.assertEqual(self.app.crypto.decrypt(account["cookie_enc"]), COOKIE_OLD)
        self.assertIn("not saved", account["last_error"])
        self.assertIsNone(account["user_id"])
        self.assertEqual(account["username"], "")
        self.assertEqual(account["display_name"], "")

    def test_settings_combobox_labels_save_canonical_values(self):
        from ram_app.dialogs import SettingsDialog

        cases = (
            ("auto — protocol then direct fallback", "ask — ask before current-session refresh", "auto", "ask"),
            ("protocol — roblox-player URL", "always — automatically renew current session", "protocol", "always"),
            ("direct — RobloxPlayerBeta.exe", "never — require Web login", "direct", "never"),
        )
        for mode_label, refresh_label, expected_mode, expected_refresh in cases:
            with self.subTest(mode=expected_mode, refresh=expected_refresh):
                dialog = SettingsDialog(self.app)
                dialog.animations_var.set(False)
                dialog.mode_var.set(mode_label)
                dialog.refresh_var.set(refresh_label)
                with (
                    mock.patch.object(self.app, "save_settings", return_value=True) as save,
                    mock.patch.object(self.app, "apply_settings"),
                    mock.patch.object(dialog, "close"),
                ):
                    dialog._save()
                saved = save.call_args.args[0]
                self.assertEqual(saved["launch_mode"], expected_mode)
                self.assertEqual(saved["auto_refresh"], expected_refresh)
                self.assertFalse(saved["animations"])
                dialog.destroy()

    def test_settings_rejects_unknown_combobox_value(self):
        from ram_app.dialogs import SettingsDialog

        dialog = SettingsDialog(self.app)
        dialog.mode_var.set("auto — protocol then direct fallback; injected")
        with (
            mock.patch.object(self.app, "save_settings") as save,
            mock.patch("ram_app.dialogs.messagebox.showerror") as error,
        ):
            dialog._save()
        save.assert_not_called()
        error.assert_called_once()
        dialog.destroy()

    def test_managed_dialogs_are_reused_and_add_web_switch_closes_old(self):
        from ram_app.dialogs import AddAccountDialog, WebLoginDialog

        add = self.app.open_add_dialog()
        self.assertIs(self.app.open_add_dialog(), add)
        self.assertEqual(
            sum(isinstance(child, AddAccountDialog) for child in self.app.winfo_children()), 1,
        )
        self.app.open_settings()  # A different modal is blocked while Add is open.
        self.assertEqual(set(self.app._dialogs), {"add"})

        add._open_web()
        self.app.update()
        web = self.app._dialogs.get("web")
        self.assertIsInstance(web, WebLoginDialog)
        self.assertEqual(set(self.app._dialogs), {"web"})
        self.assertIs(self.app.open_web_login(), web)
        web.close()
        self.assertEqual(self.app._dialogs, {})

    def test_add_dialog_long_result_scrolls_with_footer_visible(self):
        dialog = self.app.open_add_dialog()
        dialog.geometry("420x320+0+0")
        dialog.result_var.set("Network timeout; not rechecked. " * 16)
        self.app.update()
        self.app.update_idletasks()

        dialog_bottom = dialog.winfo_rooty() + dialog.winfo_height()
        self.assertLessEqual(dialog.footer.winfo_rooty() + dialog.footer.winfo_height(), dialog_bottom)
        for button in dialog.footer.winfo_children():
            self.assertGreaterEqual(button.winfo_rootx(), dialog.winfo_rootx())
            self.assertLessEqual(
                button.winfo_rootx() + button.winfo_width(),
                dialog.winfo_rootx() + dialog.winfo_width(),
            )
        self.assertTrue(dialog.scroll.scrollbar.winfo_ismapped())
        self.assertLess(dialog.scroll.canvas.yview()[1], 1.0)
        dialog.scroll.canvas.yview_moveto(1.0)
        self.app.update()
        self.assertGreater(dialog.scroll.canvas.yview()[0], 0.0)
        dialog.close()

    def test_session_maintenance_defaults_off_and_settings_can_opt_in(self):
        from ram_app.dialogs import SettingsDialog
        self.assertFalse(self.maintenance_default)
        dialog = SettingsDialog(self.app)
        self.assertFalse(dialog.maintenance_var.get())
        dialog.maintenance_var.set(True)
        with (
            mock.patch.object(self.app, "save_settings", return_value=True) as save,
            mock.patch.object(self.app, "apply_settings"),
            mock.patch.object(dialog, "close"),
        ):
            dialog._save()
        self.assertTrue(save.call_args.args[0]["session_maintenance"])
        dialog.destroy()

    def test_maintenance_unvalidated_replacement_is_not_saved(self):
        from ram_app.session_maintenance import (
            MaintenanceResult,
            read_cookie_metadata,
        )
        account = self.add_account()
        self.app.save_account_from_dialog("relink", account, COOKIE_OLD, USER, "Account")
        result = MaintenanceResult(
            "unknown", cookie=COOKIE_NEW, error="identity timeout",
            cookie_expires_at="2027-01-01T00:00:00+00:00",
        )
        outcome = self.app._apply_maintenance_result(
            account["id"], "Account", result, finish_busy=False,
        )
        self.assertEqual(outcome["status"], "unknown")
        self.assertEqual(self.app.crypto.decrypt(account["cookie_enc"]), COOKIE_OLD)
        self.assertEqual(account["status"], "unknown")
        self.assertIsNone(account["user_id"])
        self.assertIn("not saved", account["last_error"])
        metadata = read_cookie_metadata(self.app.crypto, account, COOKIE_OLD)
        self.assertIn("retry_after", metadata)
        self.assertNotIn("expires_at", metadata)
        self.assertEqual(read_cookie_metadata(self.app.crypto, account, COOKIE_NEW), {})

    def test_launch_due_maintenance_saves_validated_cookie_before_ticket(self):
        from ram_app.session_maintenance import MaintenanceResult, read_cookie_metadata
        account = self.add_account()
        self.app.settings["session_maintenance"] = True
        self.app.place_var.set("12345")
        events = []

        def fake_maintenance(_api, cookie):
            events.append(("maintenance", cookie))
            return MaintenanceResult(
                "valid", cookie=COOKIE_NEW, user=USER,
                maintained=True, validated=True,
            )

        def fake_launch(request, _api, _launcher, **_kwargs):
            events.append(("launch", request.cookie))
            events.append(("stored", self.app.crypto.decrypt(account["cookie_enc"])))
            return LaunchResult(
                True, request.account_id, method="direct", pid=4321,
                user=USER, cookie_validated=True,
            )

        with (
            mock.patch("ram_app.ui.maintain_session", side_effect=fake_maintenance),
            mock.patch("ram_app.ui.perform_launch", side_effect=fake_launch),
        ):
            self.app.launch_accounts([account])
            self.assertTrue(self.pump_until(
                lambda: not self.app.launch_ids and self.app.launch_thread is None,
            ))
        self.assertEqual(events, [
            ("maintenance", COOKIE_OLD), ("launch", COOKIE_NEW), ("stored", COOKIE_NEW),
        ])
        self.assertEqual(self.app.crypto.decrypt(account["cookie_enc"]), COOKIE_NEW)
        self.assertEqual(account["status"], "valid")
        self.assertTrue(read_cookie_metadata(
            self.app.crypto, account, COOKIE_NEW,
        ).get("maintained_at"))

    def test_launch_maintenance_unknown_stops_before_ticket_without_expired_label(self):
        from ram_app.session_maintenance import MaintenanceResult
        account = self.add_account()
        account["status"] = "valid"
        self.app.settings["session_maintenance"] = True
        self.app.place_var.set("12345")
        unknown = MaintenanceResult(
            "unknown", cookie=COOKIE_OLD, error="maintenance timeout",
        )
        with (
            mock.patch("ram_app.ui.maintain_session", return_value=unknown),
            mock.patch("ram_app.ui.perform_launch") as launch,
        ):
            self.app.launch_accounts([account])
            self.assertTrue(self.pump_until(
                lambda: not self.app.launch_ids and self.app.launch_thread is None,
            ))
        launch.assert_not_called()
        self.assertNotEqual(account["status"], "expired")
        self.assertIn("maintenance timeout", account["last_error"])

    def test_maintenance_restart_waits_for_prior_done_callback(self):
        self.app.settings["session_maintenance"] = True
        self.add_account()
        prior = mock.Mock()
        prior.is_alive.return_value = False
        self.app.maintenance_thread = prior
        generation = self.app.maintenance_generation
        with mock.patch("ram_app.ui.threading.Thread") as thread_class:
            self.app.maintain_sessions()
            self.assertIs(self.app.maintenance_thread, prior)
            self.assertEqual(self.app.maintenance_generation, generation)
            thread_class.assert_not_called()
        self.app.busy_stages.clear()

    def test_queued_launch_honors_maintenance_opt_out(self):
        self.app.settings["session_maintenance"] = True
        account = self.add_account()
        self.app.place_var.set("12345")
        with mock.patch.object(self.app, "_start_launch_worker"):
            self.app.launch_accounts([account])
        self.assertFalse(self.app.launch_queue.empty())
        self.app.settings["session_maintenance"] = False
        unknown = {
            "status": "unknown", "cookie": COOKIE_OLD, "validated": False,
            "maintained": False, "auth_error": False, "error": "should not run",
            "http_status": 0,
        }
        with (
            mock.patch.object(self.app, "_worker_launch_maintenance", return_value=unknown) as maintain,
            mock.patch("ram_app.ui.perform_launch", return_value=LaunchResult(
                True, account["id"], method="direct", pid=10,
                user=USER, cookie_validated=True,
            )) as launch,
        ):
            self.app._launch_worker(self.app.launch_generation)
            self.assertTrue(self.pump_until(lambda: not self.app.launch_ids))
        maintain.assert_not_called()
        launch.assert_called_once()

    def test_background_maintenance_selects_only_due_accounts(self):
        from ram_app.core import utc_now_iso
        from ram_app.session_maintenance import MaintenanceResult, write_cookie_metadata
        self.app.settings["session_maintenance"] = True
        due = self.add_account("Due", COOKIE_OLD)
        later = self.add_account("Later", COOKIE_NEW)
        write_cookie_metadata(
            self.app.crypto, later, COOKIE_NEW, maintained_at=utc_now_iso(),
        )
        calls = []

        def fake_maintenance(_api, cookie):
            calls.append(cookie)
            return MaintenanceResult(
                "valid", cookie=cookie, user=USER,
                maintained=True, validated=True,
            )

        with mock.patch("ram_app.ui.maintain_session", side_effect=fake_maintenance):
            self.app.maintain_sessions()
            self.assertTrue(self.pump_until(
                lambda: self.app.maintenance_thread is None and not self.app.busy_stages,
            ))
        self.assertEqual(calls, [COOKIE_OLD])
        self.assertEqual(due["status"], "valid")
        self.assertNotEqual(later["status"], "valid")

    def test_expired_row_offers_relogin_and_labels_last_check(self):
        account = self.add_account()
        account["status"] = "expired"
        account["last_check"] = "2026-12-21T01:02:03+00:00"
        self.app.update_account_rows()
        row = self.app.rows[account["id"]]
        self.assertTrue(row.relogin_btn.winfo_manager())
        self.assertFalse(row.launch_btn.winfo_manager())
        self.assertIn("Last check:", row.last_label.cget("text"))
        with mock.patch.object(self.app, "open_web_login") as open_login:
            row.relogin_btn.invoke()
        open_login.assert_called_once_with("relink", account, auto_open=True)

        account["status"] = "valid"
        row.update(account)
        self.assertFalse(row.relogin_btn.winfo_manager())
        self.assertTrue(row.launch_btn.winfo_manager())
        row.destroy()
        self.assertIsNone(row.check_var)

    def test_web_login_auto_open_requires_explicit_relogin_action(self):
        account = self.add_account()
        with (
            mock.patch.object(self.app.browser, "start") as start,
            mock.patch.object(self.app.browser, "poll", return_value=None),
        ):
            normal = self.app.open_web_login("relink", account)
            self.app.update()
            start.assert_not_called()
            normal.close()

            cancelled = self.app.open_web_login("relink", account, auto_open=True)
            self.assertIsNotNone(cancelled._auto_open_job)
            cancelled.close()
            self.app.update()
            start.assert_not_called()
            self.assertIsNone(cancelled._auto_open_job)

            dialog = self.app.open_web_login("relink", account, auto_open=True)
            self.assertTrue(self.pump_until(lambda: start.call_count == 1))
            self.assertTrue(dialog.busy)
            self.assertIsNotNone(dialog._poll_job)
            dialog.close()
            self.assertIsNone(dialog._poll_job)

    def test_refresh_consent_defaults_to_no(self):
        import queue
        from tkinter import messagebox

        response = queue.Queue(maxsize=1)
        with mock.patch("ram_app.ui.messagebox.askyesno", return_value=False) as ask:
            self.app._show_refresh_prompt("account-id", "Account", "ticket HTTP 401", response)
        self.assertFalse(response.get_nowait())
        self.assertEqual(ask.call_args.kwargs.get("default"), messagebox.NO)
        self.assertIn("Choose No", ask.call_args.args[1])

    def test_manual_refresh_consent_also_defaults_to_no(self):
        from tkinter import messagebox

        account = self.add_account()
        with mock.patch("ram_app.ui.messagebox.askyesno", return_value=False) as ask:
            self.app.refresh_account(account)
        self.assertEqual(ask.call_args.kwargs.get("default"), messagebox.NO)
        self.assertNotIn(account["id"], self.app.busy_stages)

    def test_check_success_records_the_verified_network(self):
        from ram_app.core import utc_now_iso

        account = self.add_account()
        self.app.busy_stages[account["id"]] = "checking"
        result = ValidationResult("valid", 200, USER, validated_cookie=COOKIE_OLD)
        self.app._on_check_result(
            account["id"], "Account", result, fingerprint="egress-a",
        )
        self.assertEqual(account["status"], "valid")
        self.assertEqual(account["valid_network"], "egress-a")
        self.assertEqual(account["session_note"], "valid")
        self.assertTrue(account["last_valid_at"])
        self.assertEqual(account["last_check"][:10], utc_now_iso()[:10])

    def test_expired_after_network_change_is_explained_without_changing_provenance(self):
        account = self.add_account()
        self.app.save_account_from_dialog("relink", account, COOKIE_OLD, USER, "Account")
        account["valid_network"] = "egress-old"
        account["last_valid_at"] = "2026-12-22T10:00:00+00:00"
        self.app.busy_stages[account["id"]] = "checking"
        result = ValidationResult(
            "expired", 401, error="not authenticated", rejected_cookies=(COOKIE_OLD,),
        )
        self.app._on_check_result(
            account["id"], "Account", result, fingerprint="egress-new",
        )
        self.assertEqual(account["status"], "expired")
        self.assertEqual(account["session_note"], "expired_network")
        self.assertEqual(account["last_error"], "not authenticated")
        diagnosis = self.app.session_diagnosis(account)
        self.assertIn(diagnosis.kind, {"expired_network", "expired_recent"})
        self.assertTrue(diagnosis.relogin)
        self.assertEqual(self.app.crypto.decrypt(account["cookie_enc"]), COOKIE_OLD)

    def test_automatic_maintenance_pauses_after_a_network_change(self):
        self.app.settings["session_maintenance"] = True
        account = self.add_account()
        account["valid_network"] = "egress-old"
        with (
            mock.patch.object(self.app.egress, "current", return_value="egress-new"),
            mock.patch("ram_app.ui.maintain_session") as maintain,
        ):
            self.app.maintain_sessions()
        maintain.assert_not_called()
        self.assertNotIn(account["id"], self.app.busy_stages)
        self.assertIsNone(self.app.maintenance_thread)
        self.assertNotEqual(account["status"], "expired")

    def test_launch_offers_relogin_for_a_confirmed_expired_session(self):
        account = self.add_account()
        account["status"] = "expired"
        self.app.place_var.set("12345")
        with (
            mock.patch("ram_app.ui.messagebox.askyesno", return_value=True) as ask,
            mock.patch.object(self.app, "relogin_expired") as relogin,
        ):
            self.app.launch_accounts([account])
        ask.assert_called_once()
        relogin.assert_called_once()
        self.assertTrue(self.app.launch_queue.empty())
        self.assertNotIn(account["id"], self.app.busy_stages)

    def test_relogin_queue_advances_after_each_login_window_closes(self):
        first = self.add_account("First")
        second = self.add_account("Second", COOKIE_NEW)
        first["status"] = "expired"
        second["status"] = "expired"
        from ram_app.dialogs import WebLoginDialog

        opened = []

        def fake_open(mode, account, auto_open=False):
            opened.append((mode, account["id"], auto_open))
            # The queue only continues for a real login window (isinstance check).
            return mock.Mock(spec=WebLoginDialog)

        with mock.patch.object(self.app, "open_web_login", side_effect=fake_open):
            self.app.relogin_expired([first, second])
            self.assertEqual(opened, [("relink", first["id"], True)])
            self.assertEqual(self.app.relogin_queue, [second["id"]])
            self.app._dialog_closed(mock.Mock())
            self.assertTrue(self.pump_until(lambda: len(opened) == 2, timeout=2))
        self.assertEqual(opened[1], ("relink", second["id"], True))
        self.assertFalse(self.app.relogin_queue)
        self.app.busy_stages.clear()

    def test_session_doctor_renders_a_diagnosis_and_the_network_state(self):
        from ram_app.dialogs import SessionDoctorDialog

        account = self.add_account()
        account["status"] = "expired"
        account["valid_network"] = "egress-old"
        account["last_valid_at"] = "2026-12-22T10:00:00+00:00"
        with mock.patch.object(self.app.egress, "current", return_value="egress-new"):
            dialog = SessionDoctorDialog(self.app)
            try:
                self.assertTrue(dialog.list_frame.winfo_children())
                self.assertIn("Network", dialog.network_var.get())
                self.assertIn("expired", dialog.summary_var.get())
                self.assertEqual(str(dialog.relogin_all_btn.cget("state")), "normal")
            finally:
                dialog.close()
        self.assertNotIn("doctor", self.app._dialogs)

    def test_session_doctor_refreshes_automatically_after_a_result(self):
        from ram_app.dialogs import SessionDoctorDialog

        account = self.add_account()
        doctor = mock.Mock(spec=SessionDoctorDialog)
        self.app._dialogs["doctor"] = doctor
        try:
            self.app.update_account_row(account["id"])
            pending = self.app._doctor_refresh_after
            self.assertIsNotNone(pending)
            # A batch of results must not queue one repaint per account.
            self.app.update_account_row(account["id"])
            self.assertEqual(self.app._doctor_refresh_after, pending)
            self.assertTrue(self.pump_until(lambda: doctor.render.called, timeout=3))
        finally:
            self.app._dialogs.pop("doctor", None)

    def test_export_report_writes_a_cookie_free_diagnosis(self):
        from ram_app.dialogs import SessionDoctorDialog

        account = self.add_account()
        account["status"] = "expired"
        account["valid_network"] = "egress-old"
        account["last_error"] = f"401 token={COOKIE_OLD}"
        target = Path(self.temp.name) / "diagnosis.txt"
        dialog = SessionDoctorDialog(self.app)
        try:
            with mock.patch(
                "ram_app.dialogs.filedialog.asksaveasfilename",
                return_value=str(target),
            ):
                dialog.export_report()
            self.assertTrue(target.exists())
            text = target.read_text(encoding="utf-8")
            self.assertIn("session diagnosis report", text)
            self.assertIn("Cookies, cookie values", text)
            self.assertNotIn(COOKIE_OLD, text)
            self.assertIn("Saved diagnosis report", dialog.result_var.get())
        finally:
            dialog.close()

    def test_export_report_stays_silent_when_the_dialog_is_cancelled(self):
        from ram_app.dialogs import SessionDoctorDialog

        self.add_account()
        dialog = SessionDoctorDialog(self.app)
        try:
            with mock.patch(
                "ram_app.dialogs.filedialog.asksaveasfilename", return_value="",
            ) as ask:
                dialog.export_report()
            ask.assert_called_once()
            self.assertEqual(dialog.result_var.get(), "")
        finally:
            dialog.close()

    def test_relogin_queue_skips_a_session_that_became_valid(self):
        account = self.add_account()
        account["status"] = "valid"
        self.app.relogin_progress.enqueue([account["id"]])
        with (
            mock.patch.object(self.app, "open_web_login") as open_login,
            mock.patch.object(self.app, "toast"),
        ):
            self.app._start_next_relogin()
        open_login.assert_not_called()
        self.assertFalse(self.app.relogin_queue)
        self.assertEqual(self.app.last_relogin_summary["skipped"], 1)

    def test_relogin_finish_launches_the_accounts_that_signed_in(self):
        signed = self.add_account("Signed")
        stuck = self.add_account("Stuck", COOKIE_NEW)
        signed["status"] = "valid"
        stuck["status"] = "expired"
        self.app.relogin_progress.enqueue([signed["id"], stuck["id"]])
        self.app.relogin_progress.total = 2
        self.app.relogin_progress.outcomes = {
            signed["id"]: "signed_in", stuck["id"]: "open",
        }
        self.app.pending_launch_ids = {signed["id"], stuck["id"]}
        with (
            mock.patch.object(self.app, "launch_accounts") as launch,
            mock.patch.object(self.app, "toast") as toast,
        ):
            self.app._finish_relogin()
        launch.assert_called_once()
        self.assertEqual([row["id"] for row in launch.call_args.args[0]], [signed["id"]])
        self.assertIn("Signed in", toast.call_args.args[0])
        self.assertFalse(self.app.pending_launch_ids)
        self.assertFalse(self.app.relogin_queue)

    def test_relogin_finish_without_a_signed_in_account_does_not_launch(self):
        account = self.add_account()
        account["status"] = "expired"
        self.app.pending_launch_ids = {account["id"]}
        self.app.relogin_progress.total = 1
        self.app.relogin_progress.outcomes = {account["id"]: "open"}
        with mock.patch.object(self.app, "launch_accounts") as launch:
            self.app._finish_relogin()
        launch.assert_not_called()

    def test_dialog_close_records_the_relogin_outcome(self):
        account = self.add_account()
        account["status"] = "expired"
        self.app.relogin_progress.enqueue([account["id"]])
        self.assertEqual(
            self.app.relogin_progress.take_next(self.app._find_account), account["id"],
        )
        account["status"] = "valid"  # the login window just succeeded
        self.app._dialog_closed(mock.Mock())
        self.assertEqual(
            self.app.relogin_progress.outcomes.get(account["id"]), "signed_in",
        )

    def test_expired_during_launch_offers_relogin_once_per_batch(self):
        account = self.add_account()
        self.app.save_account_from_dialog("relink", account, COOKIE_OLD, USER, "Account")
        self.app.busy_stages[account["id"]] = "launching"
        result = LaunchResult(
            False, account["id"], "ticket", "session ended", "relogin_required",
            auth_error=True, http_status=401, rejected_cookies=(COOKIE_OLD,),
        )
        with (
            mock.patch("ram_app.ui.messagebox.askyesno", return_value=True) as ask,
            mock.patch.object(self.app, "relogin_expired") as relogin,
        ):
            self.app._on_launch_result(account["id"], result)
            self.app._on_launch_result(account["id"], result)
        self.assertEqual(ask.call_count, 1)
        self.assertEqual(relogin.call_count, 1)
        self.assertTrue(relogin.call_args.kwargs.get("launch_after"))
        self.assertEqual(account["status"], "expired")

    def test_launch_summary_and_relogin_queue_are_logged(self):
        account = self.add_account()
        account["status"] = "expired"
        self.app.place_var.set("12345")
        with (
            mock.patch.object(self.app, "log") as log,
            mock.patch("ram_app.ui.messagebox.askyesno", return_value=False),
            mock.patch("ram_app.ui.messagebox.askyesnocancel", return_value=None),
        ):
            self.app.launch_accounts([account])
        messages = " ".join(str(call.args[0]) for call in log.call_args_list)
        self.assertIn("Launch: 1 selected", messages)

    def test_launch_after_an_egress_change_offers_a_fresh_sign_in_first(self):
        account = self.add_account()
        account["status"] = "valid"
        account["valid_network"] = "egress-old"
        account["last_valid_at"] = "2026-12-22T10:00:00+00:00"
        self.app.place_var.set("12345")
        with (
            mock.patch.object(self.app.egress, "current", return_value="egress-new"),
            mock.patch("ram_app.ui.messagebox.askyesnocancel", return_value=True) as ask,
            mock.patch.object(self.app, "_queue_relogin") as queue_relogin,
        ):
            self.app.launch_accounts([account])
        ask.assert_called_once()
        queue_relogin.assert_called_once()
        self.assertTrue(queue_relogin.call_args.kwargs.get("force"))
        self.assertTrue(queue_relogin.call_args.kwargs.get("launch_after"))
        self.assertTrue(self.app.launch_queue.empty())

    def test_launch_after_an_egress_change_can_be_cancelled(self):
        account = self.add_account()
        account["status"] = "valid"
        account["valid_network"] = "egress-old"
        self.app.place_var.set("12345")
        with (
            mock.patch.object(self.app.egress, "current", return_value="egress-new"),
            mock.patch("ram_app.ui.messagebox.askyesnocancel", return_value=None),
        ):
            self.app.launch_accounts([account])
        self.assertTrue(self.app.launch_queue.empty())
        self.assertNotIn(account["id"], self.app.busy_stages)

    def test_status_bar_shows_the_network_code(self):
        with mock.patch.object(self.app.egress, "current", return_value="egress-code"):
            self.app.update_stats()
        self.assertIn("net egress-code", self.app.status_counts.cget("text"))

    def test_network_banner_opens_the_session_doctor(self):
        self.assertIn("<Button-1>", self.app.network_banner.bind())

    def test_copy_report_uses_the_clipboard(self):
        from ram_app.dialogs import SessionDoctorDialog

        account = self.add_account()
        account["status"] = "expired"
        dialog = SessionDoctorDialog(self.app)
        try:
            with mock.patch.object(self.app, "network_fingerprint", return_value="egress-x"):
                dialog.copy_report()
            self.assertIn("clipboard", dialog.result_var.get())
        finally:
            dialog.close()

    def test_toast_is_single_and_animation_can_be_disabled(self):
        self.app.settings["animations"] = False
        self.app.toast("First")
        first = self.app.toast_win
        self.app.toast("Second")
        second = self.app.toast_win
        self.assertIsNot(first, second)
        self.assertFalse(first.winfo_exists())
        self.assertTrue(second.winfo_exists())
        self.app._close_toast(second)
        self.assertIsNone(self.app.toast_win)


if __name__ == "__main__":
    unittest.main()
