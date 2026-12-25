# Changelog

## Publication boundary

- **v1.0.1 is the current version.** v1.0.0 is the previous public release; these are the only two public releases. Earlier local working labels and internal 3.x candidates are not public releases.
- Internal 3.x artifacts predate the public repository and are not certified by, or automatically compatible with, this source candidate.

## v1.0.1 — 2026-12-24

### Added

- **Optional Singapore network route (OFF by default — only for Vietnam users whose IP/ISP is blocked from roblox.com).** Custom mode accepts a user-pasted Singapore HTTP/SOCKS5 proxy. **Auto** mode discovers one itself: public proxy lists download in parallel, candidates are probed in fast rounds and kept only when geolocation confirms a Singapore exit, finalists are measured with real roblox.com GETs plus a six-way parallel burst-load test (the concurrency profile of a real Chromium page load), and the winner plus verified backups are cached as a small pool (`sg-route-cache.json`) that is raced on startup/refresh for instant failover. Discovery shows live per-stage progress under the WebView2 login dialog; slow-but-working exits are ranked rather than hard-rejected when nothing faster exists, and a cache older than 10 minutes is revalidated before WebView2 opens. RAM owns no Singapore server; certificate errors fail closed while proxied and a dead route stays a transport failure — never a false "Session expired".
- **WebView2 login watchdog.** The login helper waits for the actual login form (password field via JS) instead of only the document loaded event, auto-reloads a stalled page up to three times (falling back to the document signal if JS is unavailable), and a page that still stalls triggers a background rediscovery that the running window picks up in place without reopening.
- **Rust core** (`rust/`, crate `ram-core`): same on-disk format, CI-tested with `cargo test`, shipped as `ram-core-1.0.1-windows-x64.zip` alongside the primary Python EXE. Also included: the Windows page (client window layout, anti-AFK, CPU/memory/graphics helpers, crash watcher — all OFF by default).

### Changed

- **Stable-port bridge with in-bridge upstream failover.** The loopback bridge keeps one stable port for the entire route session and holds the whole verified pool (winner + backups) internally: each CONNECT/absolute-form request tries the preferred upstream first, then the backups in order (remembering whichever upstream last worked). When the winner changes the pool is updated in place — the bridge no longer restarts on a new port and strands the open WebView2 window on a dead listener. API session checks share the same bridge and fail over identically. When Chromium cancels a request the upstream socket is shut down immediately instead of blocking a pump thread.
- The frozen Windows build is an onedir package with bundled Tcl/Tk data and the full `encodings` package; release builds must pass the `--self-check` codec gate, and transport failures surface as clean network errors (inconclusive, never proof of expiry).

### Fixed

- Fixed `ERR_TUNNEL_CONNECTION_FAILED` / bridge 502 errors when the winning public proxy died or started refusing tunnels after discovery: tunnel opens now fail over to the verified backups inside the same bridge request instead of surfacing an error page.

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
