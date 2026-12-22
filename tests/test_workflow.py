from __future__ import annotations

import unittest

from ram_app import workflow as wf
from ram_app.core import LaunchResult


def account(account_id="1", status="expired", **extra):
    row = {"id": account_id, "status": status}
    row.update(extra)
    return row


class PlanReloginTests(unittest.TestCase):
    def test_pending_work_stays_first_and_duplicates_are_dropped(self):
        plan = wf.plan_relogin(["b", "a", "b"], queued=["c"])
        self.assertEqual(plan, ["c", "b", "a"])

    def test_busy_accounts_are_not_queued(self):
        self.assertEqual(wf.plan_relogin(["a", "b"], busy={"b"}), ["a"])

    def test_empty_input(self):
        self.assertEqual(wf.plan_relogin([]), [])


class SkipReasonTests(unittest.TestCase):
    def test_missing_account(self):
        self.assertEqual(wf.relogin_skip_reason(None), "account is gone")

    def test_already_valid_is_skipped(self):
        self.assertIn("valid", wf.relogin_skip_reason(account(status="valid")))

    def test_busy_account_is_skipped(self):
        self.assertIn("another operation", wf.relogin_skip_reason(account(), busy={"1"}))

    def test_expired_idle_account_is_opened(self):
        self.assertEqual(wf.relogin_skip_reason(account()), "")

    def test_unknown_account_is_opened(self):
        self.assertEqual(wf.relogin_skip_reason(account(status="unknown")), "")


class ForcedReopenTests(unittest.TestCase):
    """A session can say valid while it was verified on another network."""

    def test_valid_rows_are_skipped_by_default(self):
        self.assertNotEqual(wf.relogin_skip_reason(account(status="valid")), "")

    def test_forced_rows_are_opened_even_when_valid(self):
        self.assertEqual(wf.relogin_skip_reason(account(status="valid"), force=True), "")

    def test_forced_row_still_respects_busy(self):
        self.assertIn(
            "another operation",
            wf.relogin_skip_reason(account(status="valid"), busy={"1"}, force=True),
        )

    def test_queue_opens_a_forced_valid_account(self):
        queue = wf.ReloginQueue()
        queue.enqueue(["a"], force=["a"])
        self.assertEqual(queue.take_next(lambda _id: account(_id, status="valid")), "a")

    def test_queue_still_skips_an_unforced_valid_account(self):
        queue = wf.ReloginQueue()
        queue.enqueue(["a"])
        accounts = {"a": account("a", status="valid")}
        self.assertIsNone(queue.take_next(accounts.get))
        self.assertEqual(queue.outcomes["a"], wf.OUTCOME_SKIPPED)


class OutcomeTests(unittest.TestCase):
    def test_outcome_from_state(self):
        self.assertEqual(wf.relogin_outcome(account(status="valid")), wf.OUTCOME_SIGNED_IN)
        self.assertEqual(wf.relogin_outcome(account()), wf.OUTCOME_OPEN)
        self.assertEqual(wf.relogin_outcome(None), wf.OUTCOME_OPEN)

    def test_summary_counts(self):
        summary = wf.summarize_relogin(4, {
            "1": wf.OUTCOME_SIGNED_IN,
            "2": wf.OUTCOME_OPEN,
            "3": wf.OUTCOME_SKIPPED,
            "4": wf.OUTCOME_SIGNED_IN,
        })
        self.assertEqual(summary["total"], 4)
        self.assertEqual(summary["signed_in"], 2)
        self.assertEqual(summary["open"], 1)
        self.assertEqual(summary["skipped"], 1)
        self.assertEqual(summary["finished"], 4)


