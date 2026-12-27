# Core authentication and launch notes — v1.0.0

Date: 2026-12-21. This describes the Python implementation in `ram_app/core.py`, `ram_app/session_maintenance.py` and their UI/helper consumers. It is **not evidence that a particular affected account has been repaired or that the reported root cause is known**.

**v1.0.0 is the single current source-candidate version.** It includes five-language UI catalogs, validated data-only themes/PNG customization, presentation settings, explicit Web re-login, Last check labeling, No-default consequential confirmations, reduced local polling intervals, and a strict helper result schema. It also hardens cookie-header scope/ambiguity handling, protected backups and legacy migration, helper transport, redaction contexts, and worker-generation guards. Polling changes are not live Roblox performance measurements, and these code-level fixes do not establish the cause of the three reported `Expired` rows.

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
- Public v1.0.0 defaults do not add VPN/proxy/fake-IP, region/age verification bypass, or any other Roblox security-control evasion. v1.1.1 adds an opt-in (default OFF) Singapore proxy route for RAM's own WebView2/API traffic only, through a loopback bridge (`ram_app/network_route.py`): either a custom HTTP/SOCKS5 proxy the user pastes in, or a built-in **auto** mode that discovers live Singapore exits from public proxy lists (parallel list downloads → TCP probe → geolocation filter → real roblox.com GET timing and a parallel burst-load test → exit verification), caches a small verified pool on disk, races/revalidates it in the background, and shows live route status (proxy, exit IP, ms, updated time, per-stage discovery progress) under the WebView2 login dialog. The loopback bridge keeps one stable port for the whole route session and fails tunnels over inside the bridge across the pool (remembering the last working upstream), so a proxy dying mid-session no longer breaks the already-open WebView2 window or API checks; the WebView watchdog waits for the actual login form instead of only the document loaded event, reloads automatically when the page stalls, and a stalled page triggers a background rediscovery that the running window picks up in place. RAM ships no VPN/proxy server of its own (auto mode uses third-party public proxies over TLS tunnels only, with certificate errors fail-closed while proxied), the game client still connects directly, route failures stay transport-inconclusive, and account region/age settings are untouched. Discovery keeps collecting verified backups across candidate chunks until the pool has at least five exits (up to ten finalists are burst-verified per chunk; the cache keeps the winner plus up to nine backups), the bridge retries transient refusals with backoff and races a second pass after fast refusals, auto mode schedules capped background top-up searches while the pool stays thin, and the WebView watchdog reloads Chromium error pages immediately instead of waiting out the readiness deadline, the bridge tracks recent tunnel-open times per upstream and races immediately (promoting the fastest recent upstream) when the preferred one measures slow, finalists are ranked by a smoothness score (average burst latency plus burst jitter — fast and steady beats fast-but-spiky), the preferred-upstream quick try scales with measured open time (0.5s floor), and tunnel sockets use TCP_NODELAY plus SO_KEEPALIVE, and the login dialog stops waiting after 5 seconds to open WebView2 on the current pool while discovery finishes in the background. The Windows page also gains an anti-AFK upgrade (proportional jitter capped safely below Roblox's idle kick, plus a rotating pulse action), repeating macro presets for tracked clients, and a one-click restore of RAM-modified settings files from backups kept in RAM's own folder (settings files are only written on a real value change — numeric-aware comparison so Roblox's float formatting never triggers a rewrite loop — and the XML writers stay out of the way while a client is running, since a running client rewrites that file from memory on exit). Session maintenance dispatch is de-synchronized per account: a deterministic account-id-based spread staggers first-ever maintenance across the current 6-hour window and adds a stable 0–30 minute offset to every recurring due time, the maintenance worker spaces accounts with jittered waits instead of a fixed metronome, failed maintenance backs off by failure kind (429 → 45 min, transport → 30 min, other → 15 min), the shared HTTP retry path honors `Retry-After` in both numeric and HTTP-date forms (capped at 15 s), the launch queue jitters its inter-client delay around the configured value, and anti-AFK pokes use jittered inter-window gaps. Expiry classification stays strict and is now also time-gated (v1.3.2): only an authoritative identity-endpoint rejection of the exact stored cookie (or an explicit invalidation chain) counts at all, and it marks the account expired only when it repeats in an independent probe at least 2 minutes after the first (evidence lives in the DPAPI cookie metadata, so strikes reset when the credential rotates; any validated probe clears them). A first rejection is a strike — last-known status is kept (surfaced as "Valid · rechecking") and a background recheck probes the account again in a fresh window, confirming expiry only on a repeat rejection. Network errors, 429/5xx, timeouts, parse failures, CSRF/challenges, legacy-endpoint results, ambiguous cookie scope, and rejection of only a replacement rotation remain inconclusive and preserve last-known status and the stored cookie; an inconclusive maintenance result at launch no longer blocks launching with the stored session (only a confirmed rejection aborts). The launch flow also retries the ticket twice with spacing when the identity probe still validates the session (the exit-IP-just-changed pattern) before considering refresh; mirror keydowns that no target accepted are not marked held but retried by the next auto-repeat after a 250 ms window, stop-flush falls back to the last known targets, and dropped mirror events are counted for diagnostics. Input link (mirror, OFF by default) optionally broadcasts keyboard and click input from the focused tracked Roblox window to every other tracked window at the same relative client position via low-level hooks (injected events ignored so anti-AFK/macro pulses are not re-mirrored; the focused window's own input is never altered). Delivery is state-based (rewritten in v1.1.0 after per-repeat delivery stuttered badly): the engine tracks physically held keys/buttons and delivers only press/release edges, so auto-repeat while holding causes zero delivery work and a held key stays held in every target until release. Focus-switch delivery is the default — a target window is foregrounded only on an edge and receives real `SendInput` input at the mapped client position (Roblox clients ignore posted messages in background windows), then focus is restored to the source window and the physical cursor is put back where it was; clicks are one atomic move+press batch per target, pure moves and drags are not mirrored in this mode, an optional hold-refresh sweep (150/300 ms, default off) re-asserts held keys for clients that clear key state on focus loss, and stopping the mirror flushes keyups/button-ups so nothing sticks in a target (releases still clean up after an Alt-Tab away mid-hold, while presses starting outside a tracked window are never mirrored). A no-switch PostMessage mode remains as an option and additionally mirrors drag moves while a button is held; a live status line in the Windows page shows linked-window count, mirrored-event count and currently held keys while hook failures surface the missing-function text. The Win32 backend also configures each API function independently, so one missing export degrades a single feature instead of disabling all window control, and surfaces the real init error in the log. Native Windows x64 and ARM64 (windows-11-arm runner) release builds are produced by a release matrix and published as four assets only — a single-file EXE (RAM_ONEFILE=1 spec mode; runs right after download) plus the onedir ZIP for each architecture — attached by a separate publish job; source archive, ram-core packages, and SHA-256 sidecars are no longer release assets (the GitHub tag archive and per-asset digests remain). The WebView2 helper is handed the UI-process pool bridge loopback URL (never the winning upstream URL directly — that silently downgraded the login window to a single-upstream bridge with no failover), the cache pool is revalidated with the same parallel burst test as discovery instead of a single GET, bridge races fan out in stages of at most four upstreams so Chromium's connection burst cannot storm the public proxies, and connections race immediately until the first measured tunnel time seeds the EMA. UI copy limits the feature to Vietnam users whose IP/ISP is blocked from roblox.com.

## Verification boundary

Unit tests use fake HTTP responses, fake launchers and Tk under Xvfb. The current v1.4.3 working-source acceptance suite contains **387 tests** (including loopback SOCKS5/HTTP-CONNECT bridge tests for the Singapore route). Coverage includes `/v1` empty POST and `/v1` versus `/v2` semantics, stable rotation bounds, exact validated/rejected cookie provenance, expiry/metadata binding, both-order duplicate/scope/attribute ambiguity, combined-cookie rejection, ambiguity stop guards across validation/launch/maintenance/manual renewal, inconclusive network states, contextual redaction, explicit backup snapshot/skip and legacy migration, valid-main migration failure, unknown-field round-trip, helper plaintext rejection, WebView capture logic, stale worker callbacks, scheduler due/retry/opt-out behavior, the two-strike expiry gate with automatic rechecks, the network-context expiry verdict (rejections from a network the cookie never validated on are inconclusive, never strikes) and maintenance deferral on foreign networks, deadline-bounded Singapore discovery/verification and a global bridge failover budget so a dead proxy pool fails fast instead of spinning the login window forever, launch paths that never write Roblox's own settings files (preset/FPS/volume only via explicit Apply, ClientAppSettings only in the per-user LocalAppData location, legacy beside-exe cleanup on restore, 773 cookie-file lock off by default), ticket retry while identity stays valid, launch-before/after-maintenance ordering, mirror held-state retry/flush fallbacks, MAIN-account bulk-select protection/exclusivity, unused-age calculation, opt-in Discord webhook gating (disabled/non-Discord URLs stay silent), and DPAPI vault backup round-trip/merge duplicate rules. Exact duration and log paths are recorded externally.

They do **not** prove real WebView2 login, .NET loading, Windows DPAPI, named-mutex behavior, cookie-share-mode locking, Roblox protocol/direct join behavior, live rate limits, or the root cause of the reported accounts. Those require sanitized real Windows/Roblox testing. See `VERIFICATION.md` for working-source checks and boundaries; hash-specific clean-replay/artifact evidence is separate.

## References consulted

- RFC 6265 cookie Domain/Path and same-name scope rules: <https://www.rfc-editor.org/rfc/rfc6265.html>. RAM's single-value ambiguity policy is deliberately more conservative than selecting an arbitrary header order.
- Roblox DevForum cookie-format/rotation announcement and staff guidance: <https://devforum.roblox.com/t/upcoming-roblosecurity-cookie-format-changes/4328913> (including the 2026-05-19 staff recommendation for periodic authenticated empty-body `/v1/session/refresh`).
- Roblox public authentication reference: <https://create.roblox.com/docs/cloud/reference/domains/auth> (current-session refresh semantics).
- `sleaze5/RobloxAccountManager` at `8245f60397b5eead5a4469d293cf43f0c86c1e1f`.
- `6E6B/bonsai` at `fbda2d6edaca9ea1ccc0dcd2dc2fe97b36c2c188`.
- `Pozit1vchic/Hive-Account-Instance` at `77966c957aa02e62785c0b43d9cc01eeba25e333`.

These are interoperability references, not live proof for the reported accounts. License/provenance details are in `THIRD_PARTY_NOTICES.txt`.

## Research notes (RAM v1.3.3)

Compared with other public Roblox account managers (studied 2026-12 via GitHub):

- **ic3w0lf22/Roblox-Account-Manager** (the original RAM, 891 stars): multi-instance is
  **off by default** because a Byfron (anti-cheat) developer said multiple clients may be
  considered malicious behaviour; accounts unused for 20+ days show a yellow/red "age" dot.
- **inspectsoftware/RoALT** (Rust, 78 stars): the MAIN account is excluded from select-all so a
  batch never takes it by accident; Discord webhook alerts (opt-in, encrypted) for crashes,
  disconnects and sign-in problems; performance settings apply only on explicit Apply;
  warns its own rules: bots/automation accounts can be banned.
- **evanovar/RobloxAccountManager** (Python, 112 stars): password-encrypted account backup
  export/import; also holds `ROBLOX_singletonMutex` for multi-instance (same approach as RAM).

Adopted for v1.3.3: multi-instance default off; main-account protection from bulk actions;
unused-age dot; opt-in Discord webhook alerts; DPAPI-encrypted vault backup export/import.
All other managers likewise never write decrypted data outside their own folder and keep
cookies encrypted at rest — RAM's DPAPI store already matches that bar.

## Footprint inventory (v1.3.4)

Everything RAM touches outside its own folder (`%LOCALAPPDATA%\RobloxAccountManager`):

- **At launch: nothing.** No Roblox file is written, no lock held, no input sent.
  The only Roblox-side effects of a launch are Roblox's own (ticket redemption +
  the client starting normally).
