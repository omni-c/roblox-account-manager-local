# Changelog

## Publication boundary

- **v1.6.0 is the current version.** Earlier local working labels and internal 3.x candidates are not public releases.
- Internal 3.x artifacts predate the public repository and are not certified by, or automatically compatible with, this source candidate.

## v1.6.0 — 2026-12-24

### Changed

- **Stable-port bridge with in-bridge upstream failover.** The loopback bridge now keeps one stable port for the entire route session and holds the whole verified pool (winner + backups) internally: each CONNECT/absolute-form request tries the preferred upstream first, then the backups in order (remembering whichever upstream last worked), instead of the bridge restarting on a new port whenever the winner changed — which stranded an already-open WebView2 window pointing at a dead listener (`ERR_TUNNEL_CONNECTION_FAILED`). API checks share the same bridge, so they fail over too. A page that ends up `stalled` in the login dialog also triggers a background rediscovery automatically; the running WebView2 window picks up the new pool in place without reopening.

### Fixed

- Fixed `ERR_TUNNEL_CONNECTION_FAILED` / bridge 502 errors when the winning public proxy died or started refusing tunnels after discovery: tunnel opens now fail over to the verified backups inside the same bridge request instead of surfacing an error page.

## v1.5.0 — 2026-12-24

### Added

- **Burst-load proxy ranking.** Finalists are now also tested with six parallel roblox.com GETs (each on its own tunnel) — the same concurrency profile as Chromium loading the login SPA. Proxies that accept a single GET but collapse under parallel load (the classic "HTML arrives, login form never appears" failure) are ranked below proxies that sustain full page loads; ranking still never hard-rejects a slow-but-working exit when it is the only option.
- **WebView2 readiness watchdog.** The login helper now waits for the actual login form (password field present via JS) after the document loads, instead of trusting the document `loaded` event alone. If the SPA stalls through a slow upstream, the page reloads automatically (up to three times) and the dialog keeps showing "loading" instead of a false "page loaded"; if the JS bridge is unavailable it falls back to the document signal.

### Fixed

- **Bridge resource churn.** When Chromium cancels a request, the loopback bridge now shuts down the upstream socket immediately instead of leaving the return-direction pump thread blocked for up to 30 s, and the listen backlog is doubled — heavy parallel page loads no longer accumulate zombie threads/sockets.

## v1.4.1 — 2026-12-24

### Fixed

- **Auto discovery no longer rejects every proxy on slow real-world networks.** v1.4.0's hard 6-second GET ceiling plus a two-GET keep-alive measurement rejected all candidates for users whose reachable Singapore proxies are slow (healthy in local tests, all rejected on real VN connections: "none stayed up through roblox.com"). Verification now measures a single browser-like GET (CONNECT + TLS + homepage headers/first body bytes) and *ranks* finalists by that real time instead of rejecting slow ones — a slow-but-working exit still wins when nothing faster exists, and the verified pool keeps the runners-up. Verify timeout is back to 10 s and the overall discovery deadline is 60 s.
- **Live, honest route status in the login dialog.** Discovery progress now refreshes every 300 ms while waiting (previously the line froze displaying the stale cached proxy), the stale cache is no longer presented as the active route while searching, and opening Web login revalidates the cached pool first whenever the last validation is over 10 minutes old — instead of opening WebView2 against a possibly-dead cached exit.

### Changed

- `test_proxy_route` now reports the real roblox.com latency even when the answer is an HTTP error status (e.g. a Cloudflare 403 still proves reachability).

## v1.4.0 — 2026-12-24

### Changed

- **Singapore auto-discovery rebuilt for speed (Settings → Network route → Auto).** Proxy lists now download in parallel (five sources), candidates are scanned in 240-proxy rounds that stop at the first successful round, and finalists are verified concurrently — a healthy route is normally found in a few seconds instead of tens of seconds, starting in the background right at app launch. Discovery progress is shown live under the WebView2 login dialog (loading lists → probing → Singapore exits → measuring roblox.com speed → verifying), localised in all five languages.

### Added

