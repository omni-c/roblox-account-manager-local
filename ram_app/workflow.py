"""Smart re-login queue and launch policy — pure logic, no Tk and no network.

Two workflows were previously handled inline in ``ram_app/ui.py``:

* signing several expired accounts in again, one isolated Web login at a time;
* launching a queue of accounts and dealing with failures.

Both hid decisions inside Tk callbacks, which made them impossible to test and
easy to get subtly wrong (a queue that stalls, an account that silently drops
out, a launch retried forever). This module keeps the decision tables pure so
they can be unit-tested, and the UI only performs the resulting action.
"""
from __future__ import annotations

from dataclasses import dataclass, field

# Outcomes recorded per queued account.
OUTCOME_SIGNED_IN = "signed_in"
OUTCOME_OPEN = "open"          # window closed, the session is still not valid
OUTCOME_SKIPPED = "skipped"    # nothing was opened (already valid, busy, gone)

# Jumping from "expired" straight to a ticket attempt never works, so the queue
# is expected to produce at least one of these per account.
MAX_RELOGIN_ATTEMPTS = 2

# Failure codes worth one automatic retry. Roblox session/credential rejections
# are never retried: a second identical request cannot fix an ended session and
# only spends the user's rate limit.
RETRYABLE_CODES = frozenset({"worker_error", "ticket_failed"})
RETRYABLE_HTTP = frozenset({0, 500, 502, 503, 504})


def relogin_skip_reason(account: dict | None, busy=(), force: bool = False) -> str:
    """Why an account does not need a login window right now ('' = open it).

    ``force`` is for the egress case: a session can still say ``valid`` while it
    was verified on a *different* network, which is exactly when Roblox has
    probably already ended it. Skipping such a row would hide the only fix.
    """
    if account is None:
        return "account is gone"
    if account.get("status") == "valid" and not force:
        return "session is already valid"
    if account.get("id") in busy:
        return "another operation is using this account"
    return ""


def plan_relogin(ids, *, queued=(), busy=()) -> list[str]:
    """Order a queue: keep pending work first, drop duplicates and busy rows."""
    ordered: list[str] = []
    for account_id in list(queued) + list(ids):
        if account_id in ordered or account_id in busy:
            continue
        ordered.append(account_id)
    return ordered


def relogin_outcome(account: dict | None) -> str:
    """Classify a closed login window by the session state it left behind."""
    if account is not None and account.get("status") == "valid":
        return OUTCOME_SIGNED_IN
    return OUTCOME_OPEN


def summarize_relogin(total: int, outcomes: dict[str, str]) -> dict:
    """Counts for the end-of-queue report."""
    signed_in = sum(1 for value in outcomes.values() if value == OUTCOME_SIGNED_IN)
    skipped = sum(1 for value in outcomes.values() if value == OUTCOME_SKIPPED)
    still_open = sum(1 for value in outcomes.values() if value == OUTCOME_OPEN)
    return {
        "total": total,
        "signed_in": signed_in,
        "open": still_open,
        "skipped": skipped,
        "finished": signed_in + still_open + skipped,
    }


@dataclass
class ReloginQueue:
    """Book-keeping for "Re-login all expired" without touching Tk.

    The UI owns the dialog; this object owns the order, the skip decisions and
    the per-account outcome so the Activity report is accurate.
    """

    queue: list[str] = field(default_factory=list)
    outcomes: dict[str, str] = field(default_factory=dict)
    current: str | None = None
    total: int = 0
    force: set[str] = field(default_factory=set)

    def enqueue(self, ids, force=()) -> int:
        before = len(self.queue)
        self.queue = plan_relogin(ids, queued=self.queue)
        self.force.update(force)
        added = len(self.queue) - before
        self.total += max(0, added)
        return added

    def take_next(self, account_lookup, busy=()) -> str | None:
        """Pop the next account that actually needs a window (``None`` = done)."""
        while self.queue:
            account_id = self.queue.pop(0)
            account = account_lookup(account_id)
            reason = relogin_skip_reason(account, busy, force=account_id in self.force)
            if reason:
                self.outcomes.setdefault(account_id, OUTCOME_SKIPPED)
                continue
            self.current = account_id
            return account_id
        self.current = None
        return None

    def finish_current(self, account: dict | None) -> str:
        account_id, self.current = self.current, None
        if account_id is None:
            return ""
        outcome = relogin_outcome(account)
        self.outcomes[account_id] = outcome
        return outcome

    def done(self) -> bool:
        return not self.queue and self.current is None

    def summary(self) -> dict:
        return summarize_relogin(self.total, self.outcomes)


def launch_retry_delay(result, attempt: int, *, max_attempts: int = 2,
                       base_delay: float = 2.0) -> float | None:
    """Seconds to wait before retrying a transient launch failure, else ``None``.

    ``attempt`` is 1 for the first try. Auth rejections, ambiguous cookies and
    rotated-but-unvalidated credentials all return ``None``: repeating those
    would risk the session the user still has.
    """
    if attempt >= max_attempts:
        return None
    if getattr(result, "ok", False) or getattr(result, "auth_error", False):
        return None
    if getattr(result, "cookie_update", None):
        return None
    if getattr(result, "rejected_cookies", ()):
        return None
    code = getattr(result, "error_code", "") or ""
    if code not in RETRYABLE_CODES:
        return None
    status = getattr(result, "http_status", 0) or 0
    if code == "ticket_failed" and status not in RETRYABLE_HTTP:
        return None
    return max(0.0, base_delay * attempt)


def launch_summary(accounts) -> dict:
    """What a launch click will actually do, before anything is queued."""
    rows = list(accounts)
    expired = [a for a in rows if a.get("status") == "expired"]
    unchecked = [a for a in rows if a.get("status") not in {"expired", "valid"}]
    return {
        "total": len(rows),
        "ready": len(rows) - len(expired),
        "expired": len(expired),
        "unchecked": len(unchecked),
    }
