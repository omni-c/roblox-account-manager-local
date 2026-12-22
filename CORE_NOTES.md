# Core authentication and launch notes — v1.0.0

Date: 2026-12-21. This describes the Python implementation in `ram_app/core.py`, `ram_app/session_maintenance.py` and their UI/helper consumers. It is **not evidence that a particular affected account has been repaired or that the reported root cause is known**.

Public versioning starts at **1.0.0**, the first GitHub public source candidate. References to 3.x below are internal pre-public history, not public GitHub releases; the version reset does not certify or establish compatibility with older internal artifacts.

v1.0.0 adds five-language UI catalogs, validated data-only themes/PNG customization, presentation settings, and public-release documentation. These UI changes do not alter the authentication boundaries below. Automatic `/v1` maintenance is now **opt-in by default** for new/missing settings; an explicit existing opt-in is preserved.

## Scope and preserved boundaries

- v3.3.0 added cookie-rotation maintenance, exact-cookie validation/rejection provenance, encrypted schedule metadata, validated WebView capture and fail-closed replacement persistence. v1.0.0 makes that maintenance opt-in for public defaults. The reported “Session expired” root cause remains unconfirmed because no sanitized affected-account evidence was supplied.
- Cookie storage still uses the account model and Windows DPAPI; frozen builds do not fall back to plaintext. Schedule metadata is also DPAPI-encrypted and bound to the exact stored credential.
- Credentialed HTTP requests use exact HTTPS API hosts (`roblox.com`, `www.roblox.com`, `auth.roblox.com`, `users.roblox.com`, and `thumbnails.roblox.com`). Legacy `assetgame.roblox.com` and arbitrary parent-domain suffixes are not credentialed allowlist entries. Anonymous avatar/CDN downloads retain separate explicit suffix rules.
- Direct Windows launch remains `RobloxPlayerBeta.exe --app -t <ticket> -j <joinURL>`. It was not rewritten to a full URI.
- `ROBLOX_singletonMutex`, the separate app mutex, launch queue/cancel behavior, and the optional `RobloxCookies.dat` share-mode lock remain separate mechanisms.
- Logs, exception text and refresh prompts redact cookies, authentication tickets, CSRF tokens and client assertions. New maintenance errors pass through the same redaction boundary.

## Automatic rotation maintenance

The Settings option `session_maintenance` defaults to **off** for new/missing settings and requires explicit opt-in. An existing explicit `true` is preserved during migration. When enabled:

- a 15-minute Tk timer checks due accounts;
- maintenance is due after 6 hours without successful maintenance, within 5 minutes of a known cookie expiry, or when no valid metadata exists;
- an inconclusive result uses a 15-minute retry backoff;
- a launch queues due maintenance before the ticket flow. Disabling the option is checked again when a queued launch executes;
- accounts already confirmed expired are not maintenance targets. Unknown/network state is not relabelled expired.

Opt-out prevents new periodic and queued `/v1` calls. It cannot recall a network request already in flight; that request may finish and its validated result may still be saved. These intervals are implementation choices, not Roblox guarantees. Startup and Settings warn that the endpoint may sign out the current browser/tool session using the same cookie.

Maintenance sends an authenticated, empty-body:

`POST https://auth.roblox.com/v1/session/refresh`

It then validates the exact newest effective credential through the stable identity flow before DPAPI storage or launch use. A final 2xx `/v1` response returning the current value in `.ROBLOSECURITY` can confirm rotation maintenance; a missing final cookie header remains unconfirmed. This is a session-replacing operation, not a read-only probe.

`POST https://auth.roblox.com/v2/session/refresh` remains the distinct Renew/recovery operation. `/v2` still requires a newer final cookie value; same-value renewal remains unconfirmed. Neither flow calls logout-from-all-sessions.

## Authentication classification

