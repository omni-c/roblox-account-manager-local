# Core authentication and launch notes — v1.4.0

Date: 2026-12-22 (v1.4.0); authentication core first documented 2026-12-21. This describes the Python implementation in `ram_app/core.py`, `ram_app/session_maintenance.py` and their UI/helper consumers. It is **not evidence that a particular affected account has been repaired or that the reported root cause is known**.

**v1.4.0 is the single current source-candidate version.** It adds a pastel dashboard, a Running sessions page (local process enumeration, `last_pid` matching and an explicit terminate) and session health on top of v1.0.0: a local egress fingerprint, failure classification, a bounded read-only re-check before an account is labelled expired, a pause of automatic `/v1` maintenance while the egress differs from the last verified session, and a queued/one-click Re-login that preserves the account entry. v1.0.0 remains the previously reviewed source candidate. It includes five-language UI catalogs, validated data-only themes/PNG customization, presentation settings, explicit Web re-login, Last check labeling, No-default consequential confirmations, reduced local polling intervals, and a strict helper result schema. It also hardens cookie-header scope/ambiguity handling, protected backups and legacy migration, helper transport, redaction contexts, and worker-generation guards. Polling changes are not live Roblox performance measurements, and these code-level fixes do not establish the cause of the three reported `Expired` rows.

Earlier local working labels and the 3.x references below are internal pre-public history, not public releases; they do not certify or establish compatibility with older internal artifacts. No public release is asserted here. Automatic `/v1` maintenance is **opt-in by default** for new/missing settings; an explicit existing opt-in is preserved.

## Scope and preserved boundaries

- v3.3.0 added cookie-rotation maintenance, exact-cookie validation/rejection provenance, encrypted schedule metadata, validated WebView capture and fail-closed replacement persistence. v1.0.0 makes that maintenance opt-in for public defaults. The reported “Session expired” root cause remains unconfirmed because no sanitized affected-account evidence was supplied.
- Cookie storage still uses the account model and Windows DPAPI; frozen builds do not fall back to plaintext. Schedule metadata is also DPAPI-encrypted and bound to the exact stored credential.
- Credentialed HTTP requests use exact HTTPS API hosts (`roblox.com`, `www.roblox.com`, `auth.roblox.com`, `users.roblox.com`, and `thumbnails.roblox.com`). Legacy `assetgame.roblox.com` and arbitrary parent-domain suffixes are not credentialed allowlist entries. Anonymous avatar/CDN downloads retain separate explicit suffix rules.
- Direct Windows launch remains `RobloxPlayerBeta.exe --app -t <ticket> -j <joinURL>`. It was not rewritten to a full URI.
- `ROBLOX_singletonMutex`, the separate app mutex, launch queue/cancel behavior, and the optional `RobloxCookies.dat` share-mode lock remain separate mechanisms.
- Logs, exception text and refresh prompts redact cookies, authentication tickets, CSRF tokens and client assertions. Named cookie fields are covered in headers and quoted/unquoted JSON contexts, including `cookie`, `cookie_enc` and `cookie_meta_enc`; known warning-prefix, `GgIQAQ.` and long hexadecimal forms are also covered. **Limit:** an arbitrary future cookie format in unrestricted free prose cannot be identified reliably, so redaction never replaces manual review before sharing an export.
- AccountStore alone may decrypt legacy plaintext/base64 credential fields for migration. Web helper success results must use the current `dpapi:` envelope; `b64:`, `dev-only:` and raw values are rejected at that process boundary.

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

## Smart re-login and launch retries (v1.2.0)

- **Pure decision tables.** `ram_app/workflow.py` owns the queue order, skip reasons, outcome
  vocabulary and retry policy. The UI keeps only side effects (open a window, launch, toast), which
  is why these paths are now unit-tested: a queue that stalls or an account that silently drops out
  used to be invisible to tests.
- **Outcome accounting.** A login window is classified when it closes by looking at the stored
  session state (`valid` -> signed in, anything else -> still open). The run reports the count, and
  a skipped account (already valid, busy, gone) is logged with the reason instead of being opened.
