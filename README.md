# Roblox Account Manager (RAM) v1.4.3

**Current session-safety, cookie-parser and storage-hardening source candidate — v1.4.3, targeting Windows x64 and ARM64.** Earlier local working labels and internal 3.x candidates are not public releases; no public release is asserted here. This source package contains **no EXE**, and no executable is Windows/Roblox-certified by this document.

RAM is a local Tkinter manager for cookies belonging to **your own Roblox accounts**. It validates sessions, stores credentials with Windows DPAPI, and creates Roblox launch requests. The UI is available in **English, Tiếng Việt, 日本語, 한국어, and 中文（简体）**.

> **Important:** RAM is an independent third-party tool and is not affiliated with Roblox Corporation or VNGGames. A cookie is equivalent to a password. Never publish it, send it to another person, or attach it to an issue/log. Follow Roblox's Terms of Use and applicable local rules.
>
> **Verification boundary:** this is a candidate, not a guarantee that every “Session expired” report is fixed. Automated tests use fake HTTP/Tk objects. Real Windows, WebView2/.NET, DPAPI, mutex/cookie-lock, Roblox refresh and launch behavior still require testing on a clean Windows machine with disposable accounts. See [VERIFICATION.md](VERIFICATION.md).

Tiếng Việt: [README.vi.md](README.vi.md) · Customization: [docs/CUSTOMIZATION.md](docs/CUSTOMIZATION.md) · Translations: [docs/I18N.md](docs/I18N.md)

## What is included in v1.4.3

