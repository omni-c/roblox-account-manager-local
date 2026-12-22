# Verification — v1.4.0 current source candidate (2026-12-22)

## Status and publication boundary

This document describes the **current `1.4.0` source candidate**.

## v1.2.0 published evidence (measured, added after the tag)

Release: <https://github.com/omni-c/roblox-account-manager-local/releases/tag/v1.2.0> (tag `v1.2.0`, commit `1e7ea0d`).

| Check | Result |
| --- | --- |
| CI on `windows-latest` (`CI`, run 51088536854) | ✅ compile, Ruff, version `1.2.0`, 289 tests, secret scan |
| Release workflow (`Release (Windows EXE + source)`, run 51088536767) | ✅ 2m08s: built the EXE, verified its self-reported `1.2.0`, ran the same gates, packaged and published |
| Assets | `RobloxAccountManager.exe` (22,403,524 B), `RAM-1.2.0-windows-x64.exe.sha256`, `RAM-1.2.0-windows-x64.zip` (22,167,434 B), `RAM-1.2.0-source.zip` (272,355 B) |

What this does **not** prove: no live Roblox request, real cookie, DPAPI store, WebView2 login, mutex/cookie
lock or game join was performed by CI, and the EXE has not been run on a physical Windows desktop by the
maintainer. The hash in the release is the authoritative artifact identity: verify it before running.
Linux/sandbox runs additionally executed 198 headless tests (core, session health, maintenance, browser,
public settings, i18n fallback, workflow) plus compile/Ruff/import gates.

## v1.4.1 release evidence (measured, 2026-12-22)

| Item | Value |
| --- | --- |
| Source commit | `Give the round-card test a window it can actually paint into` (tagged `v1.4.1`) |
| CI run (push) | `51108183346` — compile, Ruff, version `1.4.1`, full suite (357 tests, real Tk), secret scan: success |
| Release run (tag) | `51108555817` — build, `--version` gate, gates, packaging, publish: success |
| `RobloxAccountManager.exe` | 22,449,236 bytes |
| `RAM-1.4.1-windows-x64.zip` | 22,224,737 bytes |
| `RAM-1.4.1-windows-x64.exe.sha256` | 92 bytes |
| `RAM-1.4.1-source.zip` | 318,257 bytes |

`v1.4.0` remains published only as a reference: its release notes now start with a
warning that its cards raise a Tk callback error and that v1.4.1 supersedes it.

## v1.4.0 release evidence (measured, 2026-12-22)

| Item | Value |
| --- | --- |
| Source commit | `e0d033f` "Drop the Dribbble reference images from the repository" (tagged `v1.4.0`) |
| CI run (push) | `51106232727` — compile, Ruff, version `1.4.0`, full suite (353 tests, real Tk), secret scan: success |
| Release run (tag) | `51106267486` — build, `--version` gate, gates, packaging, publish: success |
| `RobloxAccountManager.exe` | 22,446,687 bytes |
| `RAM-1.4.0-windows-x64.zip` | 22,220,243 bytes |
| `RAM-1.4.0-windows-x64.exe.sha256` | 92 bytes |
| `RAM-1.4.0-source.zip` | 315,554 bytes |

An earlier `v1.4.0` tag/release of the same day was deleted and rebuilt: the first
build had accidentally archived four Dribbble reference images (copyrighted
third-party artwork, ~600 KB). They are now untracked and ignored; only this
rebuilt release is the published one. The sidecar hash cannot be read back from
this sandbox (`release-assets.githubusercontent.com` returns `EOF`), so verify
with `Get-FileHash .\RobloxAccountManager.exe -Algorithm SHA256` against the
`.sha256` from the same release.

## v1.3.0 release evidence (measured, 2026-12-22)

| Item | Value |
| --- | --- |
| Source commit | `Expect the matched client first in the session list` (branch head tagged `v1.4.0`) |
| CI run (push) | `51101684071` — compile, Ruff, version `1.4.0`, full suite, secret scan: success |
| Release run (tag) | `51102059960` — build, `--version` gate, gates, packaging, publish: success |
| `RobloxAccountManager.exe` | 22,433,929 bytes |
| `RAM-1.4.0-windows-x64.zip` | 22,205,147 bytes |
| `RAM-1.4.0-windows-x64.exe.sha256` | 92 bytes |
| `RAM-1.4.0-source.zip` | 302,416 bytes |

The sidecar hash itself could not be read back from this sandbox (`release-assets.githubusercontent.com` returned `EOF`), so it is **not** quoted here. Verify a downloaded EXE against the `.sha256` from the same release with `Get-FileHash .\RobloxAccountManager.exe -Algorithm SHA256`. Sizes are metadata from the release API, not a hash.