- **Launch intent.** `pending_launch_ids` is set only when the queue was started by a Launch click
  and cleared as soon as the queue drains, so a successful sign-in resumes the original goal.
- **Retry boundary.** Only `worker_error` and `ticket_failed` with no status or 5xx are retried, once.
  A retry is refused when the result carries `auth_error`, `rejected_cookies`, or a rotated
  (`cookie_update`) credential: repeating those would either be pointless or might spend the session
  the user still has. 429 is deliberately excluded.
- **One prompt per batch.** `_batch_expired_prompts` bounds the mid-launch recovery prompt so a
  ten-account launch cannot stack ten modals; the remaining accounts are logged for the Re-login
  action instead.
- **Egress guard before launch (v1.2.1).** When the current fingerprint differs from the one that
  verified a session, `launch_accounts` asks *Yes = sign in again first / No = launch anyway /
  Cancel = nothing* before queueing, because that is the moment a session dies. Choosing Yes routes
  the affected rows through `_queue_relogin(..., force=True)`, so a row that still says `valid` (it
  was verified elsewhere) is not skipped by `relogin_skip_reason`.
- **Dialog identity.** `open_web_login` can return the *other* focused dialog; the queue only
  continues for a `WebLoginDialog`, otherwise the account is re-queued and the wait is logged.

## Session health, egress change and re-checks (v1.1.0)

Roblox binds a login session to the IP address that created it. A VPN toggle, a Wi-Fi/hotspot switch or a new ISP address can make Roblox end that session; no client can revive it. `ram_app/session_health.py` adds the honest counterpart:

- **Local egress fingerprint.** A UDP `connect()` to a unicast address asks the OS which local address the default route would use and sends no packet. The address is hashed to 12 hex characters; the raw address is never stored and no third-party IP service is contacted. Loopback/wildcard answers and probe failures yield `""`, which callers treat as *unknown*, never as *changed*.
- **Recorded provenance.** A successful validation, maintenance, renewal, launch or Web login records `last_valid_at` and `valid_network` on the account, plus a `session_note` code. These fields are non-secret, length-capped by `normalize_account`, and are only bookkeeping — they never substitute for exact-cookie validation.
- **Automatic-probe gate.** `automatic_probe_allowed()` blocks automatic `/v1` maintenance when the current fingerprint differs from `valid_network`, and for accounts already confirmed expired. A due pre-launch maintenance job is not queued in that state. Manual Check, Renew and Re-login remain explicit user actions.
- **Batch-check confirmation.** `App.check_accounts` asks (default No) before probing more than one session whose egress moved, because a batch of identity requests from a new address is what can end several sessions at once. The prompt is skipped for silent/timer callers and for a single account; it changes no stored state when declined.
- **Report export.** `session_health.build_report` renders a plain-text diagnosis from stored facts only. Cookie fields are never read; `sanitize_error` applies `redact_text` and then a whitelist (HTTP numbers, status words, known diagnosis words), so unknown identifiers become `<redacted>`. The report leaves the machine, so it is treated as untrusted output.
- **Automatic re-render.** `App._refresh_session_doctor` holds a single pending `after` timer (400 ms); every row repaint calls it, and `_run_doctor_refresh` only re-renders a live `SessionDoctorDialog`. Rebuilding forty cards once per batch is cheaper than forty rebuilds, and a destroyed dialog is skipped.
- **Startup state line.** `App._report_startup_session_state` logs the network code once at launch when the egress moved, and how many sessions are expired, so a VPN change between runs is explained instead of silently reddening rows.
- **Template formatting guarantee.** `Translator.tr` formats the fallback source template too (`_format_source`, tolerant of stray braces). Without it, a string missing from a catalog rendered literal `{placeholder}` text — the bug the `tests/test_i18n_fallback.py` suite pins down. `ram_app.i18n` now imports without Tk so that logic is testable headlessly.
- **Bounded rejection re-check.** `recheck_rejection()` repeats only `GET /v1/users/authenticated` — idempotent and read-only — at most twice when a recently verified account (or one whose egress just moved) receives `401`. A later success wins; otherwise the original rejection object is returned unchanged, so exact-cookie provenance and error evidence are preserved. Network, 429/5xx, CSRF and ambiguity are never upgraded to `expired` by this path.
- **Diagnosis.** `diagnose_validation()`/`describe_account()` map evidence to a code, severity, title and advice (`expired_network`, `expired_recent`, `expired`, `network`, `rate_limit`, `challenge`, `ambiguous`, `unverified_rotation`, `network_changed`, `valid`). Advice strings are i18n keys; unknown languages fall back to English.
- **Recovery.** The Session Doctor dialog and the `Re-login expired` action queue one isolated WebView2 login per expired account and keep the entry, alias, description and BrowserTrackerID. Launching a confirmed-expired account offers Re-login instead of spending a ticket attempt.