| Observation | Meaning in this app |
| --- | --- |
| `401` from `https://users.roblox.com/v1/users/authenticated` | Authoritative rejection for the exact credential used by that response, subject to rotation handling below. |
| Explicit session-cookie deletion, `Max-Age <= 0`, or past `Expires` | Authoritative invalidation evidence for the affected credential; stop retry/fallback and preserve exact provenance. |
| 401/auth-looking response from assertion, ticket or refresh | A hint only. Probe Users with the newest candidate before changing account state or renewing. |
| Users probe network error, non-401 response, redirect, 429/5xx | Inconclusive; do not mark expired and do not refresh solely because of it. |
| CSRF/`Token Validation Failed`/explicit Roblox challenge | Inconclusive unless separate authoritative identity evidence proves rejection/invalidation. |
| Legacy `/my/account/json` login redirect | Not proof of expiry. The legacy endpoint can confirm identity only as a compatibility fallback. |

A rejection of a replacement does **not** prove that an older, unprobed cookie still on disk is expired. `ValidationResult.rejected_cookies` and `LaunchResult.rejected_cookies` retain the exact rejected/invalidated credentials so UI storage state can distinguish these cases. Legacy no-provenance fakes are inferred only for an unchanged direct probe.

## Rotation, expiry and validated state

`HttpResult` separates:

- `request_cookie`: credential used for that particular response;
- `response_rotated_cookie`: replacement issued by that response only;
- `cookie_update`/`rotated_cookie`: newest usable rotation carried across retries;
- `cookie_expiry_update`/`rotated_cookie_expires_at`: expiry attached to that same carried rotation, not an older cookie.

`ValidationResult.validated_cookie` records the credential used by the successful identity response. `validate_cookie_stable` follows final-response rotations for at most four rounds. A Users 200 validates the credential sent on that request, not a newer value in its own `Set-Cookie`; exhausting the rotation bound returns `unknown`, not `valid`.

Expiry is accepted only when its provenance matches the candidate. Malformed replacements cannot donate their expiry to the original cookie. Maintenance metadata likewise cannot inherit another cookie's expiry or successful `maintained_at`.

## Replacement persistence rules

- **Add/Import:** inconclusive unverified save requires an explicit opt-in. Authoritative rejected/invalidated replacements are never saved, even with that opt-in.
- **Web login:** the WebView remains open until identity accepts the exact captured credential. The UI revalidates before saving; an unvalidated final rotation is not saved.
- **Check/Renew/Launch/automatic maintenance:** only an exactly validated replacement is DPAPI-saved automatically. An unvalidated or rejected replacement leaves the previous encrypted cookie in place, sets changed-credential state to `unknown`, clears stale Roblox identity/avatar attribution, and invalidates old schedule metadata. Local alias/description are retained.
- Same-cookie network/429/5xx results can retain last-known identity/state. Confirmed expiration of the exact stored credential remains distinct.
- DPAPI/save failure restores the prior account snapshot where applicable and never marks a replacement valid. An already-requested launch event is not rolled back merely because a later cookie protection step fails.

## Launch sequence

When maintenance is not due/disabled, the existing ticket-first sequence is preserved:

1. Acquire/verify the required multi-instance controller before network activity.
2. `GET https://auth.roblox.com/v1/client-assertion` with the current cookie and website Referer.
3. `POST https://auth.roblox.com/v1/authentication-ticket` with JSON `{"clientAssertion":"..."}` and `RBXAuthenticationNegotiation: 1`.
4. If assertion retrieval fails for a non-deletion reason, still attempt the ticket with `{}` and retain a sanitized warning. Deleted/invalidated session evidence stops this fallback.
5. Require a 2xx response and a valid `rbx-authentication-ticket` header. Reject empty/overlong tickets, whitespace/control characters and `+` (the protocol delimiter).
6. Send the ticket to the launcher. Protocol uses the www `Game/PlaceLauncher.ashx` join URL; direct mode keeps the existing argv.

When due maintenance is enabled, its validated cookie is saved on the Tk main thread before the worker constructs the ticket request. There is still **no unconditional Users prevalidation for every launch**. A successful ticket launch is not itself relabelled as a fresh identity validation.

## Retry, CSRF and concurrency rules

