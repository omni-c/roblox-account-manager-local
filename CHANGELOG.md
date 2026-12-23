# Changelog

RAM's public story starts at **1.0.0**. Everything in this file describes that
release; earlier internal iterations were never published and are not supported.

Tagged releases are built by `.github/workflows/release.yml` on `windows-latest`.
This file describes the source, not a certification of any built binary.

## Unreleased — the animated window (preview)

Not part of any tagged release yet. `v1.1.0` (the Tk window) is still what the
release page ships.

A second window, built as HTML/CSS/JS inside WebView2 (`pywebview`), shares the
same Python core:

- Sliding page transitions, dialogs that fade and lift, a bubble burst on every
  button, and a slow aurora backdrop — all on `transform`/`opacity` only, all
  switched off by the Settings checkbox or `prefers-reduced-motion`.
- Six themes with contrast-checked text colours, a compact 1040×660 window
  (minimum 780×500).
- The page talks to a loopback-only HTTP bridge with a per-window token, `Host`
  and `Origin` checks, a 64 KB body cap, path-traversal-proof static serving, and
  `default-src 'none'` CSP. **No cookie is ever sent to the page.**
- If the page does not call the bridge within 20 seconds, the watchdog closes the
  blank window and the app opens the Tk window instead.

`python main.py --ui web` opens it, `--ui tk` keeps the classic window, and the
default `--ui auto` tries the web window first.

Limits, stated plainly: Web login / Re-login, batch launch, launch queue, session
maintenance and rotated-cookie persistence remain Tk-only for now, and CI cannot
render the window — see [docs/WEBUI.md](docs/WEBUI.md).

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
