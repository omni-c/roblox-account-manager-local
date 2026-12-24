# Verification — Roblox Account Manager v1.2.1

This document describes what has been checked for the **1.2.1** release, what the
tests actually exercise, and what remains unproven. It is not a certification of
any binary and it does not claim that a specific "session expired" report was
caused by, or fixed by, this code.

## What is verified automatically

CI (`.github/workflows/ci.yml`, `windows-latest`, Python 3.12 x64) runs:

```bat
python -m compileall -q main.py web_login_helper.py ram_app tests
python -m ruff check .
python main.py --version        :: must equal ram_app.core.VERSION
node --test ram_app/webui/tests/state.test.mjs
python -m unittest discover -s tests
```

plus a secret-pattern scan over the tracked text files. The Tk tests run on a
real Windows desktop session, not under a stub.

The release workflow (`.github/workflows/release.yml`) re-runs the same gates,
builds the onefile EXE, compares the built binary's `--version` with
`ram_app.core.VERSION`, and publishes:

| Asset | Purpose |
| --- | --- |
| `RobloxAccountManager.exe` | onefile Windows build |
| `RAM-1.1.0-windows-x64.exe.sha256` | hash sidecar for that EXE |
| `RAM-1.1.0-windows-x64.zip` | EXE + sidecar in one archive |
| `RAM-1.1.0-source.zip` | the matching source tree |

## Coverage highlights

| Area | What the tests pin down |
| --- | --- |
| Cookie parsing | Duplicate `Set-Cookie`, `Domain`/`Path` ambiguity, duplicate security attributes, malformed expiry and combined credentials are **inconclusive**, never first/last-wins. |
| Validation | `/v2` identity flow, `/v1` semantics, 401/9002 classification, bounded read-only re-checks, CSRF/429/5xx left `unknown`. |
| Storage | DPAPI round-trip, protected backups, legacy migration, read-only mode when a valid main file cannot be protected, unknown-field round-trip. |
| Launch | Protocol and direct argv construction, ticket validation, retry only for transient failures, expired-mid-launch recovery, generation guards against stale callbacks. |
| Egress | Fingerprint stability, tracker persistence, maintenance pause on change, pre-launch guard branches. |
| Sessions page | `tasklist` CSV and `ps` parsing, quoted `"812,345 K"` memory, `RobloxStudioBeta` excluded, `last_pid` matching, `kill_command` per platform, `terminate` reporting, card reuse when the PID set is unchanged, confirmation before ending, `last_pid` cleared only after a successful end. |
| Window | Compact geometry (980×620 default, 780×500 minimum) and dialog sizes, so the app cannot open larger than the screen it sits on. |
| UI | Accounts toolbar and page wiring, sessions page, dialogs, pill Button-API subset and caps labels, theme cycling (including the retired-theme fallback), `localize_tree`, and a callback-error recorder that fails the suite if any Tk callback raises during a rebuild or a page switch. |
| i18n | Every catalog covers the same core labels, placeholders always render, unknown strings are never invented, draft input survives a language switch. |

The **callback-error recorder** exists because a Tk exception inside a binding is
otherwise only reported through `report_callback_exception`, which the real app
turns into an "Interface error" dialog: a build once passed the suite while
throwing on every card repaint.

## Measured release evidence (2026-12-22)

