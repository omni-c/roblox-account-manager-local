# RAM v1.4.0 — Singapore route upgraded: fewer dropped connections, smarter retries

You reported it precisely: when the SG route connects it loads very fast, but errors kept appearing (ERR_CONNECTION_CLOSED in the login window, SSL UNEXPECTED_EOF on ticket requests). This release attacks the three places connections were actually dying:

- **Bridge relay fix:** after a client half-closes, the bridge now lets the response drain (10 s window) instead of slamming the upstream shut mid-flight — a classic cause of both errors above.
- **Dead-on-arrival detection:** tunnels that open and immediately die (very common on public/custom proxies) are now probed at open time and retried on a fresh tunnel in every path — custom single proxy, preferred try, and the parallel pool race. Pre-warm TTL also tightened from 30 s to 15 s.
- **Ticket mint network retry:** if the ticket POST itself is eaten by a dropped tunnel, launch now re-mints twice with spacing (2 s / 5 s) instead of failing — no session refresh, no false expiry, because an unused ticket just expires.
- **Visible custom-proxy failures:** if your own SG proxy (custom mode) keeps dropping tunnels, RAM now tells you in the Activity log (host only, never your proxy password) instead of failing silently. And the login watchdog now backs off 1 s → 2 s → 4 s → 8 s between error-page reloads, giving a recovering proxy/pool room to come back.

Honest limit, unchanged: the bridge can survive a flaky exit far better now, but it cannot resurrect a proxy that kills every tunnel — if the Activity log shows your custom proxy dropping tunnels repeatedly, Auto mode (fresh measured pool) or a stable SG proxy/VPS of your own remains the real fix.