**Limits, stated explicitly:** the fingerprint is a local heuristic; an ISP-side public-IP change that leaves the adapter unchanged is invisible. Nothing here prevents, reverses or works around a server-side revocation, and it is not VPN/proxy/fake-IP functionality — it observes the local route so the app does not add a session-replacing request from a new address right after the address moved.

## Authentication classification

| Observation | Meaning in this app |
| --- | --- |
| `401` from `https://users.roblox.com/v1/users/authenticated` | Authoritative rejection for the exact credential used by that response, subject to rotation handling below. |
| Unambiguous, applicable session-cookie deletion, `Max-Age <= 0`, or past `Expires` | Authoritative invalidation evidence for the affected credential; stop retry/fallback and preserve exact provenance. Conflicting headers instead remain inconclusive. |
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
- `cookie_expiry_update`/`rotated_cookie_expires_at`: expiry attached to that same carried rotation, not an older cookie;
- `response_cookie_ambiguous`/`ApiResult.cookie_ambiguous`/`ValidationResult.cookie_ambiguous`: conflicting or malformed applicable cookie evidence is inconclusive, not deletion or proof of expiry. Both result fields are appended after the legacy positional fields.

For session `Set-Cookie`, RAM evaluates Domain/host-only/Path against the HTTPS request URL. Unrelated domains and paths that do not path-match are ignored. Identical duplicates in one scope are accepted; different values, rotation versus deletion, duplicate Domain/Path/Max-Age/Expires attributes, malformed applicable values/expiry, combined comma-separated credentials, or multiple applicable scopes are ambiguous in **both header orders**. Ambiguity stops retry, stable-validation rotation chasing, assertion/ticket fallback, launch, maintenance, manual renewal and replacement-save decisions. It never becomes `cookie_invalidated=True` and carries no usable replacement candidate. This is deliberately conservative because RAM stores one credential value rather than a complete browser cookie jar; it is not a blanket first- or last-header-wins rule.

`ValidationResult.validated_cookie` records the credential used by the successful identity response. `validate_cookie_stable` follows final-response rotations for at most four rounds. A Users 200 validates the credential sent on that request, not a newer value in its own `Set-Cookie`; exhausting the rotation bound returns `unknown`, not `valid`.

Expiry is accepted only when its provenance matches the candidate. Malformed replacements cannot donate their expiry to the original cookie. Maintenance metadata likewise cannot inherit another cookie's expiry or successful `maintained_at`.

## Replacement persistence rules

- **Add/Import:** inconclusive unverified save requires an explicit opt-in. Authoritative rejected/invalidated replacements are never saved, even with that opt-in.
- **Web login:** the WebView remains open until identity accepts the exact captured credential. The UI revalidates before saving; an unvalidated final rotation is not saved.
- **Check/Renew/Launch/automatic maintenance:** only an exactly validated replacement is DPAPI-saved automatically. An unvalidated or rejected replacement leaves the previous encrypted cookie in place, sets changed-credential state to `unknown`, clears stale Roblox identity/avatar attribution, and invalidates old schedule metadata. Local alias/description are retained.
- Same-cookie network/429/5xx results can retain last-known identity/state. Confirmed expiration of the exact stored credential remains distinct.
- DPAPI/save failure restores the prior account snapshot where applicable and never marks a replacement valid. An already-requested launch event is not rolled back merely because a later cookie protection step fails.

