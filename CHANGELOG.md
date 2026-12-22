# Changelog

## Publication boundary

- **v1.4.1 is the current source-candidate version** (v1.4.0, v1.3.0, v1.2.1, v1.1.0 and v1.0.0 are previous source candidates). Earlier local working labels and internal 3.x candidates are not public releases. Tagged releases are built by `.github/workflows/release.yml` on `windows-latest`; this file describes the source, not a certification of any built binary.
- Internal 3.x artifacts predate the public repository and are not certified by, or automatically compatible with, this source candidate.

## v1.4.1 — the glass card no longer crashes Tk (2026-12-22)

### Fixed

- **`wrong # args: … canvas lower tagOrId ?belowThis?` on startup.** `RoundCard.redraw()`
  and `GlassCard.redraw()` called `self.canvas.lower()` to push the painted surface
  behind the content frame, but `Canvas.lower()` is the *canvas item* command, not
  the widget stacking order, so every `<Configure>` raised a Tcl error. The app
  caught it in `report_callback_exception` and showed the "Interface error" dialog,
  leaving the hero and cards unpainted. Stacking now goes through
  `ui_kit.send_to_back()` (`tk.call("lower", path)`). The test suite missed it
  because it patches `messagebox`, so a raising callback only produced a dialog;
  `test_no_widget_callback_errors_while_switching_pages` now records
  `report_callback_exception` and fails instead.
- **Hero copy no longer collides with the stat block.** The three letter-spaced
  pills overflowed their 434 px card and clipped each other; there are now two
  pills (*Re-login expired*, *Check all*) and *Sessions* / *Session Doctor* /
  *Activity log* became the micro links of the reference. The `valid / expired /
  open` block sits on a dark plate so white numerals stay readable on the petals.

### Changed

- **Backdrop reworked:** darker navy-to-royal gradient, six dithered petals, three
  darker creases and three bright rim arcs, with the oversized white glow removed
  (it read as a beach ball rather than folded ribbon).
- **`ui_rev` 3:** every built-in theme moves to `sam` once, because the redesign is
  the point of 1.4.x and a saved *Sunset* would otherwise hide it. Custom themes
  are never migrated, and from this generation a theme choice sticks for good.

## v1.4.0 — glass-blue "Sam" redesign + Introducing RAM card (2026-12-22)

### Added

- **"Sam" art direction** (after the Milkinside *Sam* agent-widget shot): `ui_kit.paint_backdrop()` paints a navy → royal-blue gradient with dithered petals and rim arcs; `ui_kit.GlassCard` is a light glass surface ringed by four darkening shadow polygons (Tk has no blur); `ui_kit.draw_logo_mark()` draws the ribbon mark; `ui_kit.draw_caps_link()` draws letter-spaced upper-case links; `ui_kit.tracked()` fakes letter-spacing for canvas text.
- **New hero on the Accounts page:** the reference composition as a live panel — glass card with the mark, greeting, `accounts · running · net` line, an *ink* pill (*Re-login expired*), two *glass* pills (*Check all*, *Sessions*), micro links to *Session Doctor* / *Activity log*, and three stat blocks (`valid / expired / open`) on the backdrop.
- **"Introducing RAM" welcome card** (`ram_app/welcome.py`): a frameless, draggable `Toplevel` with the same backdrop and card, the mark, a short introduction, *Get started* (ink) and *Sign in* (glass) pills, a *Visit the repo* caps link, and ✕/Esc to close. Opened from the new **?** header button. It is deliberately **not** auto-shown, so it cannot interrupt a check, a login window or a CI run.
- **`sam` theme** (glass blue: near-black navy type on white glass, royal-blue accent, periwinkle canvas) is the default for a fresh install; `ui_rev` 2 moves untouched `midnight`/`aurora` installs to `sam` once, and the theme button still cycles back. Built-in themes are now Sam, Aurora, Midnight, Catppuccin, Light, Forest, Sunset.
- **`PillButton` kinds `ink` and `glass`** plus a `caps=True` mode: the near-black primary and white secondary pills of the reference, with letter-spaced labels; `cget("text")` keeps the plain label for tests and translations.
- Translations for the new vocabulary (stat labels, hero links, welcome card) in all five catalogs.

