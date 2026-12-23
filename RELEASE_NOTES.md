# Roblox Account Manager v1.1.0 — smaller window, three fixes

Same app as 1.0.0, now one size smaller and with the rough edges sanded off.

## What changed

**The window is compact.** It opens at 980×620 (screen width minus margins on a
smaller display) and refuses to go below 780×500 — instead of 1120×680. Sidebar,
details panel, header, paddings, list rows, status bar and dialogs shrank with it,
so RAM can sit beside the game instead of on top of it.

**Three fixes**

- Switching theme no longer leaves *Running sessions* blank: the rebuild now
  re-renders the rows it already had, instead of waiting up to four seconds.
- The window no longer starts on an intermediate palette before applying the
  saved one — the startup default and the validated default are the same value.
- Add/Import/Settings dialogs are 460×400 (minimum 360×280) instead of 520×480.

Nothing else changed: same storage, same session rules, same commands.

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