## Protected storage and backup policy

- `_atomic_write_bytes()` never chooses backup bytes itself. AccountStore explicitly supplies a normalized/protected snapshot and a separate write/skip decision; `None` never means “copy the previous raw file.”
- A valid previous account list is normalized and both `cookie_enc` and `cookie_meta_enc` are migrated before it becomes `.bak`. Unknown account fields are retained. A protection error on a valid main aborts the save before either file changes.
- Malformed JSON, a non-list main, or an invalid account entry is not copied over a known-good backup. Recovery preserves corrupt-main evidence. A legacy main or a legacy backup used for recovery is atomically re-encrypted before its accounts are returned. If a readable, valid main cannot be protected/migrated, storage opens read-only and never substitutes an older backup or labels that valid main as corrupt. An unused older backup is replaced by a protected snapshot on the next successful save.

## Launch sequence

When maintenance is not due/disabled, the existing ticket-first sequence is preserved:

1. Acquire/verify the required multi-instance controller before network activity.
2. `GET https://auth.roblox.com/v1/client-assertion` with the current cookie and website Referer.
3. `POST https://auth.roblox.com/v1/authentication-ticket` with JSON `{"clientAssertion":"..."}` and `RBXAuthenticationNegotiation: 1`.
4. If assertion retrieval fails for a non-deletion, non-ambiguous reason, still attempt the ticket with `{}` and retain a sanitized warning. Deleted/invalidated or ambiguous session evidence stops this fallback.
5. Require a 2xx response and a valid `rbx-authentication-ticket` header. Reject empty/overlong tickets, whitespace/control characters and `+` (the protocol delimiter).
6. Send the ticket to the launcher. Protocol uses the www `Game/PlaceLauncher.ashx` join URL; direct mode keeps the existing argv.

When due maintenance is enabled, its validated cookie is saved on the Tk main thread before the worker constructs the ticket request. There is still **no unconditional Users prevalidation for every launch**. A successful ticket launch is not itself relabelled as a fresh identity validation.

## Retry, CSRF and concurrency rules

- Safe GET/HEAD/OPTIONS requests may retry transport errors and only HTTP 408, 429, 500, 502, 503 and 504, up to the configured bound. A retry uses any replacement cookie immediately.
- Ticket and refresh POSTs are not blindly retried on transport error, 429 or 5xx because they are not declared idempotent here.
- An authenticated POST retries at most one actual CSRF challenge: HTTP 403, no `Rblx-Challenge-Type`, and a nonempty new `x-csrf-token`. A second challenge is inconclusive rather than looping.
- Maintenance workers perform network I/O sequentially under the existing network lock. Account/DPAPI/file mutations return through the Tk main-thread event queue. Check, launch and maintenance callbacks carry generation IDs; stale result/progress/cancel/prompt events cannot clear busy markers or overwrite newer account state. A finished worker is not replaced until its done callback has been dequeued.

## Encrypted schedule metadata

`cookie_meta_enc` contains a version, SHA-256 fingerprint of the normalized exact cookie, and optional `maintained_at`, `expires_at`, `retry_after` timestamps. The fingerprint and timestamps are inside the DPAPI payload. Metadata is returned only after successful decryption and exact fingerprint match. UI callers pass `crypto` explicitly; without it, scheduling fails safe as due rather than assuming maintenance recently ran.

## Public UI and customization boundaries

