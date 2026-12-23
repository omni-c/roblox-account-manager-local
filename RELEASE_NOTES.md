# Roblox Account Manager v1.2.1 — the layout fixed

`1.2.0` opened with a single oversized account card, two thirds of the window
empty, a blank banner bar and a stray scrollbar. That was not a rendering quirk: it
was three CSS mistakes, and this build fixes all three.

## What was wrong

- **Every account row became a giant card.** The two-column rule written for the
  fields in the launch dialog also matched the account row, and — being later in
  the file — won. The dialog now has its own class.
- **Two thirds of the window was blank.** Inactive pages were hidden with
  `visibility: hidden`, which still reserves space, so the page you were looking at
  only got a third of the height. Inactive pages are now out of flow, and the
  active one animates in.
- **The banner bar had no text and an empty card floated under the list.**
  `hidden` was being overridden by the components' own `display` rules.

## What else changed

Six rows now fit in the default 1000×640 window instead of three: a 78 px rail
with icons that stay visible at any size, smaller statistic cards, 38 px avatars,
one scroll container per page with a thin scrollbar, and a layout pass for the
780×500 minimum width.

## Why the version number moved

The tag `v1.2.0` and its assets are removed: a version number must keep pointing at
one build. `v1.2.1` is the same code with the fix, and it is what the release page
now carries.

## Still true

Web login/Re-login, batch launch, session maintenance and rotated-cookie
persistence remain Tk-only — `RobloxAccountManager.exe --ui tk`. No cookie is ever
sent to the page. CI cannot render a window, so the layout is checked by hand on
Windows plus static CSS contracts in the test suite.

---

# Roblox Account Manager v1.2.0 — the animated window

The big one: RAM now has a second window, drawn as HTML/CSS/JS inside WebView2.
Same accounts, same DPAPI storage, same Roblox calls — sliding pages, dialogs that
fade and lift, a bubble burst on click, a slow aurora backdrop. The classic Tk
window is untouched and still the complete one.

## What changed

**A new window.** `--ui auto` (the default) opens it when WebView2 is available;
`--ui tk` opens the classic window; `--ui web` refuses to fall back silently.
Six themes (Midnight, Aurora, Catppuccin, Forest, Sunset, Light), all contrast
checked, in a 1000×640 window that cannot be dragged below 780×500.

**Smooth without cheating.** Every animation touches only `transform` and
`opacity` — nothing that forces layout — and one checkbox (or
`prefers-reduced-motion`) turns all of it off.

**Nothing new to trust.** The page is served by the app itself over loopback with
a fresh token per window, `Host` and `Origin` checks, a 64 KB body cap, and a
`default-src 'none'` CSP. Accounts are addressed by id: **no cookie is ever sent to
the page**, and DPAPI/Roblox stay in Python. An account whose save fails is refused
and rolled back, not shown as added.

**No blank windows.** If the page does not reach the bridge within 20 seconds, a
watchdog closes it and the app opens the classic window instead.

## What is still classic-window only

Stated plainly, because it matters when you need it:

- **Web login and Re-login** (the account is already stored; this is the flow that
  signs it back in without re-adding it).
- **Batch launch and the launch queue**, session maintenance automation, and
  storing a rotated cookie that Roblox hands back during a check.

Run the classic window with `RobloxAccountManager.exe --ui tk` for those. The
animated window answers "Re-login from this window is not built yet" when asked,
and the Activity log says so when a rotated cookie was not stored.

## Verification boundary

CI builds and tests this source on Windows: the full suite (bridge, server,
watchdog, assets, JavaScript units) plus the Tk tests. CI does **not** open a
window — layout, animation feel and WebView2 quirks were checked by hand, and the
binary is unsigned (SmartScreen will warn). A build is code-level evidence, not a
promise about your account or Roblox's servers. See `VERIFICATION.md`.

---

# v1.0.0 — first public release

A local Windows app for managing **your own** Roblox accounts: encrypted cookies,
honest session checks, Re-login that keeps the account, and launching the game
without opening a browser for every alt.

Download `RobloxAccountManager.exe` (or `RAM-1.1.0-windows-x64.zip`), verify it
against the `.sha256` sidecar from the same release, then run it. Source is in
`RAM-1.1.0-source.zip`; the repository is the same code.

## What it does

**Accounts.** One list with alias, description, avatar, status (`valid` /
`expired` / `inconclusive`) and the last check. Cookies are encrypted with DPAPI
for your Windows user, and nothing is uploaded anywhere.

**Sessions that tell the truth.** *Check* asks Roblox whether the exact stored
cookie still works. Duplicate `Set-Cookie` headers, ambiguous Domain/Path scopes
and malformed attributes are reported as *inconclusive* instead of guessing.
*Re-login* opens the Web login and keeps the alias and settings — it never
deletes the account to "fix" it.

**Smart Re-login and Launch.** The re-login queue records each window
(`signed_in` / `open` / `skipped`), skips accounts that became valid or are busy,
and launches the ones that signed in when the queue came from a Launch click.
Launch retries once on transient failures only, and a session that dies mid-launch
offers Re-login once per batch.

**Networks that need a VPN.** RAM never suggests turning the VPN off. It shows a
local `net <code>` fingerprint; if the network changed since a session was
verified, Launch asks *sign in again first / launch anyway / cancel*. Automatic
`/v1` maintenance is opt-in, off by default, and pauses when the egress moved.

**Running sessions.** A new page lists the Roblox clients actually open on this
PC — PID, image, uptime, RAM — matched to an account only through the `last_pid`
it recorded. Refresh runs every four seconds while the page is open; *End client*
and *End all* ask first and report the OS error verbatim if Windows refuses.

**Interface.** A plain window: launch target on top, one toolbar (*Select
visible*, *Check all*, *Re-login expired*, *Session Doctor*), the account list
with a details panel beside it, and the counts plus the `net` code in the status
bar. Six themes, five languages, custom JSON themes and optional local PNGs.
There is no decorative hero or glass card — that design was dropped.

## Verify before you trust it

```bat
python -m compileall -q main.py web_login_helper.py ram_app tests
python -m ruff check .
python -m unittest discover -s tests
python main.py --version   :: expect 1.0.0
```

```powershell
Get-FileHash .\RobloxAccountManager.exe -Algorithm SHA256
```

CI runs those gates on `windows-latest` with a real Tk display; the release
workflow rebuilds the EXE, compares its `--version` with `ram_app.core.VERSION`,
then publishes the EXE, its SHA-256 sidecar, a Windows ZIP and a source archive.

## Boundaries

- CI never contacts Roblox, DPAPI, WebView2 or a game server. It does not prove
  that Roblox will accept your cookie, that a VPN keeps one exit IP, or that
  ending a client ends a session.
- This is unofficial tooling. It does not modify, patch or inject into the Roblox
  client — but Roblox's Terms of Use restrict third-party automation, multi-instance
  launching and sharing credentials, and accounts can be restricted for those
  reasons. Use throwaway accounts first, and never run exploits or modified
  clients alongside it.
- The binary is not code-signed, so Windows SmartScreen may warn.
