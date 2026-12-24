# Changelog

RAM's public story starts at **1.0.0**. Everything in this file describes that
release; earlier internal iterations were never published and are not supported.

Tagged releases are built by `.github/workflows/release.yml` on `windows-latest`.
This file describes the source, not a certification of any built binary.

## Unreleased — the Rust core (branch only, no download)

A second implementation of everything behind the window now lives in `rust/`:
`accounts.json`/`settings.json` read and written byte-compatibly, DPAPI cookie
envelopes, cookie checks, the session list, preferences, and the same loopback
bridge (`/api/state`, `/api/action`). The page in `ram_app/webui` is served
unchanged, so there is still one UI.

It is **not** a release. It can add and check accounts, list and end clients, and
launch a place — but the ticket flow has never met real Roblox, so the published
EXE is still the Python build. See [docs/RUST_CORE.md](docs/RUST_CORE.md) for the
contract, the option list and the exact CI numbers (102 tests, `ram-core.exe` at
1,604,608 bytes on `windows-latest`; the zip is 910,540 bytes).

Launching in this build, in the order it happens: `ROBLOX_singletonEvent` and an
*acquired* `ROBLOX_singletonMutex` (retried for ~3 s), the 773 cookie lock, a
ticket from `auth.roblox.com` (empty-body POST first, one CSRF retry, one fallback
to the client-assertion shape on a 401), then the client started directly with
`--app -t <ticket> -j <join> -b <tracker> --launchtime=… --rloc --gloc`. A 403 is
reported as a locked account, a 429 stops without retrying, and a 401 never marks
an account expired until the identity endpoint agrees. The `roblox-player:`
protocol is used when it is selected or when no `RobloxPlayerBeta.exe` is found,
because an old bootstrapper handler closes the other clients.

Three of those details — the empty-body ticket POST with a game-page `Referer` and
no `Origin`, the need for an *acquired* mutex next to the event, and the extra
direct-launch arguments — were cross-checked against Roblox MultiHub (GPL-3.0),
credited in `THIRD_PARTY_NOTICES.txt`. Its WinForms UI, its binaries and its
artwork were not copied; this is a Rust implementation of the same published
protocol behaviour. Nothing here has been run against real Roblox yet, a rotated
cookie is not stored, there is no retry ladder and no launch queue: those remain
Python-only for now.

## v1.2.1 — the layout the window actually needed (2026-12-22)

`v1.2.0` shipped an animated window that looked broken the moment it opened: a
single giant account card, two thirds of the window empty, a blank banner bar and a
stray scrollbar. Three CSS mistakes, each now covered by a test:

- **`.row` was defined twice.** The account row (`38px | text | buttons`) was
  overridden by a second `.row` block written for the two fields inside the launch
  dialog, so every account row became a two-column, full-height card. The dialog
  now uses `.field-row`, and a test fails if a plain class selector is ever defined
  twice.
- **All three pages stayed in the layout.** Inactive pages were hidden with
  `visibility: hidden`, which keeps a flex child in flow — so the visible page got a
  third of the window and the rest was blank gradient. Inactive pages are now
  `display: none` and the active one animates in; a test asserts the page rule
  never goes back to `visibility`.
- **`hidden` lost to `display`.** `.banner` and `.empty` set `display`, which
  overrides the `hidden` attribute, so an empty banner and "No accounts yet" kept
  painting. `[hidden] { display: none !important }` now wins, and a test pins it.

Also tightened for the real window: a 78 px rail with stroked icons that stay
visible, smaller statistics cards, 38 px avatars, 54 px rows (six fit at
1000×640), one scroll container per page with a thin scrollbar, a two-line network
banner, and a `max-width: 860px` pass for the 780×500 minimum.

## v1.2.0 — the animated window (2026-12-22)