## v1.4.1 delta (unverified on real Roblox)

Fixed: `Canvas.lower()` was used for widget stacking, raising
`wrong # args: … lower tagOrId ?belowThis?` on every card repaint and leaving the
hero unpainted behind an "Interface error" dialog. Regression cover:

- `test_no_widget_callback_errors_while_switching_pages` installs a recorder on
  `report_callback_exception`, rebuilds the whole view twice and switches pages;
  any raising Tk callback fails the test. This is the check v1.4.0 was missing —
  its dialog was patched to silence, so the error only existed on a real desktop.
- `test_glass_card_paints_and_stacks_behind_its_body` and the `RoundCard` test call
  `redraw()` directly and require the painted items to exist.

## v1.4.0 delta (unverified on real Roblox)

What the tests do cover:

- `tests/test_welcome.py` (Tk): the card is 780×540 with a 424×470 glass card, the
  title/intro/✕ are present, the pills draw letter-spaced caps while keeping the
  plain label, *Get started* / *Sign in* / ✕ all report back and close, only one
  card exists at a time, and the copy follows a switch to Vietnamese.
- `tests/test_running_sessions_ui.py` (Tk): the hero is the glass card with the
  `valid / expired / open` stat labels and the ink/glass pills, alongside the
  session-page behaviour from v1.3.0.
- `tests/test_ui_kit.py`: `tracked()` letter-spacing; colour/geometry clamping.

What the tests do **not** cover: pixel fidelity to the Dribbble shot (there is no
image comparison), the exact rendering of stipple petals or shadow rings on your
display/scaling, Tk's behaviour under a compositing window manager, or any change
in authentication behaviour (none was made).

## v1.3.0 delta (unverified on real Roblox)

What the tests do cover:

- `tests/test_sessions.py` (25 tests): Roblox image filtering (`RobloxStudioBeta` excluded), `tasklist` CSV parsing including quoted `"812,345 K"` memory, `ps` parsing, PID matching against `last_pid`, summarising, memory formatting, `kill_command` per platform, and `list_roblox_processes` / `terminate` against a fake runner.
- `tests/test_ui_kit.py`: colour math (clamping, endpoints, single-stop gradients), rounded-point geometry, and — on a display — `PillButton` (`cget("text")`, `invoke`, disabled state, palette, `localize`), `RoundCard.body`, and `GradientCanvas` overlay repaint.
- `tests/test_running_sessions_ui.py` (Tk): page switching and nav state, hero presence, rows matched through `last_pid`, card reuse when the PID set is unchanged, background refresh landing rows, the confirmation before ending a client, `last_pid` cleared after a successful end, the failure path kept as an error log, *End all* asking once, and pill/nav/page-title text following a language switch.
- `tests/test_public_settings.py` / `test_core.py`: invalid themes still fall back to `midnight`; a legacy untouched `midnight` install is migrated to `aurora` exactly once.

What the tests do **not** cover: the real `tasklist.exe`/`taskkill.exe` output on your machine, whether Windows allows terminating a given client, whether Roblox actually ends a session when a client is killed, VPN provider behaviour, or a live Roblox validation. An open client listing is local process data, not proof of cookie validity.

## v1.2.1 delta (unverified on real Roblox)

- Headless tests: `relogin_skip_reason(force=True)` opens a row that still says `valid`, while a busy row stays skipped; `ReloginQueue` honours the force set for forced rows only.
- Tk tests: the guard's three branches (sign in first, launch anyway, cancel) and the status-bar egress code.
- Not proven: whether a given VPN keeps one exit IP, whether Roblox is reachable through it, or whether a reported `401` came from an egress change. CI makes no live Roblox request.

## v1.2.0 delta (unverified on real Roblox)

- New `ram_app/workflow.py` with headless tests for queue planning/order, skip reasons, outcome classification and summary counts, plus the launch retry policy — including every case that must **not** be retried (401, ambiguous, rotated credential, rejected cookies, 429, 4xx, non-retryable codes).
- Tk tests (CI only) cover: skipping an account that became valid, finishing the queue and launching the accounts that signed in, refusing to launch when none signed in, recording an outcome when a window closes, one expiry prompt per batch, the pre-flight summary log line, the clickable banner and clipboard copy.
- `.github/workflows/release.yml` builds the Windows EXE and repeats the gates on `windows-latest`; it has not been executed yet, so the first tagged run is the actual evidence for the binary.

