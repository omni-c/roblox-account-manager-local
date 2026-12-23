# Local HTTP boundary: a request that does not prove it belongs is refused.
# ruff: noqa: BLE001
"""Local-only HTTP bridge for the web UI.

Bound to 127.0.0.1 on an ephemeral port, guarded by a per-run token, and serving
exactly the files under ``ram_app/webui``. Everything the UI can do arrives as a
JSON action on ``/api/action``; nothing here accepts a path, a shell command or a
cookie from the client.
"""
from __future__ import annotations

import json
import secrets
import threading
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

WEB_ROOT = Path(__file__).resolve().parent / "webui"
CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".woff2": "font/woff2",
}
MAX_BODY_BYTES = 64 * 1024
ACTION_HANDLERS = {
    "add": "add",
    "remove": "remove",
    "check": "check",
    "check_all": "check_all",
    "launch": "launch",
    "refresh_sessions": "refresh_sessions",
    "end_session": "end_session",
    "set_pref": "set_pref",
    "set_prefs": "set_prefs",
    "relogin_expired": "relogin_expired",
}


class BridgeServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, address, backend, token: str):
        self.backend = backend
        self.token = token
        # Set by the first successful /api/state: proof that the page really
        # loaded and its JavaScript is running, not just that a socket exists.
        self.first_state = threading.Event()
        super().__init__(address, _Handler)

    def wait_for_first_state(self, timeout: float) -> bool:
        return bool(self.first_state.wait(max(0.0, float(timeout))))

    @property
    def origin(self) -> str:
        host, port = self.server_address[:2]
        return f"http://{host}:{port}"


class _Handler(BaseHTTPRequestHandler):
    server_version = "RAMBridge"
    sys_version = ""
    protocol_version = "HTTP/1.1"

    # -- plumbing ------------------------------------------------------
    def log_message(self, format, *args):
        return  # the app has its own Activity log; never write request lines

    @property
    def bridge(self) -> BridgeServer:
        return self.server  # type: ignore[return-value]

    def _send(self, status: int, body: bytes, content_type: str,
              extra: dict | None = None) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        # The UI is same-origin only: no framing, no cross-origin reads.
        self.send_header("X-Frame-Options", "DENY")
        for key, value in (extra or {}).items():
            self.send_header(key, value)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, status: int, payload: dict) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self._send(status, body, "application/json; charset=utf-8")

    def _token_ok(self, supplied: str) -> bool:
        return bool(supplied) and secrets.compare_digest(supplied, self.bridge.token)

    def _host_ok(self) -> bool:
        """Reject DNS-rebinding: only the loopback origin may talk to us."""
        host = (self.headers.get("Host") or "").strip()
        port = self.bridge.server_address[1]
        return host in {f"127.0.0.1:{port}", f"localhost:{port}"}

    # -- verbs ---------------------------------------------------------
    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        if not self._host_ok():
            self._json(HTTPStatus.FORBIDDEN, {"error": "Bad Host header"})
            return
        parsed = urlparse(self.path)
        path = parsed.path
        if path == "/api/state":
            if not self._token_ok(self.headers.get("X-RAM-Token", "")):
                self._json(HTTPStatus.UNAUTHORIZED, {"error": "Bad token"})
                return
            self._json(HTTPStatus.OK, self.bridge.backend.state())
            self.bridge.first_state.set()
            return
        if path in {"/", "/index.html"}:
            # The page itself carries the token in its query string; it is only
            # ever served to loopback and never cached.
            supplied = dict(
                pair.split("=", 1) for pair in parsed.query.split("&") if "=" in pair
            ).get("t", "")
            if not self._token_ok(supplied):
                self._json(HTTPStatus.UNAUTHORIZED, {"error": "Bad token"})
                return
            self._serve_static("index.html")
            return
        rel = path.lstrip("/")
        self._serve_static(rel)

    def do_POST(self):
        if not self._host_ok():
            self._json(HTTPStatus.FORBIDDEN, {"error": "Bad Host header"})
            return
        if urlparse(self.path).path != "/api/action":
            self._json(HTTPStatus.NOT_FOUND, {"error": "Unknown endpoint"})
            return
        if not self._token_ok(self.headers.get("X-RAM-Token", "")):
            self._json(HTTPStatus.UNAUTHORIZED, {"error": "Bad token"})
            return
        origin = self.headers.get("Origin", "")
        if origin and origin != self.bridge.origin:
            # A form on some other page cannot make the browser send our header,
            # but refuse the cross-origin shape anyway.
            self._json(HTTPStatus.FORBIDDEN, {"error": "Cross-origin request"})
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            length = 0
        if length <= 0 or length > MAX_BODY_BYTES:
            self._json(HTTPStatus.BAD_REQUEST, {"error": "Bad body size"})
            return
        try:
            payload = json.loads(self.rfile.read(length).decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            self._json(HTTPStatus.BAD_REQUEST, {"error": "Bad JSON"})
            return
        if not isinstance(payload, dict):
            self._json(HTTPStatus.BAD_REQUEST, {"error": "Bad JSON"})
            return
        action = str(payload.pop("action", ""))
        handler_name = ACTION_HANDLERS.get(action)
        if handler_name is None:
            self._json(HTTPStatus.NOT_FOUND, {"error": f"Unknown action: {action}"})
            return
        handler = getattr(self.bridge.backend, handler_name, None)
        if handler is None:
            self._json(HTTPStatus.NOT_IMPLEMENTED, {"error": "Not implemented"})
            return
        try:
            result = handler(payload)
        except Exception as exc:
            from .core import redact_text, safe_exception
            self.bridge.backend.log(f"{action} failed: {safe_exception(exc)}", "error")
            self._json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": redact_text(safe_exception(exc), 200)})
            return
        self._json(HTTPStatus.OK, result if isinstance(result, dict) else {"ok": True})

    # -- static --------------------------------------------------------
    def _serve_static(self, relative: str) -> None:
        try:
            target = (WEB_ROOT / relative).resolve()
            target.relative_to(WEB_ROOT)
        except (ValueError, OSError):
            self._json(HTTPStatus.NOT_FOUND, {"error": "Not found"})
            return
        if not target.is_file():
            self._json(HTTPStatus.NOT_FOUND, {"error": "Not found"})
            return
        content_type = CONTENT_TYPES.get(target.suffix.lower())
        if content_type is None:
            self._json(HTTPStatus.NOT_FOUND, {"error": "Not found"})
            return
        self._send(HTTPStatus.OK, target.read_bytes(), content_type)


def create_server(backend, token: str | None = None) -> BridgeServer:
    token = token or secrets.token_urlsafe(24)
    return BridgeServer(("127.0.0.1", 0), backend, token)


def start_server(backend, token: str | None = None) -> tuple[BridgeServer, threading.Thread]:
    server = create_server(backend, token)
    thread = threading.Thread(
        target=server.serve_forever, kwargs={"poll_interval": 0.2},
        daemon=True, name="ram-webui",
    )
    thread.start()
    return server, thread


def window_url(server: BridgeServer) -> str:
    return f"{server.origin}/?t={server.token}"
