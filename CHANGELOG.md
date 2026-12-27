# Changelog

## Publication boundary

- **v1.4.3 is the current version.** v1.4.2 is the previous public release; v1.3.0, v1.2.1, v1.1.1 and v1.0.0 are earlier public releases (v1.2.0 was superseded before publication). Earlier local working labels and internal 3.x candidates are not public releases.
- Internal 3.x artifacts predate the public repository and are not certified by, or automatically compatible with, this source candidate.

## v1.4.3 — 2026-12-27

### Fixed (second proxy, same dead end)

- **Protocol-mismatch rescue.** A custom endpoint that answers in a different proxy protocol than its URL claims (socks5:// URL on an HTTP-speaking port-443 server, or the reverse) previously failed every tunnel with ERR_TUNNEL_CONNECTION_FAILED and no hint why. The bridge now detects a genuine protocol mismatch from the first reply bytes and retries the same host:port with the other protocol (HTTP, then HTTPS-wrapped HTTP for SOCKS; SOCKS5 for HTTP). Proper-protocol refusals (auth rejected, CONNECT refused) are not retried cross-protocol.
- **Fallback starts from the login dialog immediately.** When the WebView page is loading/stalled while the bridge failure streak is non-zero, the dialog now starts the automatic fallback search right away (throttled inside the starter) instead of waiting for the watchdog reload budget to burn down first.
- **Watchdog error-reload budget 8 → 12**, giving pool discovery more room to land within a single login window session.
- **Last tunnel error in the Activity log.** When the custom-proxy failure warning fires, it now includes the bridge last open error (e.g. SOCKS5 auth rejection, connection refused), so a dead or misconfigured proxy is diagnosable without guessing.

## v1.4.2 — 2026-12-27

### Fixed (fallback triggered too late for a dead custom proxy)

- **Single-upstream failure trigger 4 → 2.** The bridge failure callback that starts the automatic fallback (and the Auto pool rediscovery) needed four consecutive all-upstream failures; with a dead custom proxy each failure cycle takes seconds, so the login window sat at ERR_TUNNEL_CONNECTION_FAILED long before the fallback search even began. One-upstream bridges now signal after two.
- **Warm-fill failures count for one-upstream pools.** Pre-warm failures were excluded from the failure streak (still true for multi-upstream pools, where warm churn must not trigger rediscovery storms). For a single custom upstream, warm fills are now the early-warning probe: a dead custom proxy is detected before the user even opens the login window.
- **Faster single-upstream attempts.** Connect attempts against the only upstream time out after 4 s instead of 8 s, so failures are declared (and fallen back from) sooner.
- **Stalled login page starts the fallback directly.** The dialog stuck-page recovery now also calls the custom-fallback starter (the auto-mode ensure call is a no-op in custom mode), instead of waiting for the bridge streak alone.

## v1.4.1 — 2026-12-27

### Fixed (custom proxy completely unreachable)

- **Automatic pool fallback for a dead custom proxy.** In custom mode a single dead upstream previously meant a permanently dead login window (ERR_CONNECTION_CLOSED on every reload), because there was nothing else to fail over to. After the bridge failure streak triggers, RAM now searches the automatic measured Singapore pool in the background and, when exits verify, temporarily routes the session through that pool on the same loopback port (the saved custom proxy is kept as the last upstream and settings are not modified; saving Settings restores custom-only routing). The login dialog and Activity log say so plainly.
- **Tunnel settle probe (0.25 s).** The dead-on-arrival check now waits briefly after opening: proxies that accept the handshake and close a few hundred milliseconds later are caught and retried on a fresh tunnel instead of surfacing after the client already saw a 200.
- **Pre-warm refill backoff.** A failed warm fill now pauses further refills for 20 s, so a struggling proxy is not hammered by continuous warm-up attempts on top of real traffic.

## v1.4.0 — 2026-12-27

### Improved (Singapore route resilience)

- **Bridge relay no longer truncates half-closed responses.** When a client half-closes (FIN) after sending its request, the bridge used to kill the upstream socket immediately, cutting the response still in flight (ERR_CONNECTION_CLOSED in WebView2 / UNEXPECTED_EOF in API calls). The relay now gives the upstream-to-client direction a 10 s drain window on clean EOF; transport errors still tear down instantly.
- **Dead-on-arrival tunnels are detected and retried.** A tunnel that opens then immediately EOFs (a common public-proxy behavior) is now probed at open time in all paths (single custom upstream, preferred try, and the parallel race) and treated as a failed attempt instead of being handed to the relay.
- **Pre-warm TTL tightened 30 s to 15 s**, closer to real public-proxy idle-kill windows; liveness validation at pop is unchanged.
- **Ticket mint retries pure network failures.** A dropped SG tunnel mid ticket-POST (status 0, UNEXPECTED_EOF) now re-mints twice with 2 s / 5 s spacing — no identity probe, no session refresh — because an unused ticket simply expires. Auth rejections keep the existing confirmation flow.
- **Custom-proxy failure visibility:** when a custom (single) proxy keeps dropping tunnels, the Activity log now says so explicitly (host only, never credentials) instead of staying silent; Auto mode keeps its automatic pool rediscovery.
- **Login watchdog backoff:** error-page reloads now wait 1 s, 2 s, 4 s (cap 8 s) between tries instead of hammering a recovering proxy/pool flat-out.

## v1.3.9 — 2026-12-26

### Added (risky-settings audit + safe configuration)

- **Startup/save audit of dangerous options.** If a saved settings.json enables multi-instance, anti-AFK, input mirroring, the 773 fix, or a raised CPU priority, RAM now logs a plain-language risk warning at startup and on every settings save, instead of silently honoring a leftover tutorial configuration. All five are off/normal by default and remain so.
- **Apply safe settings one-click fix** (Settings → Advanced and the Windows section): turns multi-instance, anti-AFK, input mirroring and the 773 fix OFF and resets CPU priority to normal, saves immediately, and re-applies. It refuses while a launch queue is running with multi-instance on, matching the existing guard.
- **Shared-exit guidance:** the custom Singapore proxy panel now states explicitly that shared/datacenter exits can link every account using them, recommending a stable exit you control (own SG VPS or a reputable VPN SG server). The route itself is deliberately not auto-disabled: where roblox.com is IP-blocked (Vietnam) there is no bare-IP alternative.

## v1.3.8 — 2026-12-26

### Fixed (instant ERR_CONNECTION_CLOSED on login page first paint)

- **Pre-warmed tunnels are liveness-validated before use.** Public proxies idle-kill CONNECT tunnels aggressively; v1.3.7 handed out warm tunnels by age alone (≤45 s), so a dead tunnel reached Chromium and surfaced as `ERR_CONNECTION_CLOSED` at ~0.2 s, with recovery only via slow retry. `_pop_warm` now checks each candidate with a zero-timeout `select`: a healthy idle tunnel is perfectly silent (the TLS origin sends nothing before ClientHello), so any readability means EOF/death or protocol desync — the socket is closed, discarded, and the next candidate or the normal failover race takes over. TTL tightened 45 s → 30 s.
- **Discovery fills its measurement sample when SG exits are scarce.** When geolocation labels only 2–3 candidates as SG in a round, the measured set is now topped up with other live candidates (geolocation matches the proxy *host* IP, which often differs from the real exit). The verify stage still enforces a genuine Singapore exit via exit-info, so no wrong-country proxy can enter the pool.
- **Login dialog status line:** while the page itself is loading through the route, the line now says so instead of showing the background discovery stage ("Measuring roblox.com speed..."), which read as "the web isn't working".

## v1.3.7 — 2026-12-26

### Improved (SG route smoothness/speed)

- **Pre-warmed bridge tunnels.** The loopback bridge now keeps a small pool of already-established CONNECT tunnels to `www.roblox.com:443` (×4) and `auth.roblox.com:443` (×2). The login page's first parallel burst reuses them instantly instead of paying a proxy handshake (typically 0.5–3 s on public proxies) per connection; the pool refills in the background after each use and on upstream changes. Entries expire after 45 s (public proxies idle-kill tunnels), warm-up failures never count toward the bridge failure streak, and `stop()` closes everything.
- **Discovery ranks by real delivery.** The roblox.com probe now measures time until 16 KB of body has actually been downloaded (or EOF), not just headers + first bytes — proxies with fast headers but a dripping body now rank below proxies that stream the page quickly, which is what login-page smoothness actually depends on.
- Honest ceiling: the upstream public proxies themselves remain the bottleneck. For a genuinely fast, stable route, Custom mode with your own Singapore proxy/VPS skips discovery entirely (see the v1.3.5 Vietnam setup notes).

## v1.3.6 — 2026-12-26

### Fixed / Improved (Singapore route would spin without opening the page)

- **The login window opens as soon as the first verified exit exists.** Discovery reports partial results (`on_partial`) the moment a chunk yields verified proxies; the UI builds the pool bridge immediately and the Web-login fallback opens the WebView, while backup search continues in the background and the final callback only refreshes the pool in place. Previously a cold cache meant staring at the spinner for the whole discovery round (up to the 60 s deadline) with no window at all.
- **Discovery survives geolocation outages.** If ip-api returns nothing at all (down/rate-limited), the round no longer discards every alive candidate: it measures a sample of live candidates directly. The per-finalist verification still enforces a real Singapore exit (exit-info country + roblox.com burst), so no wrong-country proxy can slip through.
- **Sixth public list source** (TheSpeedX HTTP list, verified live) joins the parallel fetch.
- **Explicit override:** the Web-login dialog gains an "Open without SG route" button, enabled while a route search is pending — one click opens the window directly instead of waiting (and if the route later becomes ready, the existing restart-helper-once logic applies the proxy properly).
- **Diagnostics:** each discovery round logs a one-line summary (per-stage counts) to the Activity log, so a future "route spins forever" report comes with evidence instead of guesswork.

## v1.3.5 — 2026-12-26

### Fixed / Added (Vietnam VPN-toggle research)

- **The details panel now shows the cookie's validated-network state.** "Session validated on this network" (green, with last-validated time) or an amber warning when the session was last validated on a different network (VPN/IP changed): a rejection from here is inconclusive, not expiry — return to the validated network (same VPN exit or same SG route) and check again instead of relogging. Backed by the new `validated_network_state` helper in session_maintenance.
- **Settings → Singapore route gains the Vietnam tip:** with the route ON, leave the system VPN off and log in through RAM's Web login instead of Chrome; toggling a system VPN between login and checks changes the exit IP and caused most false "Session Expired" errors. One stable network context per cookie is the fix.
- Research cross-check (CORE_NOTES.md): roblox.com web is geo-blocked for VN IPs (community consensus: a stable non-VN exit such as ProtonVPN Singapore is the working route); DevForum users report the same toggle→logout symptom. RoALT (own WebView) and Evanovar (real Chrome) have no built-in proxy — both inherit the system VPN state; RAM's SG bridge is the differentiator. On bans: no tool can promise a percentage; CORE_NOTES lists the reducers that actually matter (no multi-instance/automation on valued accounts, one reputable stable exit per account, official GitHub downloads only).

## v1.3.4 — 2026-12-26

### Changed / Fixed (footprint reduction, continued)

- **Leftover WebView2 login profiles are swept at startup.** Normal close already discards the per-login profile, but a crash or hard kill could leave `webview-*` storage (including sign-in state) in RAM's own folder. RAM now deletes those leftovers on startup, before any login can run, and logs how many were removed. (Same discard-the-profile practice as RoALT, extended to crash leftovers.)
- **Dead code removed:** the unused `roblox_is_running()` helper (which spawned `tasklist.exe`) had no callers left and is gone; process inspection elsewhere stays handle-based (query/priority only — RAM has never injected code into Roblox).
- **Explicit automation risk note (Windows page):** anti-AFK, macros and input mirroring now carry a clear warning that they send synthetic input which Roblox/games can treat as botting. They remain off unless enabled.
- Community cross-check recorded in CORE_NOTES.md: the original ic3w0lf22 RAM is archived (2024-10-01, no fixes); RoALT and Evanovar RAM are the maintained neighbours. Evanovar's admin Handle64 handle-closing mode and RoALT's temporary FFlag writes were deliberately not adopted (more invasive than RAM's approach).

## v1.3.3 — 2026-12-26

### Changed / Added (learned from other public Roblox account managers)

- **Multi-instance is off by default on new installs.** The original ic3w0lf22 RAM disables it by default after a Byfron (anti-cheat) developer stated multiple clients may be considered malicious behaviour; RAM now follows the same conservative default. Saved explicit choices are respected — if you had it on, it stays on; check Settings → Advanced.
- **MAIN account protection (RoALT).** Mark one account as MAIN from its details panel ("Mark as main account"). "Select visible" then skips it, so a batch check/launch never takes your main by accident; clicking it manually still works. Only one MAIN at a time; the row shows a ★ MAIN badge.
- **Unused-account age dots (ic3 RAM).** A yellow stripe/dot appears after 20 days without launch/check and red after 40 days, with the day count shown on the row.
- **Optional Discord webhook alerts (RoALT).** Settings → Discord alerts (off by default): session-expired and launch-failure errors are posted to your own webhook. The URL stays in the local settings; only the event text and account name are sent — never cookies. Non-Discord URLs are ignored.
- **Encrypted vault backup export/import (Evanovar RAM / ic3 RAMDecrypt workflow).** "Export vault backup" writes a DPAPI-encrypted backup file (same PC/user only — it refuses to run without DPAPI instead of writing readable data); "Import vault backup" merges it in, skipping duplicates by username/user-id/id and never overwriting an existing cookie silently.

## v1.3.2 — 2026-12-25

### Fixed

- **Launching a client no longer writes Roblox's own settings files — period.** Report: accounts banned with a "suspected client modification" flavor while using only RAM. Audit found the most tamper-looking footprint in the launch path: every launch re-applied the performance file settings, and the graphics preset was merged into `ClientAppSettings.json` **inside the client install folder beside RobloxPlayerBeta.exe** (the Versions tree). Any write inside the client's own installation directory is indistinguishable from client tampering to an integrity check, and repeated launch-time rewrites churn timestamps/content. Now: launches never touch Roblox settings files; preset/FPS-cap/volume apply only from the explicit Apply buttons on the Windows page; `ClientAppSettings.json` is only ever written to the documented per-user `%LOCALAPPDATA%\Roblox\ClientSettings` location (the beside-exe path helper is demoted to a cleanup-only legacy path); and the "Restore RAM-modified settings files" button additionally removes RAM-managed flags that older versions left beside the exe. GlobalBasicSettings backups continue to live in RAM's own folder, never beside Roblox's files.
- **The 773 fix is off by default.** It held `RobloxCookies.dat` open with share-mode 0 (contents untouched, but an exclusive handle on a client file for the whole session). New installs and default migrations now leave the file completely alone; enable it in Settings only if multi-launch actually fails with error 773 (or create `no773fix.txt` as before). Existing explicit choices in saved settings are respected — check Settings → the 773 checkbox after upgrading.

## v1.3.1 — 2026-12-25

### Fixed

- **Singapore-route Web login can no longer spin forever on a black window.** The report: the login dialog sits on "Verifying the fastest Singapore exits..." while the WebView2 window stays black. Three compounding causes, all fixed at the root: (1) `discover_singapore_proxy`'s 60-second deadline was only checked between chunks — the finalist-verification stage (route test with two sequential timed stages + a burst test per candidate) could overrun it by minutes per chunk, and topping up to a 5-proxy pool kept the spinner alive indefinitely. Verification and measurement are now hard-bounded by the discovery deadline (late finalists are cancelled, already-verified ones are kept), and discovery stops topping up once it holds a winner and the budget is nearly spent. (2) The route tick re-ran a forced full discovery every minute while the route state was "error", and the dialog's stalled-page recovery also forced full discovery. Failed attempts now back off (5 minutes between forced retries, 2 minutes for cache refreshes), and a stalled page first revalidates the cached pool (seconds) instead. (3) When the whole proxy pool was dead, a single CONNECT could wait ~30-40 s through every failover stage before the bridge answered 502, so the WebView sat on its dark background through repeated watchdog reloads. Tunnel opening now has a global 15-second budget across all phases; a dead pool fails fast with a reloadable error page.
- **The login dialog no longer hides a working page behind the search spinner, and never opens a proxy-less window it cannot fix.** Page state (loaded/stalled) now outranks the background-discovery spinner in the route line. The 5-second "open with whatever pool exists" fallback also no longer fires when no bridge/proxy exists at all — the helper's proxy is fixed by environment at spawn time, so opening direct first meant a permanently blocked window; the dialog now waits for the route callback, and if a window did start without a proxy, it restarts the helper once when the route becomes ready.
- **Cookie network contexts include the active route proxy.** With the Singapore route carrying Roblox traffic, local interfaces and the direct public IP cannot see exit changes; the validated-network fingerprint now folds in the active proxy identity, so switching proxies/winners is a network-context change (inconclusive rejections, no strikes) instead of repeated rejections on the validated network.

## v1.3.0 — 2026-12-25

### Fixed

- **Expiry is now network-context-aware — the definitive end of false "Session expired" for VPN/IP toggling.** v1.2.1's two-strike gate stopped a single bad moment from expiring an account, but a sustained wrong-network state (cookie validated through a VPN, then all probes running with the VPN off) could still collect the second strike a few minutes later and confirm a false expiry. The gate now also stores, inside the same DPAPI cookie metadata, a fingerprint of the network each cookie last validated on (default-route interface + local interface addresses + cached public egress IP). A rejection from any other context — VPN toggled, ISP/country change, different VPN exit — yields a new `network` verdict: no strike is recorded, the last-known status is kept, the details explain "network/IP changed since this cookie was last validated — treated as inconclusive, not expiry", and the account is rechecked every 60 seconds until a probe validates (which moves the cookie's home context to the current network) or the validated network returns. Expiry can now only be confirmed by repeated rejections on the very network context the cookie last validated on. Background maintenance likewise defers accounts while the current context differs from the validated one, instead of spending probes that can only come back inconclusive. Accounts without a recorded context keep the v1.2.1 two-strike behavior until their next successful validation.

## v1.2.1 — 2026-12-25

### Fixed

- **One bad network moment can no longer brand an account "Expired" — expiry now requires two independent authoritative rejections (the root fix for the "turn VPN off → Session expired" report).** Previously a single identity-endpoint 401 on the stored cookie, inside a single check/launch/maintenance chain lasting seconds, persisted `status="expired"` immediately. When the exit IP changes mid-flight (VPN toggled), every probe in that window can 401 while the session is actually fine — and the other accounts checked the same minute stay Valid, which is exactly the reported symptom. Results now flow through a two-strike gate: the first authoritative rejection of the exact stored cookie is recorded as a strike in the DPAPI cookie metadata (bound to the credential fingerprint, so rotation resets it), the account keeps its last-known status and shows "Valid · rechecking", and a background recheck re-probes it in a fresh window at least 2 minutes later. Only a repeat rejection confirms expiry; any validated probe (check, maintenance, or a successful launch) clears the strikes. The gate sits on all four persistence paths — manual check, maintenance results, manual renewal, and launch results — and launch-time maintenance likewise proceeds on a first strike instead of aborting as `relogin_required`.
- **Launches retry the ticket when identity still validates.** If the ticket request is rejected but the identity probe confirms the session is alive (the exit-IP-just-changed pattern), the launch now retries the ticket twice with spacing (2 s, then 5 s) instead of failing outright or refreshing from that state; refresh is only attempted after identity itself rejects. A confirmed rejection still stops the launch exactly as before.
- **Avatars render at readable sizes with download backoff.** Account rows now show a true 48px image (the label no longer squeezes it into a text-sized cell) and the details panel a dedicated 132px image instead of the shared 64px thumbnail; loading also retries opportunistically on row refreshes, with a 2–5 minute backoff after failures instead of re-downloading on every refresh or never again after one failure.

### Changed

- **Input link self-healing:** a keydown that no target window accepted (foreground-locked) is no longer marked as held — the next auto-repeat retries delivery after a 250 ms window instead of the key being lost for the whole hold; stopping the mirror flushes held keys/buttons into the last known targets even if the window provider answers empty at that moment; and events dropped because the 512-deep mirror queue was full are now counted and shown in the Windows-page status line (`· N dropped`) instead of vanishing silently. Held-state edge delivery, repeat suppression, cursor/focus restore, and the "including your own clicks" behavior are unchanged.

## v1.2.0 — 2026-12-25

### Changed

- **Session maintenance is de-synchronized per account.** Enabling maintenance (or importing many accounts) previously made every due account fire within seconds of startup/toggle-on, and a cohort maintained together stayed due together every 6 hours — a uniform burst pattern. First-ever maintenance now spreads deterministically across the current 6-hour window by account id (SHA-256 of the stable id; accounts without an id keep the legacy immediate behavior), recurring due times add a stable per-account 0–30 minute offset, and the maintenance worker spaces accounts with jittered 2–5 s waits instead of a fixed 1 s metronome. The spread is derived from the id only, so it survives cookie rotation and restarts with no stored state.
- **Failed maintenance backs off by failure kind.** A 429 now waits 45 minutes before the next attempt (retrying into a rate limit only extends it), a transport failure 30 minutes, and other failures keep the 15-minute base. The shared HTTP retry path also honors the HTTP-date form of `Retry-After` (previously only the numeric form, capped at 5 s; both forms now cap at 15 s), and malformed values fall back to plain exponential backoff.

### Fixed

- **An inconclusive maintenance result no longer blocks launching.** When session maintenance at launch hit a network problem, 429, or 5xx, the launch was aborted with `maintenance_failed` even though the stored session might be perfectly fine. Inconclusive outcomes now proceed with the stored credential and let the ticket flow surface any real authentication error; only a confirmed rejection of the exact stored cookie aborts the launch (with the existing relogin flow). Expiry classification itself is unchanged and was re-audited end to end: only an authoritative identity-endpoint rejection of the exact stored cookie marks an account expired — transport errors, 429/5xx, timeouts, parse failures, CSRF/challenges, legacy-endpoint results, ambiguous cookie scope, and rejection of only a replacement rotation all stay inconclusive and preserve last-known status and the stored cookie.
- **Launch-queue and anti-AFK cadence is jittered.** The launch queue multiplied the configured inter-client delay by a fixed factor per client; it now jitters ×0.7–1.4 around your setting, and anti-AFK pulses use jittered 0.05–0.35 s inter-window gaps instead of a fixed 50 ms — less mechanical uniformity from automation that is already on your own machine. No detection evasion is claimed or attempted: RAM does not hide its files, processes, or traffic, and no network cadence change can guarantee an account will never be flagged.

## v1.1.1 — 2026-12-25

### Fixed

- **RAM no longer rewrites Roblox's settings files on every launch.** The FPS-cap/volume writers compared `MasterVolume` as text, so Roblox's own float formatting (`0.500000`) never matched RAM's (`0.5`) and `GlobalBasicSettings` was rewritten launch after launch even when nothing had changed; launching another client while one was running also alternately overwrote the file (a running client saves its in-memory settings on exit). The writers now compare values numerically and skip the write entirely when the setting is already correct, the launch-time apply leaves `GlobalBasicSettings` alone while any client is running (values already on disk still take effect for the new client; the graphics JSON is unaffected), and pre-edit backups moved out of Roblox's folder into RAM's own `setting-backups` dir — legacy in-place `.ram-backup` files are still restored and cleaned up. In steady state RAM does not touch Roblox's files at all, and what it does change stays plainly visible in Roblox's own settings files.

## v1.1.0 — 2026-12-25

### Changed

- **Input link rebuilt around held-key state — holding W now actually holds W in every client.** v1.0.10 forwarded every key event including OS auto-repeat through a full focus-switch cycle (holding W meant roughly 30 window switches per second), which flooded the mirror queue, delayed key releases behind repeat spam, left the real cursor teleported at the last target's coordinates, and made movement stutter while clicks dragged. The mirror engine now tracks which keys/buttons are physically held and delivers only press/release **edges**: auto-repeat events are dropped at zero cost, a held key stays pressed in every linked window until you release it, and a window is foregrounded once per edge instead of dozens of times per second. Clicks are atomic — one [move, press] `SendInput` batch per target with the physical cursor restored afterwards — stopping the mirror (toggle off or app shutdown) flushes keyups/button-ups so nothing can stick in a target, releases still clean up if you Alt-Tab away mid-hold while presses that start in another app are never mirrored, and PostMessage mode now mirrors drag moves while a button is held. The Windows page status line also shows the currently held keys (e.g. `holding W+A`), and a new optional **Hold refresh** setting (focus mode, default Off, 150/300 ms) re-asserts held keys periodically for clients that clear key state on focus loss.
- Pointer-lock camera movement remains un-mirrorable by design (it bypasses client messages and focus-gated input entirely); keyboard holds, clicks/held buttons and the wheel are the mirrored set.

## v1.0.10 — 2026-12-25

### Fixed

- **Input link now actually drives the other windows.** v1.0.9 mirrored input with `PostMessage` only, and real Roblox clients ignore posted keyboard/mouse messages in background windows, so linking appeared completely inactive on a real machine. Input link now defaults to **focus-switch delivery**: for every mirrored event the worker briefly brings each linked window to the foreground, sends real keystrokes/clicks with `SendInput` at the same relative client position (absolute cursor coordinates, wheel deltas, and X-button codes preserved), then returns focus to the window you are operating — so WASD and clicks land exactly as if typed/clicked there. The trade-off is visible flicker between windows while mirroring; pure mouse moves are not mirrored in this mode so your cursor is not fought over. The v1.0.9 PostMessage mode remains available (no window switching) for games that accept posted messages.
- **Mirror diagnostics in the Windows page.** The Input link section now shows live status next to the toggle — linked-window count and the number of events successfully mirrored — and hook-install failures report the real missing-function/error text instead of a generic message, so a dead mirror is obvious at a glance. Mouse side buttons (XBUTTON1/2) are mirrored now too (the low-level hook previously dropped them).

## v1.0.9 — 2026-12-24

### Added

- **Input link (mirror) for tracked Roblox windows (Windows page, OFF by default).** When enabled, key presses and clicks in the focused tracked Roblox window are mirrored live to every other tracked window: WASD/jump/shortcuts arrive as key messages with proper scan codes (plus `WM_CHAR`), and clicks (left/right/middle button and wheel) land at the same relative client position, scaled to each window's size, with the button state set on the preceding move message. Implementation uses low-level keyboard/mouse hooks that only *observe* real input — the focused window's own input is never altered or delayed beyond an immediate `CallNextHookEx`, injected/synthetic events are ignored so anti-AFK and macro pulses are not re-mirrored, and posted client messages reach background windows without focus-stealing flicker. Only windows RAM launched and currently tracks are ever linked, nothing is sent while the toggle is off, and mirroring stops the moment it is turned off (including at app shutdown). Note: input paths that bypass client messages (for example pointer-lock camera movement) cannot be duplicated this way — keyboard and clicks are the mirrored set.

## v1.0.8 — 2026-12-24

### Fixed

- **The WebView2 login window now actually uses the pooled bridge.** The helper process was handed only the winning upstream URL and built its own single-upstream bridge, so the login page had no failover or racing at all — when that one proxy (the same 952 ms exit in every report) choked under Chromium's connection burst, the page died with `ERR_TUNNEL_CONNECTION_FAILED` and only a full rediscovery could save it. The helper now receives the UI-process pool bridge's loopback URL at startup, on settings apply, and on every discovery finish, so the login window rides the same raced/failover pool (with in-place pool swaps on the stable port) as API checks.
- **Cached pools are burst-revalidated, not single-GET raced.** A half-dead cache entry passes one GET and collapses under Chromium's parallel load; cache validation now runs the same parallel burst test as discovery (ranked by the smoothness score), falling back to single-GET order only when nothing passes the burst, and to full discovery when nothing reaches roblox.com.
- **Bridge races in stages.** Parallel races now fan out to at most four upstreams per stage (the remaining upstreams form the next stage), so a Chromium connection burst multiplied by a 10-proxy pool no longer storms the public proxies into refusal; and the first connections after a pool is set race immediately instead of waiting out the 3s Phase A timeout to seed the timing EMA.

## v1.0.7 — 2026-12-24

### Changed

- **Release assets slimmed to four files.** Each release now publishes only the single-file EXE and the onedir ZIP for x64 and for ARM64 (`RAM-<version>-windows-x64.exe/.zip`, `RAM-<version>-windows-arm64.exe/.zip`). The onefile EXE runs directly after download — no extraction step — at the cost of a few seconds' self-extraction on each start; the ZIP remains the full onedir package (`_internal` beside the EXE) for faster startups. The spec gained a `RAM_ONEFILE=1` mode for the single-file build, and release CI probes `--version`/`--self-check` (a real Tcl interpreter) on the onefile EXE exactly as it does on the onedir build. The source archive, ram-core packages, and SHA-256 sidecars are no longer attached as release assets (source remains available as the GitHub tag archive; every asset carries a SHA-256 digest on the release page). The Rust core is still tested in CI.

## v1.0.6 — 2026-12-24

### Changed

- **Singapore route optimized for lowest latency and the smoothest load.** Discovery now verifies up to ten finalists per chunk and keeps collecting until at least five burst-verified exits exist; the cache keeps the winner plus up to nine backups. Finalists are ranked by a smoothness score — average burst latency plus burst jitter — so a steady exit beats a spiky one with the same average, which is what makes a browser page load feel smooth instead of stalling in bursts.
- **Bridge reacts faster.** The preferred-upstream quick try now waits proportionally to its measured open time (0.5s floor instead of a hard 1s), a backup measured >15% faster is promoted to preferred sooner, and upstream tunnel sockets enable SO_KEEPALIVE (on top of TCP_NODELAY) so dead idle tunnels are detected instead of hanging.

### Added

- **Native Windows ARM64 builds.** The release workflow now builds on both `windows-latest` (x64) and `windows-11-arm` (ARM64) runners — Python app and Rust core — and a separate publish job attaches all nine assets (both architectures, checksums, source) to one release. CI also runs the Python suite and the Rust core on ARM64. On Snapdragon/Copilot+ PCs the ARM64 package runs natively instead of under x64 emulation.

## v1.0.5 — 2026-12-24

### Changed

- **Page loads ride the fastest pool member, not the discovery winner.** The bridge tracks recent tunnel-open times per upstream (exponential moving average). When the preferred upstream measures slow (>0.7s to open), new connections skip the quick try and race the whole pool immediately, and the fastest recently measured upstream is promoted to preferred. A winner that has slowed down since discovery no longer drags every page load at its latency — with a faster backup in the pool this is a multiple-times speedup of the login page.
- **Discovery ranks by burst speed.** Finalists with equal parallel-burst success are now ordered by their average burst GET latency (how fast a real browser page load through them completes), ahead of single-GET time.
- **Login dialog opens within seconds.** When cache validation/full discovery runs long, the dialog opens WebView2 on the current bridge pool after 5 seconds while discovery continues in the background and updates the pool in place — instead of blocking on a full discovery round before the browser even starts. The bridge race and the error-page watchdog cover a pool that turns out to be dead.

## v1.0.4 — 2026-12-24

### Fixed

- **Login no longer dies just because the pool was thin.** Discovery used to stop at the first candidate chunk even when only one proxy survived verification, leaving the bridge with nothing to fail over to when that proxy died or started refusing tunnels (the reported `ERR_TUNNEL_CONNECTION_FAILED`). Discovery now keeps collecting burst-verified backups across chunks until the pool holds at least three exits (up to seven finalists), the saved cache keeps up to six backups, and auto mode schedules capped background top-up searches (at most three per hour) whenever a finished pool is still thinner than three.
- **Bridge retries transient refusals.** A single-upstream pool retries with backoff (0.25s / 0.75s), and a race in which every upstream refuses fast now runs a second pass after a short pause — the exact pattern of an upstream momentarily refusing under Chromium's connection burst.
- **WebView watchdog recognises Chromium error pages.** "Hmmm... can't reach this page" / `ERR_*` pages are detected via JS and reloaded immediately (own budget of eight reloads) instead of waiting out the 30s readiness deadline or being misreported as "loaded"; a page whose JS never answers at all is likewise reloaded rather than declared loaded.

### Changed

- Route status in custom mode now refreshes its "updated" timestamp whenever the route is (re)applied, instead of showing a previous test's timestamp indefinitely.

## v1.0.3 — 2026-12-24

### Fixed

- **Window control no longer dies wholesale on Windows.** The Win32 backend used to configure every API function in one all-or-nothing block: a single missing export (or one DLL failing to load) silently disabled layout, anti-AFK, priority, memory trim and macro, and the log misleadingly blamed the operating system ("available on Windows only") even on Windows. Each DLL and each function is now configured independently; a missing export degrades only the feature that needs it, and the real init error (DLL name + exception) is recorded and shown in place of the generic message.
- Launch no longer waits on a redundant pre-launch network maintenance round-trip when the cookie was validated successfully within the last 15 minutes; the background maintenance timer still runs on its normal schedule.

### Changed

- Faster launches on affected installs: with a working window backend, the configured CPU priority is actually applied to tracked clients by the watcher starting, and recently validated launches skip straight to the ticket flow.

## v1.0.2 — 2026-12-24

### Added

- **Macro presets (Windows page).** Repeating input sequences for tracked clients — `idle`, `wander`, `jump_loop` — run with the same focus safety as anti-AFK (only tracked windows are touched, the previously focused window is restored) and stop immediately when requested.
- **Restore RAM-modified settings files (Windows page → Performance).** One click copies your original `GlobalBasicSettings` back from RAM's `.ram-backup` and removes RAM-managed graphics flags from `ClientAppSettings.json`; your other keys stay untouched.

### Changed

- **Bridge failover upgraded to a race.** When the preferred Singapore upstream is dead or hanging, the loopback bridge now races the whole verified pool in parallel (upstream that connects first wins, late tunnels are closed) instead of trying upstreams one by one — one hung proxy no longer makes the healthy backups wait through its timeout. After repeated total-pool failures the bridge signals the app, which automatically searches for a fresh pool in the background; the open WebView2 window picks it up in place.
- **Anti-AFK upgraded.** Pulse spacing now jitters proportionally to the configured interval (0.8–1.05x) and is hard-capped at 17 minutes so a 19-minute setting can no longer jitter past Roblox's ~20-minute idle kick. A new `rotate` pulse action cycles nudge → space → zoom per client.
- **Smoother animation.** Button hover transitions use 8 eased (ease-out cubic) steps instead of 3, and the Singapore route status in the login dialog gets a spinning indicator with a faster refresh tick while discovery runs (both honour the existing animations setting).

### Fixed

- Fixed the login window dying with `ERR_TUNNEL_CONNECTION_FAILED` when the preferred proxy hung or died mid-session while healthy backups sat idle in the pool: the race plus automatic background rediscovery keep the same stable loopback port serving the WebView2 window throughout.

### Security

- Bridge hardening: concurrent-connection cap (192), idle timeout on relayed tunnels (180s; real traffic resets it per segment), an HTTP method allowlist for absolute-form requests (405 otherwise), and credentialed URLs are dropped when loading the SG route cache. Proxy passwords remain masked in all displayed route text.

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
