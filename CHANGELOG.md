# Changelog

## Publication boundary

- **v1.0.0 is the current source-candidate version.** Earlier local working labels and internal 3.x candidates are not public releases. This file does not assert that a public release or publication has occurred.
- Internal 3.x artifacts predate the public repository and are not certified by, or automatically compatible with, this source candidate.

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
