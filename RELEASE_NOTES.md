# Roblox Account Manager v1.3.0 — the dashboard redesign and a Running sessions page

v1.3.0 is a look-and-feel release with one new feature. Nothing about cookie
validation, launch or the egress guard changed; the same rules from v1.2.1 still
apply, including "keep one VPN exit IP and Re-login instead of Launch when the
network code changes".

## New look: the aurora dashboard

- **Pill navigation** on the left — *Accounts*, *Sessions*, *Activity* — instead of
  three flat rows.
- **Gradient hero banner** on the Accounts page: greeting, live counters
  (`accounts · valid · expired · running · net <code>`) and three one-click
  actions — *Re-login expired*, *Check all*, *Session Doctor*.
- **Rounded cards** for the account list, details and the new page, on a soft
  pastel background.
- Everything is drawn with plain Tk canvases (`ram_app/ui_kit.py`): **no Pillow,
  no bundled images, no new dependency**, and every older theme keeps the new
  layout. The hero gradient follows the theme, and a custom theme without a
  gradient falls back to the default one instead of an unpainted banner.
- **Aurora is the default for a fresh install.** An existing install that never
  touched its theme moves from `midnight` to `aurora` once (`ui_rev` in
  `settings.json`); the theme button still cycles back, and a theme you chose
  yourself is never overridden again.

## New page: Running sessions

Sidebar → **Sessions** answers "which Roblox clients are open on this PC?"

- Reads `tasklist /fo csv /nh` on Windows (`ps` elsewhere) on a worker thread,
  keeping only `RobloxPlayerBeta`, `RobloxPlayerLauncher` and `RobloxPlayer`;
  `RobloxStudioBeta` and unrelated processes are ignored.
- Each row: PID, image name, uptime, working set, and the account it belongs to —
  matched **only** through the `last_pid` RAM recorded when it launched that
  account. Anything else is *Unknown account* rather than a guess.
- Refreshes every four seconds while the page is open and stops when you leave
  it. Rows are rebuilt only when the PID set changes, so hovering and scrolling
  do not jump.
- **Check session** asks Roblox whether the matched account's cookie still works.
- **End client** / **End all** ask first, then `taskkill /PID … /T /F`
  (`kill -TERM` elsewhere), and show the OS error verbatim when Windows refuses.
  A successful end clears the stale `last_pid`; the account and its encrypted
  cookie are not deleted.

> An open client is **not** proof that its cookie is still valid — a client can
> keep running after Roblox already ended the session. The page says so; *Check
> session* is the step that actually asks Roblox.

## Everything from v1.2.1 is still here

Egress guard before launch, the always-visible `net <hash>` code, smart Re-login,
smart Launch retry, Session Doctor, DPAPI storage, redacted Activity log, five
languages, JSON-only custom themes — unchanged.

## Verify before you trust it

```bat
python -m compileall -q main.py web_login_helper.py ram_app tests
python -m ruff check .
python -m unittest discover -s tests
python main.py --version   :: expect 1.3.0
```

Windows CI runs exactly those gates, and the release workflow rebuilds the EXE on
`windows-latest`, compares its `--version` with `ram_app.core.VERSION`, then
publishes the EXE, its SHA-256 sidecar, a Windows ZIP and a source archive.

Check the hash of the EXE you downloaded against the `.sha256` sidecar from the
**same** release:

```powershell
Get-FileHash .\RobloxAccountManager.exe -Algorithm SHA256
```

## Boundaries

- The tests use fake `tasklist`/`ps`/`taskkill` runners. They do not prove that a
  specific Windows machine lets RAM terminate a client, that Roblox ends a
  session when a client dies, or that a VPN keeps its IP.
- The screenshots-free UI is verified by Tk tests (page wiring, card reuse,
  confirmation flow, language switch), not by pixel comparison with a design.
- The binary is not code-signed; Windows SmartScreen may warn.