## v1.1.0 delta (unverified on real Roblox)

- Added `ram_app/session_health.py` with tests for the local egress fingerprint (including that no packet is sent and failures degrade to "unknown"), the TTL tracker, failure classification, the automatic-probe gate, and the bounded rejection re-check.
- Added Tk integration tests for recorded verification state, maintenance pausing after an egress change, launch-to-Re-login, the sequential Re-login queue, the Session Doctor dialog, its automatic re-render, and the cookie-free report export.
- Added `tests/test_i18n_fallback.py` (runs **without** Tk) pinning the formatting fallback: a source template with no catalog entry must still render its values instead of leaking `{placeholder}` text.
- Ruff, compilation and the non-Tk tests (`core`, `session_health`, `session_maintenance`, `browser`, `public_settings`, `i18n_fallback`) pass in this working copy on Linux/Python 3.11 **without Tk**; Tk-dependent tests could not run in this environment and must be executed by CI on Windows or under Xvfb. No live Roblox request, real cookie, Windows DPAPI/WebView2 or game join was performed, so no claim is made that a specific reported `Expired` row is repaired or preventable.
- The egress fingerprint is a local heuristic. It cannot detect an ISP-side public-IP change that leaves the network adapter unchanged, and it cannot stop Roblox from revoking a session. It exists to avoid provoking revocation and to explain a rejection accurately. Earlier local working labels and internal 3.x artifacts are not public releases. No public release, publication, Windows certification, or Roblox certification is asserted by this document.

The source package contains exactly **53 reviewed files** and no EXE. Any separately supplied executable is an unsigned candidate tied only to its own exact SHA-256 and delivery guide.

## Current working-source evidence

The v1.0.0 working source passed compilation, Ruff, **203 synthetic fake-HTTP/storage/helper/Tk tests**, the `1.0.0` version check, positional-constructor compatibility checks, and the private-data/AST security scan on Linux/Xvfb. The acceptance log and warning scan contain no `Exception ignored`, Tk variable-teardown warning, `RuntimeError: main thread is not in main loop`, traceback, or unexpected failure.

Exact duration and log paths are retained in external delivery evidence. Hash-specific clean-ZIP replay, static-packaging replay, recursive EXE inspection, and delivered-copy checks are **not asserted inside this source file**: editing this document changes the ZIP bytes, so those results belong in a separate guide tied to the final SHA-256 values.

Only warning-free green logs are accepted as gate evidence. A unittest summary of `OK` is not sufficient when tests were skipped or the log contains teardown/runtime warnings.

## Commands

Windows source gate:

```bat
python -m compileall -q main.py web_login_helper.py ram_app tests
python -m ruff check .
python -m unittest discover -s tests
python main.py --version
```

Linux/Xvfb source gate:

```bash
python3 -m py_compile main.py web_login_helper.py ram_app/*.py tests/*.py
python3 -m ruff check .
xvfb-run -a python3 -m unittest discover -s tests
python3 main.py --version
```

The expected version output is:

```text
1.4.0
```

## What the 203 tests cover

- Exact credential host allowlists, assertion/ticket flow, bounded safe retries, one CSRF retry, current-session `/v2` renewal, redaction, fail-closed DPAPI storage, launch formatting, mutex/cookie-lock fakes, and queue/cancel safety.
- `/v1` authenticated empty POST, current-value acceptance, exact newest-cookie validation, `/v1` versus `/v2` same-value distinction, and inconclusive network/429/5xx/CSRF handling.
- Exact validated/rejected/invalidated cookie provenance, stable rotation bounds, expiry ownership, encrypted metadata fingerprints, and prevention of cross-cookie expiry/success reuse.
- Both-order duplicate `Set-Cookie` headers, Domain/host-only/Path scope, duplicate attributes, malformed expiry, combined-cookie ambiguity, and unrelated/out-of-scope header handling.
- Ambiguity stop guards across retry, stable validation, legacy fallback, assertion/ticket, launch, maintenance, manual renewal, and replacement persistence. Ambiguous evidence carries no candidate and is not converted into authoritative expiration.
- Add/Import/Web-login/Check/Renew/Launch/maintenance persistence boundaries, including rejection of unvalidated replacements and preservation of the prior stored credential.
- Explicit protected-backup snapshots, invalid-main backup protection, valid-main migration failure, legacy cookie/metadata migration, recovered-backup protection, and unknown-field round-trip.
- Strict Web-helper result schema/current `dpapi:` envelope, WebView capture logic, contextual redaction, manual No-default consent, and stale check/launch/maintenance/prompt callbacks.
- Public defaults and explicit maintenance opt-in preservation; an inert timer while opted out; due-account selection; queued-launch opt-out; worker-generation ordering; and validated-cookie save-before-ticket ordering.
- Five-language fallback, dynamic labels, dialog titles, account-data/raw-diagnostic preservation, and details-draft preservation across language switches.
- Theme validation/registration/reload behavior, presentation settings, PNG path/dimension checks, valid image import, and truncated-image rejection with broken-copy removal.

