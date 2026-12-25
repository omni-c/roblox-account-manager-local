# RAM v1.1.0 — Input link rebuilt: hold W once, every client holds W

> **Only use the Singapore route feature if you are in Vietnam and Roblox blocks your IP address, or your ISP blocks roblox.com.** It is not for changing your account's country/region or bypassing age verification. RAM has no Singapore server of its own.

v1.0.10's Input link switched windows for **every** key repeat — hold W for a second and it force-switched roughly 30 times, flooding its own queue: releases arrived late, clicks turned into drags, and alts stuttered instead of walking. v1.1.0 rebuilds the mirror around *held state*, not raw events:

- **Hold is hold.** RAM now tracks which keys/buttons you are physically holding and delivers only the press and the release. Auto-repeat keystrokes cost nothing, the window switch happens once per press/release instead of dozens of times a second, and W stays pressed in every linked client until you lift the key — WASD movement finally feels normal. The status line even shows what you are holding (`holding W+A`).
- **Clicks are one clean stroke.** Each click reaches a target as a single atomic move+press batch, and your real mouse cursor is put back exactly where it was afterwards (v1.0.10 left it teleported at the last alt's window). No more accidental drags from late releases.
- **Nothing can stick.** Turning Input link off (or closing RAM) while holding keys sends the keyups to every target immediately. Pressing keys while another app is focused is never mirrored, and releasing a mirrored key still cleans up even if you Alt-Tabbed away mid-hold. In PostMessage mode, mouse drags are mirrored while a button is held.
- **Hold refresh (optional, focus mode).** A few clients clear held keys when they lose focus; if an alt only taps a key instead of holding it, set Hold refresh to 150 ms and RAM re-asserts the held keys a few times a second. Off by default because most setups will not need it.

Unchanged otherwise: Input link is OFF by default, only RAM-tracked windows are ever linked, your input in the focused window is never altered, synthetic anti-AFK/macro pulses are not re-mirrored, pointer-lock camera movement still cannot be duplicated, and the Singapore route, pooled-bridge login fix and the four release assets (single-file EXE that runs right after download, plus the onedir ZIP, for x64 and ARM64) are unchanged.
