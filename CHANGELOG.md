# Changelog

## Public versioning

- **v1.0.0 is designated as the first GitHub public source candidate** (2026-12-21).
- Internal 3.x candidates predate the public repository and are **not GitHub releases**. The public version reset does not certify those artifacts or establish compatibility with them.

## v1.0.0 — first public source candidate (2026-12-21)

### Added

- Five UI languages: English, Vietnamese, Japanese, Korean, and Simplified Chinese, with English/source fallback and draft-preserving language switches.
- Five built-in themes: Midnight, Catppuccin, Light, Forest, and Sunset.
- Validated data-only JSON themes and runtime code registration that survives theme reloads.
- Optional local PNG logo/header assets with path, signature, size, dimension, and decode checks.
- Accent, font family/size, button style/padding, and animation-speed settings.
- Exact-cookie validation/rejection provenance, encrypted maintenance metadata, validated WebView capture, and fail-closed replacement persistence.
- GitHub CI, security/contributing guides, localization/customization docs, and a release checklist.

### Changed

- Automatic `/v1` session maintenance is **OFF by default** for new/missing settings; explicit existing opt-in is preserved. Opt-out stops new periodic/queued calls but cannot recall an in-flight request.
- `/v2` Renew/recovery remains distinct from `/v1` maintenance and retains inconclusive handling for network/429/5xx/CSRF states.
- Settings is reorganized into language/appearance, PNG, launch, session safety, and advanced sections.
- Primary README is English, with a Vietnamese companion guide.
- Build script uses stable English diagnostics, removes stale outputs, checks the source version, and stops on compilation, Ruff, test, or version-check failure.

### Fixed

- Details scroll position can be clamped to zero when a rebuilt Tk canvas is still 1×1; geometry is now flushed before restoring the saved position.
- Runtime-registered themes are no longer erased by a JSON theme reload.
- Dynamic labels and `textvariable` labels are included in language changes.
- Account names, IDs, raw dialog/status/toast diagnostics, and details drafts are preserved during language switches; only static UI fragments are translated.

### Verification boundary

This source candidate is not a claim that all session-expiry/root-cause issues are fixed. It contains no certified v1.0.0 EXE. Real Windows/WebView2/DPAPI/Roblox behavior remains subject to the checks in `VERIFICATION.md` and `docs/RELEASE_CHECKLIST.md`.

## Internal pre-public history — not GitHub releases

- **Internal v3.4.0:** prepared the five-locale UI, customization, public documentation, and opt-in maintenance default later carried into the v1.0.0 public versioning reset.
- **Internal v3.3.0:** added exact-cookie provenance, encrypted metadata, validated WebView capture, fail-closed persistence, and automatic `/v1` maintenance (default-on at that time).
- **Internal v3.2.0 and earlier:** earlier account/storage/launch/UI candidates. Treat old executables, ZIPs, and diffs as historical material, not current public releases.