These are synthetic fake-HTTP/fake-launcher/fake-window/Tk tests. They do not contact a real account or prove live Roblox behavior.

## Security, privacy, and packaging review

- Source/docs/CI/build text is reviewed while generated outputs are excluded. No private key, AWS access-key pattern, real-looking cookie value, local account-data file, forbidden artifact, or symlink may be present. Test credentials must be explicitly synthetic.
- Production review checks for `eval`/`exec`, `shell=True`, disabled TLS verification, and Python theme evaluation. Reviewed subprocess calls must use fixed argument arrays without a shell.
- Static local import-closure review must reach all local application/helper modules. `RobloxAccountManager.spec` explicitly includes i18n/customization/settings modules and collects WebView2, Python.NET/clr_loader, and EdgeChromium assets. Static review is not EXE archive inspection.
- `build_exe.bat` and CI require version `1.2.0`; batch `goto` labels are checked statically. The batch file has not been executed on native Windows.
- Recursive PyInstaller archive inspection, exact notices/licenses comparison, PE/unsigned-status checks, and `--version` on the exact delivered EXE are separate artifact gates recorded externally.

## Verification limitations

These results do **not** establish a common root cause for the three reported live `Expired` rows, prove those accounts are repaired, or certify native Windows DPAPI, WebView2/.NET, GUI/DPI, mutex/cookie locks, refresh side effects, Roblox launch/join, signing, Defender, or SmartScreen.

No real cookie, Roblox request, refresh consent, native Windows test, live benchmark, or game join was used. Mocks, Xvfb, synthetic headers, a source version check, static packaging review, and Wine cannot prove that the reported problem is fixed. Synthetic malformed/duplicate cookie formats are defensive cases, not confirmed Roblox wire formats.

Redaction covers named fields and known opaque formats, not arbitrary unknown credentials in free prose. Review every Activity export manually before sharing. Never publish cookies, passwords, tokens, tickets, CSRF values, client assertions, `accounts.json`, backups, WebView profiles, or unredacted account-identifying images.

## Required before calling v1.0.0 release-verified

1. On a clean Windows 10/11 x64 machine with Python 3.12 x64, rerun compilation, Ruff, all tests, and the exact version check; build from the reviewed clean source with `RobloxAccountManager.spec`/`build_exe.bat`.
2. Record the exact executable's size and SHA-256; inspect its onefile archive for helper, maintenance, UI/core, i18n, theme, customization, EdgeChromium, Python.NET/clr_loader, and WebView2 assets. Run `--version` and helper dispatch on that exact hash and verify the delivered copy byte-for-byte.
3. Test the real GUI at supported resolutions/DPI: all five languages, long translations, draft preservation, account-data/raw-diagnostic fidelity, custom themes, valid/broken PNGs, fonts/buttons, reduced motion, scrolling, and dialog/process teardown.
4. With disposable/sanitized accounts, test real Edge WebView2/.NET login and exact-cookie capture, DPAPI across reboot/user boundaries, app/Roblox mutexes, `RobloxCookies.dat` share mode, protocol/direct launch and join, cancellation, and process-tree cleanup.
5. Test `/v1` maintenance only with informed consent on a disposable session. Verify OFF defaults, explicit opt-in preservation, sanitized request/result evidence, browser/tool side effects, exact-cookie persistence, retry/pre-launch ordering, and opt-out for new periodic/queued calls. Separately record the in-flight request boundary. Never publish credentials or account identifiers.
6. For the reported error, collect the exact sanitized message, endpoint, HTTP status, response header names, rotation/CSRF occurrence, Users probe result, assertion/ticket outcome, and a reviewed/redacted Activity log. Only reviewed real Windows/Roblox evidence can support a claim that the issue is fixed.

## References

- Protocol decisions and limitations: `CORE_NOTES.md`.
- Release procedure: `docs/RELEASE_CHECKLIST.md`.
- Localization/customization boundaries: `docs/I18N.md` and `docs/CUSTOMIZATION.md`.
- Implemented changes: `CHANGELOG.md`.
