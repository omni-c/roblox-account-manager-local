#!/usr/bin/env python3
"""Development preview of the animated window — fake data, no real accounts.

This exists so the page can be looked at (and clicked through) in a normal
browser, on any OS, without Windows, WebView2 or a Roblox cookie. It serves the
same files from ``ram_app/webui`` and answers the same ``/api/state`` and
``/api/action`` shapes, from an in-memory demo state.

It is not the app: there is no DPAPI, no network, no Roblox, no account store, and
nothing is written to disk. It binds 0.0.0.0 and skips the token/Host checks that
the real bridge enforces, so **never** point it at real data — it has none to
point at.

    python tools/preview_webui.py --port 8000
"""
from __future__ import annotations

import argparse
import json
import threading
import time
import uuid
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

WEB_ROOT = Path(__file__).resolve().parent.parent / "ram_app" / "webui"
CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".svg": "image/svg+xml",
}


def _stamp(minutes_ago: float = 0) -> str:
    moment = datetime.now(UTC) - timedelta(minutes=minutes_ago)
    return moment.isoformat(timespec="seconds")


class DemoState:
    """A believable account list, with the same field names as the bridge."""

    def __init__(self) -> None:
        self.accounts = [
            {"id": "a1", "label": "Main", "username": "builderpro", "description": "daily driver",
             "status": "valid", "last_check": _stamp(3), "last_launch": _stamp(3),
             "last_pid": 8420, "busy": ""},
            {"id": "a2", "label": "Alt — MeepCity", "username": "tradefriend",
             "description": "second shop", "status": "expired",
             "last_check": _stamp(46), "last_launch": _stamp(600), "last_pid": 0, "busy": ""},
            {"id": "a3", "label": "Storage", "username": "", "description": "unchecked for a while",
             "status": "unknown", "last_check": _stamp(2400), "last_launch": "",
             "last_pid": 0, "busy": ""},
            {"id": "a4", "label": "Nephew", "username": "blockyboi", "description": "",
             "status": "valid", "last_check": _stamp(11), "last_launch": _stamp(11),
             "last_pid": 9012, "busy": ""},
            {"id": "a5", "label": "Test 3", "username": "", "description": "disposable",
             "status": "expired", "last_check": _stamp(120), "last_launch": "",
             "last_pid": 0, "busy": ""},
        ]
        self.sessions = [
            {"pid": 8420, "image": "RobloxPlayerBeta.exe", "memory_kb": 786432,
             "uptime": "0:41:07", "account_id": "a1", "account_label": "Main"},
            {"pid": 9012, "image": "RobloxPlayerBeta.exe", "memory_kb": 512000,
             "uptime": "0:12:44", "account_id": "a4", "account_label": "Nephew"},
            {"pid": 9310, "image": "RobloxPlayerBeta.exe", "memory_kb": 410624,
             "uptime": "0:02:19", "account_id": "", "account_label": ""},
        ]
        self.log = [
            {"stamp": _stamp(46), "level": "error",
             "text": "Alt — MeepCity: expired — Roblox rejected this cookie. Sign in again."},
            {"stamp": _stamp(45), "level": "info", "text": "Ran 2 entries in 0.30s."},
            {"stamp": _stamp(11), "level": "success", "text": "Nephew: valid"},
            {"stamp": _stamp(11), "level": "success", "text": "Nephew: launch requested (player)"},
            {"stamp": _stamp(3), "level": "success", "text": "Main: valid"},
            {"stamp": _stamp(3), "level": "info", "text": "Queued 1 launch request"},
        ]
        self.prefs = {"theme": "midnight", "language": "en", "animations": True}
        self.busy = {"check": False}
        self.network_changed = True
        self._lock = threading.Lock()

    def state(self) -> dict:
        with self._lock:
            return {
                "version": "1.1.0-preview",
                "net": "9f2c41ab7d10",
                "network_changed": self.network_changed,
                "accounts": [dict(a) for a in self.accounts],
                "sessions": [dict(s) for s in self.sessions],
                "log": list(self.log[-80:]),
                "busy": dict(self.busy),
                "prefs": dict(self.prefs),
            }

    # -- actions -------------------------------------------------------
    def act(self, action: str, payload: dict) -> dict:
        if action == "check_all":
            return self._check_all()
        if action == "check":
            return self._check(str(payload.get("id") or ""))
        if action == "add":
            return self._add(payload)
        if action == "remove":
            return self._remove(str(payload.get("id") or ""))
        if action == "launch":
            return self._launch(str(payload.get("id") or ""), str(payload.get("place") or ""))
        if action == "refresh_sessions":
            return {"ok": True, "count": len(self.sessions)}
        if action == "end_session":
            return self._end(int(payload.get("pid") or 0))
        if action == "set_pref":
            return self._set_pref(str(payload.get("key") or ""), payload.get("value"))
        if action == "set_prefs":
            for key in ("theme", "language", "animations"):
                if key in payload:
                    self._set_pref(key, payload[key])
            return {"ok": True, "message": "Settings saved"}
        if action == "relogin_expired":
            return {"ok": False, "error": "In the real app this opens the Web login flow (Tk window only for now)."}
        return {"ok": False, "error": f"Unknown action: {action}"}

    def _record(self, level: str, text: str) -> None:
        self.log.append({"stamp": _stamp(0), "level": level, "text": text})

    def _check(self, account_id: str) -> dict:
        account = next((a for a in self.accounts if a["id"] == account_id), None)
        if account is None:
            return {"ok": False, "error": "That account is gone."}
        with self._lock:
            account["busy"] = "checking"
            self.busy["check"] = True
        threading.Thread(target=self._finish_check, args=(account,), daemon=True).start()
        return {"ok": True, "queued": True}

    def _check_all(self) -> dict:
        ids = [a["id"] for a in self.accounts if not a["busy"]]
        for account_id in ids:
            self._check(account_id)
        return {"ok": True, "queued": bool(ids), "count": len(ids)}

    def _finish_check(self, account: dict) -> None:
        time.sleep(0.9)
        with self._lock:
            account["busy"] = ""
            # Demo rule: the two "expired" rows stay expired, everything else is valid.
            if account["status"] == "expired":
                self._record("error", f"{account['label']}: expired — Roblox rejected this cookie.")
            else:
                account["status"] = "valid"
                account["last_check"] = _stamp(0)
                self._record("success", f"{account['label']}: valid")
            if not any(a["busy"] for a in self.accounts):
                self.busy["check"] = False

    def _add(self, payload: dict) -> dict:
        cookie = str(payload.get("cookie") or "").strip()
        if not cookie:
            return {"ok": False, "error": "The cookie is empty."}
        label = str(payload.get("label") or "").strip() or "New account"
        account = {
            "id": uuid.uuid4().hex[:16], "label": label, "username": "",
            "description": "", "status": "valid" if payload.get("verify") else "unknown",
            "last_check": _stamp(0) if payload.get("verify") else "",
            "last_launch": "", "last_pid": 0, "busy": "",
        }
        with self._lock:
            self.accounts.append(account)
            self._record("success", f"Added {label}")
        return {"ok": True, "id": account["id"], "status": account["status"]}

    def _remove(self, account_id: str) -> dict:
        with self._lock:
            account = next((a for a in self.accounts if a["id"] == account_id), None)
            if account is None:
                return {"ok": False, "error": "That account is gone."}
            self.accounts = [a for a in self.accounts if a["id"] != account_id]
            self.sessions = [s for s in self.sessions if s["account_id"] != account_id]
            self._record("warning", f"Removed {account['label']}")
        return {"ok": True, "message": f"Removed {account['label']}"}

    def _launch(self, account_id: str, place: str) -> dict:
        account = next((a for a in self.accounts if a["id"] == account_id), None)
        if account is None:
            return {"ok": False, "error": "That account is gone."}
        if not place.strip():
            return {"ok": False, "error": "Enter a place ID or a Roblox game URL."}
        if self.network_changed:
            # Show the real guard once, then let the demo continue.
            with self._lock:
                self.network_changed = False
            return {"ok": False, "error": (
                "The network changed since this session was verified. Roblox can end the "
                "session when it is used from a new address — sign in again on the network "
                "you will keep using, then launch.")}
        with self._lock:
            account["last_launch"] = _stamp(0)
            self._record("success", f"{account['label']}: launch requested (player)")
        return {"ok": True, "queued": True, "message": f"Launching {account['label']}"}

    def _end(self, pid: int) -> dict:
        with self._lock:
            row = next((s for s in self.sessions if s["pid"] == pid), None)
            if row is None:
                return {"ok": False, "error": "That client is no longer running."}
            self.sessions = [s for s in self.sessions if s["pid"] != pid]
            if row["account_id"]:
                for account in self.accounts:
                    if account["id"] == row["account_id"]:
                        account["last_pid"] = 0
            self._record("warning", f"Ended pid {pid}")
        return {"ok": True, "message": f"Ended pid {pid}"}

    def _set_pref(self, key: str, value) -> dict:
        if key not in {"theme", "language", "animations"}:
            return {"ok": False, "error": "Unknown preference."}
        with self._lock:
            self.prefs[key] = bool(value) if key == "animations" else str(value)[:40]
        return {"ok": True}


