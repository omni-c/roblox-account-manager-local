# RAM v1.3.7 — smoother Singapore route: pre-warmed tunnels + real-throughput ranking

The SG route's ceiling is the public proxies, but two engineering costs on RAM's side are now gone:

- **Pre-warmed bridge tunnels.** The local bridge keeps ready-made CONNECT tunnels to www.roblox.com (×4) and auth.roblox.com (×2). When the WebView2 login page fires its first parallel burst of connections, they reuse warm tunnels instead of paying a proxy handshake (often 0.5–3 s each on public proxies) per connection. The pool refills itself in the background, expires entries after 45 s, and warm-up failures never poison the bridge's failure streak.
- **Ranking by real delivery.** Discovery's roblox.com probe now times the download of the first 16 KB of the page, not just response headers. Proxies that answer fast but then drip now rank below proxies that actually stream — the pool the bridge races is measurably better suited to loading the login page.

Straight talk on expectations: no software update turns shared public proxies into a private line, so feel free to ignore any "100×/3× faster" promises from anyone. If you want a genuinely fast route, put your own Singapore proxy/VPS URL in Settings → SG route → Custom mode — discovery is skipped entirely and the bridge uses your exit directly. Auto mode remains the no-setup fallback, now with a better pool and a head start on every page load.
