# Roblox Account Manager (RAM)

**Roblox Account Manager (RAM) is a free, open-source Windows app to manage multiple Roblox accounts on one PC:** keep every cookie encrypted with Windows DPAPI, check which sessions still work, sign in again without losing the account, and launch the game for any account — including when Roblox only works through a VPN and a changed IP keeps ending your session.

The Python core is shared by two windows: an animated HTML/CSS/JS window inside WebView2 (the default in 1.2.0) and the classic Tk window (`--ui tk`) that still owns Web login, batch launch and session maintenance. Download `RobloxAccountManager.exe` from the release page, or run the source. Session checks are honest (`valid` / `expired` / `inconclusive`), Re-login keeps your alias, and the *Running sessions* page shows which Roblox clients are actually open. A build is code-level evidence, not Windows/Roblox certification of your account.

RAM is a local manager (Python core, WebView2 or Tk front end) for cookies belonging to **your own Roblox accounts**. It validates sessions, stores credentials with Windows DPAPI, and creates Roblox launch requests. The UI is available in **English, Tiếng Việt, 日本語, 한국어, and 中文（简体）**.

> **Important:** RAM is an independent third-party tool and is not affiliated with Roblox Corporation or VNGGames. A cookie is equivalent to a password. Never publish it, send it to another person, or attach it to an issue/log. Follow Roblox's Terms of Use and applicable local rules.
>
> **Verification boundary:** this is a first public release, not a guarantee that every “Session expired” report is fixed. Automated tests use fake HTTP/Tk objects. Real Windows, WebView2/.NET, DPAPI, mutex/cookie-lock, Roblox refresh and launch behavior still require testing on a clean Windows machine with disposable accounts. See [VERIFICATION.md](VERIFICATION.md).

Tiếng Việt: [README.vi.md](README.vi.md) · Customization: [docs/CUSTOMIZATION.md](docs/CUSTOMIZATION.md) · Translations: [docs/I18N.md](docs/I18N.md) · Publishing this repo: [docs/PUBLISHING.md](docs/PUBLISHING.md)

## What RAM does

- **Two windows, one core.** The default window is HTML/CSS/JS inside WebView2: a rail, an Accounts page with statistics and account rows, a Sessions page and an Activity log, with sliding pages and spring-y dialogs. The classic Tk window (`--ui tk`) keeps the launch target card, the toolbar (*Select visible*, *Check all*, *Re-login expired*, *Session Doctor*), the details panel and the status bar, and it is the only window with Web login, batch launch and session maintenance. Both read the same encrypted store; neither bundles imagery.
- **Running sessions** (sidebar entry): lists the Roblox clients actually running on this machine — PID, image (`RobloxPlayerBeta.exe`), uptime and working set — matches them to the stored account through its recorded last PID, and offers *Check session* for the matched account or *End client* (with a confirmation) to close one client or all of them. A client being open is **not** proof that its cookie still works; the page says so and *Check session* is how you ask Roblox.
- **Six built-in themes (Aurora, Midnight, Catppuccin, Light, Forest, Sunset).** *Aurora* is the default; the header theme button cycles through all of them plus your JSON themes.
- **Smart Re-login:** the queue records each window's result and reports it ("signed in 2 of 3"), skips accounts that became valid or are busy, and — when the queue started from a Launch click — launches the accounts that signed in successfully once the queue drains.
- **Smart Launch:** one automatic retry for transient failures (network/5xx/worker) and never for a Roblox rejection; an expired session discovered mid-launch offers the one action that works; Activity logs a pre-flight summary (ready / expired / unchecked) before anything is queued.
- Expired rows provide an explicit **Re-login** action instead of another blind Launch; the timestamp is labeled **Last check**, not a cookie expiry date.
- Conflicting duplicate `Set-Cookie` headers, ambiguous Domain/Path scopes, duplicate security attributes, malformed expiry and combined credentials are **inconclusive**, not first/last-wins rotation or proof of expiry. Ambiguity stops validation/launch/maintenance/renewal candidate use; unrelated/out-of-scope headers are ignored using the request URL.
- Account backups use an explicit protected snapshot or are skipped for an invalid main file. Legacy cookie/metadata is migrated to DPAPI, unknown account fields round-trip, and a recovered legacy backup is re-encrypted before use. A valid main that cannot be protected opens read-only rather than restoring an older backup.
- Web login helper success results accept only the current `dpapi:` envelope; legacy plaintext/base64 decryption is confined to explicit AccountStore migration.
- Check/launch callbacks carry worker generations so stale results/progress/prompts cannot overwrite newer account state.
- Refresh/destructive confirmations default to **No**. Activity redaction covers named cookie fields in headers/JSON and known opaque formats; unknown future formats in arbitrary free prose still require manual review before sharing.
- Local Web login polling latency is reduced (cookie polling 0.5s; helper-result polling 250ms) without removing exact-cookie validation, DPAPI, host allowlists, backoff, or profile cleanup. This does not promise faster Roblox authentication or permanent sessions.
- Five selectable UI languages with English fallback and preserved draft input when switching languages.
- Six built-in themes: Aurora, Midnight, Catppuccin, Light, Forest, and Sunset.
- Data-only custom themes from JSON files or the source API; no theme file is executed as Python.
- Optional locally imported PNG logo/header images, with file-signature, path, size, and pixel-dimension checks.
- Configurable accent color, font family/size, button style/padding, and animation speed.
- A larger, validated Settings dialog with fixed footer and scrolling on small screens.
- **Automatic `/v1` session maintenance is now opt-in (OFF by default for new/missing settings).** An explicit existing opt-in is preserved.
- More robust details-scroll restoration after rebuilding a Tk canvas.
- GitHub-oriented CI, security/contributing docs, release checklist, clean-source packaging, and reproducible test commands.

