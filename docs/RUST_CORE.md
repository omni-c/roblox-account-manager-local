# The Rust core

`rust/` holds a Rust implementation of the part of RAM that sits behind the
window: the account store, DPAPI cookie protection, cookie checks, the session
list, preferences, and the loopback bridge the page talks to.

It is **not** what ships as `RobloxAccountManager.exe`. The published binary is
still the Python build from `main.py`. This crate is a second implementation of
the same contract, published here so the port can be reviewed and tested in the
open instead of being rewritten in private.

## What is already true

| Area | Status |
| --- | --- |
| `accounts.json`, `settings.json` | Read and written byte-compatibly. Fields this crate does not know about survive a save. |
| Cookie storage | `dpapi:` + base64 through `CryptProtectData`/`CryptUnprotectData`, `CRYPTPROTECT_UI_FORBIDDEN`. A Windows build always picks DPAPI, even with `--dev-insecure`. |
| Cookie checks | `users.roblox.com/v1/users/authenticated`: 200 with an id is `valid`, 401 is `expired`, everything else (429, 5xx, no network) is `unknown`. |
| Sessions | `tasklist` / `taskkill`, matched to an account through `last_pid`. |
| Preferences | `theme`, `language`, `animations`, validated on the way in. |
| The bridge | `GET /api/state`, `POST /api/action`, token in a header, same-origin POSTs, loopback-only `Host`, path-safe static files, `no-store`, no framing. |
| The window | `ram_app/webui` is served unchanged — there is no second UI to keep in sync. |

## What is **not** there yet

- **Launching a client.** The ticket exchange, the launch queue and the
  multi-instance rules are still Python-only. `launch` answers
  `"Launching is not ported to the Rust core yet"` instead of doing something
  half-right.
- **Web login and re-login.** Same answer, same reason.
- **Storing a rotated cookie.** If Roblox rotates a cookie during a check, this
  crate logs it and keeps the working credential. That is the conservative
  behaviour, not parity with Python.
- **Packaging.** No installer, no icon, no signed binary. There is nothing to
  download.

## Build and run (Windows)

```bat
cd rust
cargo test
cargo run --release -- --info
cargo run --release -- --dev-insecure   :: only outside Windows
```

`cargo run --release` prints the page URL with its one-run token. Open it in a
browser on the same machine, or point a WebView2 window at it later.

Options:

| Option | Meaning |
| --- | --- |
| `--data-dir <PATH>` | Where `accounts.json`/`settings.json` live. Default `%LOCALAPPDATA%\RobloxAccountManager`. |
| `--web-root <PATH>` | The page folder. Default: this checkout's `ram_app/webui`. |
| `--port <PORT>` | Loopback port; `0` (default) asks the OS for a free one. |
| `--token <TOKEN>` | Bridge token; random per run by default. |
| `--allow-host <HOST>` | Also accept this `Host` header. Only for a deliberate tunnel. |
| `--dev-insecure` | Allow non-DPAPI cookie storage on a non-Windows machine. Ignored on Windows. |
| `--info` | Print the resolved paths and whether DPAPI is available, then exit. |

## The storage contract

A cookie is stored as `dpapi:` + base64 of the DPAPI blob. `b64:`, `dev-only:`
and plaintext are accepted only so a legacy file can be migrated; new writes
always go through DPAPI on Windows. If DPAPI fails, the write fails and the
account is not added, rather than being stored readable.

`accounts.json` is a JSON list of account objects using the same keys the Python
build writes: `id`, `label`, `cookie_enc`, `cookie_meta_enc`, `user_id`,
`username`, `display_name`, `status`, `last_check`, `last_error`, `selected`,
`browser_tracker_id`, `alias`, `description`, `last_valid_at`, `valid_network`,
`session_note`, `session_note_at`, `last_launch`, `last_pid`.

The fixture in `rust/tests/fixtures/accounts_python.json` is the output of
`ram_app.core.normalize_account`, not a hand-written sample, so
`rust/tests/compat.rs` fails if the two shapes drift apart.

Writes go through a temporary file with a `.bak` of the previous list. A file
that is not a JSON list opens the store **read-only** — an unreadable
`accounts.json` is never replaced by an empty one.

## The bridge contract

```
GET  /            ?t=<token>        the page
GET  /api/state   X-RAM-Token       the snapshot
POST /api/action  X-RAM-Token       {action, ...fields}
GET  /healthz                       {"ok": true, "version": "…"}
```

`Host` must be `127.0.0.1:<port>` or `localhost:<port>` unless a host is allowed
explicitly. Actions this crate does not implement answer 404; actions it
implements but cannot complete answer `{"ok": false, "error": "…"}`.

## What CI has actually measured

The `Rust core` job on `windows-latest` (run
[51355656548](https://github.com/omni-c/roblox-account-manager-local/actions/runs/51355656548))
reported:

| Measurement | Value |
| --- | --- |
| `cargo test` | **79 passed, 0 failed** (59 unit + 3 CLI + 8 bridge + 5 file format + 4 page parity) |
| `cargo build --release` | `ram-core.exe` = **1,565,184 bytes** (1.49 MB) |
| `ram-core --info` on Windows | reports DPAPI as available |
| DPAPI round trip | `CryptProtectData` → `CryptUnprotectData` passes on a normal Windows user account |

That 1.49 MB is the core only: no window, no WebView2 runtime, no launch code.
It is not comparable to the 22,480,235-byte Python EXE as a product, and it is
not offered as a download. It does show that the Rust side of this app does not
need to be large.

`cargo fmt --check` is not part of the gate yet; `cargo clippy --all-targets`
is, and passes.

## Testing

`rust/tests/` holds three kinds of check:

- `compat.rs` — a file written by the Python build loads, keeps its fields, and
  survives a save; a corrupt file is refused rather than overwritten.
- `bridge.rs` — the wire protocol over a real socket: token, `Host`, `Origin`,
  body size, unknown actions, truncated bodies, path traversal, and a background
  check that shows up in the next snapshot.
- `webui_parity.rs` — every file `index.html` asks for is served, `js/api.js`
  still calls the endpoints the server routes, and the snapshot keys the client
  reads still exist.

The sandbox this work was written in has no Rust toolchain, so the crate is
compiled and tested by the `Rust core` job in `.github/workflows/ci.yml` on
`windows-latest`. Local `cargo test` runs the same suite.

## Why not ship it yet

Two reasons, both about the user's experience rather than taste:

1. Without launching, the plugin can manage accounts but not start a game
   session. Shipping that as "the Rust build" would be a downgrade dressed up as
   a rewrite.
2. Nothing here has been through the packaging, signing and first-launch path
   that `release.yml` exercises for the Python build.

When launching lands, the release can offer both binaries and a migration note,
and this document gets a size and a checksum for the real thing.
