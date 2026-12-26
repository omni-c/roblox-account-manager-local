# RAM v1.3.4 — footprint reduction, continued

What v1.3.4 changes on RAM's side:

- **Crash-leftover login profiles are swept at startup.** Closing the WebView2 login normally already discards its profile; if RAM or the helper was killed/crashed, the leftover profile (with sign-in state) now gets deleted automatically the next time RAM starts, and the log tells you how many were removed.
- **Dead code removed:** an unused helper that spawned `tasklist.exe` is gone. RAM still never injects anything into Roblox — process handles are used for queries/priority only.
- **Clearer risk warning** on the Windows page: anti-AFK, macros and input mirroring send synthetic input, which Roblox and some games treat as botting. All three stay off unless you turn them on; think twice before using them on accounts you care about.
- A full **footprint inventory** now lives in CORE_NOTES.md: at launch RAM writes no Roblox files and holds no locks; settings files are touched only when you click Apply; everything invasive is opt-in and off by default.

Community note from this round of research: the original ic3w0lf22 RAM has been archived since October 2024 and gets no security fixes anymore. The maintained neighbours are RoALT and Evanovar RAM. Beware "RAM download" videos that push random browser-extension sites instead of GitHub releases — several top YouTube results for "Roblox Account Manager tutorial" link to third-party extension download pages (rbxtool/multirbx-style), which are not the GitHub projects and are exactly how cookies get stolen. Only download RAM-family apps from their official GitHub releases pages (for this app: github.com/omni-c/roblox-account-manager-local/releases).

Same honest limits as always: no update can unban an already-banned account, and no tool can promise ban immunity — multi-instance use, automation, shared public proxy exits, and many-accounts-one-machine patterns carry their own risk. v1.3.4 just keeps narrowing what RAM itself does.