- **Only on explicit Apply (Windows page):** graphics preset (FFlags merged into
  `%LOCALAPPDATA%\Roblox\ClientSettings\ClientAppSettings.json` — the documented
  per-user location, never the Versions install tree) and FPS cap / volume
  (`GlobalBasicSettings_13.xml`, backed up first into RAM's folder; the restore
  button also cleans legacy beside-exe flags from pre-v1.3.2).
- **Only when explicitly enabled (all OFF by default):** multi-instance mutex
  hold; 773 `RobloxCookies.dat` share-mode-0 lock (contents never written);
  anti-AFK / macro / input-mirror synthetic input; session maintenance
  (`/v1/session/refresh`); SG proxy route (RAM's own traffic only — WebView2
  login + API calls, never the game client).
- **Never:** DLL/process injection (no `VirtualAllocEx`/`WriteProcessMemory`/
  `CreateRemoteThread` anywhere — process handles are query/priority only);
  registry writes (reads only, to locate the client); writing inside the Roblox
  install tree; sending cookies anywhere except Roblox itself (webhook alerts
  carry event text only); keeping WebView2 login profiles (discarded on close,
  and any `webview-*` leftovers from a crash are swept at startup, v1.3.4).
- **External-process spawns:** only the PyInstaller-bundled WebView2 helper.
  (A dead `tasklist.exe` helper was removed in v1.3.4.)
