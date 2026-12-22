# Verification — v1.0.0 first public source candidate (2026-12-21)

## Status and publication boundary

**v1.0.0 is the designated first GitHub public version and is currently a source-only candidate.** Internal 3.x candidates predate the public repository; they are not earlier GitHub releases, and the version reset does not certify those artifacts or establish compatibility with them.

The source and an independent clean copy passed compilation, Ruff, **165 synthetic fake-HTTP/storage/helper/Tk tests**, and the `1.0.0` version check on Linux/Xvfb. Their pre-gate recursive diff was empty. This is source-candidate evidence, **not release-verified Windows/Roblox behavior**.

**No v1.0.0 Windows executable has been built or verified.** This package contains no v1.0.0 EXE or EXE SHA-256 sidecar. GitHub Actions CI run **#2** on the private repository passed on Windows with Python **3.12.10 x64**: dependency installation, compilation, Ruff, the `1.0.0` version gate, **165 tests in 17.006s**, and the secret-pattern check all succeeded. The run emitted only a non-fatal Node.js 20 deprecation warning for `actions/checkout@v4` and `actions/setup-python@v5`. **No release or public publication has been made.** Historical internal 3.x executables do not contain this source and must not be renamed or represented as v1.0.0.

No real Roblox credential was accessed. No real WebView2/.NET login, Windows GUI/DPI, DPAPI, named mutex/cookie-share lock, refresh/rate-limit, protocol/direct launch, or game join has been tested. The root cause of the reported “Session expired” problem remains unconfirmed. Mocks, Xvfb, a source version check, or Wine cannot prove that the problem is fixed.

## v1.0.0 scope

- Five UI catalogs: English, Vietnamese, Japanese, Korean, and Simplified Chinese, with English/source fallback and locale normalization.
- Source-tracked widget translation with explicit data/diagnostic exclusions. Account names, IDs, cookies, entry/details drafts, and raw status/toast/dialog diagnostics are not translated as catalog keys; static UI fragments still change language.
- Five built-in themes, validated data-only JSON themes, and runtime theme registration that survives JSON reloads. Colors and presentation values are allowlisted/validated; theme files are not executed.
- Optional local PNG logo/header assets with basename confinement, symlink rejection, file-size/dimension/pixel bounds, Settings decode verification, and broken-copy cleanup.
- Automatic `/v1` maintenance is **OFF for new/missing settings**. An explicit existing `true` is preserved; string `"false"` is not truthy. Opt-out stops new periodic and queued calls, but cannot recall an in-flight request; that request may finish and its validated result may still be saved.
- Existing exact-cookie validation/rejection provenance, encrypted schedule metadata, stable rotation bounds, fail-closed replacement persistence, and distinct `/v1` versus `/v2` behavior remain covered by the regression suite. These are implementation boundaries, not live Roblox certification.

## Executed automated source checks

Environment: `Linux-6.1.190+-x86_64-with-glibc2.41`, Python `3.13.18` (`GCC 14.2.0`), Ruff `0.17.8`, and Xvfb. The Windows target remains Python 3.12 x64; the local interpreter is not the target runtime.

Commands:

```bash
python3 -m py_compile main.py web_login_helper.py ram_app/*.py tests/*.py
python3 -m ruff check .
xvfb-run -a python3 -m unittest discover -s tests
python3 main.py --version
```

Qualification results before synchronization of this verification document:

| Tree | Compilation | Ruff | Tests | Version | Total gate time |
| --- | --- | --- | --- | --- | --- |
| Working source | Passed | All checks passed | **165 OK in 16.715s** | `1.0.0` | 17.647s |
| Independent clean copy | Passed | All checks passed | **165 OK in 16.541s** | `1.0.0` | 17.548s |

The pre-gate source/clean-copy recursive diff was **0 bytes**. Generated `build/`, `dist/`, cache, and bytecode paths were excluded from the clean copy and comparison. A test count alone is not sufficient: logs must also be checked for `Traceback`, `RuntimeError`, `Exception ignored`, Tk variable-teardown warnings, and unexpected failures.

## What the 165 tests cover

- Exact credential host allowlists, assertion/ticket flow, bounded safe retries and one CSRF retry, current-session `/v2` renewal, redaction, fail-closed DPAPI storage, launch formatting, mutex/cookie-lock fakes, and queue/cancel safety.
- `/v1` authenticated empty POST, current-value acceptance, exact newest-cookie validation, `/v1` versus `/v2` same-value distinction, and inconclusive network/429/5xx/CSRF handling.
- Exact validated/rejected/invalidated cookie provenance, rotation bounds, expiry ownership, encrypted metadata fingerprints, and prevention of cross-cookie expiry/success reuse.
- Add/Import/Web-login/Check/Renew/Launch/maintenance persistence boundaries, including rejection of unvalidated replacements and preservation of the prior stored credential.
- Public defaults and explicit maintenance opt-in preservation; an inert timer while opted out; due-account selection; queued-launch opt-out; worker-generation ordering; and validated-cookie save-before-ticket ordering.
- Five-language fallback, dynamic labels, dialog titles, account-data/raw-diagnostic preservation, and details-draft preservation across language switches.
- Theme validation/registration/reload behavior, presentation settings, PNG path/dimension checks, valid image import, and truncated-image rejection with broken-copy removal.

