# RAM v1.3.6 — Singapore route opens early instead of spinning

Report addressed: with the SG route on, the login dialog could sit on "Verifying the fastest Singapore exits…" for a full minute while no window ever opened.

What changed:

- **First verified exit wins immediately.** Discovery now reports partial results: the moment the first Singapore proxy passes real roblox.com verification, RAM builds the bridge and opens the Web login window. Searching for backup proxies continues in the background; the pool refreshes in place. No more staring at a spinner for the whole 60-second round.
- **Survives ip-api outages.** If the geolocation service is down or rate-limited (it silently returned nothing, discarding every round), discovery now measures live candidates directly — the verify stage still requires a real Singapore exit, so quality doesn't drop.
- **A sixth public proxy list** joins the parallel download (TheSpeedX HTTP list).
- **"Open without SG route" button** in the login dialog: if you don't want to wait for Auto discovery at all, one click opens the window directly. (If you have your own proxy/VPN exit, Custom mode or Method B from the v1.3.5 notes remain the fastest setup — no discovery round involved.)
- **Discovery summary in the Activity log** (lists/alive/SG/verified counts per round) so any future stall is diagnosable from the exported log.

Unchanged and still true: with the route ON, keep your system VPN off and always use RAM's Web login — one stable network context per cookie. No update can unban accounts or promise ban percentages; see CORE_NOTES.md for the honest risk reducers.