### Fixed

- **Session state was being reset by Session Doctor refreshes.** The v1.3.0 state initialiser for the running-sessions page had been inserted into `_refresh_session_doctor()` and `_run_doctor_refresh()`, so every debounced doctor repaint cleared `sessions_rows`, `session_cards`, `session_signature` and the refresh timer. The block now lives only in `__init__`, and the hero state is tracked separately.

### Verification boundary

- Tk tests cover the welcome card (size, copy, caps labels, all three actions, language switch, single instance), the hero (glass card, stat labels, raw vs drawn pill text) and the previous sessions page behaviour. Pixel-level fidelity to the shot cannot be asserted automatically: there is no image diff, and Tk draws no true blur, so the shadow and petals are approximations.

## v1.3.0 — aurora dashboard + Running sessions (2026-12-22)

### Added

- **Running sessions page** (`ram_app/sessions.py`, sidebar → *Sessions*): enumerates the Roblox clients actually running on the PC via `tasklist /fo csv /nh` (Windows) or `ps -eo pid=,etime=,rss=,args=` (elsewhere), keeping only `RobloxPlayerBeta` / `RobloxPlayerLauncher` / `RobloxPlayer` images (`RobloxStudioBeta` excluded). Each row shows PID, image, uptime and working set, and is matched to a stored account **only** through that account's recorded `last_pid`; anything else is labelled *Unknown account* instead of guessed.
- **Refresh and end-session actions:** the list refreshes every four seconds while the page is open and stops as soon as you leave it; rows are only rebuilt when the PID set changes, so hover and scroll stay stable. *Check session* validates the matched account. *End client* / *End all* confirm first, then `taskkill /PID … /T /F` (`kill -TERM` elsewhere), and surface the OS error verbatim when the kill fails. A successful end clears the stale `last_pid`; the account and its cookie are untouched.
- **Aurora dashboard:** pill-shaped sidebar navigation, a gradient hero banner with the greeting, live counters (accounts / valid / expired / running / `net <code>`) and one-click *Re-login expired* / *Check all* / *Session Doctor*, plus rounded white cards. Drawn entirely with Tk canvases (`ram_app/ui_kit.py`) — no Pillow, no bundled imagery, no extra dependency, and older themes keep the new layout.
- **`ram_app/ui_kit.py`:** `GradientCanvas` (resize-aware gradient + stipple light blobs + overlay hooks), `RoundCard` (rounded surface exposing a normal `.body` Frame), `PillButton` (canvas pill with the Button API subset the app uses, plus `localize()`), and the `mix` / `gradient_color` / `rounded_points` / `hex_to_rgb` helpers.
- **Six built-in themes:** `aurora` joins Midnight, Catppuccin, Light, Forest and Sunset, with per-theme hero gradients (`ram_app.theme.THEME_GRADIENTS`). Aurora is the default for a fresh install.
- **One-time appearance migration:** an untouched `midnight` install moves to `aurora` exactly once, tracked by the new `ui_rev` setting; the theme button still cycles back, and an explicit choice is never overridden again.
- **Translations:** new UI strings (page, hero greeting, counters, session rows, confirmations) in all five catalogs; `PillButton` text is retranslated on a language switch through `_localize_pills()`.

### Verification boundary

- 25 non-Tk tests cover process parsing/matching/kill commands, and Tk tests cover the page wiring, card reuse, confirmation flow, failure logging and language switch. The real `tasklist`/`taskkill` behaviour of a specific Windows machine, whether Roblox ends a session when a client dies, and the visual result on your monitor are **not** tested here.

## v1.2.1 — egress guard for mandatory-VPN networks (2026-12-22)

### Added