- **Real-download verification.** Candidates are now ranked by an actual roblox.com fetch through the tunnel (TLS + two GETs) instead of a CONNECT-only probe, and finalists whose real GET through `test_proxy_route` exceeds 6 s are rejected. "Half-dead" public proxies that accept CONNECT but crawl or stall mid-download — the classic cause of a WebView2 login page that never finishes loading — no longer win.
- **Verified proxy pool + instant failover.** Discovery keeps up to three extra verified Singapore exits in `sg-route-cache.json`; startup, refresh ticks and dialog opens race the whole pool in parallel and use the first that answers, swapping in a backup immediately when the winner dies instead of rescanning from scratch. The login dialog also shows the WebView2 page-load state (loading/loaded/stalled) next to the route status.
- **WebView2 page-load watchdog.** While the login window opens, the helper tracks the page `loaded` event and automatically reloads roblox.com/login up to three times if a slow upstream stalls the first load, reporting `stalled` afterwards instead of leaving a blank window.

### Fixed

- Flaky latency-tie handling in discovery: equal measured latencies are now tie-broken deterministically by candidate order (unit-test race on Windows CI).

## v1.3.1 — 2026-12-24

### Added

- **Auto mode for the Singapore route ("always updated", Settings → Route mode → Auto).** Instead of pasting a proxy by hand, RAM now discovers one itself: it downloads public proxy lists, probes candidates, keeps only exits geolocation-confirmed as Singapore, measures CONNECT latency to roblox.com, verifies the winner's exit, then caches it on disk (`sg-route-cache.json`), revalidates it in the background, refreshes it when stale, and swaps automatically when it dies — so the WebView2 login always rides the fastest live Singapore exit found ("siêu mượt" without a system VPN). Custom mode from v1.3.0 is unchanged.
- **Live route status under the WebView2 login dialog.** The login dialog now shows the current route directly below its controls and keeps it updated while open: proxy (password-redacted), exit IP/country, latency in ms, and the last-updated time (or OFF/searching/error states). In Auto mode with no fresh proxy cached, opening Web login first finds the fastest proxy and reports progress in the dialog instead of opening a direct window.
- **Clear intended-use notice.** Settings, the login dialog, README and release notes now state plainly: only enable this feature if you are in Vietnam and Roblox/your ISP blocks your IP or roblox.com; it is not for changing account country/region or bypassing age verification. (`sg_route_mode` setting; new UI strings ship in all five languages.)

### Changed

- Route tests now also report measured latency (ms); while a route is active, WebView2 certificate errors fail closed instead of pywebview's default allow, so an untrusted upstream proxy cannot MITM the proxied login page.

## v1.3.0 — 2026-12-24

### Added

- **Optional Singapore network route (Settings → Network route — Singapore proxy, default OFF).** Users whose ISP blocks the global roblox.com site previously had to run a system-wide VPN just to use Web login. Paste your own Singapore HTTP/HTTPS/SOCKS5 proxy and RAM now routes both the WebView2 login window **and** every API check/launch ticket through a loopback bridge (`ram_app/network_route.py`: HTTP CONNECT + absolute-form forwarding, SOCKS5 with optional auth, HTTP-proxy upstream with optional auth) to that proxy. The WebView gets `--proxy-server` via a narrowly-scoped patch of pywebview 6.2.1's hardcoded `AdditionalBrowserArguments` (fail-closed if the patch cannot apply — the window never silently falls back to a direct connection when the route is on), and the helper process receives the proxy via environment, never argv. A **Test route** button verifies the exit IP/country (Singapore or not) and whether roblox.com answers. RAM owns no Singapore server and ships no proxy of its own; the Roblox game client still connects directly, and proxy hosts are never sent credentials outside the existing HTTPS allowlist. A dead/unreachable route surfaces as an ordinary transport failure (`unknown`, last-known status preserved), never as proof of expiry. The proxy password is stored only in `settings.json` on this PC and is redacted from logs/messages. New settings strings ship in English, Vietnamese, Japanese, Korean, and Simplified Chinese; `--self-check` now also probes that the loopback bridge can start, and the Rust core gains the matching settings defaults.

## v1.2.4 — 2026-12-24

### Fixed

