# The animated window (preview)

RAM has two windows sharing one Python core:

| Window | Entry point | Status |
| --- | --- | --- |
| Classic **Tk** window | `ram_app/ui.py` | The complete UI: web login, batch launch, maintenance. `--ui tk`. |
| **Web window** (WebView2 + HTML/CSS/JS) | `ram_app/webapp.py` + `ram_app/webui/` | The animated UI. What `v1.2.0` opens by default. |

`python main.py --ui tk` forces the classic window, `--ui web` demands the web
window, and the default `--ui auto` tries the web window first and quietly opens
the classic one when WebView2, `pywebview`, or the page itself is not working.

```powershell
python main.py --ui web     # the animated window
python main.py --ui tk      # the classic window
python main.py              # auto: web, falling back to Tk
```

The packaged `RobloxAccountManager.exe` already carries `pywebview`, `pythonnet`
and the WebView2 assets (they were added for the Web login helper), and the
PyInstaller spec now bundles `ram_app/webui` as data, so the frozen build can show
the same page.

## Why a browser engine for a local app

The brief was animation — sliding pages, spring-y popups, a bubble burst on click,
a slowly drifting backdrop — plus a window that must stay small. Tk can do a lot,
but every frame of that has to be drawn and timed by hand (`ram_app/ui_kit.py`),
and a canvas redraw is where a "smooth" Tk app stops being smooth. CSS does the
same work on the compositor thread, animating only `transform` and `opacity`.

So the UI is a normal web page. Nothing about it is a website: it is served from
disk by the app itself, over loopback, to one window.

## How the two halves talk

```
WebView2 window  ──HTTP (127.0.0.1, random port)──►  ram_app/webui_server.py
   index.html                                            │
   css/app.css                                           ▼
   js/*.js                                        ram_app/webbridge.py
                                                  (accounts, DPAPI, Roblox)
                                                         │
                                                         ▼
                                                  ram_app/core.py (unchanged)
```

- `GET /api/state` returns one snapshot: version, `net` fingerprint, accounts
  (id, label, username, description, status, timestamps, last PID, busy), running
  sessions (PID, image, RAM, uptime, matched account), the Activity log, prefs.
- `POST /api/action` takes `{action, …}` and returns `{ok, error?, message?}`.
  The allowed actions are exactly the keys of `ACTION_HANDLERS` in
  `ram_app/webui_server.py`; anything else is a 404.
- Checks and launches run on daemon threads and publish into that snapshot; the
  page polls every 1.5 s and re-renders only when the JSON changed.

## Security model

The window is a browser, so the boundary is treated like one:

- **The bridge listens on loopback only** and refuses any request whose `Host`
  header is not loopback (DNS-rebinding defence).
- **A random token per window** (`secrets.token_urlsafe(24)`) is required on every
  request; the page gets it in its own URL (`/?t=…`) and sends it as
  `X-RAM-Token`. Requests are compared with `hmac.compare_digest`.
- **Cross-origin POSTs are refused** by comparing `Origin` with the bridge origin.
- **Bodies are capped at 64 KB**; only `GET`/`POST` are implemented.
- **Static files come from one directory** (`ram_app/webui`), resolved and
  checked with `Path.relative_to` so `../` cannot escape it.
- **CSP `default-src 'none'`** with `style-src 'self'`, `script-src 'self'`,
  `connect-src 'self'`: no CDN, no remote font, no inline script, no `eval`. The
  page cannot reach the internet even if a bug tried to.
- **No cookie ever reaches the page.** The bridge encrypts with DPAPI and sends
  ids and statuses only. `tests/test_webui.py` asserts that the snapshot and the
  HTTP responses never contain the test cookie, and that no `cookie_enc` field is
  exposed.
- **The server dies with the window** (`server.shutdown()` in a `finally`).

If the page never calls `/api/state` within 20 seconds — a JavaScript error, a
missing asset, a broken WebView2 — the watchdog closes the blank window and the
app opens the Tk window instead.

## What works today

- Accounts list with status badges, search, expired-first ordering, counts.
- Add account (label + cookie, optional verification), remove with confirmation.
- Check one account, check all, with the same `validate_latest_cookie`,
  `diagnose_validation`, `record_session_success/failure` logic as the Tk window.
- Launch one account into a place ID / Roblox URL with Job ID and Launch data,
  including the network-changed refusal before a ticket is minted.