class ReloginQueueTests(unittest.TestCase):
    def test_queue_skips_valid_and_missing_accounts_without_opening(self):
        queue = wf.ReloginQueue()
        self.assertEqual(queue.enqueue(["gone", "valid", "expired"]), 3)
        accounts = {
            "valid": account("valid", status="valid"),
            "expired": account("expired"),
        }
        self.assertEqual(queue.take_next(accounts.get), "expired")
        self.assertEqual(queue.outcomes["gone"], wf.OUTCOME_SKIPPED)
        self.assertEqual(queue.outcomes["valid"], wf.OUTCOME_SKIPPED)

    def test_finish_and_summary(self):
        queue = wf.ReloginQueue()
        queue.enqueue(["a", "b"])
        self.assertEqual(queue.take_next(lambda _id: account(_id)), "a")
        self.assertEqual(queue.finish_current(account("a", status="valid")),
                         wf.OUTCOME_SIGNED_IN)
        self.assertEqual(queue.take_next(lambda _id: account(_id)), "b")
        self.assertEqual(queue.finish_current(account("b")), wf.OUTCOME_OPEN)
        self.assertIsNone(queue.take_next(lambda _id: account(_id)))
        summary = queue.summary()
        self.assertEqual((summary["signed_in"], summary["open"], summary["total"]),
                         (1, 1, 2))
        self.assertTrue(queue.done())

    def test_enqueue_keeps_pending_work_and_counts_new_rows_only(self):
        queue = wf.ReloginQueue()
        queue.enqueue(["a", "b"])
        queue.take_next(lambda _id: account(_id))
        self.assertEqual(queue.enqueue(["b", "c"]), 1)
        self.assertEqual(queue.queue, ["b", "c"])
        self.assertEqual(queue.total, 3)

    def test_finish_without_current_is_a_noop(self):
        queue = wf.ReloginQueue()
        self.assertEqual(queue.finish_current(account()), "")


def result(**overrides):
    values = {"ok": False, "account_id": "1", "stage": "ticket", "error": "boom"}
    values.update(overrides)
    return LaunchResult(**values)


class LaunchRetryTests(unittest.TestCase):
    def test_transient_ticket_failure_is_retried_once(self):
        delay = wf.launch_retry_delay(result(error_code="ticket_failed", http_status=503), 1)
        self.assertEqual(delay, 2.0)

    def test_network_level_failure_is_retried(self):
        delay = wf.launch_retry_delay(result(error_code="ticket_failed", http_status=0), 1)
        self.assertIsNotNone(delay)

    def test_worker_error_is_retried(self):
        delay = wf.launch_retry_delay(result(error_code="worker_error", http_status=0), 1)
        self.assertIsNotNone(delay)

    def test_second_attempt_is_the_last(self):
        failure = result(error_code="ticket_failed", http_status=503)
        self.assertIsNone(wf.launch_retry_delay(failure, 2))
        self.assertIsNone(wf.launch_retry_delay(failure, 3))

    def test_auth_rejection_is_never_retried(self):
        failure = result(error_code="ticket_failed", http_status=401, auth_error=True)
        self.assertIsNone(wf.launch_retry_delay(failure, 1))

    def test_rejected_cookie_is_never_retried(self):
        failure = result(error_code="ticket_failed", http_status=503,
                         rejected_cookies=("abc",))
        self.assertIsNone(wf.launch_retry_delay(failure, 1))

    def test_rotated_cookie_is_not_retried_blind(self):
        failure = result(error_code="ticket_failed", http_status=503,
                         cookie_update="new-cookie")
        self.assertIsNone(wf.launch_retry_delay(failure, 1))

    def test_rate_limit_and_client_errors_are_not_retried(self):
        for status in (429, 400, 403, 404):
            failure = result(error_code="ticket_failed", http_status=status)
            self.assertIsNone(wf.launch_retry_delay(failure, 1), status)

    def test_non_retryable_codes(self):
        for code in ("relogin_required", "launch_failed", "multi_instance_blocked",
                     "refresh_failed", "maintenance_failed", ""):
            failure = result(error_code=code, http_status=503)
            self.assertIsNone(wf.launch_retry_delay(failure, 1), code)

    def test_success_is_not_retried(self):
        self.assertIsNone(wf.launch_retry_delay(result(ok=True), 1))

    def test_delay_grows_with_the_attempt(self):
        failure = result(error_code="ticket_failed", http_status=503)
        self.assertLess(wf.launch_retry_delay(failure, 1),
                        wf.launch_retry_delay(failure, 2, max_attempts=3))


class LaunchSummaryTests(unittest.TestCase):
    def test_counts(self):
        summary = wf.launch_summary([
            account("1", status="valid"),
            account("2", status="expired"),
            account("3", status="unknown"),
            account("4", status="expired"),
        ])
        self.assertEqual(summary["total"], 4)
        self.assertEqual(summary["ready"], 2)
        self.assertEqual(summary["expired"], 2)
        self.assertEqual(summary["unchecked"], 1)

    def test_empty(self):
        self.assertEqual(wf.launch_summary([])["total"], 0)


if __name__ == "__main__":
    unittest.main()