class Handler(BaseHTTPRequestHandler):
    server_version = "RAMPreview"
    protocol_version = "HTTP/1.1"
    demo: DemoState

    def log_message(self, fmt, *args):
        return

    def _send(self, status: int, body: bytes, content_type: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, status: int, payload: dict) -> None:
        self._send(status, json.dumps(payload).encode("utf-8"), "application/json; charset=utf-8")

    def do_GET(self):
        path = urlparse(self.path).path
        if path == "/api/state":
            self._json(200, self.demo.state())
            return
        relative = "index.html" if path in {"/", "/index.html"} else path.lstrip("/")
        target = (WEB_ROOT / relative).resolve()
        try:
            target.relative_to(WEB_ROOT)
        except ValueError:
            self._json(404, {"error": "Not found"})
            return
        if not target.is_file():
            self._json(404, {"error": "Not found"})
            return
        self._send(200, target.read_bytes(),
                   CONTENT_TYPES.get(target.suffix, "application/octet-stream"))

    def do_POST(self):
        if urlparse(self.path).path != "/api/action":
            self._json(404, {"error": "Not found"})
            return
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = 0
        if length <= 0 or length > 64 * 1024:
            self._json(400, {"error": "Bad body"})
            return
        try:
            payload = json.loads(self.rfile.read(length).decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            self._json(400, {"error": "Bad JSON"})
            return
        action = str(payload.get("action") or "")
        self._json(200, self.demo.act(action, payload))


def main() -> int:
    parser = argparse.ArgumentParser(description="Preview the RAM web UI with demo data")
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()

    handler = type("PreviewHandler", (Handler,), {"demo": DemoState()})
    server = ThreadingHTTPServer((args.host, args.port), handler)
    server.daemon_threads = True
    port = server.server_address[1]
    print(f"RAM web UI preview on http://{args.host}:{port}/ (demo data only)", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