- **Network:** roblox.com APIs, avatar thumbnails, ip-api lookups (SG auto
  route only), public proxy-list downloads (SG auto only), and the user's own
  Discord webhook (opt-in only). No telemetry, no RAM accounts, no servers.

Community cross-check (2026-12-26): the original ic3w0lf22 RAM was archived
2024-10-01 and receives no fixes; currently maintained neighbours are RoALT
(official YouTube: @RoALTDev, links to roalt.dev + GitHub) and Evanovar RAM.
Not adopted: Evanovar's admin Handle64 mode (closes Roblox's singleton handles
— more invasive than RAM's pre-created mutex) and RoALT's temporary FFlag
writes (RAM keeps its stricter never-at-launch rule). Several high-ranking
"YouTube RAM download" videos instead push random browser-extension sites
(rbxtool/multirbx-style) — not GitHub projects; treat those links as untrusted.

## Vietnam access, VPN toggling and "Session Expired" (2026-12-26 research)

Community reports (Roblox DevForum thread on the Vietnam block, Vietnamese tech
press, YouTube) agree on the shape of the problem since mid-2026:

- roblox.com web traffic from Vietnamese IPs is blocked/redirected (Cloudflare
  geo-filtering plus the Roblox↔VNG regional arrangement); VN-location accounts
  get region-linked to the VNG version. Community consensus workaround for the
  global site is a VPN exit outside VN (ProtonVPN Singapore exits are the most
  commonly reported working ones). DNS tricks are unreliable against an
  IP/geo-level block.