- Running sessions: refresh, match by recorded PID, end one client.
- Theme cycling across the six palettes, language and animation preferences,
  Activity log (redacted the same way the Tk log is).
- Six themes, and every text/background pair is contrast-checked by
  `tests/test_webui_assets.py` (4.5:1 for body text, 3:1 for status pills).

## What is deliberately not here yet

This window is a preview, so these are limits rather than bugs:

- **Web login / Re-login is Tk-only.** Re-login needs a separate WebView2 helper
  process (`web_login_helper.py`) with its own result channel; the web window
  reports `Re-login from this window is not built yet` instead of pretending.
- **A rotated cookie is not stored by the bridge.** When Roblox hands back a new
  cookie during a check, the Tk path persists it through the verified flow; the
  bridge logs `a rotated cookie was not stored here` and keeps the old one. Until
  that flow is ported with the same tests, do long-lived maintenance in the Tk
  window.
- **No batch launch, no launch queue, no session-maintenance automation.**
- **Settings are the three visual preferences**, not the full Tk Settings dialog
  (launch method, delays, paths, refresh policy).
- **No visual verification in CI.** CI runs the Python bridge tests, the
  JavaScript unit tests (`node --test`), and static contracts on the HTML/CSS
  (CSP, ids, classes, theme completeness, contrast, `node --check`). It does not
  open a window: rendering, WebView2 version quirks and real click feel are
  checked by hand, on Windows.

## Files

```text
ram_app/webapp.py           Window + watchdog around the bridge
ram_app/webui_server.py     Loopback HTTP server, token/host/origin checks
ram_app/webbridge.py        State snapshots and actions over the core
ram_app/webui/index.html    Page shell: rail, pages, dialogs, toasts
ram_app/webui/css/app.css   Themes, layout, motion
ram_app/webui/js/state.js   Pure helpers (sorted/filtered/formatting), no DOM
ram_app/webui/js/api.js     fetch + token, no cookie knowledge
ram_app/webui/js/ui.js      DOM rendering (textContent only), dialogs, toasts
ram_app/webui/js/main.js    Polling, routing, form wiring
ram_app/webui/tests/        node --test unit tests
tests/test_webui.py         Bridge + server + watchdog tests (fake Roblox)
tests/test_webui_assets.py  CSP, id/class contracts, contrast, node --check
tools/preview_webui.py      Demo bridge + demo data, for looking at the page
tools/smoke_webui.mjs       jsdom click-through of the real page (45 checks)
```

## Running the checks

```bash
python -m ruff check .
python -m unittest discover -s tests        # or: python -m pytest -q
node --test ram_app/webui/tests/state.test.mjs
```

### Looking at the page without Windows

`tools/preview_webui.py` serves the same HTML/CSS/JS with an in-memory demo
account list (no cookies, no DPAPI, no disk, nothing real), so the layout and the
animations can be clicked through in any browser:

```bash
python tools/preview_webui.py --port 8000      # then open http://127.0.0.1:8000/
```

`tools/smoke_webui.mjs` drives the real page in jsdom — the same bundle the
browser runs — and checks 45 behaviours: first paint, counts, expired-first
ordering, navigation, add (and its empty-cookie refusal), theme cycling and
persistence, busy rows during *Check all*, the launch dialog including the
network guard, settings, the confirm dialog's *No* and *Yes*, ending a client,
search, the empty-filter message and Escape. jsdom has no ES modules, so the file
bundles the modules with esbuild first:

```bash
cd tools && npm install --no-save jsdom esbuild && cd ..
node tools/smoke_webui.mjs
```

It is not part of CI (it needs those two npm packages) and it cannot judge
layout, animation feel or WebView2 quirks.

## Next steps

1. **Close the feature gap in this window**: port Web login / Re-login (the helper
   process and its result channel already exist for Tk), then batch launch, the
   launch queue and rotated-cookie persistence. Once those have the same tests as
   the Tk path, `--ui tk` becomes a fallback instead of the complete window.
2. **Move onto Tauri + Rust**, which keeps this exact HTML/CSS/JS and replaces the
   Python bridge with Rust commands; the page already talks to a small JSON API, so
   that port is about the backend, not the design.

`v1.2.0` is the first release that opens this window by default; the Tk window is
still shipped in the same exe (`--ui tk`) and still owns the features listed in
"what is deliberately not here yet".
