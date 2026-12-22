# Roblox Account Manager v1.2.0 — smart re-login, smart launch

**This release contains a Windows x64 executable built by GitHub Actions from this
exact commit, plus the matching source archive.** The executable is not certified
as working with a specific Roblox account or game: verify the SHA-256 published
next to it before running it.

## Why a session ends when you toggle a VPN

Roblox binds every login session to the IP address that created it. Turning a VPN
or proxy off/on, switching Wi-Fi/hotspot, or an ISP re-numbering can end the
session server-side. No client can revive it. RAM therefore (a) stops provoking
the revocation, (b) explains it accurately, and (c) makes signing in again one
click — and now finishes the job you started.

## New in v1.2.0

### Smart Re-login
- **Re-login feed-back:** each window's outcome is recorded. When the queue drains
  you get an honest summary — "signed in 2 of 3, 1 still needs a sign-in" — not a
  silent stop.
- **Skip what no longer needs you:** an account that became valid (or is busy) is
  skipped automatically with a logged reason.
- **Launch-after-login:** if the queue started because you pressed **Launch**, the
  accounts that signed in successfully are launched automatically once the queue
  finishes. "Launch → session ended → sign in" now ends with the game opening.
- One prompt per batch, so a 10-account launch cannot stack 10 modals.

### Smart Launch
- **One automatic retry** for transient failures (network error, 5xx, worker
  error) with a short backoff. Roblox rejections (401/expired, ambiguous cookie,
  rotated-but-unvalidated credential, 429, 4xx) are never retried: repeating them
  cannot help and spends your rate limit.
- **Expired mid-launch:** if the session ends between the check and the ticket,
  RAM offers the one action that works and remembers the launch intent.
- **Pre-flight summary** in Activity: how many accounts are ready, expired or
  unchecked before anything is queued.

### Session Doctor
- Refreshes itself as results arrive, shows the short **network code** so two runs
  can be compared, and its banner is clickable.
- **Export report** / **Copy report**: a plain-text diagnosis that is safe to
  share — cookies, tokens and e-mail addresses never enter it.

### Fixes
- Untranslated strings could render literal `{count}`/`{path}` placeholders in
  English and other languages; the fallback is now formatted safely.
- Session Doctor notes no longer stack duplicates on every repaint.
- Localization of the session-health vocabulary (vi/ja/ko/zh).

## Verification boundary

- CI runs compile, Ruff, the full unit/Tk suite and a version check; this release
  workflow repeats those gates on Windows and compares `--version` from the built
  EXE against the source version.
- No live Roblox request, real cookie, DPAPI/WebView2 or game join is performed by
  CI, so these gates are code-level evidence, not proof about your account.
- The egress fingerprint is a local routing heuristic: an ISP-side public-IP
  change without an adapter change is invisible to it.

## Install

1. Download `RAM-1.2.0-windows-x64.zip` (or the bare `RobloxAccountManager.exe`).
2. Run `Get-FileHash .\RobloxAccountManager.exe -Algorithm SHA256` and compare it
   with `RAM-1.2.0-windows-x64.exe.sha256`.
3. Windows x64, Microsoft Edge WebView2 Runtime and .NET Framework 4.7.2+ are
   required for the Web login.
