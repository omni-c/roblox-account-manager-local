# Security policy

## Sensitive data

`.ROBLOSECURITY` cookies are authentication credentials. RAM also handles authentication tickets, CSRF tokens, client assertions, user IDs, and local activity logs. Treat all of them as sensitive.

**Never** post cookies, tokens, `accounts.json`, backups, WebView profiles, unredacted logs, or account-identifying screenshots in GitHub issues, discussions, pull requests, or release assets.

## Supported versions

Public versioning starts at **1.0.0**, the first GitHub public source candidate; **1.2.1** is the current source candidate. Internal 3.x candidates are historical pre-public material, not supported public releases.

Only the latest reviewed public source tag and its explicitly identified candidate are eligible for security fixes. Older executables/ZIPs are not automatically supported or safe to redistribute.

## Report a vulnerability

Use the repository's private security reporting channel if available. Otherwise, open a minimal issue that describes the affected version and impact **without credentials or exploitable account data**. The maintainer may request a sanitized reproduction.

Include:

- RAM version and exact artifact SHA-256;
- Windows version/architecture;
- a redacted description of the trust boundary or file/network path involved;
- steps to reproduce using synthetic data;
- suggested impact and mitigation.

Do not include a real Roblox cookie, password, authentication ticket, CSRF token, client assertion, or another user's data.

## Design boundaries

- Frozen builds fail closed rather than storing new cookies in plaintext when DPAPI is unavailable.
- DPAPI is tied to the Windows user/machine; it is not a safe way to share account exports.
- Credentialed network requests use exact HTTPS host allowlists and response-size limits.
- Activity/export redaction covers named cookie fields in header/JSON contexts and known opaque formats. Arbitrary future cookie formats in unrestricted free prose cannot be recognized reliably; redaction is defensive, not a substitute for reviewing a file before sharing it.
- Account backups require an explicit protected snapshot or an explicit skip. Invalid main files never replace a known-good backup, and legacy credential/metadata migration failures fail closed.
- Web helper success results require the current `dpapi:` envelope; legacy plaintext/base64 decryption is confined to AccountStore migration.
- Conflicting duplicate cookie headers, ambiguous Domain/Path scope, duplicate security attributes, malformed expiry and combined credentials are inconclusive, not first/last-wins rotation or authoritative expiration. Validation, launch, maintenance and manual renewal stop before using an ambiguous replacement candidate.
- Theme JSON is data-only. PNG imports are copied into a local asset vault and checked for path, signature, size, dimensions, and decodability; a broken imported copy is removed.
- Automatic `/v1` maintenance is opt-in in public v1.0.0+ defaults because it can sign out another browser/tool using the same cookie. It is additionally paused while the local egress differs from the last verified session, since a session-replacing POST from a new address is the request most likely to finish off a session Roblox is about to revoke. Opt-out stops new periodic/queued calls, but cannot recall a request already in flight.
- RAM does not intend to bypass Roblox account, region, age, rate-limit, or other security controls.

## Verification limitation

Fake HTTP/Tk tests and Wine command checks do not certify real Windows DPAPI, WebView2/.NET, named mutexes, cookie-share locks, Roblox refresh behavior, or game joining. See `VERIFICATION.md` before distributing an artifact as tested.