These are synthetic fake-HTTP/fake-launcher/fake-window/Tk tests. They do not contact a real account or prove live Roblox behavior.

## Regression evidence from the audit

A focused synthetic regression initially reproduced an account named `Accounts` becoming `Tài khoản` after a language switch. After separating data/diagnostic widgets from static-label localization, all seven focused public-UI tests passed. The final regression also checks raw status/toast/dialog text, account IDs/names, details drafts, the opted-out maintenance timer, and truncated-PNG cleanup.

This was a synthetic UI regression reproduction, not a reproduction of the reported live account error. Earlier authentication red/green logs are historical synthetic evidence, not live proof.

## Security, privacy, and packaging review

- The release review covers source/docs/CI/build text while excluding generated outputs. No private key, AWS access-key pattern, real-looking cookie value, or local account-data file may be present. Test credentials must be explicitly synthetic.
- Production review checks for `eval`/`exec`, `shell=True`, disabled TLS verification, and Python theme evaluation. Reviewed subprocess calls must use argument arrays without a shell.
- Static local import-closure review must reach `main`, `web_login_helper`, `ram_app.core`, `ram_app.ui`, `ram_app.session_maintenance`, `ram_app.i18n`, `ram_app.customization`, `ram_app.settings_dialog`, and `ram_app.theme`. This is **not** an EXE archive inspection.
- `RobloxAccountManager.spec` explicitly includes the i18n/customization/settings modules and collects WebView2/Python.NET/clr_loader assets. `build_exe.bat` and CI use Windows-compatible `compileall` arguments and require version `1.0.0`. Batch `goto` labels are checked statically; the batch file has not been executed on Windows.
- The build script uses English diagnostics, removes stale `build`/`dist` outputs before its gates, and stops on compile/Ruff/test/source-version failure. Ignored local `build/` and `dist/` directories are not release evidence.

## Historical artifacts and rollback — not v1.0.0

- Historical internal v3.3.0 candidate: 21,466,569 bytes, SHA-256 `b041bc5dabe8e3e6ac02ef61453d01732f2322bb42386ca339bb140ca97bebd1`. Its earlier Wine build/command checks do not verify v1.0.0.
- Older internal v3.2.0 rollback SHA-256: `b0a4e220e7f305884c017c63eab1a1e219ec9bd796c2a20eec00538f9b6cf42b`.
- Previous logs identify Python 3.12.16 and PyInstaller 6.16.0 for the internal v3.3 build. Wine output would not constitute real Windows/Roblox certification in any case.
- A diff against an internal baseline is review evidence only. It is not a standalone source archive and must not be uploaded as the first GitHub source package or applied to an empty repository.

## Required before calling v1.0.0 release-verified

1. On a clean Windows 10/11 x64 machine with Python 3.12 x64, rerun compilation, Ruff, all tests, and the exact version check; build from the reviewed clean source with `RobloxAccountManager.spec`/`build_exe.bat`.
2. Record the exact executable's size and SHA-256; inspect its onefile archive for helper, maintenance, UI/core, i18n, theme, customization, EdgeChromium, Python.NET/clr_loader, and WebView2 assets. Run `--version` and helper dispatch on that exact hash and verify the delivered copy byte-for-byte.
3. Test the real GUI at supported resolutions/DPI: all five languages, long translations, draft preservation, account-data/raw-diagnostic fidelity, custom themes, valid/broken PNGs, fonts/buttons, reduced motion, scrolling, and dialog/process teardown.
4. With disposable/sanitized accounts, test real Edge WebView2/.NET login and exact-cookie capture, DPAPI across reboot/user boundaries, app/Roblox mutexes, `RobloxCookies.dat` share mode, protocol/direct launch and join, cancellation, and process-tree cleanup.
5. Test `/v1` maintenance only with informed consent on a disposable session. Verify OFF defaults, explicit opt-in preservation, sanitized request/result evidence, browser/tool side effects, exact-cookie persistence, retry/pre-launch ordering, and opt-out for new periodic/queued calls. Separately record the in-flight request boundary. Never publish cookies, assertions, CSRF tokens, tickets, or account identifiers.
6. For the reported error, collect the exact sanitized message, endpoint, HTTP status, response header names, rotation/CSRF occurrence, Users probe result, assertion/ticket outcome, and a redacted Activity log/screenshot. Only reviewed real Windows/Roblox evidence can support a claim that the issue is fixed.

## Reference material

- Protocol decisions and limitations: `CORE_NOTES.md`.
- Release procedure: `docs/RELEASE_CHECKLIST.md`.
- Localization/customization boundaries: `docs/I18N.md` and `docs/CUSTOMIZATION.md`.