## Who it is for, and the questions people actually search for

- **“Roblox session expired after turning VPN off/on”** — Roblox binds a session to the IP that created it; this app detects the change, stops automatic refresh from provoking a revocation, and gives you a one-click Re-login. [Details](#session-expired-after-switching-vpn-or-network).
- **“How to manage multiple Roblox accounts on one PC”** — one list, per-account cookies, multi-instance launch, no browser juggling.
- **“Roblox account manager for Windows”** — a single `RobloxAccountManager.exe`, no installer, no account cloud, data stays in `%LOCALAPPDATA%\RobloxAccountManager\`.
- **“How to check if a Roblox cookie is still valid”** — *Check* asks Roblox for the exact stored cookie and reports `valid`, `expired` or `inconclusive` instead of guessing.
- **“Which Roblox client is using my account?”** — the *Running sessions* page lists the open `RobloxPlayerBeta.exe` processes with PID, uptime and RAM, matched to an account through its recorded `last_pid`.
- **“Roblox needs a VPN in my country”** — the app is built for that setup: one fixed exit, a visible `net <code>`, and Re-login instead of blind launches. [Guide](#when-a-vpn-is-mandatory-to-reach-roblox).

**Topics:** roblox account manager · multiple Roblox accounts · Roblox cookie manager ·
Roblox session checker · Roblox multi-instance · Roblox launcher for Windows ·
Python Tkinter desktop app · DPAPI cookie encryption · VPN-stable Roblox sessions.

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

The application does **not** provide VPN, proxy, fake-IP, region-lock, age-verification, or Roblox security-control bypass functionality. Users in Vietnam should consult Roblox's current Vietnam/Roblox-VNG terms and official channels.

## “Session expired” after switching VPN or network

Roblox binds a login session to the IP address that created it. Turning a VPN or proxy off/on, switching Wi-Fi/hotspot, or a new ISP address changes that IP, and Roblox can end the session on the next request (usually `401` from `users.roblox.com/v1/users/authenticated`). Once Roblox has ended a session, **no client can revive it** — `/v1` refresh and `/v2` renewal included. Signing in again on the network you will keep using is the only fix.

RAM does not promise the impossible. It does six concrete things:

- **It stops provoking the revocation.** RAM stores a short hash of the local egress address (no third-party IP service, no raw address). When the egress changed, *automatic* `/v1` refresh is paused, because a session-replacing POST from the new address is exactly what can finish off a session Roblox is about to revoke. A banner above the list and a **Network changed** row note say so.
- **It does not cry “Expired” by mistake.** If an account was validated recently, or its egress just moved, a `401` is re-probed up to twice with read-only `GET`s before the row is labelled. Network errors, 429/5xx and CSRF challenges remain `unknown`.
- **It signs you back in with one click, and reports honestly.** Expired rows show **Re-login**; **Re-login expired** queues every expired account, opening one isolated WebView2 login at a time while keeping the account entry, alias, description and BrowserTrackerID. Accounts that became valid are skipped, and the run ends with "signed in 2 of 3" instead of a silent stop. **Session Doctor** explains each account's state, the evidence, and the next step.
- **It finishes what you started.** When the queue began because you pressed Launch, the accounts that signed in successfully are launched once it drains. If the session dies between the check and the ticket, RAM offers the same fix and launches afterwards.
- **Launch does not shoot itself in the foot.** One automatic retry for transient failures only; a Roblox rejection (401, ambiguous cookie, rotated-but-unvalidated credential, 429) is never repeated. Checking several accounts right after an egress change asks first (default **No**), because probing many sessions from a new address can end them together.
- **It explains itself.** Startup reports a moved network with a short network code, the doctor refreshes as results arrive, and **Export report** / **Copy report** produce a cookie-free diagnosis you can share.

Recommended routine: pick one stable network for Roblox, sign in there (preferably through RAM's Web login so no browser keeps a competing copy), never use the same cookie in two places at once, and when you must move networks, use **Session Doctor → Re-login all expired**.

The fingerprint is read from the local routing table only (a UDP `connect()` sends no packet). If an ISP re-numbers the public IP without changing the network adapter, RAM cannot see it — rely on **Last verified** in Details/Session Doctor in that case.

## The layout

There is no art direction to explain, and that is deliberate: the glass-blue hero
that used to sit above the list is gone, because a card, pills and stat blocks
painted on one canvas are the easiest way to end up with text on top of text in
Tk. What is left is the composition that has to work every day:

| Area | What is there |
| --- | --- |
| Header | Page title, search box, language selector, theme button. |
| Accounts page | Launch target card (Place ID / Job ID / Launch data / method), toolbar, account list, details panel. |
| Sessions page | One card per running Roblox client: PID, image, uptime, RAM, account match, *End client*. |
| Status bar | Selected / valid / expired counts, the `net` fingerprint and the version. |

The window opens at 980×620 (or the screen minus margins, whichever is smaller)
and cannot be dragged below 780×500, so it fits above a taskbar and leaves room
for the game beside it. Rounded cards and pills are drawn with Tk canvases
(`ram_app/ui_kit.py`), the themes are data-only palettes, and nothing depends on a
screenshot or an image asset.

## The animated window

Next to the classic Tk window there is now a second one: the same account list,
checks and launches drawn as HTML/CSS/JS inside WebView2, with sliding pages,
spring-y dialogs, a bubble burst on click and a drifting aurora backdrop. It is
served by the app itself over loopback, so nothing leaves the PC.

```powershell
python main.py --ui web    # animated window (what 1.2.0 opens)
python main.py --ui tk     # classic window (web login, batch launch)
python main.py             # auto: animated, falling back to Tk
```

That window is what `v1.2.1` opens by default. Web login/Re-login, batch launch,
session maintenance and rotated-cookie persistence are still Tk-only — start with
`--ui tk` for those. The bridge exposes no cookie to the page at all; see
[docs/WEBUI.md](docs/WEBUI.md) for the security model and the exact limits.

### Rust core (branch only)

`rust/` is a Rust implementation of the layer behind the window — the account
store, DPAPI protection, cookie checks, sessions, preferences and the same
`/api/state` + `/api/action` bridge — serving the same page. It also launches a
place (ticket, then `roblox-player:` or `--app -t <ticket>`). It is **not** what
you download: its ticket flow has never met real Roblox, and Web login / re-login
are still Python-only, so the published EXE is unchanged. On `windows-latest` it
builds, passes 102 tests and produces a 1,604,608-byte binary; see
[docs/RUST_CORE.md](docs/RUST_CORE.md) for the contract and the honest limits of
that number.

## Running sessions — what is open right now

**Sessions** in the sidebar answers one question: which Roblox clients are running on this PC?

- `tasklist /fo csv /nh` on Windows (`ps -eo pid=,etime=,rss=,args=` elsewhere) is read on a worker thread; only image names matching `RobloxPlayerBeta`, `RobloxPlayerLauncher` or `RobloxPlayer` are kept, so `RobloxStudioBeta` and unrelated processes are ignored.
- The list refreshes every four seconds while the page is open (and stops as soon as you leave it). Rows are only rebuilt when the PID set changes, so hovering and scrolling stay stable.
- A row is matched to an account only through the PID RAM recorded the last time it launched that account (`last_pid`). Anything else is shown as *Unknown account* rather than guessed.
- **End client** asks first and then terminates that PID (`taskkill /PID … /T /F`, `kill -TERM` elsewhere). It reports the OS error verbatim when Windows refuses. Ending a client does not delete the account or its cookie; it only clears the stale `last_pid` so the row cannot keep claiming a dead session.
- **Check session** asks Roblox whether the cookie still works. An open client proves nothing about cookie validity — a client can keep running after Roblox already ended the session.

Process names, PIDs and account names are data: they are never translated or redacted into something misleading, and the enumeration never sends anything off the machine.

## When a VPN is mandatory to reach Roblox

If Roblox is blocked on your network, a VPN is required just to load `roblox.com`. That does not conflict with this app — it only requires **one stable exit**:

1. Pick **one VPN server** (same country/city, same exit IP) and connect **before signing in**. Avoid "random/fastest server" or reconnects that hand out a new IP — that is what ends sessions.
2. **Sign in once while connected**, then keep the VPN on while using the app and launching.
3. The status bar shows the egress code (`net 3f9a1c2b7d40`). If the VPN reconnects elsewhere the code changes and the **Network changed** banner appears — use **Re-login**, not Launch.
4. With split tunnelling, route `RobloxPlayerBeta.exe` and the app's WebView2 window through the VPN. What matters is that the IP Roblox sees is the same at sign-in, check and launch.
5. Shared datacenter exits can trigger captchas or blocks; switching servers means signing in again.

The app supports this directly: a changed network triggers *Yes = sign in again first (then the game opens) / No = launch anyway / Cancel = nothing* before launching, automatic `/v1` refresh stays paused after an egress change, and **Re-login expired** / **Session Doctor** re-open accounts one at a time while keeping their entries.

## Requirements

- Windows 10/11 x64.
- Roblox Player installed/launched at least once for launch features.
- .NET Framework 4.7.2+ and Microsoft Edge WebView2 Runtime Evergreen for Web login.
- For source builds: Python 3.12 x64 from python.org, with **Add python.exe to PATH** enabled.

## Install and first run

**Download the EXE and its `.sha256` from the same release page and compare hashes before running it. Any executable supplied outside a release is unverified and is not Windows/Roblox-certified by this document.**

1. Back up your existing `%LOCALAPPDATA%\RobloxAccountManager\` directory before replacing anything.
2. Review `VERIFICATION.md`, install Python 3.12 x64 and the pinned requirements, then run the source checks in **Build from source**.
3. Start the reviewed source with `python main.py`. New installations start with automatic maintenance **OFF**.
4. Open **Settings → Session safety** and read the warning before opting in. Keep `ask` for `/v2` renewal unless you intentionally choose another policy.
5. Add an account through **Roblox Web login** or manual cookie entry. Use a disposable account for initial testing.

Releases are produced by `.github/workflows/release.yml`, which builds on `windows-latest`, runs the same gates as CI, compares the built EXE's `--version` with the source version, and publishes the EXE, the SHA-256 sidecar, a Windows ZIP and a source archive. Follow the [release checklist](docs/RELEASE_CHECKLIST.md), run PowerShell `Get-FileHash` on the exact downloaded file, and compare it before running. Do not run an executable whose hash does not match, and do not take a build from anywhere except this repository's release page.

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
node --test ram_app/webui/tests/state.test.mjs
python -m unittest discover -s tests
python main.py --version
python main.py
```

To build the Windows onefile executable locally, run `build_exe.bat` (releases use `.github/workflows/release.yml` instead). It installs the pinned requirements, removes stale `build`/`dist` outputs, runs compile/Ruff/all tests/the source version check, and then invokes the reviewed `RobloxAccountManager.spec`. The spec collects WebView2, Python.NET/clr_loader, and EdgeChromium assets and bundles `ram_app/webui` so the animated window has its page; do not replace it with a bare PyInstaller command. A successful build still requires exact-artifact and real Windows/Roblox verification before release.

Expected version:

```text
1.2.1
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
ram_app/theme.py            Built-in/custom theme manager + gradient stops
ram_app/ui_kit.py           Gradient canvas, rounded cards, pill buttons
ram_app/sessions.py         Roblox process enumeration, matching, kill
ram_app/webapp.py           WebView2 window + fallback watchdog
ram_app/webui_server.py     Loopback HTTP bridge for that window
ram_app/webbridge.py        State snapshots and actions over the core
ram_app/webui/              The HTML/CSS/JS page and its node tests
ram_app/customization.py    Data-only theme/PNG validation
ram_app/widgets.py          Buttons, cards, scrolling, dialogs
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