**A second window, drawn as HTML/CSS/JS inside WebView2.** Same accounts, same
DPAPI storage, same Roblox calls — but sliding page transitions, dialogs that fade
and lift, a bubble burst on every button, and a slow aurora backdrop. The classic
Tk window is still there and still complete: `python main.py --ui tk` (or
`RobloxAccountManager.exe --ui tk`).

- **Motion that respects the machine.** Every animation runs on `transform` and
  `opacity` only — no layout, no repaint of the list — and the Settings checkbox or
  `prefers-reduced-motion` switches all of it off.
- **Six themes** (Midnight, Aurora, Catppuccin, Forest, Sunset, Light) with text
  contrast asserted in the test suite, in a 1000×640 window that cannot be dragged
  below 780×500.
- **The page cannot see a cookie.** It talks to a loopback-only HTTP bridge with a
  fresh random token per window, a `Host` check (DNS rebinding), an `Origin` check,
  a 64 KB body cap, traversal-proof static serving from one directory, and a
  `default-src 'none'` CSP. Accounts are addressed by id; DPAPI and Roblox stay in
  Python. A failed write is rolled back instead of pretending the account was added.
- **A blank window is not an option.** If the page never calls the bridge within
  20 seconds (JavaScript error, missing asset, broken WebView2), a watchdog closes
  it and the app opens the Tk window instead.
- **Fallback everywhere.** `--ui auto` (the default) tries the animated window and
  falls back to Tk when `pywebview`, the WebView2 runtime, or the page itself is
  unavailable; `--ui web` makes that failure an error instead of a silent switch.

Limits, stated plainly: **Web login / Re-login, batch launch, the launch queue,
session maintenance and rotated-cookie persistence are still Tk-only.** Re-login
from the animated window answers with that sentence instead of failing quietly, and
a rotated cookie discovered during a check is logged, not stored — use the classic
window (`--ui tk`) for those. CI cannot render a window, so layout, animation feel
and WebView2 behaviour are hand-checked on Windows only; see
[docs/WEBUI.md](docs/WEBUI.md) and `VERIFICATION.md`.

## v1.1.0 — a window that fits (2026-12-22)

**Smaller by default.** The window opens at 980×620 (or the screen minus margins,
whichever is smaller) instead of 1120×680, and cannot be dragged below 780×500.
The sidebar is 168 px, the details panel 232 px, the header title 14 pt, and the
paddings, rows, status bar and dialogs were tightened to match, so the app no
longer covers the screen it is sitting next to.

### Fixes

- **A theme change emptied the Running sessions page.** `_rebuild_main_view()`
  destroyed the widgets and rebuilt them, but the rows and the summary line were
  only filled by the next four-second scan — so the page looked empty right after
  switching theme. The rebuild now re-renders the cached rows and their summary.
- **The first theme before settings load was still "midnight"**, while the
  validated default is *Aurora*; a fresh window therefore had to repaint once on
  startup. Both now come from one constant, and an unknown saved name falls back
  to the same palette.
- Dialogs open at 460×400 (minimum 360×280) instead of 520×480, so they no longer
  sit on top of the account list they are asking about.

### Known limits

Same as v1.0.0: no live Roblox/WebView2/DPAPI verification in CI, and the binary
is unsigned. See `VERIFICATION.md`.

## v1.0.0 — Roblox Account Manager, first public release (2026-12-22)

A local Windows app for managing **your own** Roblox accounts: keep each cookie
encrypted, check which sessions still work, sign in again without re-adding the
account, and launch the game — one window, no browser tab juggling.

### Accounts and sessions

- **Multiple accounts in one list** with alias, description, avatar, status
  (`valid` / `expired` / `inconclusive`), last-check time and last launch.
- **Check** validates the exact stored cookie against Roblox's identity flow;
  duplicates, ambiguous cookie scopes and malformed attributes are treated as
  *inconclusive* instead of guessing first/last-wins.
- **Re-login** opens the Web login for one account and keeps its alias,
  description and settings; the account is never deleted to "fix" a session.