- Expired rows provide an explicit **Re-login** action instead of another blind Launch; the timestamp is labeled **Last check**, not a cookie expiry date.
- Conflicting duplicate `Set-Cookie` headers, ambiguous Domain/Path scopes, duplicate security attributes, malformed expiry and combined credentials are **inconclusive**, not first/last-wins rotation or proof of expiry. Ambiguity stops validation/launch/maintenance/renewal candidate use; unrelated/out-of-scope headers are ignored using the request URL.
- Account backups use an explicit protected snapshot or are skipped for an invalid main file. Legacy cookie/metadata is migrated to DPAPI, unknown account fields round-trip, and a recovered legacy backup is re-encrypted before use. A valid main that cannot be protected opens read-only rather than restoring an older backup.
- Web login helper success results accept only the current `dpapi:` envelope; legacy plaintext/base64 decryption is confined to explicit AccountStore migration.
- Check/launch callbacks carry worker generations so stale results/progress/prompts cannot overwrite newer account state.
- Refresh/destructive confirmations default to **No**. Activity redaction covers named cookie fields in headers/JSON and known opaque formats; unknown future formats in arbitrary free prose still require manual review before sharing.
- Local Web login polling latency is reduced (cookie polling 0.5s; helper-result polling 250ms) without removing exact-cookie validation, DPAPI, host allowlists, backoff, or profile cleanup. This does not promise faster Roblox authentication or permanent sessions.
- **Optional Singapore network route (Settings → Network route, OFF by default — only for users in Vietnam whose IP/ISP is blocked from roblox.com):** either paste your own Singapore HTTP/SOCKS5 proxy, or switch **Route mode** to **Auto** and RAM finds a working Singapore exit itself in seconds: it loads public proxy lists in parallel, probes candidates in fast rounds, keeps only exits geolocation-confirmed in Singapore, then measures **real roblox.com downloads under parallel load** (concurrent GET bursts like a real browser page load, not just a single CONNECT) and ranks “half-dead” proxies that crawl or collapse under parallelism below ones that sustain full loads. The winner plus verified backups are cached as a small pool that is raced on startup and swapped automatically inside the same loopback bridge when one dies — the login window never needs reopening, so the WebView2 login always rides a live, fast Singapore exit with no manual setup. The login dialog shows the live route underneath with per-stage progress (loading lists → probing → measuring → verifying), exit IP/country, real GET latency in ms, page-load state, and update time; if a slow upstream stalls the page, the WebView waits for the real login form and reloads itself automatically until it appears. **Test route** verifies a custom proxy or forces a fresh auto search. RAM owns no Singapore server; a dead route stays a transport failure (inconclusive, never a false expiry), certificate errors fail closed while proxied, and the Roblox game client still connects directly.
- Five selectable UI languages with English fallback and preserved draft input when switching languages.
- Five built-in themes: Midnight, Catppuccin, Light, Forest, and Sunset.
- Data-only custom themes from JSON files or the source API; no theme file is executed as Python.
- Optional locally imported PNG logo/header images, with file-signature, path, size, and pixel-dimension checks.
- Configurable accent color, font family/size, button style/padding, and animation speed.
- A larger, validated Settings dialog with fixed footer and scrolling on small screens.
- **Automatic `/v1` session maintenance is now opt-in (OFF by default for new/missing settings).** An explicit existing opt-in is preserved.
- **Session maintenance is de-synchronized and failure-aware (v1.2.0):** accounts no longer all become due at once — first-ever maintenance is spread deterministically across the current 6-hour window by account id, recurring due times carry a stable per-account offset, the maintenance worker spaces accounts with jittered waits, and failures back off by kind (rate-limited → 45 min, network → 30 min, other → 15 min). The shared retry path honors `Retry-After` in numeric and HTTP-date form (up to 15 s). Launch-queue delays and anti-AFK inter-window gaps are jittered around your settings instead of firing on an exact metronome. Expiry marking stays strict: only an authoritative rejection of the exact stored cookie marks an account expired — network blips, 429s, 5xx, timeouts and parse failures stay inconclusive and keep your last-known status, and an inconclusive maintenance check no longer blocks launching with the stored session.
- **"Expired" now requires two independent proofs (v1.2.1):** toggling a VPN off mid-check used to turn one unlucky moment into a permanently "Expired" row, even though the other nine accounts were fine. A single authoritative rejection is now only a *strike*: the account keeps its last-known status (shown as "Valid · rechecking") and RAM automatically re-probes it in a fresh window a few minutes later; only a repeat rejection confirms expiry, and any successful check/launch clears the strike. Launches also retry the ticket a few times when the identity probe still validates the session (the classic "exit IP just changed" pattern) instead of failing or refreshing into a false expiry. Account avatars now render at proper sizes everywhere (row and details panel) with download backoff, and Input link gained self-healing: a keydown no target accepted is retried by the next auto-repeat, stopping flushes release held keys into the last-known targets, and dropped events are counted in the status line instead of vanishing silently.
- **Session validity is now network-aware (v1.3.0):** a cookie can be perfectly valid through your VPN yet rejected from your home IP (and vice versa), because Roblox sessions are partly IP-bound. RAM now records the network fingerprint (interfaces + public egress) each cookie last validated on. A rejection from any *other* network — VPN just toggled off, different ISP/country, new VPN exit — is treated as inconclusive ("network/IP changed" in the details), records **no** expiry strike, and simply rechecks periodically; the moment a probe validates, that network becomes the cookie's home context. Expiry can now only be confirmed by repeated rejections on the very network the cookie last validated on, so the classic "log in with VPN on, log out / play with VPN off" workflow can no longer brand accounts Expired. Background maintenance likewise defers accounts while you are on a different network instead of burning probes that can only fail inconclusively.
- **Web login through the Singapore route no longer spins forever (v1.3.1):** the discovery deadline is now enforced inside the finalist-verification stage too (previously a hanging candidate could stretch "Verifying the fastest Singapore exits..." for many minutes), a dead proxy pool fails CONNECTs fast within a 15-second bridge budget so the WebView shows a reloadable error instead of a black window, the one-minute route tick backs off instead of re-running full discovery endlessly, a stalled page revalidates the cached pool before any full re-discovery, the login dialog shows the real page state (loaded/stalled) above the background search spinner, and the window is no longer opened direct-then-stuck when no bridge exists yet — it waits for (or restarts once with) the real route. Cookie network contexts now also include the active route proxy, so switching proxies counts as a network change rather than repeated rejections.
- **Protocol-mismatch rescue + instant fallback trigger (v1.4.3):** if an endpoint answers in a different proxy protocol than its URL says (a common port-443 mislabel: socks5:// URL, HTTP-speaking server, or the reverse), the bridge now retries the same host:port with the other protocol instead of failing every tunnel. The login dialog also starts the automatic fallback search as soon as the page is loading/stalled while the bridge is failing, the watchdog error-reload budget rises from 8 to 12 tries, and the Activity log now shows the last tunnel error text (for example auth refusals) to make a dead proxy diagnosable at a glance.
- **Faster dead-custom-proxy detection (v1.4.2):** a single-upstream (custom) bridge now signals failure after 2 consecutive dead opens instead of 4, failed pre-warm fills count toward that signal (so a dead custom proxy is detected even before the login window opens), single-upstream connect attempts time out in 4 s instead of 8 s, and a stalled login page starts the automatic fallback search immediately — together these cut the time from proxy death to automatic-pool covering from minutes to tens of seconds.
- **Automatic fallback when your custom proxy dies (v1.4.1):** if a custom Singapore proxy keeps dropping tunnels, RAM now searches the automatic measured SG pool and temporarily routes this session through it (your saved custom proxy stays untouched and is kept as the last upstream; saving Settings returns to it). Fresh tunnels also get a 0.25 s settle probe so proxies that accept-then-close a beat later are retried transparently, and failed pre-warm refills back off for 20 s instead of hammering a struggling proxy.
- **SG route resilience (v1.4.0):** the local bridge now drains responses properly after a client half-close instead of killing the upstream socket mid-response (a classic cause of ERR_CONNECTION_CLOSED / UNEXPECTED_EOF), probes freshly opened tunnels and retries ones that die instantly, and pre-warms with a tighter 15 s TTL. Launch now retries a ticket mint that failed purely on the network (dropped tunnel) without treating it as an auth problem, custom-proxy tunnel drops are reported in the Activity log, and the login watchdog backs off between error-page reloads instead of hammering a recovering proxy.
- **Risky-settings audit + one-click safe settings (v1.3.9):** if a saved settings.json turns ON multi-instance, anti-AFK, input mirroring, the 773 fix or a raised CPU priority, startup and every settings save now log a plain-language risk warning, and **Apply safe settings** (Settings → Advanced, or the Windows section) turns them all OFF in one click. The Singapore route is intentionally left unchanged — on blocked networks there is no bare-IP path; you instead get a note that shared/datacenter exits can link accounts using them. All of these remain OFF/normal by default.
- **Warm tunnels validated before use (v1.3.8):** pre-warmed tunnels are now liveness-checked at pop time (an idle-killed or desynced tunnel is discarded instead of handed to the browser, which previously surfaced as an instant ERR_CONNECTION_CLOSED on first paint), TTL tightened to 30 s. Discovery also fills its measurement sample with other live candidates when geolocation finds only a few SG exits (verification still enforces a real SG exit), and the login dialog stops showing "measuring" once the page itself is loading.
- **Smoother SG route (v1.3.7):** the local bridge now pre-warms CONNECT tunnels to www.roblox.com/auth.roblox.com so the login page's first connection burst doesn't pay proxy handshake latency per connection, refilling in the background (45 s TTL, failures never count toward the bridge failure streak). Discovery ranking now measures real delivery (time to download the first 16 KB of roblox.com), not just headers — so the pool prefers proxies that actually stream pages fast. The remaining ceiling is the public proxies themselves; for a genuinely fast route use your own SG proxy/VPS in Custom mode.
- **Singapore route opens early (v1.3.6):** the login window no longer waits for a full discovery round — as soon as the first Singapore proxy passes real verification, the bridge is built and RAM's Web login opens, while backup proxies keep being searched in the background. Discovery also survives ip-api outages (falls back to measuring live candidates directly; verification still enforces a real SG exit), gained a sixth public list source, and the login dialog has an explicit **Open without SG route** override when you don't want to wait at all. A one-line discovery summary (lists/alive/SG/verified counts) lands in the Activity log for diagnosis.
- **Vietnam VPN-toggle fix (v1.3.5):** the account details panel now states whether the session was last validated on the current network or on a different one (VPN/IP changed) — a rejection from a different network is inconclusive, never proof of expiry, so return to the validated network (same VPN exit or same SG route) and check again instead of relogging. Recommended stable setup for VN users: system VPN **off**, Settings → Singapore route **on**, always log in through RAM's Roblox Web login (Chrome not needed) — one stable network context per cookie. Toggling a system VPN between login and checks is what caused most false "Session Expired" errors. See CORE_NOTES.md for the research and the honest ban-risk reducers (no tool can promise a ban-free percentage).
- **Smaller footprint, continued (v1.3.4):** leftover WebView2 login profiles from a crashed/killed session are swept automatically at startup (normal close already discarded them); a dead tasklist.exe code path was removed; and the Windows page now carries an explicit risk note that anti-AFK, macros and input mirroring send synthetic input that Roblox/games can treat as botting — all three stay off unless you enable them. See the footprint inventory in CORE_NOTES.md for everything RAM touches outside its own folder.
- **Learned from other Roblox account managers (v1.3.3):** multi-instance is now **off by default** on new installs (the original ic3w0lf22 RAM also disables it by default after a Byfron developer warned multiple clients may be treated as malicious behaviour — your saved explicit choice is still respected, check Settings → Advanced); you can **mark one MAIN account** in its details panel and bulk "Select visible" will never sweep it into a batch by accident (RoALT's approach — manual clicking still works); accounts unused for 20+ days get a yellow dot, 40+ days red (ic3 RAM's age dots); optional **Discord webhook alerts** for session-expired/launch failures (Settings → Discord alerts, off by default — only the event text and account name are sent, never cookies); and a **DPAPI-encrypted vault backup** (Export/Import vault backup buttons — same-PC only, duplicates are skipped, nothing is ever overwritten silently).
- **Launching no longer modifies Roblox's files (v1.3.2):** preset/FPS/volume writes used to re-apply at every launch, and the graphics preset file was written inside the client install folder beside the exe — exactly the kind of footprint that looks like client tampering. Launches now never touch Roblox's settings files at all: preset, FPS cap and volume apply only when you click Apply, the preset file lives only in the documented per-user `%LOCALAPPDATA%\Roblox\ClientSettings` location, the "Restore RAM-modified settings files" button also cleans flags older RAM left beside the exe, and the 773 fix (exclusive lock on RobloxCookies.dat) is off by default — enable it in Settings only if multi-launch actually fails with error 773.
- More robust details-scroll restoration after rebuilding a Tk canvas.
- GitHub-oriented CI, security/contributing docs, release checklist, clean-source packaging, and reproducible test commands.
- **Windows page (Windows only):** client window layout (auto/grid/fixed-size with measured Roblox minimum sizes, gap/margin/scale, multi-monitor and work-area support, optional borderless/always-on-top/account-named titles), per-client **anti-AFK** pulses (nudge/space/zoom with jitter; the window in use is skipped and focus/cursor are restored), CPU priority, memory trimming, graphics presets merged into `ClientAppSettings.json` (your other keys are preserved), FPS-cap and in-game-volume writers for Roblox's `GlobalBasicSettings` (written only on a real value change; pre-edit backups are kept in RAM's own folder, never inside Roblox's), and an opt-in crash watcher with bounded relaunches, cooldowns, and a mass-exit pause. Only windows RAM launched in the current session are ever touched; everything on this page is OFF by default.
- **Input link (Windows page, OFF by default):** with at least two tracked clients running, keys and clicks you do in the focused Roblox window (WASD, jump, shortcuts, clicks at the same relative position) are mirrored live to every other tracked window, scaled to each window's size. Mirroring is **state-based** (rewritten in v1.1.0): the engine tracks physically held keys/buttons and delivers only press/release edges, so holding W keeps W pressed in every linked window until you release it — auto-repeat keystrokes cause no extra work and no repeated window switching — and clicks are sent as one atomic move+press batch with your real cursor restored afterwards. The default **focus-switch delivery** briefly brings each linked window forward only on a press/release and sends real input with `SendInput` (pure mouse moves are not mirrored in this mode); **PostMessage delivery** never switches windows but some games ignore posted messages, and it does mirror drags while a button is held. An optional **Hold refresh** (focus mode, default Off) periodically re-asserts held keys for clients that drop key state on focus loss. A live status line shows the linked-window count, mirrored-event count and currently held keys; stopping the mirror flushes keyups so nothing can stick in a target. Only RAM-tracked windows are linked, your own input is never altered, and injected anti-AFK/macro pulses are not re-mirrored. Pointer-lock camera movement cannot be duplicated.
- **v1.0.8 fixes the login window's tunnel failures at the root:** the WebView2 helper now receives the UI pool bridge's loopback URL instead of only the winning upstream URL (which silently gave the login page a single-upstream bridge with no failover — the same 952 ms proxy died in every `ERR_TUNNEL_CONNECTION_FAILED` report). Cached pools are now revalidated with the parallel burst test instead of a single GET, and bridge races fan out in stages of at most four upstreams, racing immediately until the first tunnel timing is seeded.
- **v1.0.7 slims releases to four files:** a single-file EXE you can run right after downloading (no unzip; startup self-extracts for a few seconds) and the full onedir ZIP, for both x64 and ARM64. The source archive, ram-core packages, and SHA-256 sidecars are no longer release assets (the GitHub tag archive and per-asset SHA-256 digests remain).
- **v1.0.6 optimizes the Singapore route for lowest latency and smoothness:** discovery verifies up to ten finalists, keeps collecting until at least five burst-verified exits exist, caches the winner plus up to nine backups, and ranks finalists by a smoothness score (average burst latency + burst jitter) so steady exits beat spiky ones; the bridge quick-try timeout now scales with measured open time (0.5s floor), promotes a >15%-faster backup sooner, and tunnel sockets use SO_KEEPALIVE alongside TCP_NODELAY.
- **Native Windows ARM64 builds:** releases now ship `windows-arm64` packages (Python app + Rust core) built on ARM64 runners, alongside the x64 packages — Snapdragon/Copilot+ PCs run natively instead of under x64 emulation.
- **v1.0.5 fixes frozen-build HTTPS:** the packaged EXE lost Python's `idna` codec, so every session check/launch failed with `unknown encoding: idna`. The spec now bundles the full `encodings` package, `main.py` has a `--self-check` codec gate that release builds must pass, and transport failures surface as clean network errors (inconclusive, never proof of expiry). This release also standardizes the in-progress **Rust core** (`rust/`, crate `ram-core`) into the tree: same on-disk format, CI-tested with `cargo test`, shipped as `ram-core-1.0.5-windows-x64.zip` (binary + bundled web UI) alongside the primary Python EXE.

## Session safety — read before enabling refresh

RAM distinguishes three states:

| State | Meaning |
| --- | --- |
| `valid` | The exact effective cookie was accepted by the identity flow. |
| `expired` | Authoritative identity rejection/invalidation applies to the exact stored credential. |
| `unknown` / `Not checked` | Network, rate-limit, CSRF, rotation, or validation evidence is inconclusive. It is **not** proof that the cookie is dead. |

- **Automatic maintenance (opt-in):** when enabled, RAM can send authenticated empty-body `POST https://auth.roblox.com/v1/session/refresh` every six hours when due and before a due launch. The timer polls every 15 minutes; inconclusive retry backoff is 15 minutes and expiry skew is five minutes. These are RAM implementation choices, not Roblox guarantees.
- Turning maintenance off stops new periodic and queued `/v1` calls. A network request already in flight cannot be recalled; it may finish and a validated result may still be saved.
- `/v1` maintenance can replace the current session and **sign out a browser or tool using the same cookie**. It is not a read-only probe and is not logout-all. Only enable it after understanding that side effect.
- **Renew current session** uses the distinct `/v2/session/refresh` flow. Its default policy is `ask`; `always` and `never` are available. A newer final cookie and exact identity validation are required before automatic replacement storage/launch use.
- Network errors, HTTP 429/5xx, CSRF/challenge responses, and unvalidated rotations remain inconclusive. RAM does not blindly retry non-idempotent POST requests.
- Only an exactly validated replacement is automatically DPAPI-saved. Add/Import have explicit unverified-save opt-ins, but those opt-ins cannot override authoritative rejection.

RAM ships **no VPN or proxy server and no fake IP of its own**. The optional Singapore route (Settings, OFF by default) only forwards RAM's own WebView2 login window and API requests through a proxy/VPS **you supply** in Singapore; it does not change account region/age settings, bypass Roblox security controls, or route the Roblox game client itself. You are responsible for your proxy credentials and for following Roblox's terms and applicable local rules; users in Vietnam should also consult Roblox's current Vietnam/Roblox-VNG terms and official channels.

## Requirements

- Windows 10/11 x64, or Windows 11 ARM64 (Snapdragon/Copilot+ PCs: use the `windows-arm64` package; the x64 package runs under emulation there but slower).
- Roblox Player installed/launched at least once for launch features.
- .NET Framework 4.7.2+ and Microsoft Edge WebView2 Runtime Evergreen for Web login.
- For source builds: Python 3.12 matching your machine (x64 on Intel/AMD, ARM64 on ARM) from python.org, with **Add python.exe to PATH** enabled.

## Install and first run

**The current source package contains no EXE. Any separately supplied v1.4.3 candidate must be verified against its own exact hash and is not Windows/Roblox-certified.**

1. Back up your existing `%LOCALAPPDATA%\RobloxAccountManager\` directory before upgrading.
2. Review `VERIFICATION.md`, install Python 3.12 matching your machine (x64/ARM64) and the pinned requirements, then run the source checks in **Build from source**.
3. Start the reviewed source with `python main.py`. New installations start with automatic maintenance **OFF**.
4. Open **Settings → Session safety** and read the warning before opting in. Keep `ask` for `/v2` renewal unless you intentionally choose another policy.
5. Add an account through **Roblox Web login** or manual cookie entry. Use a disposable account for initial testing.

If a Windows EXE is published later, follow the [release checklist](docs/RELEASE_CHECKLIST.md): download the asset from the release (every asset carries a SHA-256 digest on the release page), run PowerShell `Get-FileHash` on the exact downloaded file, and compare the values before running it. Do not run an executable whose hash does not match, and do not represent an older internal 3.x executable as v1.4.3.

“Launch requested” means RAM sent a request to Roblox; it does not prove that a game server join succeeded.

## Settings and customization

| Area | Options |
| --- | --- |
| Language & appearance | UI language, built-in/custom theme, accent `#RRGGBB`, font family/size, button style/padding, animation enable/speed |
| PNG assets | Optional logo and header PNG; use **Browse** so RAM copies the validated image into its local asset vault |
| Roblox launch | Executable path/auto-detect, 0–60 second queue delay, auto/protocol/direct method |
| Session safety | `/v2` ask/always/never policy and separate opt-in `/v1` maintenance |
| Advanced | Multi-instance mutex, optional 773 cookie-file share-mode lock, startup checks, details panel |

Custom theme JSON files go in:

```text
%LOCALAPPDATA%\RobloxAccountManager\themes\
```

Use **Settings → Open themes folder**, add a `.json` file, then **Reload themes**. Example: [docs/custom-theme.example.json](docs/custom-theme.example.json). PNGs are imported into `%LOCALAPPDATA%\RobloxAccountManager\assets\`; arbitrary paths and Python theme files are not executed.

See [docs/CUSTOMIZATION.md](docs/CUSTOMIZATION.md) for the JSON schema, code API, precedence rules, and security limits.

## Data protection and privacy

- Data directory: `%LOCALAPPDATA%\RobloxAccountManager\`.
- Files include `accounts.json`, `settings.json`, backups, local assets, and optional custom themes.
- Cookies and maintenance metadata are encrypted using DPAPI for the current Windows user. Frozen builds do not fall back to plaintext storage. New backups require an explicit protected snapshot; invalid main files never replace a known-good backup.
- Maintenance metadata is bound to the exact cookie with a SHA-256 fingerprint inside the encrypted payload.
- Credentialed requests use exact HTTPS Roblox host allowlists. Cookies, tickets, CSRF tokens, and client assertions are redacted from Activity/exported logs. Redaction is defensive: arbitrary future cookie formats in free prose cannot be recognized reliably, so review every export before sharing.
- Web login uses a separate helper process; cookies are not passed on its command line. Temporary WebView profiles/results are cleaned up.
- RAM has no telemetry or crash-report upload in this source. Activity logs stay local unless you explicitly export them.

DPAPI protects data at rest for the same Windows user/machine; it does not make sharing an exported `accounts.json` safe. Do not publish your data directory.

## Build from source

```bat
python -m pip install -r requirements.txt
python -m compileall -q main.py web_login_helper.py ram_app tests
python -m ruff check .
python -m unittest discover -s tests
python main.py --version
python main.py
```

To build the Windows executable (onedir folder: EXE + `_internal`), run `build_exe.bat`. It installs the pinned requirements, removes stale `build`/`dist` outputs, runs compile/Ruff/all tests/the source version check, and then invokes the reviewed `RobloxAccountManager.spec`. The spec collects WebView2, Python.NET/clr_loader, and EdgeChromium assets; do not replace it with a bare PyInstaller command. A successful build still requires exact-artifact and real Windows/Roblox verification before release.

Expected version:

```text
1.4.3
```

On Linux with a virtual display, the local source checks are:

```bash
python3 -m py_compile main.py web_login_helper.py ram_app/*.py tests/*.py
python3 -m ruff check .
xvfb-run -a python3 -m unittest discover -s tests
```

## Project layout

```text
main.py                     Entry point and helper dispatch
web_login_helper.py         Isolated WebView login helper
ram_app/core.py             Storage, crypto, HTTP, validation, launch logic
ram_app/session_maintenance.py
ram_app/ui.py               Tk application and worker/event boundaries
ram_app/dialogs.py          Account/Web/Import workflows
ram_app/settings_dialog.py  Validated public settings
ram_app/i18n.py             Five-language catalogs and widget localization
ram_app/theme.py            Built-in/custom theme manager
ram_app/customization.py    Data-only theme/PNG validation
ram_app/widgets.py          Buttons, cards, scrolling, dialogs
ram_app/window_manager.py   Win32 layout/anti-AFK/watcher + client-settings writers
tests/                      Fake-HTTP, storage, helper, and Tk tests
docs/                       Customization, i18n, and release guides
```

## Verification and release

See [VERIFICATION.md](VERIFICATION.md) for exact commands, test coverage, and untested boundaries. Exact clean-replay results and artifact hashes belong to a separate hash-specific delivery guide. See [docs/RELEASE_CHECKLIST.md](docs/RELEASE_CHECKLIST.md) before tagging a release. Do not describe mocks, Wine, or a `--version` check as proof of a live Roblox fix.

## Contributing and security

- [CONTRIBUTING.md](CONTRIBUTING.md)
- [SECURITY.md](SECURITY.md)
- [CHANGELOG.md](CHANGELOG.md)

## License

GPL-3.0; see [LICENSE](LICENSE) and [THIRD_PARTY_NOTICES.txt](THIRD_PARTY_NOTICES.txt). Library notices are in `licenses/`.
