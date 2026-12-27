# Tk teardown intentionally contains unexpected cleanup failures.
# ruff: noqa: BLE001
import base64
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
        self.config_patch.stop()
        _cleanup_temp_dir(self.temp)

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

    def test_login_dialog_fallback_opens_browser_after_wait(self):
        from ram_app.dialogs import WebLoginDialog
        dialog = object.__new__(WebLoginDialog)
        dialog.closed = False
        dialog.busy = True
        dialog.owns_browser = False
        dialog._route_open_fallback_job = "job-1"
        dialog.app = mock.Mock()
        dialog.exists = lambda: True
        dialog._refresh_route_status = lambda: None
        opened: list[bool] = []
        dialog._open_browser = lambda: opened.append(True)
        # Hết thời gian chờ validate: mở ngay bằng pool hiện có.
        dialog._open_browser_after_wait()
        self.assertEqual(opened, [True])
        self.assertFalse(dialog.busy)
        self.assertIsNone(dialog._route_open_fallback_job)
        # Discovery xong sau đó: không mở cửa sổ thứ hai.
        dialog.owns_browser = True
        dialog._open_after_route(True, "")
        self.assertEqual(opened, [True])

    def test_login_dialog_waits_for_bridge_and_restarts_proxyless_browser(self):
        from ram_app.dialogs import WebLoginDialog

        dialog = object.__new__(WebLoginDialog)
        dialog.closed = False
        dialog.busy = True
        dialog.owns_browser = False
        dialog._route_open_fallback_job = None
        dialog._discovery_poll_job = None
        dialog._browser_started_without_proxy = False
        browser = mock.Mock()
        browser.proxy_url = ""
        app = mock.Mock()
        app.browser = browser
        app.sg_route_needs_discovery.return_value = True
        dialog.app = app
        dialog.exists = lambda: True
        dialog._refresh_route_status = lambda: None
        opened: list[bool] = []
        dialog._open_browser = lambda: opened.append(True)
        # Chưa có bridge: fallback không mở cửa sổ đi thẳng, hẹn lại sau.
        dialog._open_browser_after_wait()
        self.assertEqual(opened, [])
        self.assertIsNotNone(dialog._route_open_fallback_job)
        # Bridge đã sẵn sàng: mới mở.
        browser.proxy_url = "http://127.0.0.1:18080"
        dialog._open_browser_after_wait()
        self.assertEqual(opened, [True])
        # Cửa sổ lỡ mở không proxy trước đó: route xong thì khởi động lại
        # helper một lần để nhận proxy qua env.
        dialog.owns_browser = True
        dialog._browser_started_without_proxy = True
        dialog._open_after_route(True, "")
        browser.cancel.assert_called_once()
        self.assertEqual(opened, [True, True])
        self.assertFalse(dialog._browser_started_without_proxy)

    def test_launch_never_writes_roblox_settings_files(self):
        # Regression (v1.3.2): launching must never apply performance file
        # settings — preset/FPS/volume writes happen only from the explicit
        # Apply buttons, never as a side effect of starting a client.
        self.assertFalse(hasattr(self.app, "_apply_performance_files"))

    def test_main_protection_unused_age_and_webhook_gating(self):
        # v1.3.3 (RoALT/ic3 ideas), kept in ONE Tk app session: Select visible
        # must never sweep the MAIN account into a bulk batch, marking a new
        # main is exclusive, unused-age math matches the yellow/red dots, and
        # the Discord webhook stays silent unless explicitly enabled with a
        # real discord.com URL. messagebox is patched so a failed save can
        # never modal-block the suite (same pattern as other save-path tests).
        from datetime import UTC, datetime

        from ram_app.account_row import unused_days

        with mock.patch("ram_app.ui.messagebox.showerror"):
            main = self.add_account("MainAcc")
            alt = self.add_account("AltAcc", COOKIE_NEW)  # distinct cookie: no duplicate prompt
            self.app.set_main_account(main, True)
            self.assertTrue(self.app._find_account(main["id"])["is_main"])
            self.assertNotIn(main["id"], self.app.selected_ids)
            self.app.toggle_select(alt["id"], False)  # added accounts start selected
            self.assertNotIn(alt["id"], self.app.selected_ids)
            self.app.select_visible()
            self.assertNotIn(main["id"], self.app.selected_ids)
            self.assertIn(alt["id"], self.app.selected_ids)
            # Manual toggle still works for the main account.
            self.app.toggle_select(main["id"], True)
            self.assertIn(main["id"], self.app.selected_ids)
            # Moving the main flag is exclusive.
            self.app.set_main_account(alt, True)
            self.assertFalse(self.app._find_account(main["id"])["is_main"])
            self.assertTrue(self.app._find_account(alt["id"])["is_main"])

        now = datetime(2026, 12, 24, tzinfo=UTC)
        old = {"last_launch": "2026-11-20T00:00:00+00:00", "last_check": "", "added_at": ""}
        self.assertEqual(unused_days(old, now), 34)
        fresh = {"last_launch": "", "last_check": "2026-12-24T00:00:00+00:00", "added_at": ""}
        self.assertEqual(unused_days(fresh, now), 0)
        self.assertIsNone(unused_days({}, now))

        # Webhook: silent while disabled, and never sends to non-Discord URLs.
        self.app.settings["webhook_enabled"] = False
        self.app.settings["webhook"] = "https://discord.com/api/webhooks/1/x"
        self.assertIsNone(self.app._notify_webhook("expired: someone"))
        self.app.settings["webhook_enabled"] = True
        self.app.settings["webhook"] = "https://example.com/hook"
        self.assertIsNone(self.app._notify_webhook("expired: someone"))
        self.app.settings["webhook_enabled"] = False

    def test_web_login_direct_override_opens_without_route(self):
        # v1.3.6: khi SG route dò quá lâu, người dùng chủ động bấm
        # "Open without SG route" -> hủy fallback/poll, mở thẳng một lần.
        from ram_app.dialogs import WebLoginDialog

        dialog = object.__new__(WebLoginDialog)
        dialog.closed = False
        dialog.busy = True
        dialog.owns_browser = False
        dialog._route_open_fallback_job = "job-1"
        dialog._discovery_poll_job = "job-2"
        app = mock.Mock()
        dialog.app = app
        dialog.exists = lambda: True
        opened: list[bool] = []
        dialog._open_browser = lambda: opened.append(True)
        dialog._open_without_route()
        self.assertEqual(opened, [True])
        self.assertIsNone(dialog._route_open_fallback_job)
        self.assertIsNone(dialog._discovery_poll_job)
        self.assertFalse(dialog.busy)

    def test_sg_partial_ready_builds_bridge_early(self):
        # v1.3.6: winner đầu tiên verify xong giữa chừng -> bridge dựng ngay
        # để cửa sổ login mở sớm, không chờ trọn vòng discovery.
        from ram_app.network_route import stop_route_bridge

        self.app.settings["sg_route_enabled"] = True
        self.app.settings["sg_route_mode"] = "auto"
        try:
            self.app._sg_partial_ready(["http://127.0.0.1:9"])
            self.assertTrue(
                (self.app.browser.proxy_url or "").startswith("http://127.0.0.1:"))
            first_url = self.app.browser.proxy_url
            self.app._sg_partial_ready(["http://127.0.0.1:9"])  # same pool: no-op
            self.assertEqual(self.app.browser.proxy_url, first_url)
        finally:
            stop_route_bridge()

    def test_sg_tick_backs_off_after_failed_discovery(self):
        self.app.settings["sg_route_enabled"] = True
        self.app.settings["sg_route_mode"] = "auto"
        self.app._sg_status = {"state": "error"}
        self.app._sg_last_attempt_at = time.time()
        with mock.patch.object(self.app, "ensure_sg_route_async") as ensure:
            self.app._sg_route_tick()
        ensure.assert_not_called()
        self.app._sg_last_attempt_at = time.time() - 301
        with mock.patch.object(self.app, "ensure_sg_route_async") as ensure:
            self.app._sg_route_tick()
        ensure.assert_called_once_with(force=True)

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

    def test_check_original_rejection_needs_repeat_before_expiring(self):
        from datetime import UTC, datetime, timedelta

        from ram_app.session_maintenance import record_expiry_probe

        account = self.add_account()
        self.app.save_account_from_dialog("relink", account, COOKIE_OLD, USER, "Account")
        self.app.busy_stages[account["id"]] = "checking"
        result = ValidationResult(
            "expired", 401, error="both rejected", rotated_cookie=COOKIE_NEW,
            rejected_cookies=(COOKIE_OLD, COOKIE_NEW),
        )
        self.app._on_check_result(account["id"], "Account", result)
        # One authoritative rejection is only a strike: status is preserved
        # and an independent recheck is scheduled. Nothing is saved.
        self.assertEqual(account["status"], "valid")
        self.assertIn("not confirmed expired", account["last_error"])
        self.assertIn(account["id"], self.app.expiry_suspects)
        self.assertEqual(self.app.crypto.decrypt(account["cookie_enc"]), COOKIE_OLD)
        # A second rejection in an independent window confirms expiry, still
        # without saving the rejected replacement.
        record_expiry_probe(
            self.app.crypto, account, COOKIE_OLD, False,
        )
        record_expiry_probe(
            self.app.crypto, account, COOKIE_OLD, True,
            now=datetime.now(UTC) - timedelta(minutes=10),
        )
        self.app._on_check_result(account["id"], "Account", result)
        self.assertEqual(account["status"], "expired")
        self.assertNotIn(account["id"], self.app.expiry_suspects)
        self.assertEqual(self.app.crypto.decrypt(account["cookie_enc"]), COOKIE_OLD)

    def test_check_rejection_from_other_network_keeps_status_without_strike(self):
        from ram_app.session_maintenance import read_cookie_metadata

        vpn_ctx = "vpnctx0000000000000001"
        home_ctx = "homectx000000000000002"
        account = self.add_account()
        self.app.save_account_from_dialog("relink", account, COOKIE_OLD, USER, "Account")
        # Cookie last validated on the VPN network.
        with mock.patch("ram_app.ui.network_context", return_value=vpn_ctx):
            self.assertEqual(
                self.app._apply_expiry_gate(account, COOKIE_OLD, False), "cleared")
        self.app.busy_stages[account["id"]] = "checking"
        result = ValidationResult(
            "expired", 401, error="User is not authenticated",
            rejected_cookies=(COOKIE_OLD,),
        )
        # VPN now off: the same rejection from the home network proves
        # nothing about the cookie — validity is partly IP-bound.
        with mock.patch("ram_app.ui.network_context", return_value=home_ctx):
            self.app._on_check_result(account["id"], "Account", result)
        self.assertEqual(account["status"], "valid")
        self.assertIn("network/IP changed", account["last_error"])
        self.assertIn(account["id"], self.app.expiry_suspects)
        metadata = read_cookie_metadata(self.app.crypto, account, COOKIE_OLD)
        self.assertEqual(metadata.get("net_ctx"), vpn_ctx)
        self.assertNotIn("expiry_strikes", metadata)
        self.assertTrue(metadata.get("net_probe_at"))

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

    def test_launch_rejection_first_strike_keeps_status_until_repeat(self):
        from datetime import UTC, datetime, timedelta

        from ram_app.session_maintenance import record_expiry_probe

        account = self.add_account()
        self.app.save_account_from_dialog("relink", account, COOKIE_OLD, USER, "Account")
        result = LaunchResult(
            False, account["id"], stage="refresh",
            error="refresh confirmation (HTTP 401): User is not authenticated — "
                  "the cookie expired or was signed out.",
            error_code="relogin_required", auth_error=True,
            rejected_cookies=(COOKIE_OLD,),
        )
        self.app.launch_ids.add(account["id"])
        self.app.busy_stages[account["id"]] = "launching"
        self.app._on_launch_result(account["id"], result)
        # The exact VPN-toggle failure from the field report: one launch chain
        # of 401s must not persist "expired".
        self.assertEqual(account["status"], "valid")
        self.assertIn("not confirmed expired", account["last_error"])
        self.assertIn(account["id"], self.app.expiry_suspects)
        self.assertEqual(self.app.crypto.decrypt(account["cookie_enc"]), COOKIE_OLD)
        record_expiry_probe(self.app.crypto, account, COOKIE_OLD, False)
        record_expiry_probe(
            self.app.crypto, account, COOKIE_OLD, True,
            now=datetime.now(UTC) - timedelta(minutes=10),
        )
        self.app.launch_ids.add(account["id"])
        self.app.busy_stages[account["id"]] = "launching"
        self.app._on_launch_result(account["id"], result)
        self.assertEqual(account["status"], "expired")
        self.assertNotIn(account["id"], self.app.expiry_suspects)

    def test_successful_launch_clears_expiry_strike(self):
        from ram_app.session_maintenance import record_expiry_probe

        account = self.add_account()
        self.app.save_account_from_dialog("relink", account, COOKIE_OLD, USER, "Account")
        self.assertEqual(
            record_expiry_probe(self.app.crypto, account, COOKIE_OLD, True), "suspect")
        self.app.expiry_suspects.add(account["id"])
        self.app.launch_ids.add(account["id"])
        self.app.busy_stages[account["id"]] = "launching"
        result = LaunchResult(
            True, account["id"], method="direct", pid=55,
            user=USER, cookie_validated=True,
        )
        self.app._on_launch_result(account["id"], result)
        self.assertEqual(account["status"], "valid")
        self.assertNotIn(account["id"], self.app.expiry_suspects)

    def test_maintenance_first_rejection_is_suspect_not_expired(self):
        from ram_app.session_maintenance import MaintenanceResult

        account = self.add_account()
        self.app.save_account_from_dialog("relink", account, COOKIE_OLD, USER, "Account")
        result = MaintenanceResult(
            "expired", cookie=COOKIE_OLD, error="identity rejected", auth_error=True,
        )
        outcome = self.app._apply_maintenance_result(
            account["id"], "Account", result, finish_busy=False,
        )
        self.assertEqual(account["status"], "valid")
        self.assertIn("not confirmed expired", account["last_error"])
        self.assertFalse(outcome["auth_error"])
        self.assertTrue(outcome["expiry_suspect"])
        self.assertIn(account["id"], self.app.expiry_suspects)

    def test_due_expiry_recheck_probes_and_clears_suspect(self):
        from datetime import UTC, datetime, timedelta

        from ram_app.session_maintenance import record_expiry_probe

        account = self.add_account()
        self.app.save_account_from_dialog("relink", account, COOKIE_OLD, USER, "Account")
        record_expiry_probe(
            self.app.crypto, account, COOKIE_OLD, True,
            now=datetime.now(UTC) - timedelta(minutes=10),
        )
        self.app.expiry_suspects.add(account["id"])
        valid = ValidationResult("valid", 200, USER, validated_cookie=COOKIE_OLD)
        with mock.patch("ram_app.ui.validate_latest_cookie", return_value=valid):
            self.app._queue_expiry_rechecks()
            self.assertTrue(self.pump_until(lambda: self.app.expiry_thread is None))
        self.assertEqual(account["status"], "valid")
        self.assertNotIn(account["id"], self.app.expiry_suspects)

    def _settle_avatar(self, account):
        self.assertTrue(self.pump_until(
            lambda: account["id"] not in self.app.avatar_loading))
        self.app.avatar_images.pop(account["id"], None)
        self.app.avatar_images_big.pop(account["id"], None)
        self.app.avatar_retry_after.pop(account["id"], None)
        cache = self.app.avatar_dir / f"{USER['id']}.png"
        cache.unlink(missing_ok=True)
        return cache

    def test_avatar_failure_backs_off_instead_of_retrying_every_refresh(self):
        account = self.add_account()
        self.app.save_account_from_dialog("relink", account, COOKIE_OLD, USER, "Account")
        self._settle_avatar(account)
        calls = []

        def fake_url(_uid):
            calls.append(1)

        with mock.patch.object(self.app.api, "get_avatar_url", side_effect=fake_url):
            self.app.load_avatar(account)
            self.assertTrue(self.pump_until(
                lambda: account["id"] not in self.app.avatar_loading))
            self.assertEqual(len(calls), 1)
            self.assertIn(account["id"], self.app.avatar_retry_after)
            # Row refreshes inside the backoff window must not re-download.
            self.app.load_avatar(account)
            self.app.update_account_rows()
            self.assertEqual(len(calls), 1)

    def test_avatar_cache_produces_row_and_details_sizes(self):
        from PIL import Image

        account = self.add_account()
        self.app.save_account_from_dialog("relink", account, COOKIE_OLD, USER, "Account")
        cache = self._settle_avatar(account)
        Image.new("RGBA", (150, 150), (10, 20, 30, 255)).save(cache)
        self.app.load_avatar(account)
        row_photo = self.app.avatar_photo(account)
        big_photo = self.app.avatar_photo_big(account)
        self.assertIsNotNone(row_photo)
        self.assertIsNotNone(big_photo)
        self.assertEqual((row_photo.width(), row_photo.height()), (48, 48))
        self.assertEqual((big_photo.width(), big_photo.height()), (132, 132))
        self.assertNotIn(account["id"], self.app.avatar_retry_after)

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

    def test_manual_refresh_identity_401_needs_repeat_before_expiring(self):
        from datetime import UTC, datetime, timedelta

        from ram_app.session_maintenance import record_expiry_probe

        account = self.add_account()
        account["status"] = "valid"
        self.app.busy_stages[account["id"]] = "refreshing"
        refreshed = ApiResult(False, status=401, error="refresh rejected", auth_rejected=True)
        validation = ValidationResult("expired", 401, error="identity rejected")
        with mock.patch("ram_app.ui.messagebox.showerror"):
            self.app._on_refresh_account_result(account["id"], refreshed, validation)
        # First strike only: last-known status preserved, recheck scheduled.
        self.assertEqual(account["status"], "valid")
        self.assertIn("not confirmed expired", account["last_error"])
        self.assertIn(account["id"], self.app.expiry_suspects)
        record_expiry_probe(
            self.app.crypto, account, COOKIE_OLD, False,
        )
        record_expiry_probe(
            self.app.crypto, account, COOKIE_OLD, True,
            now=datetime.now(UTC) - timedelta(minutes=10),
        )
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


    def test_risky_settings_warn_and_safe_configuration_applies(self):
        from ram_app.dialogs import SettingsDialog

        self.app.settings.update({
            "multi_instance": True,
            "anti_afk_enabled": True,
            "input_mirror_enabled": True,
            "apply_773_fix": True,
            "cpu_priority": "above_normal",
            "sg_route_enabled": True,
            "sg_route_mode": "custom",
            "sg_proxy_url": "socks5://203.0.113.9:1080",
        })
        self.app._warn_risky_settings()
        logged = "\n".join(message for _stamp, _level, message in self.app.logs)
        self.assertIn("multi-instance is ON", logged)
        self.assertIn("anti-AFK automation is ON", logged)
        self.assertIn("input mirroring is ON", logged)
        self.assertIn("773 fix is ON", logged)
        self.assertIn("CPU priority is raised", logged)
        self.assertIn("custom proxy exit", logged)
        self.assertIn("Apply safe settings", logged)

        dialog = SettingsDialog(self.app)
        self.assertTrue(dialog.multi_var.get())
        self.assertTrue(dialog.fix773_var.get())
        with mock.patch.object(self.app, "apply_settings"):
            dialog._apply_safe_settings()
        self.assertFalse(self.app.settings["multi_instance"])
        self.assertFalse(self.app.settings["anti_afk_enabled"])
        self.assertFalse(self.app.settings["input_mirror_enabled"])
        self.assertFalse(self.app.settings["apply_773_fix"])
        self.assertEqual(self.app.settings["cpu_priority"], "normal")
        self.assertTrue(self.app.settings["sg_route_enabled"])
        self.assertEqual(
            self.app.settings["sg_proxy_url"], "socks5://203.0.113.9:1080")
        self.assertFalse(dialog.multi_var.get())
        self.assertFalse(dialog.fix773_var.get())
        dialog.destroy()


    def test_custom_sg_failure_poll_warns_about_proxy_without_credentials(self):
        self.app.settings.update({
            "sg_route_enabled": True,
            "sg_route_mode": "custom",
            "sg_proxy_url": "socks5://alice:s3cret@203.0.113.9:1080",
        })
        self.app._signal_bridge_failure()
        with mock.patch.object(
                self.app, "_begin_sg_custom_fallback", return_value=True) as begin:
            self.app._poll_bridge_failure()
        begin.assert_called_once()
        logged = "\n".join(message for _stamp, _level, message in self.app.logs)
        self.assertIn("keeps dropping tunnels", logged)
        self.assertIn("203.0.113.9", logged)
        self.assertNotIn("s3cret", logged)
        self.assertIn("alice:***@", logged)


    def test_custom_sg_fallback_begins_once_and_settings_restore_custom(self):
        from ram_app import network_route as nr

        self.app.settings.update({
            "sg_route_enabled": True,
            "sg_route_mode": "custom",
            "sg_proxy_url": "socks5://203.0.113.9:1080",
        })
        started = threading.Event()

        def _fake_worker(force=False):
            started.set()

        with mock.patch.object(
                self.app, "_sg_discovery_worker", side_effect=_fake_worker) as worker:
            self.app._signal_bridge_failure()
            self.app._poll_bridge_failure()
            self.assertTrue(started.wait(5))
            self.assertTrue(self.app._sg_fallback_active)
            self.assertEqual(worker.call_count, 1)
            # Đang fallback: tín hiệu hỏng tiếp theo không mở thêm vòng dò.
            self.app._signal_bridge_failure()
            self.app._poll_bridge_failure()
            self.assertEqual(worker.call_count, 1)
        try:
            # Lưu cài đặt = kết thúc fallback, bridge quay về custom thuần.
            self.app._apply_network_route()
            self.assertFalse(self.app._sg_fallback_active)
            bridge = nr._bridge
            self.assertIsNotNone(bridge)
            self.assertEqual(
                bridge.upstream_urls,
                (nr.clean_proxy_url("socks5://203.0.113.9:1080"),),
            )
        finally:
            nr.stop_route_bridge()


    def test_web_login_loading_with_bridge_failures_begins_custom_fallback(self):
        # v1.4.3: trang đang tải mà bridge hỏng liên tiếp (fail_streak>=1)
        # -> dialog khởi động fallback ngay, không chờ watchdog hết lượt.
        from ram_app.dialogs import WebLoginDialog

        dialog = object.__new__(WebLoginDialog)
        dialog.owns_browser = True
        dialog.busy = False
        dialog._sg_stalled_refreshed = False

        class _Var:
            def __init__(self):
                self.value = ""

            def get(self):
                return self.value

            def set(self, value):
                self.value = value

        dialog.route_var = _Var()
        dialog.route_label = mock.Mock()
        dialog.colors = {"muted": "#888888", "amber": "#cc8800"}
        dialog.tr = lambda text, **values: (
            text.format(**values) if values else text)
        dialog._with_route_spinner = lambda text: text
        app = mock.Mock()
        app.webview_page_state.return_value = "loading"
        app.sg_route_status.return_value = {
            "enabled": True, "mode": "custom", "fallback": False,
            "state": "ready", "proxy_url": "", "fail_streak": 2,
        }
        dialog.app = app
        dialog._refresh_route_status()
        app._begin_sg_custom_fallback.assert_called_once_with()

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
        from datetime import UTC, datetime, timedelta

        from ram_app.session_maintenance import (
            MaintenanceResult,
            read_cookie_metadata,
            write_cookie_metadata,
        )
        account = self.add_account()
        # Deterministically due: first-ever maintenance is spread across a
        # 6h window per account id, so an old maintained_at is required.
        write_cookie_metadata(
            self.app.crypto, account, COOKIE_OLD,
            maintained_at=(datetime.now(UTC) - timedelta(days=8)).isoformat(),
        )
        account["last_check"] = ""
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

    def test_launch_maintenance_unknown_proceeds_without_expired_label(self):
        from datetime import UTC, datetime, timedelta

        from ram_app.session_maintenance import MaintenanceResult, write_cookie_metadata

        account = self.add_account()
        account["status"] = "valid"
        account["last_check"] = ""
        write_cookie_metadata(
            self.app.crypto, account, COOKIE_OLD,
            maintained_at=(datetime.now(UTC) - timedelta(days=8)).isoformat(),
        )
        self.app.settings["session_maintenance"] = True
        self.app.place_var.set("12345")
        unknown = MaintenanceResult(
            "unknown", cookie=COOKIE_OLD, error="maintenance timeout",
        )
        launched = []

        def fake_launch(request, _api, _launcher, **_kwargs):
            launched.append(request.cookie)
            return LaunchResult(
                True, request.account_id, method="direct", pid=777,
                user=USER, cookie_validated=True,
            )

        with (
            mock.patch("ram_app.ui.maintain_session", return_value=unknown),
            mock.patch("ram_app.ui.perform_launch", side_effect=fake_launch),
        ):
            self.app.launch_accounts([account])
            self.assertTrue(self.pump_until(
                lambda: not self.app.launch_ids and self.app.launch_thread is None,
            ))
        # Inconclusive (network) maintenance must not block a launch whose
        # stored session may be perfectly fine; only an authoritative,
        # repeated rejection (expiry gate) stops it. No false "expired".
        self.assertEqual(launched, [COOKIE_OLD])
        self.assertEqual(account["status"], "valid")
        self.assertEqual(account["last_error"], "")
        self.assertEqual(self.app.crypto.decrypt(account["cookie_enc"]), COOKIE_OLD)

    def test_launch_skips_maintenance_when_recently_validated(self):
        from ram_app.core import utc_now_iso
        account = self.add_account()
        account["status"] = "valid"
        account["last_check"] = utc_now_iso()
        self.app.settings["session_maintenance"] = True
        self.app.place_var.set("12345")
        self.assertTrue(self.app._recently_validated(account))
        with (
            mock.patch("ram_app.ui.maintain_session") as maintain,
            mock.patch("ram_app.ui.perform_launch", return_value=LaunchResult(
                True, account["id"], method="direct", pid=10,
                user=USER, cookie_validated=True)) as launch,
        ):
            self.app.launch_accounts([account])
            self.assertTrue(self.pump_until(lambda: not self.app.launch_ids))
        maintain.assert_not_called()
        launch.assert_called_once()
        account["last_check"] = "2000-01-01T00:00:00+00:00"
        self.assertFalse(self.app._recently_validated(account))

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
        # Deterministically due despite the first-ever spread window.
        from datetime import UTC, datetime, timedelta
        write_cookie_metadata(
            self.app.crypto, due, COOKIE_OLD,
            maintained_at=(datetime.now(UTC) - timedelta(days=8)).isoformat(),
        )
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
            # The worker spaces accounts with jittered waits (2-5s), so the
            # default 4s pump window is not always enough on a slow runner.
            self.assertTrue(self.pump_until(
                lambda: self.app.maintenance_thread is None and not self.app.busy_stages,
                timeout=15,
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