- **Pre-launch egress guard:** if a selected account was verified on a different network than the current one, Launch asks *Yes — sign in again first (the game opens afterwards) / No — launch anyway / Cancel — do nothing*, instead of spending a session Roblox has probably already ended. Choosing Yes queues those rows with `force`, so a row that still says `valid` (verified elsewhere) is not skipped by the queue's "already valid" rule.
- **Always-visible egress code** in the status bar (`net <hash>`), so a VPN that reconnected to a different server is visible before it costs a session.
- README/README.vi section for networks where Roblox itself needs a VPN: one fixed server, sign in while connected, split-tunnel the player and the login window, and a server switch means signing in again.

### Fixed

- `messagebox.askyesnocancel` is silenced in the Tk test harness. An unpatched modal waiting for a click was what hung the Windows CI job until its timeout.

### Verification boundary

- Headless tests cover the forced re-open rules (valid-but-forced, still-skipped-while-busy) and queue behaviour; Tk tests cover the three guard branches and the status-bar code. VPN provider behaviour, Roblox reachability and whether a reported `401` came from an egress change are not tested here.

## v1.2.0 (previous) — smart re-login, smart launch, release pipeline (2026-12-22)

### Added

- **`ram_app/workflow.py`** — the re-login queue and launch-retry decisions as pure, unit-tested logic instead of Tk callbacks.
- **Honest re-login reporting:** every login window's outcome is recorded (`signed_in` / `open` / `skipped`) and the run ends with counts ("signed in 2 of 3, 1 still needs a sign-in") plus a warning listing how many sessions remain expired.
- **Queue hygiene:** an account that became valid (or is busy) is skipped with a logged reason instead of opening a pointless window; a dialog that is already open no longer counts as a login window.
- **Launch-after-login:** when the queue was started by a Launch click, the accounts that signed in successfully are launched automatically once it drains.
- **Smart launch retry:** one automatic retry with a short backoff for transient failures only (`worker_error`, `ticket_failed` with no HTTP status or 5xx). Roblox rejections, ambiguous cookies, rotated-but-unvalidated credentials, 429 and 4xx are never retried.
- **Expired mid-launch recovery:** if the session ends between the check and the ticket request, the app offers Re-login (once per batch) and remembers the launch intent.
- **Pre-flight summary** in Activity before anything is queued: selected / ready / expired / unchecked.
- **Session Doctor:** *Copy report* (same cookie-free text as the export), a clickable network banner, and the short network code in the banner and network line.
- **Release pipeline:** `.github/workflows/release.yml` builds `RobloxAccountManager.exe` on `windows-latest`, runs the CI gates, verifies the built binary's `--version` against the source, and publishes the EXE, its SHA-256 sidecar, a Windows ZIP and a source archive.

### Changed

- The egress fingerprint is re-read (bypassing the short cache) at login, check, launch and maintenance start, so a session is never pinned to a stale route.
- `Translator.tr` formats the fallback template, so a string without a catalog entry can no longer render literal `{count}`/`{path}` text in English or any untranslated language.
- `ram_app/i18n.py` imports without Tk so the catalog/formatting logic is testable headlessly.
- `build_exe.bat` now gates on version `1.2.0` (it still checked `1.0.0`).

### Fixed

- Session Doctor notes ("nothing to show", "showing the first N of M") were packed into the dialog body and stacked a duplicate on every repaint; they now belong to the rebuilt list frame.
- A resume of the re-login queue after a *non-login* dialog returned truthy could book a window that never opened; only a `WebLoginDialog` counts now.
- `RobloxAccountManager.spec` carries `ram_app.workflow` as a hidden import.

### Verification boundary

- New pure-logic tests cover queue planning, skip reasons, outcomes/summary, and the retry policy (including every case that must **not** be retried). Tk tests cover skip-on-valid, finish-and-launch, outcome recording, the once-per-batch expiry prompt, the pre-flight log line, the clickable banner and clipboard copy.
- The release workflow builds a Windows binary in CI; that build is repeated-gate evidence, not a live Roblox/DPAPI/WebView2 certification, and no game join is attempted.

## v1.1.0 — session health and network-bound sessions (2026-12-22)

### Added

