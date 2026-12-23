# Changelog

RAM's public story starts at **1.0.0**. Everything in this file describes that
release; earlier internal iterations were never published and are not supported.

Tagged releases are built by `.github/workflows/release.yml` on `windows-latest`.
This file describes the source, not a certification of any built binary.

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

- **Glass-blue "Sam" design:** deep navy → royal backdrop with soft folded
  petals, a light glass card with layered shadow, a near-black primary pill and a
  white secondary pill, letter-spaced upper-case micro labels — all drawn with
  Tk canvases (`ram_app/ui_kit.py`), so there is no Pillow, no bundled imagery
  and no new dependency.
- **Introducing RAM welcome card** (`ram_app/welcome.py`): the same composition
  as a frameless, draggable window with *Get started*, *Sign in* and a repo link.
  Open it from the **?** button; it never opens itself.
- **Seven built-in themes** (Sam, Aurora, Midnight, Catppuccin, Light, Forest,
  Sunset), data-only custom themes from JSON, and optional local PNG logo/header.
- **Five UI languages** (English, Tiếng Việt, 日本語, 한국어, 中文) with English
  fallback, letter-spaced labels included.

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

- 360+ unit and Tk tests: cookie parsing and ambiguity rules, DPAPI round-trips,
  backup/migration, launch URL construction and retry policy, egress gating,
  process parsing/matching/kill commands, i18n catalogs, and Tk tests for the
  account list, dialogs, sessions page, hero, welcome card, theme switching and
  the end-client confirmation.
- CI (`windows-latest`) runs compile, Ruff, the version gate, the full suite with
  a real Tk display and a secret-pattern scan; the release workflow rebuilds the
  EXE, compares its `--version` with `ram_app.core.VERSION` and publishes the
  EXE, its SHA-256 sidecar, a Windows ZIP and a source archive.

**Boundaries:** CI never contacts Roblox, DPAPI, WebView2 or a live game; a
reported `401`, a VPN provider's IP stability and the effect of ending a client
on a running session are not proven here. See `VERIFICATION.md`.
