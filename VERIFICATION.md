# Verification — v1.3.3 current source candidate (2026-12-26)

## Status and publication boundary

This document describes the **current `1.3.3` source candidate**. Earlier local working labels and internal 3.x artifacts are not public releases. No public release, publication, Windows certification, or Roblox certification is asserted by this document.

The source package contains exactly **53 reviewed files** and no EXE. Any separately supplied executable is an unsigned candidate tied only to its own exact SHA-256 and delivery guide.

## Current working-source evidence

The v1.3.3 working source passed compilation, Ruff, **356 synthetic fake-HTTP/storage/helper/Tk/loopback-socket tests**, the `1.3.3` version check, positional-constructor compatibility checks, and the private-data/AST security scan on Linux/Xvfb. The acceptance log and warning scan contain no `Exception ignored`, Tk variable-teardown warning, `RuntimeError: main thread is not in main loop`, traceback, or unexpected failure.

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
1.3.2
```

## What the 324 tests cover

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
- Singapore route: proxy URL parsing/redaction, loopback bridge CONNECT/absolute-form tunnels against fake SOCKS5 and HTTP-CONNECT upstreams (including auth), route-test exit reporting, dead-route transport-failure classification (never expiry), settings sanitisation, and helper proxy delivery via environment instead of argv.
- Singapore auto-discovery v2: candidate parsing/deduplication, injected-fake staged discovery picking the fastest geolocation-confirmed SG exit by real roblox.com GET time, rank-by-real-GET plus parallel burst-load checks (slow-but-working finalists accepted and ranked, never hard-rejected), second-chunk fall-through, safe failures with no SG/no lists, verified-pool cache round-trip (including legacy cache files) and pool racing, stable-port bridge upstream failover, WebView page-load watchdog (document + login-form JS readiness) reload/stalled behaviour, route-mode settings sanitisation, and measured route-test latency.
- Theme validation/registration/reload behavior, presentation settings, PNG path/dimension checks, valid image import, and truncated-image rejection with broken-copy removal.

These are synthetic fake-HTTP/fake-launcher/fake-window/Tk tests. They do not contact a real account or prove live Roblox behavior.

## Security, privacy, and packaging review

- Source/docs/CI/build text is reviewed while generated outputs are excluded. No private key, AWS access-key pattern, real-looking cookie value, local account-data file, forbidden artifact, or symlink may be present. Test credentials must be explicitly synthetic.
- Production review checks for `eval`/`exec`, `shell=True`, disabled TLS verification, and Python theme evaluation. Reviewed subprocess calls must use fixed argument arrays without a shell.
- Static local import-closure review must reach all local application/helper modules. `RobloxAccountManager.spec` explicitly includes i18n/customization/settings modules and collects WebView2, Python.NET/clr_loader, and EdgeChromium assets. Static review is not EXE archive inspection.
- `build_exe.bat` and CI require version `1.3.2`; batch `goto` labels are checked statically. The batch file has not been executed on native Windows.
- Recursive PyInstaller archive inspection, exact notices/licenses comparison, PE/unsigned-status checks, and `--version` on the exact delivered EXE are separate artifact gates recorded externally.

## Verification limitations

These results do **not** establish a common root cause for the three reported live `Expired` rows, prove those accounts are repaired, or certify native Windows DPAPI, WebView2/.NET, GUI/DPI, mutex/cookie locks, refresh side effects, Roblox launch/join, signing, Defender, or SmartScreen.

No real cookie, Roblox request, refresh consent, native Windows test, live benchmark, or game join was used. Mocks, Xvfb, synthetic headers, a source version check, static packaging review, and Wine cannot prove that the reported problem is fixed. Synthetic malformed/duplicate cookie formats are defensive cases, not confirmed Roblox wire formats.

Redaction covers named fields and known opaque formats, not arbitrary unknown credentials in free prose. Review every Activity export manually before sharing. Never publish cookies, passwords, tokens, tickets, CSRF values, client assertions, `accounts.json`, backups, WebView profiles, or unredacted account-identifying images.

## Required before calling v1.3.2 release-verified

1. On clean Windows 10/11 x64 and ARM64 machines with Python 3.12 matching each architecture, rerun compilation, Ruff, all tests, and the exact version check; build from the reviewed clean source with `RobloxAccountManager.spec`/`build_exe.bat`.
2. Record the exact executable's size and SHA-256; inspect its onefile archive for helper, maintenance, UI/core, i18n, theme, customization, EdgeChromium, Python.NET/clr_loader, and WebView2 assets. Run `--version` and helper dispatch on that exact hash and verify the delivered copy byte-for-byte.
3. Test the real GUI at supported resolutions/DPI: all five languages, long translations, draft preservation, account-data/raw-diagnostic fidelity, custom themes, valid/broken PNGs, fonts/buttons, reduced motion, scrolling, and dialog/process teardown.
4. With disposable/sanitized accounts, test real Edge WebView2/.NET login and exact-cookie capture, DPAPI across reboot/user boundaries, app/Roblox mutexes, `RobloxCookies.dat` share mode, protocol/direct launch and join, cancellation, and process-tree cleanup.
5. Test `/v1` maintenance only with informed consent on a disposable session. Verify OFF defaults, explicit opt-in preservation, sanitized request/result evidence, browser/tool side effects, exact-cookie persistence, retry/pre-launch ordering, the two-strike expiry gate with automatic rechecks, ticket retry while identity stays valid, and mirror held-state retry/flush fallbacks, and opt-out for new periodic/queued calls. Separately record the in-flight request boundary. Never publish credentials or account identifiers.
6. For the reported error, collect the exact sanitized message, endpoint, HTTP status, response header names, rotation/CSRF occurrence, Users probe result, assertion/ticket outcome, and a reviewed/redacted Activity log. Only reviewed real Windows/Roblox evidence can support a claim that the issue is fixed.

## References

- Protocol decisions and limitations: `CORE_NOTES.md`.
- Release procedure: `docs/RELEASE_CHECKLIST.md`.
- Localization/customization boundaries: `docs/I18N.md` and `docs/CUSTOMIZATION.md`.
- Implemented changes: `CHANGELOG.md`.