- **Startup crash in the packaged EXE** (`pyi_rth_tkinter`: `Tcl data directory "..._MEIxxxxx\_tcl_data" not found`): the onefile build extracted to `%TEMP%` at launch and could lose its Tcl/Tk data to antivirus or temp cleanup. The build is now **onedir** (EXE + `_internal/` folder, nothing extracted at startup), Tcl/Tk data (`_tcl_data`/`_tk_data`) and `tcl86t.dll`/`tk86t.dll` are bundled explicitly in the spec, and the release workflow fails fast unless `_internal\_tcl_data` and `_internal\_tk_data` exist and the EXE passes `--version`/`--self-check` under a timeout guard (a startup error dialog can no longer hang or slip through). `--self-check` also probes a real Tcl interpreter and Pillow now.

### Changed

- Release layout: the Python app ships as `RAM-<ver>-windows-x64.zip` containing the onedir folder (run `RobloxAccountManager.exe` from the extracted folder and keep `_internal/` beside it) instead of a bare onefile EXE; the `.sha256` sidecar now hashes the zip. `build_exe.bat` echoes the new paths.

## v1.2.3 — 2026-12-24

### Fixed

- **Frozen EXE lost the `idna` codec**, so every HTTPS request (session checks, ticket fetch, refresh) failed with `LookupError: unknown encoding: idna` in the packaged build while source runs stayed green. The PyInstaller spec now bundles the whole `encodings` package, `main.py` imports `encodings.idna` statically, transport failures surface as a clean "missing codec in this build" network error, and release builds must pass the new `RobloxAccountManager.exe --self-check` gate before publishing. Classification is unchanged where it matters: a transport failure is inconclusive (last-known status preserved), never proof of expiry — authoritative expiry still requires the identity endpoint's 401 / cookie invalidation with provenance, so previously stuck accounts revalidate conclusively on the next check.

### Added

- **Rust core standardized into this tree** (`rust/`, crate `ram-core` 1.2.3, adopted from the parallel Rust port): same `accounts.json`/`settings.json` storage and `dpapi:` cookie format (no migration step), loopback HTTP bridge serving the bundled web UI (`ram_app/webui/`). CI gains a `rust-core` job (build all targets, `cargo test`, release build on `windows-latest`), and the release ships `ram-core-1.2.3-windows-x64.zip` (binary + web UI) with a SHA-256 sidecar next to the primary Python EXE. Launching a client and Web login are not ported to Rust yet and answer "not ported" instead of doing nothing; the Python/Tk app remains the primary executable this release.

## v1.2.2 — 2026-12-24

### Added

- **Windows page** (Windows only; inert elsewhere): a third workspace page for the clients RAM launched in the current session.
  - Window layout: auto/grid/fixed-size placement with measured Roblox minimum window sizes (second-pass probe), gap/margin/scale, last-row stretching, multi-monitor and work-area targeting, manual/name/PID ordering, optional borderless windows (original styles restored on RAM close), always-on-top, and account-named titles. Windows overlap gracefully when Roblox will not shrink below its minimum.
  - Anti-AFK: per-window scheduled pulses (5–19 minutes, default 12, jittered) with nudge (cursor-safe mouse move), space, or zoom actions. The foreground window is skipped, focus and cursor position are restored, and only RAM-tracked clients are pulsed.
  - Performance: CPU priority for tracked clients, working-set memory trimming, graphics presets (default/light/lowcpu/lowest) merged into `ClientAppSettings.json` without clobbering unknown user keys, and FPS-cap / in-game-volume writers for `GlobalBasicSettings_*.xml` with readback verification and `.ram-backup` copies. Preset, cap, and volume re-apply automatically before launches.
  - Opt-in auto-relaunch watcher: crashed clients relaunch to their last target with a per-account breaker (max tries, cooldown) and a 60-second pause after mass exits (Roblox updates). Direct launches now also carry `-b <browser-tracker-id>` so spawned processes can be matched back to accounts.
  - All new settings default OFF (anti-AFK, auto-relaunch) or neutral (priority, preset, volume/FPS untouched); Windows-page strings ship in English, Vietnamese, Japanese, Korean, and Simplified Chinese.
- `ram_app/window_manager.py`: platform-guarded Win32 backend (all `ctypes`, no new dependencies) behind a fakeable protocol; layout math, scheduling, adoption, breaker, and file writers are unit-tested with fakes (`tests/test_window_manager.py`).

## v1.0.0 — current source candidate (2026-12-21)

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
