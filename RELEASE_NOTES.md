# RAM v1.0.10 — Input link fixed: it now really drives the other windows

> **Only use the Singapore route feature if you are in Vietnam and Roblox blocks your IP address, or your ISP blocks roblox.com.** It is not for changing your account's country/region or bypassing age verification. RAM has no Singapore server of its own.

v1.0.9's Input link looked like it did nothing on a real machine — because it didn't: Roblox clients ignore keyboard/mouse messages posted to background windows. v1.0.10 fixes the delivery:

- **Focus-switch delivery (new default).** For every mirrored key press or click, RAM briefly brings each linked window to the foreground, sends *real* input with `SendInput` at the same relative position, then puts focus back on the window you are operating. WASD, jump, shortcuts and clicks now land in every tracked client exactly as if you typed/clicked there. The visible trade-off: the screen flickers between windows while you type or click, and pure mouse moves are not mirrored (your cursor stays yours). Mouse side buttons and the wheel are mirrored too.
- **PostMessage delivery (optional).** The v1.0.9 mode is still there if your setup prefers zero window switching — but expect some games, Roblox included, to ignore it.
- **Live mirror status.** The Input link section now shows how many windows are linked and how many events have been mirrored, and if the hooks fail to install you get the real error text instead of silence — so you can see at a glance whether mirroring is actually running.

Everything else is unchanged from v1.0.9: Input link remains OFF by default, only RAM-tracked windows are ever linked, your own input in the focused window is never altered, synthetic anti-AFK/macro pulses are not re-mirrored, and pointer-lock camera movement still cannot be duplicated. The Singapore route, pooled bridge login fix, and the four release assets (single-file EXE that runs right after download, plus the onedir ZIP, for x64 and ARM64) are unchanged.
