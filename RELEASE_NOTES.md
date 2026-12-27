# RAM v1.4.3 — mislabelled proxies rescued, fallback starts instantly

Second report in a row with ERR_TUNNEL_CONNECTION_FAILED — this time on a different custom proxy (socks5://43.134.48.140:443). Two different endpoints dying at tunnel-open pointed at two gaps, both fixed here:

- **Wrong-protocol endpoints:** port-443 proxies are frequently mislabelled — the URL says socks5:// but the server speaks HTTP CONNECT (or the reverse). The bridge now recognises a genuine protocol mismatch from the first reply bytes and retries the same host:port with the other protocol automatically. Real refusals (bad credentials, proxy says no) are not retried cross-protocol — they fail as before.
- **Fallback no longer waits for the watchdog:** the moment the login page is loading/stalled while the bridge is failing, the dialog starts the automatic pool search (with the usual throttling), instead of burning through reload attempts first.
- **More reload attempts:** watchdog error-page budget 8 → 12.
- **Visible last error:** the custom-proxy warning in the Activity log now ends with the actual last tunnel error (connection refused, auth rejected, ...), so you can see whether the proxy is down, misconfigured, or rejecting credentials.

Update, watch the Activity log for a "Last tunnel error" line if it still fails — that line now tells us exactly which of those three it is.