- `ram_app/i18n.py` contains `en`, `vi`, `ja`, `ko`, and `zh` catalogs. Missing entries fall back to English/source text; widget source tracking prevents cumulative translation. Entry drafts, account names, cookies, and arbitrary diagnostic details are not translated: data/diagnostic leaf widgets are excluded from tree localization, while callers translate static fragments only.
- `ram_app/customization.py` accepts only known `#RRGGBB` colors and validated presentation values. JSON themes are data, never executable Python. Invalid files are ignored with warnings.
- Custom JSON files are read from the local `themes` directory (maximum 64 files, 1 MB each). Runtime themes registered through `App.register_theme()` survive JSON reloads.
- PNGs are copied into the local asset vault and checked for basename/path confinement, symlinks, PNG signature/IHDR, an 8 MB file limit, 4096 px per side, and 16 MP total. Settings import also decodes/verifies the image and removes a broken copy. Logo/header images are optional and local.
- Font family/size, button style/padding, and animation speed are validated on settings load and in the Settings dialog. Custom-theme presentation values take precedence while that theme is selected; built-ins restore global values.
- Public v1.0.0+ defaults do not add VPN/proxy/fake-IP, region/age verification bypass, or any other Roblox security-control evasion. The v1.1.0 egress fingerprint is a read-only local routing observation used to *avoid* provoking a revocation; it does not change, hide or route traffic.

## Verification boundary

Unit tests use fake HTTP responses, fake launchers and Tk under Xvfb. The v1.0.0 working-source acceptance suite contained **203 tests**; v1.1.0 adds pure-logic tests for the fingerprint/tracker/diagnosis/gate/re-check and Tk tests for health recording, maintenance pausing, launch-to-Re-login, the queue and the Session Doctor; v1.2.0 adds pure-logic tests for queue planning/skip/outcome/retry policy and Tk tests for skip-on-valid, finish-and-launch, per-batch prompting, the pre-flight log line, the banner and clipboard copy, so the total must be re-measured by CI (it is not asserted here). Coverage includes `/v1` empty POST and `/v1` versus `/v2` semantics, stable rotation bounds, exact validated/rejected cookie provenance, expiry/metadata binding, both-order duplicate/scope/attribute ambiguity, combined-cookie rejection, ambiguity stop guards across validation/launch/maintenance/manual renewal, inconclusive network states, contextual redaction, explicit backup snapshot/skip and legacy migration, valid-main migration failure, unknown-field round-trip, helper plaintext rejection, WebView capture logic, stale worker callbacks, scheduler due/retry/opt-out behavior and launch-before/after-maintenance ordering. Exact duration and log paths are recorded externally.

They do **not** prove real WebView2 login, .NET loading, Windows DPAPI, named-mutex behavior, cookie-share-mode locking, Roblox protocol/direct join behavior, live rate limits, or the root cause of the reported accounts. Those require sanitized real Windows/Roblox testing. See `VERIFICATION.md` for working-source checks and boundaries; hash-specific clean-replay/artifact evidence is separate.

## References consulted

- RFC 6265 cookie Domain/Path and same-name scope rules: <https://www.rfc-editor.org/rfc/rfc6265.html>. RAM's single-value ambiguity policy is deliberately more conservative than selecting an arbitrary header order.
- Roblox DevForum cookie-format/rotation announcement and staff guidance: <https://devforum.roblox.com/t/upcoming-roblosecurity-cookie-format-changes/4328913> (including the 2026-05-19 staff recommendation for periodic authenticated empty-body `/v1/session/refresh`).
- Roblox public authentication reference: <https://create.roblox.com/docs/cloud/reference/domains/auth> (current-session refresh semantics).
- `sleaze5/RobloxAccountManager` at `8245f60397b5eead5a4469d293cf43f0c86c1e1f`.
- `6E6B/bonsai` at `fbda2d6edaca9ea1ccc0dcd2dc2fe97b36c2c188`.
- `Pozit1vchic/Hive-Account-Instance` at `77966c957aa02e62785c0b43d9cc01eeba25e333`.

These are interoperability references, not live proof for the reported accounts. License/provenance details are in `THIRD_PARTY_NOTICES.txt`.
