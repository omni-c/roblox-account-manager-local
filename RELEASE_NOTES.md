# RAM v1.3.8 — warm tunnels validated live (fixes instant ERR_CONNECTION_CLOSED)

Report addressed: the WebView2 login window showed "Hmmm... can't reach this page / ERR_CONNECTION_CLOSED" about 0.2 s after opening, then slowly loaded after a while.

Cause: public proxies idle-kill pre-established CONNECT tunnels very aggressively. v1.3.7's pre-warm pool handed tunnels to the browser by age alone, so a dead tunnel went straight into Chromium's first paint. Fixes:

- **Warm tunnels are liveness-checked at the moment of use.** A healthy idle tunnel is completely silent, so any socket that is readable at pop time (EOF from an idle kill, or unexpected desync bytes) is closed and discarded; the next warm tunnel or the normal failover race takes over seamlessly. TTL also tightened from 45 s to 30 s.
- **Discovery measures a fuller sample.** When geolocation finds only 2–3 SG candidates in a round (your screenshot's situation), the measurement set is topped up with other live candidates — the verify stage still requires a proven Singapore exit, so quality is unchanged but fewer rounds are wasted.
- **Clearer dialog status:** once the page itself is loading, the route line says so instead of showing the background discovery stage.

On VPNs (you asked for a measurement source): independent testers measured from Vietnam — Safelyo's Singapore results put Proton VPN's SG servers at ~483 Mbps / 46 ms ping, with NordVPN and ExpressVPN also among the fastest SG exits tested [safelyo.com/best-vpn/for-singapore](https://safelyo.com/best-vpn/for-singapore); Cybernews' 44-provider Singapore round ranked NordVPN first for speed retention [cybernews.com/best-vpn/vpn-for-singapore](https://cybernews.com/best-vpn/vpn-for-singapore). For RAM's own route the equivalent measurement is built in: Settings → Test route, or watch the discovery summary in the Activity log. And as before: your own SG proxy/VPS in Custom mode remains the fastest, most stable option of all.