- **Session Doctor** dialog: per-account diagnosis (what happened, what to do), last verified time, and the exact next action. Bulk **Re-login all expired** opens one isolated WebView2 login at a time and keeps each account entry, alias, description and BrowserTrackerID.
- **Egress tracking without third-party requests:** a 12-character hash of the local routing address is recorded when a session is validated; a UDP `connect()` asks the OS for the route and sends no packet. No IP is stored, no external service is contacted.
- **Network-changed warning:** a banner above the account list and a per-row **Network changed** note appear when the egress differs from the one that last validated a session.
- **Queued Re-login** from the account list toolbar, with automatic advance when each login window closes.
- **Last verified** timestamp in Details and Session Doctor.
- **Session Doctor refreshes itself** as check results arrive (one debounced repaint per batch), so a diagnosis is never stale after an in-dialog check.
- **Export report** writes a plain-text diagnosis (status, diagnosis, timestamps, short network code) that is deliberately cookie-free: free-text errors pass a whitelist scrubber, so a report is safe to attach to a bug report.
- **Startup notice:** if the network moved since the last verified session, or sessions are already expired, the Activity log says so once at launch (with the short network code) and a toast points at the pause.
- The network code is shown in the banner and the Session Doctor so two runs can be compared by eye.

### Changed

- Automatic `/v1` session maintenance is **skipped while the egress differs from the last verified session**, and a due pre-launch maintenance is not queued in that state. A session-replacing refresh from a new address is what can finish off a session Roblox is about to revoke; the app now pauses instead of spending the session. Opt-in defaults are unchanged.
- Launching an account whose session is already confirmed `expired` no longer burns a ticket attempt: the app offers **Re-login** instead, and skips only the expired rows of a mixed selection.
- Checking **more than one** account right after the egress changed now asks first (default **No**), because probing a batch of sessions from a new address is what can end them all at once. A single explicit check still runs immediately.
- Re-login/renew actions are available where a diagnosis is shown, and the Session Doctor re-renders on demand.

### Fixed

- A single transient `401` no longer immediately labels a recently validated account as `expired`: the check runs up to two bounded, read-only identity re-probes first. Network/429/5xx/CSRF results still never become `expired`.
- `Translator.tr` now formats a source template even when it has no catalog entry yet; previously an untranslated string could render literal `{count}`/`{path}` placeholders (English and any not-yet-translated language).
- Redaction patterns are compiled once instead of on every log/diagnostic call.
- Response `Set-Cookie` state is parsed once per response instead of once per property, and the no-redirect opener is built once per API instance.

### Verification boundary

- New pure-logic tests cover the fingerprint, tracker caching, diagnosis classification, egress-change gating, and bounded re-checks; new Tk integration tests cover health recording, maintenance pausing, launch-to-relogin, the queue, and the Session Doctor. Suite totals must be re-measured by CI on Windows/Xvfb — this entry does not assert a live Roblox result.
- The fingerprint is a local heuristic: an ISP-side public-IP change without an adapter change is invisible. It does not, and cannot, prevent Roblox from revoking a session server-side.

## v1.0.0 — previous source candidate (2026-12-21)

### Added

- Five UI languages: English, Vietnamese, Japanese, Korean, and Simplified Chinese, with English/source fallback and draft-preserving language switches.
- Five built-in themes: Midnight, Catppuccin, Light, Forest, and Sunset; validated data-only JSON themes and runtime theme registration.
- Optional local PNG logo/header assets with path, signature, size, dimension, and decode checks.
- Accent, font family/size, button style/padding, and animation-speed settings.
- Expired account rows provide an explicit **Re-login** action instead of another blind Launch. The timestamp is labeled **Last check**, distinguishing a local observation from a Roblox cookie-expiry time.
- GitHub-oriented CI, security/contributing guides, localization/customization documentation, and a release checklist.

### Changed