- Toggling the VPN between login and later checks is reported to cause exactly
  the user's symptom: random web logouts and near-guaranteed app logout.
  Root cause: the session is validated from one exit context; presenting the
  same cookie from a different exit (VPN off/on, different server) makes
  Roblox reject/invalidate it. RAM's network-context gate (v1.3.0) already
  refuses to call that "expired", and v1.3.5 surfaces it in the details panel
  ("different network" amber line) so users go back to the validated network
  instead of relogging into the flip-flop.

How the other managers handle login reachability (checked 2026-12-26):

- **RoALT**: sign-in via its own WebView on the *system* network — no built-in
  proxy. It inherits whatever VPN state the machine has.
- **Evanovar RAM**: sign-in via real Chrome/Chromium/Edge — also system network,
  no built-in proxy.
- **RAM (this app)**: the SG route already tunnels WebView2 login *and* every
  API check/launch ticket through one chosen exit while the system VPN stays
  off and the game client connects directly. For VN users that is the stable
  setup the others cannot offer: system VPN OFF → Settings SG route ON (own
  proxy/VPS preferred; Auto public pool works but exits are shared) → always
  log in with RAM Web login → never toggle anything mid-session. Setup B
  (keep one system VPN exit always on for Chrome + RAM, never toggle) also
  works; finding wanted ads on a VN IP mid-session is what breaks the context.

On "avoid 99% of bans": no such guarantee exists from any tool — Roblox decides,
and causation for any specific ban is rarely provable. What actually lowers risk,
roughly in order: don't run multi-instance/automation (anti-AFK, macros, input
mirroring, executors) on accounts you care about; keep one stable, reputable
exit IP per account (your own VPS > reputable VPN > shared public proxies/free
VPN exits); never share cookies or account files; enable 2-step verification;
don't buy/rent aged accounts; download account managers only from official
GitHub releases (fake "RAM download" sites/extensions are a leading cookie-theft
vector); and keep other cheating tools away from the same accounts/machine.

Third-party DLLs injected into Roblox (executor modules such as Frost-Module.dll)
are the largest single ban risk in that list and are entirely outside RAM: this
app never loads, injects, or hides third-party modules, and no setting here can
offset running one. The old ic3w0lf22 RAM file Downloads\Roblox.Account.Manager.3.7.2\RAMSettings.ini
(EnableMultiRbx/AutoCookieRefresh) likewise belongs to that separate app; this
RAM never reads it. Since v1.3.9, if a saved settings.json nevertheless enables
multi-instance, anti-AFK, input mirroring, the 773 fix or a raised CPU priority,
startup and every settings save log a plain-language risk warning, and Settings
offers 'Apply safe settings' to turn them all off in one click (Singapore route kept).
Since v1.4.0 the bridge also drains responses after a client half-close instead of
killing the upstream socket mid-response, probes freshly opened tunnels and
retries ones that die immediately after opening (warm TTL 15 s), the launch flow
retries a ticket mint that failed purely on the network (status 0) without treating
it as an auth problem, and custom-mode tunnel-drop streaks are logged explicitly.
Since v1.4.1, a custom proxy that keeps failing triggers a background auto-pool
search whose verified exits temporarily front the bridge pool (custom kept as
the last upstream; saving Settings restores custom-only routing), fresh tunnels
get a 0.25 s settle probe, and failed warm fills back off for 20 s.
Since v1.4.2 the single-upstream failure trigger is 2 consecutive dead opens (not
4), warm-fill failures count toward it for one-upstream pools only, single-upstream
connect attempts time out at 4 s, and a stalled login page starts the fallback
search immediately — the whole dead-custom-proxy path now completes in tens of
seconds, inside one watchdog reload budget.
Since v1.4.3, endpoints answering in the wrong proxy protocol are retried with the
other protocol on the same host:port, the login dialog starts the fallback search
as soon as the page is loading with a non-zero bridge failure streak, the watchdog
budget is 12 error reloads, and the custom-proxy warning includes the last tunnel
error text.
