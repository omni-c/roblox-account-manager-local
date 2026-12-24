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
| Launching | Ticket from `auth.roblox.com`, then `RobloxPlayerBeta.exe --app -t <ticket> -j <join> -b <tracker> --launchtime=…` or a `roblox-player:` URL. Direct is the default; the protocol is used when it is asked for, or when no executable is found. |
| Multi-instance | `ROBLOX_singletonEvent` is created and `ROBLOX_singletonMutex` is *acquired* (retried for ~3 s), and the 773 fix keeps `RobloxCookies.dat` open with share mode 0. Both are optional; a failure is noted, not fatal. |
| The window | `ram_app/webui` is served unchanged — there is no second UI to keep in sync. |

## What is **not** there yet

- **Web login and re-login.** Still Python-only; the page hides those buttons
  because the snapshot advertises `caps.launch`/`caps.relogin`.
- **Storing a rotated cookie.** If Roblox rotates a cookie during a check or a
  ticket exchange, this crate logs it and keeps the working credential. That is
  the conservative behaviour, not parity with Python.
- **A retry ladder for a rejected ticket.** Python re-validates and retries; here
  one attempt is made and the failure is reported.
- **The launch queue.** One launch per account at a time, no batching.
- **Downloading a place by URL short-code** (`roblox.com/share?...`, `?privateServerLinkCode`).
- **Desktop, Start-menu or `%PATH%` discovery of `RobloxPlayerBeta.exe`.** The
  setting, the `roblox-player` protocol handler and the newest `version-*` folder
  under LocalAppData/Program Files are checked; nothing else is.
- **Packaging.** No installer, no icon, no signature.

## Try it without installing anything

The `Rust core` job uploads a zip from every run:

1. Open [Actions → CI](https://github.com/omni-c/roblox-account-manager-local/actions/workflows/ci.yml)
   and pick the newest green run on this branch.
2. Download the artifact **`ram-core-windows-x64`** (GitHub asks you to be signed in).
3. Unzip, then in PowerShell in that folder:

```bat
.\ram-core.exe --info
.\ram-core.exe --open
```

`--open` starts the bridge and opens the page in your default browser. Without it,
the program prints a URL with a one-run token; open it in Edge or Chrome:
that is the real 1.2.1 page, served by the Rust core. It reads the same
`%LOCALAPPDATA%\RobloxAccountManager` profile as the Python build. Windows may
warn about an unsigned binary; the zip is built by CI from this branch, nothing
else.

**This is not a replacement app, and not yet a tested launcher.** It has no window
of its own, no Web login and no re-login, and its launch path has never met real
Roblox: the ticket exchange and the client start are covered by tests against a
scripted transport, a fake starter and a fake executable. `READ-ME-FIRST.txt`
inside the zip says the same thing.

## Build and run from source (Windows)

The `rust/` folder exists **only on this branch**, not on `main`. Cloning the
default branch and then `cd rust` is the first thing that goes wrong:

```bat
git clone -b arena/9ca011e2-roblox-account-manager-local https://github.com/omni-c/roblox-account-manager-local.git
cd roblox-account-manager-local\rust
cargo run --release
```

`cargo` is not part of Windows. Two prerequisites, both one-time:

```bat
winget install --id Microsoft.VisualStudio.2022.BuildTools -e --override "--wait --passive --add Microsoft.VisualStudio.Workload.VCTools --includeRecommended"
winget install --id Rustlang.Rustup -e
```

Rust on Windows links with MSVC, so the C++ build tools are required, and they are
a few gigabytes. **Close and reopen PowerShell** afterwards (the new `cargo` is
only on the PATH of a new shell), then check `cargo --version` before building.

Rustup asks for a default toolchain the first time; press Enter to take `stable`.

Then:

| Command | What it does |
| --- | --- |
| `cargo test` | the 102 tests, including the DPAPI round trip |
| `cargo run --release -- --info` | prints the data folder, the page folder, DPAPI status |
| `cargo run --release` | starts the bridge and prints the page URL with its token |
| `cargo run --release -- --dev-insecure` | non-Windows only |

### If it did not work

| Message | Cause |
| --- | --- |
| `cd : Cannot find path ...\rust because it does not exist` | the clone is on `main`; clone with `-b arena/9ca011e2-roblox-account-manager-local` |
| `The term 'cargo' is not recognized` | Rust is not installed, or the shell predates the install; finish `winget install Rustlang.Rustup`, then reopen PowerShell |
| `error: linker 'link.exe' not found` | the MSVC build tools are missing; install `Microsoft.VisualStudio.2022.BuildTools` with the `VCTools` workload |
| The page shows `{"error": "Bad token"}` | the URL lost its `?t=...`; copy the whole line the program printed |
| `Adding an account failed: DPAPI is not available` | this binary was run somewhere other than a normal Windows user session |

Options:

| Option | Meaning |
| --- | --- |
| `--data-dir <PATH>` | Where `accounts.json`/`settings.json` live. Default `%LOCALAPPDATA%\RobloxAccountManager`. |
| `--web-root <PATH>` | The page folder. Default: the `ram_app/webui` next to the binary, else this checkout's. |
| `--port <PORT>` | Loopback port; `0` (default) asks the OS for a free one. |
| `--token <TOKEN>` | Bridge token; random per run by default. |
| `--allow-host <HOST>` | Also accept this `Host` header. Only for a deliberate tunnel. |
| `--dev-insecure` | Allow non-DPAPI cookie storage on a non-Windows machine. Ignored on Windows. |
| `--open` | Open the page in the default browser once the bridge is listening. |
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
[51511594112](https://github.com/omni-c/roblox-account-manager-local/actions/runs/51511594112))
reported:

| Measurement | Value |
| --- | --- |
| `cargo test` | **102 passed, 0 failed** (81 unit + 4 CLI + 8 bridge + 5 file format + 4 page parity) |
| `cargo build --release` | `ram-core.exe` = **1,604,608 bytes** (1.53 MB); the uploaded zip is 910,540 bytes |
| `ram-core --info` on Windows | reports DPAPI as available |
| DPAPI round trip | `CryptProtectData` → `CryptUnprotectData` passes on a normal Windows user account |

That 1.53 MB is the core only: no window and no WebView2 runtime.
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

1. **Launching has never run against Roblox.** The ticket flow was cross-checked
   against two independent working builds — this project's Python one and Roblox
   MultiHub (GPL-3.0, credited in `THIRD_PARTY_NOTICES.txt`) — and is covered by
   tests with a scripted transport, a fake starter and a fake executable. The first
   real ticket exchange happens on a real machine, with a real account, by a real
   person — and until that is done, calling this a working launcher would be a
   guess. The tests prove the *rules*, not the network.
2. **Nothing here has been through packaging or signing.** `release.yml` exercises
   that path for the Python build only; this binary is unsigned and unpublished.

The plan is: someone runs a launch from the zip with an alt account, the failure
modes get fixed from that log, and then the release can offer both binaries with a
migration note and a checksum for the real thing.