- Automatic `/v1` session maintenance is **OFF by default** for new/missing settings; an explicit existing opt-in is preserved. Opt-out stops new periodic/queued calls but cannot recall an in-flight request.
- `/v2` Renew/recovery remains distinct from `/v1` maintenance. Refresh, duplicate-replacement, unverified-save, account-removal, and manual Renew confirmations default to **No**.
- Web login local cookie polling changed from 2.0s to 0.5s and helper-result polling from 500ms to 250ms. These are local waiting-time changes, not evidence that Roblox authentication is faster.
- Closing Web login cancels scheduled auto-open/poll callbacks. Account rows release their check `BooleanVar` during rebuild/destroy.
- Settings is reorganized into language/appearance, PNG, launch, session safety, and advanced sections. The primary README is English, with a Vietnamese companion guide.

### Fixed

- Duplicate `.ROBLOSECURITY` `Set-Cookie` headers no longer use order-dependent first/last-match behavior. Domain/host-only/Path scope is evaluated against the request URL. Conflicting values, rotation/deletion, duplicate security attributes, malformed expiry, multiple applicable scopes, and combined comma-separated credentials remain **inconclusive** in both orders; unrelated domains and out-of-scope paths are ignored.
- Ambiguous cookie evidence stops retry, stable-validation rotation chasing, assertion/ticket fallback, launch, maintenance, manual renewal, and replacement-save decisions. It carries no usable replacement candidate and is never relabelled as authoritative expiration.
- Stale check/launch result, progress, cancellation, maintenance, and refresh-prompt callbacks cannot overwrite a newer worker generation's account state.
- Backup creation requires an explicit normalized/protected snapshot or an explicit skip. Invalid main JSON/list data cannot replace a known-good `.bak`; valid-main protection failures abort before either file changes. A valid main whose migration/protection fails opens read-only instead of silently restoring an older backup.
- Legacy `cookie_enc` and `cookie_meta_enc` are migrated to DPAPI. Recovered legacy backups are re-encrypted before use, and unknown account fields round-trip through main/backup saves.
- Redaction covers named cookie fields in header/JSON contexts and known opaque formats without leaving a known prefix behind. Arbitrary future formats in unrestricted free prose still require manual review.
- Details scroll position is clamped safely when a rebuilt Tk canvas is still 1×1; geometry is flushed before restoring the saved position.
- Runtime-registered themes are not erased by a JSON theme reload. Dynamic labels and `textvariable` labels are included in language changes while account data, IDs, raw diagnostics, and details drafts are preserved.

### Security

- Web helper success results require the current `dpapi:` envelope and strict field schema. Raw, `b64:`, `dev-only:`, plaintext, and unexpected-field results are rejected at that boundary; legacy decryption remains confined to explicit AccountStore migration.
- Exact-cookie validation/rejection provenance, encrypted maintenance metadata, validated WebView capture, fail-closed replacement persistence, HTTPS/host allowlists, retry bounds, and temporary-profile cleanup remain in place.
- Cookies and maintenance metadata are encrypted using Windows DPAPI for the current user. Frozen builds do not fall back to plaintext storage.

### Verification boundary

- The current working-source acceptance suite contains **203 fake-HTTP/storage/helper/Tk tests** under Linux/Xvfb, plus compilation, Ruff, the `1.0.0` version check, positional-constructor compatibility checks, and private-data/AST security scans. Exact working-source, clean-ZIP replay, and artifact results are tied to separate logs and a hash-specific delivery guide.
- These are synthetic code-level regressions, not proof that the three reported live `Expired` rows have a common root cause or are repaired. No real cookie, Roblox request, refresh consent, native Windows DPAPI/WebView2 test, live benchmark, or game join establishes those outcomes.
- This source candidate is not a guarantee against future Roblox server-side revocation. Real Windows/WebView2/DPAPI/Roblox behavior remains subject to `VERIFICATION.md` and `docs/RELEASE_CHECKLIST.md`.

## Internal pre-public history — not public releases

- **Internal v3.4.0:** prepared the five-locale UI, customization, public documentation, and opt-in maintenance default later carried into the current source candidate.
- **Internal v3.3.0:** added exact-cookie provenance, encrypted metadata, validated WebView capture, fail-closed persistence, and automatic `/v1` maintenance (default-on at that time).
- **Internal v3.2.0 and earlier:** earlier account/storage/launch/UI candidates. Treat old executables, ZIPs, and diffs as historical material, not current public releases.
