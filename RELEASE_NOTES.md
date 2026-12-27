# RAM v1.4.2 — dead custom proxy detected and routed around within seconds

The v1.4.1 fallback worked, but too slowly for a completely dead custom proxy: it needed four consecutive all-upstream failures before even starting the pool search, while the login window was already showing ERR_TUNNEL_CONNECTION_FAILED.

- Failure signal for a single custom upstream now fires after 2 dead opens instead of 4.
- Failed pre-warm fills also count toward that signal for one-upstream pools — a dead custom proxy is now detected at app start, before you open the login window.
- Single-upstream connect attempts time out after 4 s instead of 8 s.
- A stalled login page now starts the automatic fallback search immediately.

Net effect: proxy death → automatic pool covering in tens of seconds (often already done by the time you click Web login), instead of minutes of error pages.
