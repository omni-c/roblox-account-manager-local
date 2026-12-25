# RAM v1.0.9 — Input link: drive every tracked Roblox window at once

> **Only use the Singapore route feature if you are in Vietnam and Roblox blocks your IP address, or your ISP blocks roblox.com.** It is not for changing your account's country/region or bypassing age verification. RAM has no Singapore server of its own.

New on the Windows page: **Input link (mirror)**, OFF by default.

- **Link your tracked clients and drive them together.** With Input link on and at least two RAM-tracked Roblox windows open, everything you do in the focused window is mirrored live to all the others: WASD movement, jump, inventory shortcuts — and clicks, which land at the same *relative* position in each window (scaled when window sizes differ, pixel-exact when they match). One leader, every alt follows.
- **Your own input is never touched.** Low-level keyboard/mouse hooks only observe real input and immediately pass it on; focused-window keystrokes and clicks behave exactly as before. Copies are posted as client messages, so background windows receive them without focus-stealing flicker, and synthetic input (anti-AFK pulses, macro runs) is ignored by the mirror instead of bouncing between windows.
- **Only RAM's own tracked windows are ever linked** — nothing is sent to windows RAM did not launch, nothing is sent while the toggle is off, and mirroring stops instantly when you turn it off or close the app.
- Honest limitation: input paths that bypass client messages — notably pointer-lock camera movement (first-person mouse-look) — cannot be duplicated this way. Keyboard and clicks are the mirrored set; if mouse-look following is essential for your setup, say so and it becomes the next feature to design.

Everything else is unchanged from v1.0.8: the login window riding the pooled Singapore bridge (the `ERR_TUNNEL_CONNECTION_FAILED` root-cause fix), burst-revalidated cache pools, staged bridge races, smoothness-ranked discovery, and the four release assets (single-file EXE that runs right after download, plus the onedir ZIP, for x64 and ARM64).
