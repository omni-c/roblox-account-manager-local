# Roblox Account Manager v1.2.1 — egress guard for networks that need a VPN

**This release contains a Windows x64 executable built by GitHub Actions from this exact commit,
its SHA-256 sidecar, and the matching source archive.** The executable is not certified for a
specific Roblox account or game: verify the SHA-256 published next to it before running it.

## The problem this release solves

If Roblox is blocked on your connection (for example in Vietnam), a VPN is the only way to load
`roblox.com`. But Roblox binds a session to the IP that created it, so a VPN that reconnects to a
different server silently ends your sessions — and the next launch fails with
`401 User is not authenticated`.

v1.2.1 makes that moment explicit instead of expensive:

- **Egress guard before launch.** When the current network differs from the one that verified a
  session, Launch asks: **Yes** — sign in again first (the game opens afterwards) · **No** — launch
  anyway · **Cancel** — do nothing. No silent guessing, no wasted ticket attempt.
- **Forced re-open.** A session can still say `valid` while it was verified on the old network; the
  queue now re-opens exactly those rows instead of skipping them as "already valid".
- **Status-bar network code** (`net 3f9a1c2b7d40`). If your VPN reconnects elsewhere the code
  changes immediately — check it before you press Launch.
- **Docs in both languages** describing the working recipe: one fixed VPN server, sign in while
  connected, keep it on, split-tunnel the player and the login window, and sign in again after
  switching servers.

Everything from v1.2.0 is included: honest re-login reporting ("signed in 2 of 3"), launch-after-login,
one automatic retry for transient launch failures only, expired-mid-launch recovery, the Session
Doctor with cookie-free report export/copy, and the session-health work from v1.1.0 (no automatic
`/v1` refresh after an egress change, bounded read-only re-checks before labelling `expired`).

## Verification

- Windows CI and the release workflow both run: compile, Ruff, version check (`1.2.1`), the full
  unit/Tk suite, and a secret scan. The workflow also runs the built EXE with `--version-out` and
  compares the version it reports with the source.
- No live Roblox request, real cookie, DPAPI store, WebView2 login or game join is performed by CI,
  so this is code-level evidence, not proof about your account or your VPN provider.

## Install

1. Download `RAM-1.2.1-windows-x64.zip` (or the bare `RobloxAccountManager.exe`).
2. Run `Get-FileHash .\RobloxAccountManager.exe -Algorithm SHA256` and compare it with
   `RAM-1.2.1-windows-x64.exe.sha256`.
3. Windows x64, Microsoft Edge WebView2 Runtime and .NET Framework 4.7.2+ are required for Web login.
   The binary is unsigned, so SmartScreen may warn; only continue when the hash matches.
