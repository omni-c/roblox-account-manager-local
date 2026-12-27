# RAM v1.4.1 — if your custom SG proxy is dead, RAM now routes around it automatically

Reported: three login attempts in a row, all ending at ERR_CONNECTION_CLOSED — the custom proxy in that report is currently killing nearly every tunnel, and custom mode had exactly one upstream to fail over to: itself.

This release removes that dead end:

- **Automatic fallback pool:** when your custom proxy repeatedly drops tunnels, RAM searches the automatic measured Singapore pool in the background and temporarily routes the session through it — same loopback port, so the open login window recovers on the watchdog's next reload instead of dying forever. Your saved proxy is not changed (it stays available in the pool, last in line), the login dialog tells you the fallback is active, and saving Settings returns to custom-only routing.
- **Settle probe:** freshly opened tunnels are watched for 0.25 s; proxies that accept then close a moment later are retried transparently before your browser ever sees the failed tunnel.
- **Gentler pre-warm:** a failed warm-up now backs off for 20 s instead of repeatedly hammering a struggling proxy.

If your custom proxy is healthy again later, Settings → Save brings routing fully back to it. And if the automatic pool is what you end up on permanently, that is fine too — it is the same measured-exit machinery Auto mode uses.