- **Smart Re-login queue:** every login window records `signed_in` / `open` /
  `skipped`, the run ends with counts, accounts that became valid or are busy are
  skipped with a logged reason, and a queue started from Launch launches the
  accounts that signed in once it drains.
- **Smart Launch:** one automatic retry for transient failures (network, 5xx,
  worker error) and never for a Roblox rejection, 429 or ambiguous cookie; a
  session that expires mid-launch offers Re-login once per batch.
- **Session Doctor:** a cookie-free report (copy or export), per-account diagnosis
  and the short network code, so an "expired" row can be explained.

### Networks that require a VPN

- **Local egress fingerprint** (`net <hash>` in the status bar and Activity): if
  the network differs from the one that verified a session, Launch asks *sign in
  again first / launch anyway / cancel* instead of silently spending a session.
- Automatic `/v1` session maintenance is **opt-in and off by default**, and it is
  paused while the egress differs from the verified one.
- The README documents the sequence for networks where Roblox needs a fixed VPN
  exit: one server, sign in while connected, split-tunnel the player and login
  window, a server switch means signing in again.

### Running sessions page

- Lists the Roblox clients actually open on the PC (`tasklist` on Windows, `ps`
  elsewhere), with PID, image, uptime and working set; `RobloxStudioBeta` and
  unrelated processes are ignored.
- A row is matched to an account **only** through the `last_pid` that account
  recorded at launch; anything else reads *Unknown account* rather than a guess.
- Refreshes every four seconds while the page is open, rebuilds rows only when
  the PID set changes, and can end one client or all of them after a
  confirmation (`taskkill /T /F`), surfacing the OS error verbatim on failure.
  Ending a client never deletes an account or its cookie.

### Interface

- **Plain, predictable layout:** the Accounts page is the launch target card, one
  toolbar (*Select visible*, *Check all*, *Re-login expired*, *Session Doctor*),
  then the account list with its details panel. No hero card, no decorative
  backdrop, no overlapping panels — the redesign that shipped a glass hero was
  dropped, and a `theme: "sam"` left in an old settings file is mapped back to
  *Aurora* on load.
- **Six built-in themes** (Aurora, Midnight, Catppuccin, Light, Forest, Sunset),
  data-only custom themes from JSON, and optional local PNG logo/header.
- **Five UI languages** (English, Tiếng Việt, 日本語, 한국어, 中文) with English
  fallback.

### Storage and privacy

- Cookies and maintenance metadata are encrypted with **DPAPI** for the current
  Windows user; new backups require an explicit protected snapshot and an invalid
  main file never replaces a known-good backup.
- Credentialed requests use exact HTTPS Roblox host allowlists; cookies, tickets,
  CSRF tokens and client assertions are redacted from Activity and exports.
- Web login runs in a separate helper process; cookies are never passed on its
  command line, and temporary WebView profiles are cleaned up.
- No telemetry, no crash upload, no network call except the Roblox endpoints the
  feature you use requires.

### Verification

- The unit and Tk suite in `tests/` covers: cookie parsing and ambiguity rules, DPAPI round-trips,
  backup/migration, launch URL construction and retry policy, egress gating,
  process parsing/matching/kill commands, i18n catalogs, and Tk tests for the
  account list, dialogs, sessions page, toolbar, theme switching and the
  end-client confirmation.
- CI (`windows-latest`) runs compile, Ruff, the version gate, the full suite with
  a real Tk display and a secret-pattern scan; the release workflow rebuilds the
  EXE, compares its `--version` with `ram_app.core.VERSION` and publishes the
  EXE, its SHA-256 sidecar, a Windows ZIP and a source archive.

**Boundaries:** CI never contacts Roblox, DPAPI, WebView2 or a live game; a
reported `401`, a VPN provider's IP stability and the effect of ending a client
on a running session are not proven here. See `VERIFICATION.md`.