- Safe GET/HEAD/OPTIONS requests may retry transport errors and only HTTP 408, 429, 500, 502, 503 and 504, up to the configured bound. A retry uses any replacement cookie immediately.
- Ticket and refresh POSTs are not blindly retried on transport error, 429 or 5xx because they are not declared idempotent here.
- An authenticated POST retries at most one actual CSRF challenge: HTTP 403, no `Rblx-Challenge-Type`, and a nonempty new `x-csrf-token`. A second challenge is inconclusive rather than looping.
- Maintenance workers perform network I/O sequentially under the existing network lock. Account/DPAPI/file mutations return through the Tk main-thread event queue. A finished maintenance worker is not replaced until its done callback has been dequeued, preventing stale-generation events from leaving busy markers behind.

## Encrypted schedule metadata

`cookie_meta_enc` contains a version, SHA-256 fingerprint of the normalized exact cookie, and optional `maintained_at`, `expires_at`, `retry_after` timestamps. The fingerprint and timestamps are inside the DPAPI payload. Metadata is returned only after successful decryption and exact fingerprint match. UI callers pass `crypto` explicitly; without it, scheduling fails safe as due rather than assuming maintenance recently ran.

## Public UI and customization boundaries

- `ram_app/i18n.py` contains `en`, `vi`, `ja`, `ko`, and `zh` catalogs. Missing entries fall back to English/source text; widget source tracking prevents cumulative translation. Entry drafts, account names, cookies, and arbitrary diagnostic details are not translated: data/diagnostic leaf widgets are excluded from tree localization, while callers translate static fragments only.
- `ram_app/customization.py` accepts only known `#RRGGBB` colors and validated presentation values. JSON themes are data, never executable Python. Invalid files are ignored with warnings.
- Custom JSON files are read from the local `themes` directory (maximum 64 files, 1 MB each). Runtime themes registered through `App.register_theme()` survive JSON reloads.
- PNGs are copied into the local asset vault and checked for basename/path confinement, symlinks, PNG signature/IHDR, an 8 MB file limit, 4096 px per side, and 16 MP total. Settings import also decodes/verifies the image and removes a broken copy. Logo/header images are optional and local.
- Font family/size, button style/padding, and animation speed are validated on settings load and in the Settings dialog. Custom-theme presentation values take precedence while that theme is selected; built-ins restore global values.
- Public v1.0.0 defaults do not add VPN/proxy/fake-IP, region/age verification bypass, or any other Roblox security-control evasion.

## Verification boundary

Unit tests use fake HTTP responses, fake launchers and Tk under Xvfb. They cover `/v1` empty POST and `/v1` versus `/v2` semantics, stable rotation bounds, exact validated/rejected cookie provenance, expiry/metadata binding, inconclusive network states, redaction, fail-closed persistence, WebView capture logic, scheduler due/retry/opt-out behavior and launch-before/after-maintenance ordering.

They do **not** prove real WebView2 login, .NET loading, Windows DPAPI, named-mutex behavior, cookie-share-mode locking, Roblox protocol/direct join behavior, live rate limits, or the root cause of the reported accounts. Those require sanitized real Windows/Roblox testing. See `VERIFICATION.md` for executed checks and artifact status.

## References consulted

- Roblox DevForum cookie-format/rotation announcement and staff guidance: <https://devforum.roblox.com/t/upcoming-roblosecurity-cookie-format-changes/4328913> (including the 2026-05-19 staff recommendation for periodic authenticated empty-body `/v1/session/refresh`).
- Roblox public authentication reference: <https://create.roblox.com/docs/cloud/reference/domains/auth> (current-session refresh semantics).
- `sleaze5/RobloxAccountManager` at `8245f60397b5eead5a4469d293cf43f0c86c1e1f`.
- `6E6B/bonsai` at `fbda2d6edaca9ea1ccc0dcd2dc2fe97b36c2c188`.
- `Pozit1vchic/Hive-Account-Instance` at `77966c957aa02e62785c0b43d9cc01eeba25e333`.

These are interoperability references, not live proof for the reported accounts. License/provenance details are in `THIRD_PARTY_NOTICES.txt`.