| Item | Value |
| --- | --- |
| Version | `1.2.1` (`ram_app.core.VERSION`, CI gate, `build_exe.bat`) |
| Source commit | `53410f8` (tag `v1.2.1`) |
| CI run (push) | [51325540361](https://github.com/omni-c/roblox-account-manager-local/actions/runs/51325540361) — success (compile, Ruff, version gate, Web UI unit tests, complete suite, secret scan) |
| CI run (last push, 1000×640 window) | [51326471475](https://github.com/omni-c/roblox-account-manager-local/actions/runs/51326471475) — success |
| CI run (tag) | [51326756952](https://github.com/omni-c/roblox-account-manager-local/actions/runs/51326756952) — success |
| Release run | [51326756952](https://github.com/omni-c/roblox-account-manager-local/actions/runs/51326756952) — success, tag `v1.2.1`, published as Latest |
| `RobloxAccountManager.exe` | 22,480,235 B |
| `RAM-1.2.1-windows-x64.zip` | 22,248,984 B |
| `RAM-1.2.1-windows-x64.exe.sha256` | 92 B |
| `RAM-1.2.1-source.zip` | 362,004 B |
| Local suite, 1.2.1 (Linux, no Tk display) | 304 passed, 101 skipped, 78 subtests |
| JavaScript unit tests (`node --test`, Node 22) | 13 passed |
| jsdom click-through (`tools/smoke_webui.mjs`) | 45/45 checks, no runtime errors |
| CI suite (Windows, real Tk) | the complete suite, every Tk test included; the count is printed in the CI log |

### Previous release: v1.2.0 (withdrawn)

The `v1.2.0` tag and release were deleted: the animated window opened with a broken
layout (a duplicated `.row` rule, pages left in flow behind `visibility: hidden`, and
`hidden` losing to `display`). Its numbers are not quoted because that build is no
longer downloadable; `v1.2.1` is the same code with those three fixes.

### Previous release: v1.1.0

| Item | Value |
| --- | --- |
| Source commit | `aed1b96` (tag `v1.1.0`) |
| CI run (push) | [51248291694](https://github.com/omni-c/roblox-account-manager-local/actions/runs/51248291694) — success (compile, Ruff, version gate, complete suite, secret scan) |
| CI run (tag) | [51248590322](https://github.com/omni-c/roblox-account-manager-local/actions/runs/51248590322) — success |
| Release run | [51248590320](https://github.com/omni-c/roblox-account-manager-local/actions/runs/51248590320) — success, tag `v1.1.0` |
| `RobloxAccountManager.exe` | 22,433,986 B |
| `RAM-1.1.0-windows-x64.zip` | 22,199,331 B |
| `RAM-1.1.0-windows-x64.exe.sha256` | 92 B |
| `RAM-1.1.0-source.zip` | 301,639 B |
| Local suite (Linux, no Tk display) | 252 passed, 101 skipped (Tk tests skip without a display) |

### Previous release: v1.0.0

| Item | Value |
| --- | --- |
| Source commit | `a4fd913` |
| CI run (push) | [51220507860](https://github.com/omni-c/roblox-account-manager-local/actions/runs/51220507860) — success |
| CI run (tag) | [51220786454](https://github.com/omni-c/roblox-account-manager-local/actions/runs/51220786454) — success |
| Release run | [51220786476](https://github.com/omni-c/roblox-account-manager-local/actions/runs/51220786476) — success, tag `v1.0.0` |
| `RobloxAccountManager.exe` | 22,432,277 B |
| `RAM-1.0.0-windows-x64.zip` | 22,196,298 B |
| `RAM-1.0.0-windows-x64.exe.sha256` | 92 B |
| `RAM-1.0.0-source.zip` | 299,753 B |

The sidecar hash cannot be read back from the sandbox that produced these notes
(`release-assets.githubusercontent.com` returns `EOF`), so it is not quoted here:
verify a downloaded EXE against the `.sha256` from the same release with
`Get-FileHash .\RobloxAccountManager.exe -Algorithm SHA256`.

## Not verified here

- No live Roblox request: CI never contacts `auth.roblox.com`, `users.roblox.com`
  or a game server. Whether Roblox accepts a given cookie, and whether a `401`
  came from an egress change, is outside these tests.
- No DPAPI, WebView2 or .NET round-trip on a real user profile; the tests use
  fakes for those boundaries.
- No VPN behaviour: a provider keeping one exit IP, split tunnelling and
  provider-side rotation are the user's setup, not something this repo can prove.
- No proof that ending a client ends a Roblox session, only that the process was
  terminated and the OS error is reported verbatim when it was not.
- No screenshot comparison for the window: layout is verified by construction and
  by tests that the widgets exist and paint, not by an image diff.
- The binary is not code-signed.
- **The 1.2.0 layout failure is the cautionary tale for this section:**
  three CSS mistakes (a duplicate `.row`, pages hidden with `visibility`, `hidden`
  losing to `display`) shipped in a build whose tests were all green, because no
  test could see a pixel. The suite now pins those three contracts and the release
  notes name them, but a static CSS check is still not a screenshot.
- **The web window is not rendered anywhere in CI.** `tests/test_webui.py` runs the
  real loopback server and the real bridge against fake Roblox/DPAPI/process
  boundaries; `tests/test_webui_assets.py` checks the CSP, that every id and class
  the JavaScript uses exists, that every theme defines every token, contrast
  ratios, that `@keyframes` only animate transform/opacity, and that all four
  JavaScript modules parse (`node --check` through a `.mjs` copy). None of that
  paints a pixel, so layout, animation feel and WebView2-specific quirks are
  checked by hand on Windows only.

## Rust core (branch only, not in the published binary)

`rust/` is a second implementation of everything behind the window. CI runs it as
a separate job, `Rust core`, on `windows-latest`:

```bat
cargo build --all-targets
cargo clippy --all-targets
cargo test
cargo build --release
target\release\ram-core.exe --info
```

Measured on run
[51511594112](https://github.com/omni-c/roblox-account-manager-local/actions/runs/51511594112):

| Check | Result |
| --- | --- |
| `cargo test` | 102 passed, 0 failed |
| `cargo clippy --all-targets` | no warnings |
| `ram-core.exe` (release, stripped, LTO) | 1,604,608 bytes |
| `--info` | reports DPAPI available, resolves the data folder and page folder |
| DPAPI round trip in a test | `CryptProtectData` → `CryptUnprotectData` returns the original cookie |

What those tests actually prove: the JSON shape written by the Python build loads
and survives a save (the fixture is generated by `ram_app.core.normalize_account`,
not typed by hand), a corrupt file opens read-only instead of being replaced, the
wire contract rejects the wrong token / wrong `Host` / wrong `Origin` / oversized
or truncated bodies and never serves a path outside the page folder, and the page
files the crate serves are the ones in `ram_app/webui`.

What they do not prove: **a real launch**. The ticket flow, the protocol URL, the
`--app -t <ticket> -j <join> -b <tracker> --launchtime=…` argument list, the CSRF
retry and the "confirm before expiring" rule are all exercised against fakes — a
scripted transport, a fake starter, a fake executable. The shapes themselves were
cross-checked against two independent working builds (this project's Python one
and Roblox MultiHub, GPL-3.0), which is why both are tried and why a 403 is
reported as "locked" rather than "expired"; that cross-check is a reading of their
source, not a run of ours. No test here has ever talked to `auth.roblox.com` or
started a real client, and the 773 cookie lock and `ROBLOX_singletonMutex` hold are
only checked for "created without crashing", not for two clients running side by
side. The layout is still never rendered anywhere in CI, and this binary is not a
published, signed replacement for the EXE.

## Manual checks worth doing before relying on it

1. Run with a disposable account, check it, launch a place, then end the client
   from the Sessions page.
2. Move networks with the VPN on (same server) and confirm the `net` code does not
   change; switch servers and confirm the launch guard asks before spending a
   session.
3. Confirm `accounts.json` in `%LOCALAPPDATA%\RobloxAccountManager\` contains
   `dpapi:` payloads, not readable cookies.
4. Confirm the exported Activity log contains no cookie or ticket material.
5. For the web window: `python main.py --ui web`, then confirm the page uses the
   WebView2 window (not Tk), that Add/Check/Launch/End client work, that
   `--ui tk` still opens the classic window, and that closing the window leaves no
   `python.exe` behind (the bridge is a daemon thread and the server is closed in a
   `finally`).
