# RAM v1.1.1 — Settings files are only touched when a value really changes

> **Only use the Singapore route feature if you are in Vietnam and Roblox blocks your IP address, or your ISP blocks roblox.com.** It is not for changing your account's country/region or bypassing age verification. RAM has no Singapore server of its own.

v1.1.0 kept rewriting Roblox's settings files on every launch — even when you had changed nothing. Two reasons: the volume check compared text, so Roblox's `0.500000` never equalled RAM's `0.5`; and launching a new client while another was running made RAM and the running client take turns overwriting `GlobalBasicSettings`. v1.1.1 fixes the churn:

- **Write only on a real change.** FPS cap and volume are now compared numerically, so already-correct settings are left completely alone — no writes, no modification-time churn, launch after launch.
- **No fighting running clients.** If a client is already running, the launch-time apply skips `GlobalBasicSettings` (the graphics preset JSON still applies). Values RAM wrote earlier are already on disk and take effect for the new client; the Apply buttons still work on demand.
- **RAM's backups moved home.** Pre-edit snapshots of `GlobalBasicSettings` used to sit inside Roblox's folder as `.ram-backup` files. They now live in RAM's own folder (`setting-backups`), and Restore still understands the old in-place backups, restoring and cleaning them up. One-click restore is unchanged.

To be straight with you: this reduces RAM's footprint to nothing in steady state and keeps every change plainly inside Roblox's own settings files — but no tool can promise anything about bans, and RAM does not hide or disguise anything it writes. If you want a zero footprint, use **Restore settings files** on the Windows page and everything RAM ever changed goes back to your originals.

Everything else is unchanged from v1.1.0: the state-based Input link, the Singapore route and pooled-bridge login fix, and the four release assets (single-file EXE that runs right after download, plus the onedir ZIP, for x64 and ARM64).
