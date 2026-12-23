// Unit tests for the pure helpers behind the animated UI.
// Run from the repository root:  node --test ram_app/webui/tests/
import test from "node:test";
import assert from "node:assert/strict";

import {
  capabilities, clockTime, counts, filterAccounts, formatMemory, formatUptime, initials,
  logLevelClass, nextTheme, relativeTime, slideDirection, sortAccounts,
  statusLabel,
} from "../js/state.js";

test("initials keeps names readable and never returns an empty badge", () => {
  assert.equal(initials("Main account"), "MA");
  assert.equal(initials("main_account"), "MA");
  assert.equal(initials("Zed"), "ZE");
  assert.equal(initials("  "), "?");
  assert.equal(initials(null), "?");
  assert.equal(initials("🙂"), "🙂");
});

test("statusLabel is honest about unchecked accounts", () => {
  assert.equal(statusLabel("valid"), "Valid");
  assert.equal(statusLabel("expired"), "Expired");
  assert.equal(statusLabel("unknown"), "Not checked");
  assert.equal(statusLabel("inconclusive"), "Not checked");
  assert.equal(statusLabel("something-new"), "Not checked");
});

test("counts splits accounts and counts open clients", () => {
  const accounts = [{ status: "valid" }, { status: "expired" }, { status: "unknown" }];
  assert.deepEqual(counts(accounts, [{}, {}]), {
    total: 3, valid: 1, expired: 1, unknown: 1, running: 2,
  });
  assert.deepEqual(counts([]), { total: 0, valid: 0, expired: 0, unknown: 0, running: 0 });
});

test("sortAccounts puts the rows that need attention first", () => {
  const sorted = sortAccounts([
    { label: "b-valid", status: "valid" },
    { label: "c-unknown", status: "unknown" },
    { label: "a-expired", status: "expired" },
    { label: "a-valid", status: "valid" },
  ]);
  assert.deepEqual(sorted.map((a) => a.label), ["a-expired", "c-unknown", "a-valid", "b-valid"]);
});

test("sortAccounts does not mutate its input", () => {
  const input = [{ label: "b", status: "valid" }, { label: "a", status: "expired" }];
  sortAccounts(input);
  assert.deepEqual(input.map((a) => a.label), ["b", "a"]);
});

test("filterAccounts matches label, username, description and status", () => {
  const accounts = [
    { label: "Main", username: "builder", description: "alt shop", status: "valid" },
    { label: "Second", username: "trader", description: "", status: "expired" },
  ];
  assert.equal(filterAccounts(accounts, "").length, 2);
  assert.deepEqual(filterAccounts(accounts, "BUILD").map((a) => a.label), ["Main"]);
  assert.deepEqual(filterAccounts(accounts, "shop").map((a) => a.label), ["Main"]);
  assert.deepEqual(filterAccounts(accounts, "expired").map((a) => a.label), ["Second"]);
  assert.deepEqual(filterAccounts(accounts, "nothing"), []);
});

test("relativeTime reads like a person wrote it", () => {
  const now = Date.parse("2026-12-22T12:00:00Z");
  assert.equal(relativeTime("", now), "never");
  assert.equal(relativeTime("not a date", now), "never");
  assert.equal(relativeTime("2026-12-22T11:59:30Z", now), "just now");
  assert.equal(relativeTime("2026-12-22T11:35:00Z", now), "25 min ago");
  assert.equal(relativeTime("2026-12-22T06:00:00Z", now), "6 h ago");
  assert.equal(relativeTime("2026-12-18T12:00:00Z", now), "4 d ago");
  // A clock that runs backwards must not print "-3 min ago".
  assert.equal(relativeTime("2026-12-22T12:05:00Z", now), "just now");
});

test("formatMemory stays in MB until it is worth saying GB", () => {
  assert.equal(formatMemory(0), "—");
  assert.equal(formatMemory(null), "—");
  assert.equal(formatMemory(512), "1 MB");
  assert.equal(formatMemory(2048), "2 MB");
  assert.equal(formatMemory(3 * 1024 * 1024), "3.0 GB");
});

test("formatUptime accepts the tasklist and ps shapes", () => {
  assert.equal(formatUptime(""), "—");
  assert.equal(formatUptime(null), "—");
  assert.equal(formatUptime("0:02:10"), "2m 10s");
  assert.equal(formatUptime("1:02:03"), "1h 2m");
  assert.equal(formatUptime("00:42"), "42s");
  assert.equal(formatUptime("45"), "45m 0s");
  assert.equal(formatUptime("garbage"), "garbage");
});

test("slideDirection animates forward and back, and nothing for a no-op", () => {
  assert.equal(slideDirection("accounts", "sessions"), "forward");
  assert.equal(slideDirection("activity", "accounts"), "back");
  assert.equal(slideDirection("accounts", "accounts"), "none");
  assert.equal(slideDirection("nope", "accounts"), "none");
  assert.equal(slideDirection("accounts", "nope"), "none");
});

test("nextTheme wraps around and survives an unknown theme", () => {
  const themes = ["midnight", "aurora", "light"];
  assert.equal(nextTheme(themes, "midnight"), "aurora");
  assert.equal(nextTheme(themes, "light"), "midnight");
  assert.equal(nextTheme(themes, "gone"), "midnight");
  assert.equal(nextTheme([], "midnight"), "midnight");
  assert.equal(nextTheme(null, "midnight"), "midnight");
});

test("logLevelClass never emits an unknown class name", () => {
  assert.equal(logLevelClass("error"), "error");
  assert.equal(logLevelClass("warning"), "warning");
  assert.equal(logLevelClass("success"), "success");
  assert.equal(logLevelClass("info"), "info");
  assert.equal(logLevelClass("weird"), "info");
  assert.equal(logLevelClass(null), "info");
});

test("clockTime prints HH:MM and a placeholder for junk", () => {
  assert.equal(clockTime("nonsense"), "--:--");
  assert.match(clockTime("2026-12-22T12:07:00Z"), /^\d{2}:\d{2}$/);
});

test("capabilities assume the full build unless a backend says otherwise", () => {
  // The Python bridge sends no `caps`, and must keep every button.
  assert.deepEqual(capabilities({}), { launch: true, relogin: true, endSession: true });
  assert.deepEqual(capabilities({ caps: {} }), { launch: true, relogin: true, endSession: true });
  // The Rust core says what it cannot do, and only that.
  const rust = capabilities({ caps: { launch: false, relogin: false, end_session: true } });
  assert.equal(rust.launch, false);
  assert.equal(rust.relogin, false);
  assert.equal(rust.endSession, true);
  // A missing or null state is a page that has not loaded yet: never crash.
  assert.equal(capabilities(null).launch, true);
  assert.equal(capabilities({ caps: null }).launch, true);
});
