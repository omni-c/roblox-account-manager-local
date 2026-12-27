"""SG route: proxy parsing, local bridge tunnels, API fail-safe behaviour."""
import json
import socket
import tempfile
import threading
import time
import unittest
import urllib.request
from pathlib import Path
from unittest import mock

from ram_app.browser_login import BrowserLoginManager
from ram_app.core import AccountStore, RobloxAPI, SimpleCrypto
from ram_app.network_route import (
    ROUTE_ENV_VAR,
    LocalBridgeProxy,
    ProxyConfigError,
    _fetch_exit_info,
    clean_proxy_url,
    ensure_bridge,
    ensure_bridge_pool,
    parse_proxy_url,
    redact_proxy_url,
    sg_cache_pool,
    stop_route_bridge,
    test_proxy_route,
)


def _recv_exact(sock, count):
    data = b""
    while len(data) < count:
        chunk = sock.recv(count - len(data))
        if not chunk:
            raise EOFError("connection closed")
        data += chunk
    return data


def _pump(source, destination):
    try:
        while True:
            data = source.recv(65536)
            if not data:
                break
            destination.sendall(data)
    except OSError:
        pass
    finally:
        try:
            destination.shutdown(socket.SHUT_WR)
        except OSError:
            pass


class _FakeOrigin:
    """Tiny HTTP origin on loopback answering any request with a fixed body."""

    def __init__(self, body=b"hello-origin"):
        self.body = body
        self.requests = []
        self.port = 0
        self._server = socket.socket()
        self._server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._server.bind(("127.0.0.1", 0))
        self._server.listen(16)
        self._server.settimeout(0.2)
        self.port = self._server.getsockname()[1]
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._loop, daemon=True)

    def start(self):
        self._thread.start()
        return self

    def stop(self):
        self._stop.set()
        self._thread.join(timeout=3)
        self._server.close()

    def _loop(self):
        while not self._stop.is_set():
            try:
                client, _ = self._server.accept()
            except TimeoutError:
                continue
            except OSError:
                break
            threading.Thread(target=self._handle, args=(client,), daemon=True).start()

    def _handle(self, client):
        try:
            client.settimeout(5)
            data = b""
            while b"\r\n\r\n" not in data and len(data) < 65536:
                chunk = client.recv(16384)
                if not chunk:
                    break
                data += chunk
            self.requests.append(data.split(b"\r\n", 1)[0])
            # Drain a declared body so short requests do not race the close.
            head, _, rest = data.partition(b"\r\n\r\n")
            length = 0
            for line in head.split(b"\r\n"):
                if line.lower().startswith(b"content-length:"):
                    try:
                        length = int(line.split(b":", 1)[1])
                    except ValueError:
                        length = 0
            while len(rest) < length:
                chunk = client.recv(16384)
                if not chunk:
                    break
                rest += chunk
            client.sendall(
                b"HTTP/1.1 200 OK\r\nContent-Type: text/plain\r\n"
                b"Content-Length: " + str(len(self.body)).encode()
                + b"\r\nConnection: close\r\n\r\n" + self.body)
        except OSError:
            pass
        finally:
            client.close()


class _FakeSocks5:
    """Minimal SOCKS5 upstream (no-auth or user/pass) forwarding to loopback."""

    def __init__(self, expect_auth=None, drop_first=0, drop_delay=0.0):
        self.expect_auth = expect_auth  # (user, password) tuple or None
        self._drop_left = drop_first
        self._drop_delay = drop_delay
        self._drop_lock = threading.Lock()
        self.accepted = 0
        self.port = 0
        self._server = socket.socket()
        self._server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._server.bind(("127.0.0.1", 0))
        self._server.listen(16)
        self._server.settimeout(0.2)
        self.port = self._server.getsockname()[1]
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._loop, daemon=True)

    def start(self):
        self._thread.start()
        return self

    def stop(self):
        self._stop.set()
        self._thread.join(timeout=3)
        self._server.close()

    def _loop(self):
        while not self._stop.is_set():
            try:
                client, _ = self._server.accept()
            except TimeoutError:
                continue
            except OSError:
                break
            threading.Thread(target=self._handle, args=(client,), daemon=True).start()

    def _handle(self, client):
        upstream = None
        drop = False
        with self._drop_lock:
            self.accepted += 1
            if self._drop_left > 0:
                self._drop_left -= 1
                drop = True
        try:
            client.settimeout(10)
            greeting = _recv_exact(client, 2)
            methods = _recv_exact(client, greeting[1])
            if self.expect_auth:
                if 0x02 not in methods:
                    client.sendall(b"\x05\xff")
                    return
                client.sendall(b"\x05\x02")
                _ver, ulen = _recv_exact(client, 2)
                user = _recv_exact(client, ulen).decode()
                plen = _recv_exact(client, 1)[0]
                password = _recv_exact(client, plen).decode()
                if (user, password) != self.expect_auth:
                    client.sendall(b"\x05\x01")
                    return
                client.sendall(b"\x05\x00")
            else:
                client.sendall(b"\x05\x00")
            request = _recv_exact(client, 4)
            atyp = request[3]
            if atyp == 0x03:
                host = _recv_exact(client, _recv_exact(client, 1)[0]).decode()
            elif atyp == 0x01:
                host = socket.inet_ntoa(_recv_exact(client, 4))
            else:  # pragma: no cover - bridge always sends a domain
                host = ""
            port = int.from_bytes(_recv_exact(client, 2), "big")
            if drop:
                # Hoàn tất bắt tay SOCKS5 rồi đóng ngay: tunnel "mở thành
                # công" nhưng chết tức thì — đúng kiểu upstream công cộng
                # accept-rồi-cắt mà bridge phải phát hiện và thử lại.
                client.sendall(b"\x05\x00\x00\x01\x7f\x00\x00\x01\x00\x00")
                if self._drop_delay > 0:
                    time.sleep(self._drop_delay)
                return
            upstream = socket.create_connection((host, port), timeout=5)
            client.sendall(b"\x05\x00\x00\x01\x7f\x00\x00\x01\x00\x00")
            back = threading.Thread(target=_pump, args=(upstream, client), daemon=True)
            back.start()
            _pump(client, upstream)
            back.join(timeout=5)
        except (OSError, EOFError):
            pass
        finally:
            client.close()
            if upstream is not None:
                upstream.close()


class _FakeHttpProxy:
    """Minimal HTTP CONNECT proxy upstream with optional Basic auth check."""

    def __init__(self, expect_auth_header=None):
        self.expect_auth_header = expect_auth_header
        self.port = 0
        self._server = socket.socket()
        self._server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._server.bind(("127.0.0.1", 0))
        self._server.listen(16)
        self._server.settimeout(0.2)
        self.port = self._server.getsockname()[1]
        self._stop = threading.Event()
        self._accepted_auth = []
        self._thread = threading.Thread(target=self._loop, daemon=True)

    def start(self):
        self._thread.start()
        return self

    def stop(self):
        self._stop.set()
        self._thread.join(timeout=3)
        self._server.close()

    def _loop(self):
        while not self._stop.is_set():
            try:
                client, _ = self._server.accept()
            except TimeoutError:
                continue
            except OSError:
                break
            threading.Thread(target=self._handle, args=(client,), daemon=True).start()

    def _handle(self, client):
        upstream = None
        try:
            client.settimeout(10)
            data = b""
            while b"\r\n\r\n" not in data and len(data) < 65536:
                chunk = client.recv(16384)
                if not chunk:
                    break
                data += chunk
            head, _, leftover = data.partition(b"\r\n\r\n")
            lines = head.decode("iso-8859-1", "ignore").split("\r\n")
            auth_values = [line.split(":", 1)[1].strip() for line in lines[1:]
                           if line.lower().startswith("proxy-authorization:")]
            self._accepted_auth.append(auth_values[0] if auth_values else "")
            if self.expect_auth_header and (
                    not auth_values or auth_values[0] != self.expect_auth_header):
                client.sendall(b"HTTP/1.1 407 Proxy Authentication Required\r\n"
                               b"Content-Length: 0\r\n\r\n")
                return
            parts = lines[0].split()
            if len(parts) < 2 or parts[0].upper() != "CONNECT":
                client.sendall(b"HTTP/1.1 405 Method Not Allowed\r\n"
                               b"Content-Length: 0\r\n\r\n")
                return
            host, _, port_text = parts[1].rpartition(":")
            upstream = socket.create_connection((host, int(port_text)), timeout=5)
            client.sendall(b"HTTP/1.1 200 Connection Established\r\n\r\n")
            if leftover:
                upstream.sendall(leftover)
            back = threading.Thread(target=_pump, args=(upstream, client), daemon=True)
            back.start()
            _pump(client, upstream)
            back.join(timeout=5)
        except (OSError, EOFError, ValueError):
            pass
        finally:
            client.close()
            if upstream is not None:
                upstream.close()


class ProxyParsingTests(unittest.TestCase):
    def test_bare_host_port_defaults_to_http(self):
        parsed = parse_proxy_url("203.0.113.9:3128")
        self.assertEqual(parsed.scheme, "http")
        self.assertEqual(parsed.url, "http://203.0.113.9:3128")

    def test_socks5_with_credentials_round_trips(self):
        parsed = parse_proxy_url("socks5://user:p%40ss@sg.example.com:1080")
        self.assertEqual(parsed.username, "user")
        self.assertEqual(parsed.password, "p@ss")
        self.assertEqual(parsed.url, "socks5://user:p%40ss@sg.example.com:1080")
        self.assertEqual(parsed.redacted, "socks5://user:***@sg.example.com:1080")

    def test_default_ports_and_ipv6(self):
        self.assertEqual(parse_proxy_url("socks5://sg.example.com").port, 1080)
        self.assertEqual(parse_proxy_url("https://sg.example.com").port, 443)
        parsed = parse_proxy_url("http://user:pass@[2001:db8::1]:3128")
        self.assertEqual(parsed.url, "http://user:pass@[2001:db8::1]:3128")

    def test_rejects_bad_urls_without_leaking_password(self):
        for bad in ("", "ftp://host:21", "http://host:99999", "http://host:8080/path",
                    "http://host:8080?q=1", "http://:8080", "ht tp://host:1"):
            with self.subTest(bad=bad):
                with self.assertRaises(ProxyConfigError):
                    parse_proxy_url(bad)
                self.assertEqual(clean_proxy_url(bad), "")
                self.assertEqual(redact_proxy_url(bad), "<invalid proxy>")
        with self.assertRaises(ProxyConfigError) as caught:
            parse_proxy_url("http://user:topsecret@host:99999")
        self.assertNotIn("topsecret", str(caught.exception))


class BridgeTunnelTests(unittest.TestCase):
    def setUp(self):
        self.origin = _FakeOrigin().start()
        self.addCleanup(self.origin.stop)
        self.bridges = []
        self.upstreams = []

    def tearDown(self):
        for bridge in self.bridges:
            bridge.stop()
        for upstream in self.upstreams:
            upstream.stop()
        stop_route_bridge()

    def _bridge(self, url):
        bridge = LocalBridgeProxy(url).start()
        self.bridges.append(bridge)
        return bridge

    def test_socks5_bridge_forwards_absolute_form_via_urllib(self):
        socks = _FakeSocks5().start()
        self.upstreams.append(socks)
        bridge = self._bridge(f"socks5://127.0.0.1:{socks.port}")
        opener = urllib.request.build_opener(urllib.request.ProxyHandler(
            {"http": bridge.local_url, "https": bridge.local_url}))
        body = opener.open(
            f"http://127.0.0.1:{self.origin.port}/game?x=1", timeout=10).read()
        self.assertEqual(body, b"hello-origin")
        self.assertEqual(self.origin.requests[0], b"GET /game?x=1 HTTP/1.1")

    def test_socks5_bridge_with_auth(self):
        socks = _FakeSocks5(expect_auth=("alice", "s3cret")).start()
        self.upstreams.append(socks)
        bridge = self._bridge(f"socks5://alice:s3cret@127.0.0.1:{socks.port}")
        opener = urllib.request.build_opener(urllib.request.ProxyHandler(
            {"http": bridge.local_url}))
        body = opener.open(f"http://127.0.0.1:{self.origin.port}/", timeout=10).read()
        self.assertEqual(body, b"hello-origin")

    def test_http_connect_bridge_with_auth_and_raw_connect(self):
        import base64 as _b64
        expected = "Basic " + _b64.b64encode(b"bob:hunter2").decode()
        proxy = _FakeHttpProxy(expect_auth_header=expected).start()
        self.upstreams.append(proxy)
        bridge = self._bridge(f"http://bob:hunter2@127.0.0.1:{proxy.port}")
        sock = socket.create_connection(("127.0.0.1", bridge.port), timeout=10)
        try:
            sock.sendall(
                f"CONNECT 127.0.0.1:{self.origin.port} HTTP/1.1\r\n"
                f"Host: 127.0.0.1:{self.origin.port}\r\n\r\n".encode())
            response = sock.recv(4096)
            self.assertIn(b"200", response)
            sock.sendall(b"GET /tun HTTP/1.1\r\nHost: 127.0.0.1\r\n"
                         b"Connection: close\r\n\r\n")
            data = b""
            while True:
                chunk = sock.recv(4096)
                if not chunk:
                    break
                data += chunk
            self.assertIn(b"hello-origin", data)
        finally:
            sock.close()
        self.assertEqual(proxy._accepted_auth[0], expected)

    def test_relay_drains_response_after_client_half_close(self):
        # Origin chỉ trả lời sau khi nhận EOF (half-close) từ client. Bridge
        # cũ giết upstream ngay khi pump chiều đi kết thúc nên response bị
        # cắt cụt — client phải nhận đủ "hello" mới tính là đúng.
        origin_server = socket.socket()
        origin_server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        origin_server.bind(("127.0.0.1", 0))
        origin_server.listen(4)
        origin_port = origin_server.getsockname()[1]
        self.addCleanup(origin_server.close)

        def _serve() -> None:
            try:
                conn, _addr = origin_server.accept()
            except OSError:
                return
            try:
                conn.settimeout(10)
                while conn.recv(4096):
                    pass
                conn.sendall(
                    b"HTTP/1.1 200 OK\r\nContent-Length: 5\r\n"
                    b"Connection: close\r\n\r\nhello")
            except OSError:
                pass
            finally:
                conn.close()

        threading.Thread(target=_serve, daemon=True).start()
        socks = _FakeSocks5().start()
        self.upstreams.append(socks)
        bridge = self._bridge(f"socks5://127.0.0.1:{socks.port}")
        sock = socket.create_connection(("127.0.0.1", bridge.port), timeout=15)
        try:
            sock.sendall(
                f"CONNECT 127.0.0.1:{origin_port} HTTP/1.1\r\n"
                f"Host: 127.0.0.1:{origin_port}\r\n\r\n".encode())
            response = b""
            while b"\r\n\r\n" not in response:
                chunk = sock.recv(4096)
                self.assertTrue(chunk)
                response += chunk
            self.assertIn(b"200", response)
            sock.sendall(
                b"GET /half-close HTTP/1.1\r\nHost: 127.0.0.1\r\n"
                b"Connection: close\r\n\r\n")
            sock.shutdown(socket.SHUT_WR)
            data = b""
            while True:
                chunk = sock.recv(4096)
                if not chunk:
                    break
                data += chunk
            self.assertTrue(data.endswith(b"hello"), data)
        finally:
            sock.close()

    def test_tunnel_dead_on_arrival_is_retried(self):
        # Upstream hoàn tất bắt tay rồi cắt tunnel ngay: bridge phải coi đó
        # là thất bại và mở lại tunnel khác thay vì đưa đường chết vào relay.
        socks = _FakeSocks5(drop_first=1).start()
        self.upstreams.append(socks)
        bridge = self._bridge(f"socks5://127.0.0.1:{socks.port}")
        opener = urllib.request.build_opener(urllib.request.ProxyHandler(
            {"http": bridge.local_url, "https": bridge.local_url}))
        body = opener.open(
            f"http://127.0.0.1:{self.origin.port}/", timeout=15).read()
        self.assertEqual(body, b"hello-origin")
        self.assertGreaterEqual(socks.accepted, 2)

    def test_tunnel_dying_shortly_after_open_is_retried(self):
        # Cắt trễ 150ms sau bắt tay: probe tức thì bỏ sót, cửa sổ settle
        # 0.25s phải bắt được và mở lại tunnel khác trước khi client thấy.
        socks = _FakeSocks5(drop_first=1, drop_delay=0.15).start()
        self.upstreams.append(socks)
        bridge = self._bridge(f"socks5://127.0.0.1:{socks.port}")
        opener = urllib.request.build_opener(urllib.request.ProxyHandler(
            {"http": bridge.local_url, "https": bridge.local_url}))
        body = opener.open(
            f"http://127.0.0.1:{self.origin.port}/", timeout=15).read()
        self.assertEqual(body, b"hello-origin")
        self.assertGreaterEqual(socks.accepted, 2)

    def test_warm_refill_backs_off_after_fill_failure(self):
        probe = socket.socket()
        probe.bind(("127.0.0.1", 0))
        dead_port = probe.getsockname()[1]
        probe.close()
        bridge = self._bridge(f"socks5://127.0.0.1:{dead_port}")
        self.assertFalse(bridge._warm_fill())
        self.assertGreater(bridge._warm_retry_after, time.monotonic())
        bridge._warm_enabled = True
        bridge._schedule_warm_refill()
        self.assertFalse(bridge._warm_refilling)

    def test_single_upstream_failure_callback_fires_at_streak_two(self):
        # Pool một upstream (custom chết): 2 lần hỏng toàn phần là đủ bắn
        # tín hiệu fallback — không chờ đủ 4 như pool nhiều upstream.
        probe = socket.socket()
        probe.bind(("127.0.0.1", 0))
        dead_port = probe.getsockname()[1]
        probe.close()
        bridge = self._bridge(f"socks5://127.0.0.1:{dead_port}")
        notified = []
        bridge.set_failure_callback(lambda: notified.append(1))
        for _ in range(2):
            sock = socket.create_connection(("127.0.0.1", bridge.port), timeout=15)
            try:
                sock.sendall(b"CONNECT www.roblox.com:443 HTTP/1.1\r\n\r\n")
                response = sock.recv(4096)
                self.assertIn(b"502", response)
            finally:
                sock.close()
        self.assertEqual(notified, [1])

    def test_warm_fill_failure_counts_toward_single_upstream_streak(self):
        # Nạp ấm hỏng trên pool một upstream phải bắn tín hiệu fallback:
        # proxy custom chết được phát hiện ngay cả khi chưa có client nào.
        probe = socket.socket()
        probe.bind(("127.0.0.1", 0))
        dead_port = probe.getsockname()[1]
        probe.close()
        bridge = self._bridge(f"socks5://127.0.0.1:{dead_port}")
        notified = []
        bridge.set_failure_callback(lambda: notified.append(1))
        self.assertFalse(bridge._warm_fill())
        self.assertEqual(notified, [1])

    def test_socks_url_to_http_endpoint_falls_back_to_http_connect(self):
        # Endpoint trả lời HTTP cho SOCKS5 greeting (proxy ghi sai scheme,
        # hay gặp ở cổng 443): bridge phải thử lại bằng HTTP CONNECT cùng
        # host:port thay vì hỏng toàn bộ tunnel.
        server = socket.socket()
        server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        server.bind(("127.0.0.1", 0))
        server.listen(8)
        server.settimeout(0.2)
        port = server.getsockname()[1]
        stop = threading.Event()

        def _cleanup() -> None:
            stop.set()
            server.close()

        self.addCleanup(_cleanup)

        def _handle(conn) -> None:
            upstream = None
            try:
                conn.settimeout(10)
                first = conn.recv(4096)
                if not first:
                    return
                if first[:1] == b"\x05":
                    conn.sendall(
                        b"HTTP/1.1 400 Bad Request\r\n"
                        b"Content-Length: 0\r\n\r\n")
                    return
                first_line = first.split(b"\r\n", 1)[0]
                if not first_line.upper().startswith(b"CONNECT"):
                    conn.sendall(
                        b"HTTP/1.1 405 Method Not Allowed\r\n"
                        b"Content-Length: 0\r\n\r\n")
                    return
                authority = first_line.split()[1].decode()
                host, _, port_text = authority.rpartition(":")
                upstream = socket.create_connection(
                    (host, int(port_text)), timeout=5)
                conn.sendall(b"HTTP/1.1 200 Connection Established\r\n\r\n")
                back = threading.Thread(
                    target=_pump, args=(upstream, conn), daemon=True)
                back.start()
                _pump(conn, upstream)
                back.join(timeout=5)
            except (OSError, EOFError):
                pass
            finally:
                conn.close()
                if upstream is not None:
                    upstream.close()

        def _serve() -> None:
            while not stop.is_set():
                try:
                    conn, _addr = server.accept()
                except (TimeoutError, OSError):
                    continue
                threading.Thread(
                    target=_handle, args=(conn,), daemon=True).start()

        threading.Thread(target=_serve, daemon=True).start()
        bridge = self._bridge(f"socks5://127.0.0.1:{port}")
        opener = urllib.request.build_opener(urllib.request.ProxyHandler(
            {"http": bridge.local_url, "https": bridge.local_url}))
        body = opener.open(
            f"http://127.0.0.1:{self.origin.port}/", timeout=15).read()
        self.assertEqual(body, b"hello-origin")

    def test_dead_upstream_gives_502_not_a_hang(self):
        probe = socket.socket()
        probe.bind(("127.0.0.1", 0))
        dead_port = probe.getsockname()[1]
        probe.close()
        bridge = self._bridge(f"socks5://127.0.0.1:{dead_port}")
        sock = socket.create_connection(("127.0.0.1", bridge.port), timeout=10)
        try:
            sock.sendall(b"CONNECT www.roblox.com:443 HTTP/1.1\r\n\r\n")
            response = sock.recv(4096)
            self.assertIn(b"502", response)
        finally:
            sock.close()


    def test_bridge_fails_over_to_backup_upstream(self):
        socks = _FakeSocks5().start()
        self.upstreams.append(socks)
        probe = socket.socket()
        probe.bind(("127.0.0.1", 0))
        dead_port = probe.getsockname()[1]
        probe.close()
        good_url = f"socks5://127.0.0.1:{socks.port}"
        bridge = LocalBridgeProxy(
            f"socks5://127.0.0.1:{dead_port}", [good_url]).start()
        self.bridges.append(bridge)
        sock = socket.create_connection(("127.0.0.1", bridge.port), timeout=10)
        try:
            sock.sendall(
                f"CONNECT 127.0.0.1:{self.origin.port} HTTP/1.1\r\n"
                f"Host: 127.0.0.1:{self.origin.port}\r\n\r\n".encode())
            response = sock.recv(4096)
            self.assertIn(b"200", response)
            sock.sendall(b"GET /tun HTTP/1.1\r\nHost: 127.0.0.1\r\n"
                         b"Connection: close\r\n\r\n")
            data = b""
            while True:
                chunk = sock.recv(4096)
                if not chunk:
                    break
                data += chunk
            self.assertIn(b"hello-origin", data)
        finally:
            sock.close()
        self.assertEqual(bridge.parsed.url, good_url)

    def test_bridge_races_past_hanging_preferred_upstream(self):
        # Upstream ưu tiên accept TCP nhưng không bao giờ trả lời SOCKS5:
        # bridge phải đua và thắng bằng upstream dự phòng khỏe, không treo.
        hung = socket.socket()
        hung.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        hung.bind(("127.0.0.1", 0))
        hung.listen(16)
        hung_port = hung.getsockname()[1]
        held: list[socket.socket] = []
        stop_hung = threading.Event()

        def _hold() -> None:
            hung.settimeout(0.2)
            while not stop_hung.is_set():
                try:
                    conn, _addr = hung.accept()
                except (TimeoutError, OSError):
                    continue
                held.append(conn)

        def _cleanup_hung() -> None:
            stop_hung.set()
            for conn in held:
                try:
                    conn.close()
                except OSError:
                    pass
            hung.close()

        self.addCleanup(_cleanup_hung)
        threading.Thread(target=_hold, daemon=True).start()
        socks = _FakeSocks5().start()
        self.upstreams.append(socks)
        good_url = f"socks5://127.0.0.1:{socks.port}"
        bridge = LocalBridgeProxy(
            f"socks5://127.0.0.1:{hung_port}", [good_url]).start()
        self.bridges.append(bridge)
        started = time.monotonic()
        sock = socket.create_connection(("127.0.0.1", bridge.port), timeout=15)
        try:
            sock.sendall(
                f"CONNECT 127.0.0.1:{self.origin.port} HTTP/1.1\r\n"
                f"Host: 127.0.0.1:{self.origin.port}\r\n\r\n".encode())
            response = sock.recv(4096)
            self.assertIn(b"200", response)
            self.assertLess(time.monotonic() - started, 9.0)
            sock.sendall(b"GET /tun HTTP/1.1\r\nHost: 127.0.0.1\r\n"
                         b"Connection: close\r\n\r\n")
            data = b""
            while True:
                chunk = sock.recv(4096)
                if not chunk:
                    break
                data += chunk
            self.assertIn(b"hello-origin", data)
        finally:
            sock.close()
        self.assertEqual(bridge.parsed.url, good_url)

    def test_bridge_dead_pool_fails_fast_within_budget(self):
        # Pool toàn upstream treo (accept TCP, không trả lời SOCKS5): CONNECT
        # phải nhận 502 trong ngân sách tổng, không treo trắng WebView2.
        import ram_app.network_route as nr

        hung = socket.socket()
        hung.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        hung.bind(("127.0.0.1", 0))
        hung.listen(16)
        hung_port = hung.getsockname()[1]
        held: list[socket.socket] = []
        stop_hung = threading.Event()

        def _hold() -> None:
            hung.settimeout(0.2)
            while not stop_hung.is_set():
                try:
                    conn, _addr = hung.accept()
                except (TimeoutError, OSError):
                    continue
                held.append(conn)

        def _cleanup_hung() -> None:
            stop_hung.set()
            for conn in held:
                try:
                    conn.close()
                except OSError:
                    pass
            hung.close()

        self.addCleanup(_cleanup_hung)
        threading.Thread(target=_hold, daemon=True).start()
        bridge = LocalBridgeProxy(f"socks5://127.0.0.1:{hung_port}").start()
        self.bridges.append(bridge)
        started = time.monotonic()
        with mock.patch.object(nr, "_FAILOVER_BUDGET_SECONDS", 2.0):
            sock = socket.create_connection(
                ("127.0.0.1", bridge.port), timeout=15)
            try:
                sock.sendall(
                    f"CONNECT 127.0.0.1:{self.origin.port} HTTP/1.1\r\n"
                    f"Host: 127.0.0.1:{self.origin.port}\r\n\r\n".encode())
                response = sock.recv(4096)
            finally:
                sock.close()
        self.assertTrue(response.startswith(b"HTTP/1.1 502"), response[:60])
        self.assertLess(time.monotonic() - started, 8.0)

    def test_bridge_failure_callback_after_repeated_total_failures(self):
        def _dead_url() -> str:
            probe = socket.socket()
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
            probe.close()
            return f"socks5://127.0.0.1:{port}"

        bridge = LocalBridgeProxy(_dead_url(), [_dead_url()]).start()
        self.bridges.append(bridge)
        calls: list[int] = []
        bridge.set_failure_callback(lambda: calls.append(1))

        def _attempt() -> None:
            sock = socket.create_connection(("127.0.0.1", bridge.port), timeout=10)
            try:
                sock.sendall(b"CONNECT www.roblox.com:443 HTTP/1.1\r\n\r\n")
                self.assertIn(b"502", sock.recv(4096))
            finally:
                sock.close()

        for _ in range(4):
            _attempt()
        self.assertEqual(calls, [1])
        self.assertEqual(bridge.failure_streak, 0)
        # Cooldown: thêm lỗi ngay sau đó không gọi lại.
        for _ in range(2):
            _attempt()
        self.assertEqual(calls, [1])
        self.assertEqual(bridge.failure_streak, 2)

    def test_bridge_rejects_unknown_method(self):
        socks = _FakeSocks5().start()
        self.upstreams.append(socks)
        bridge = self._bridge(f"socks5://127.0.0.1:{socks.port}")
        sock = socket.create_connection(("127.0.0.1", bridge.port), timeout=10)
        try:
            sock.sendall((
                f"TRACE http://127.0.0.1:{self.origin.port}/ HTTP/1.1\r\n"
                "Host: 127.0.0.1\r\n\r\n").encode())
            self.assertIn(b"405", sock.recv(4096))
        finally:
            sock.close()

    def test_sg_cache_pool_drops_credentialed_urls(self):
        pool = sg_cache_pool({
            "url": "socks5://user:pass@127.0.0.1:9999",
            "latency_ms": 5, "exit_ip": "1.2.3.4", "country_code": "SG",
            "checked_at": 1,
            "pool": [
                {"url": "http://user@127.0.0.1:8080", "latency_ms": 6,
                 "exit_ip": "1.2.3.5", "country_code": "SG", "checked_at": 1},
                {"url": "socks5://127.0.0.1:1080", "latency_ms": 7,
                 "exit_ip": "1.2.3.6", "country_code": "SG", "checked_at": 1},
            ],
        })
        self.assertEqual([entry.url for entry in pool], ["socks5://127.0.0.1:1080"])

    def test_single_upstream_retries_transient_failures(self):
        import ram_app.network_route as nr
        bridge = LocalBridgeProxy("socks5://127.0.0.1:1080")
        self.bridges.append(bridge)
        good_sock, peer = socket.socketpair()
        self.addCleanup(good_sock.close)
        self.addCleanup(peer.close)
        attempts = {"count": 0}

        def flaky(parsed, host, port, timeout=None):
            attempts["count"] += 1
            if attempts["count"] < 3:
                raise OSError("refused (transient)")
            return good_sock, b""

        with mock.patch.object(nr, "_open_tunnel", side_effect=flaky):
            sock, _leftover = bridge._open_with_failover("127.0.0.1", 443)
        self.assertIs(sock, good_sock)
        self.assertEqual(attempts["count"], 3)

    def test_race_second_pass_recovers_after_fast_refusals(self):
        import ram_app.network_route as nr
        bridge = LocalBridgeProxy(
            "socks5://127.0.0.1:18080", ["socks5://127.0.0.1:18081"])
        self.bridges.append(bridge)
        good_sock, peer = socket.socketpair()
        self.addCleanup(good_sock.close)
        self.addCleanup(peer.close)
        counts: dict[str, int] = {}
        lock = threading.Lock()

        def fake_open(parsed, host, port, timeout=None):
            with lock:
                counts[parsed.url] = counts.get(parsed.url, 0) + 1
                attempt = counts[parsed.url]
            if parsed.port == 18081 and attempt >= 2:
                return good_sock, b""
            raise OSError("refused")

        with mock.patch.object(nr, "_open_tunnel", side_effect=fake_open):
            sock, _leftover = bridge._open_with_failover("127.0.0.1", 443)
        self.assertIs(sock, good_sock)
        self.assertEqual(bridge.parsed.url, "socks5://127.0.0.1:18081")
        self.assertEqual(counts["socks5://127.0.0.1:18081"], 2)

    def test_race_reaches_upstreams_beyond_first_stage(self):
        # Pool 6 upstream, chỉ con cuối sống: đua theo đợt (fan-out 4) vẫn
        # phải tới được đợt hai thay vì chết ở đợt một.
        import ram_app.network_route as nr

        urls = [f"socks5://127.0.0.1:{18100 + index}" for index in range(6)]
        bridge = LocalBridgeProxy(urls[0], urls[1:])
        self.bridges.append(bridge)
        good_sock, peer = socket.socketpair()
        self.addCleanup(good_sock.close)
        self.addCleanup(peer.close)

        def fake_open(parsed, host, port, timeout=None):
            if parsed.port == 18105:
                return good_sock, b""
            raise OSError("refused")

        with mock.patch.object(nr, "_open_tunnel", side_effect=fake_open):
            sock, _leftover = bridge._open_with_failover("127.0.0.1", 443)
        self.assertIs(sock, good_sock)
        self.assertEqual(bridge.parsed.port, 18105)

    def test_first_connections_race_without_ema_seed(self):
        # Chưa có EMA nào (bridge mới đặt pool): không chờ Phase A ở upstream
        # chậm — đua ngay, backup nhanh thắng và thành preferred.
        import ram_app.network_route as nr

        bridge = LocalBridgeProxy(
            "socks5://127.0.0.1:18080", ["socks5://127.0.0.1:18081"])
        self.bridges.append(bridge)
        slow_sock, slow_peer = socket.socketpair()
        fast_sock, fast_peer = socket.socketpair()
        for sock in (slow_sock, slow_peer, fast_sock, fast_peer):
            self.addCleanup(sock.close)

        def fake_open(parsed, host, port, timeout=None):
            if parsed.port == 18080:
                time.sleep(1.5)
                return slow_sock, b""
            time.sleep(0.02)
            return fast_sock, b""

        with mock.patch.object(nr, "_open_tunnel", side_effect=fake_open):
            started = time.monotonic()
            sock, _leftover = bridge._open_with_failover("127.0.0.1", 443)
            elapsed = time.monotonic() - started
        self.assertIs(sock, fast_sock)
        self.assertLess(elapsed, 1.0)
        self.assertEqual(bridge.parsed.port, 18081)

    def test_bridge_prefers_fastest_recent_upstream(self):
        # Upstream ưu tiên đo được là chậm (>0.7s): kết nối sau phải đua ngay
        # và đường dự phòng nhanh thắng, rồi được đưa lên làm ưu tiên mặc định.
        import ram_app.network_route as nr
        bridge = LocalBridgeProxy(
            "socks5://127.0.0.1:18080", ["socks5://127.0.0.1:18081"])
        self.bridges.append(bridge)
        good_sock, peer = socket.socketpair()
        self.addCleanup(good_sock.close)
        self.addCleanup(peer.close)

        def fake_open(parsed, host, port, timeout=None):
            time.sleep(0.85 if parsed.port == 18080 else 0.02)
            return good_sock, b""

        with mock.patch.object(nr, "_open_tunnel", side_effect=fake_open):
            bridge._open_with_failover("127.0.0.1", 443)  # đo EMA của upstream chậm
            started = time.monotonic()
            sock, _leftover = bridge._open_with_failover("127.0.0.1", 443)
            raced_elapsed = time.monotonic() - started
        self.assertIs(sock, good_sock)
        self.assertLess(raced_elapsed, 0.5)
        self.assertEqual(bridge.parsed.port, 18081)

    def test_ensure_bridge_keeps_stable_port_and_pool(self):
        stop_route_bridge()
        url_a = "socks5://127.0.0.1:1080"
        url_b = "http://127.0.0.1:8080"
        first = ensure_bridge(url_a)
        port = first.port
        pooled = ensure_bridge_pool([url_a, url_b])
        self.assertIs(pooled, first)
        self.assertEqual(pooled.port, port)
        self.assertEqual(pooled.upstream_urls, (url_a, url_b))
        # API-style ensure with the winner URL must not wipe the pool.
        again = ensure_bridge(url_a)
        self.assertEqual(again.upstream_urls, (url_a, url_b))
        self.assertEqual(again.port, port)


class RouteBehaviourTests(unittest.TestCase):
    def setUp(self):
        self.origin = _FakeOrigin().start()
        self.addCleanup(self.origin.stop)
        self.socks = _FakeSocks5().start()
        self.addCleanup(self.socks.stop)
        stop_route_bridge()
        self.addCleanup(stop_route_bridge)

    def test_route_test_reports_singapore_exit(self):
        def fake_exit(opener, timeout):
            return "203.0.113.7", "SG", "Singapore"

        result = test_proxy_route(
            f"socks5://127.0.0.1:{self.socks.port}", timeout=5,
            roblox_url=f"http://127.0.0.1:{self.origin.port}/",
            _exit_fetcher=fake_exit)
        self.assertTrue(result.ok)
        self.assertEqual(result.country_code, "SG")
        self.assertEqual(result.exit_ip, "203.0.113.7")
        self.assertEqual(result.roblox_status, 200)
        self.assertGreaterEqual(result.latency_ms, 0)
        self.assertIn("Singapore route OK", result.message)

    def test_route_test_dead_proxy_fails_closed_and_redacts(self):
        probe = socket.socket()
        probe.bind(("127.0.0.1", 0))
        dead_port = probe.getsockname()[1]
        probe.close()
        result = test_proxy_route(
            f"socks5://user:topsecret@127.0.0.1:{dead_port}", timeout=3,
            roblox_url=f"http://127.0.0.1:{self.origin.port}/")
        self.assertFalse(result.ok)
        self.assertNotIn("topsecret", result.message)
        self.assertIn("***", result.message)

    def test_fetch_exit_info_parses_ipwho_then_falls_back(self):
        class FakeResponse:
            def __init__(self, payload):
                self._payload = payload

            def read(self, _size=-1):
                return self._payload

            def __enter__(self):
                return self

            def __exit__(self, *_exc):
                return False

        class FakeOpener:
            def __init__(self, payloads):
                self._payloads = list(payloads)
                self.urls = []

            def open(self, request, timeout=None):
                self.urls.append(request.full_url)
                payload = self._payloads.pop(0)
                if isinstance(payload, Exception):
                    raise payload
                return FakeResponse(payload)

        opener = FakeOpener([json.dumps(
            {"ip": "203.0.113.7", "country_code": "sg", "country": "Singapore"}
        ).encode()])
        self.assertEqual(
            _fetch_exit_info(opener, 5), ("203.0.113.7", "SG", "Singapore"))
        opener = FakeOpener([
            RuntimeError("primary down"),
            json.dumps({"query": "203.0.113.8", "countryCode": "SG",
                        "country": "Singapore"}).encode(),
        ])
        self.assertEqual(
            _fetch_exit_info(opener, 5), ("203.0.113.8", "SG", "Singapore"))

    def test_api_dead_route_is_transport_failure_never_expired(self):
        api = RobloxAPI(timeout=3, attempts=1,
                        proxy_url="socks5://user:topsecret@127.0.0.1:1")
        result = api.validate_cookie("not-a-real-cookie-value")
        # Format validation may short-circuit; use a well-shaped cookie to hit
        # the network path and assert inconclusive either way.
        self.assertNotEqual(result.status, "expired")
        shaped = "_|WARNING:-DO-NOT-SHARE-THIS.--sg00000000000000000000000000000000000001"
        http = api._request("GET", "https://users.roblox.com/v1/users/authenticated",
                            cookie=shaped)
        self.assertEqual(http.status, 0)
        self.assertNotIn("topsecret", http.error)
        self.assertNotIn("topsecret", result.error)

    def test_api_bridge_start_failure_is_transport_failure(self):
        api = RobloxAPI(timeout=3, attempts=1,
                        proxy_url="socks5://127.0.0.1:1080")
        with mock.patch("ram_app.core.ensure_bridge",
                        side_effect=OSError("bind failed")):
            http = api._request(
                "GET", "https://users.roblox.com/v1/users/authenticated",
                cookie="x")
        self.assertEqual(http.status, 0)
        self.assertIn("Singapore route unavailable", http.error)

    def test_settings_sanitize_sg_keys(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            store = AccountStore(root, SimpleCrypto())
            (root / "settings.json").write_text(json.dumps({
                "sg_route_enabled": True,
                "sg_proxy_url": "http://host:99999",
            }), encoding="utf-8")
            settings = store.load_settings()
            self.assertFalse(settings["sg_route_enabled"])
            self.assertEqual(settings["sg_proxy_url"], "")
            (root / "settings.json").write_text(json.dumps({
                "sg_route_enabled": True,
                "sg_proxy_url": "socks5://u:p@sg.example.com:1080",
            }), encoding="utf-8")
            settings = store.load_settings()
            self.assertTrue(settings["sg_route_enabled"])
            self.assertEqual(settings["sg_proxy_url"],
                             "socks5://u:p@sg.example.com:1080")


class BrowserRouteEnvTests(unittest.TestCase):
    def test_helper_gets_proxy_via_env_never_argv(self):
        class FakeCrypto:
            def encrypt(self, plaintext):
                return "dpapi:fake-" + plaintext

            def decrypt(self, stored):
                return stored[len("dpapi:fake-"):]

        with tempfile.TemporaryDirectory() as temp:
            manager = BrowserLoginManager(Path(temp), FakeCrypto(), timeout_seconds=30)
            manager.set_proxy_url("http://user:topsecret@127.0.0.1:3128")
            process = mock.Mock()
            process.poll.return_value = None
            with mock.patch("ram_app.browser_login.subprocess.Popen",
                            return_value=process) as popen:
                manager.start()
            command = popen.call_args.args[0]
            self.assertNotIn("topsecret", " ".join(command))
            env = popen.call_args.kwargs["env"]
            self.assertEqual(env[ROUTE_ENV_VAR],
                             "http://user:topsecret@127.0.0.1:3128")
            manager.cancel()


class WarmTunnelTests(unittest.TestCase):
    def test_warm_fill_pop_leftover_and_ttl(self):
        # v1.3.7: tunnel pre-warm — fill phải tạo đủ số tunnel cho từng
        # target, pop phải giữ nguyên leftover bytes, và tunnel quá hạn
        # (45s) phải bị bỏ thay vì đưa cho client một đường chết.
        import ram_app.network_route as nr

        bridge = nr.LocalBridgeProxy("http://127.0.0.1:1")
        partners = []
        opened = []

        def fake_open(host, port, record_failures=True):
            left, right = socket.socketpair()
            partners.append(right)
            opened.append((host, port))
            return left, b"left-" + host.encode()

        bridge._open_with_failover = fake_open
        bridge.WARM_TARGETS = (
            ("www.roblox.com", 443, 2), ("auth.roblox.com", 443, 1))
        try:
            bridge._warm_fill()
            self.assertEqual(len(opened), 3)
            sock, leftover = bridge._pop_warm("www.roblox.com", 443)
            self.assertEqual(leftover, b"left-www.roblox.com")
            sock.close()
            with bridge._warm_lock:
                entries = bridge._warm[("www.roblox.com", 443)]
                created, aged_sock, aged_leftover = entries[0]
                entries[0] = (created - 1000.0, aged_sock, aged_leftover)
            self.assertIsNone(bridge._pop_warm("www.roblox.com", 443))
            self.assertIsNotNone(bridge._pop_warm("auth.roblox.com", 443)[0])
        finally:
            bridge._clear_warm()
            for partner in partners:
                partner.close()

    def test_pop_warm_discards_dead_and_desync_sockets(self):
        # v1.3.8 (ảnh người dùng: ERR_CONNECTION_CLOSED ở 0.2s): tunnel ấm bị
        # proxy public cắt idle (EOF) hoặc lệch giao thức (dữ liệu lạ trước
        # ClientHello) phải bị bỏ, tunnel im lặng khoẻ mới được dùng.
        import ram_app.network_route as nr

        bridge = nr.LocalBridgeProxy("http://127.0.0.1:1")
        now = time.monotonic()
        dead_left, dead_right = socket.socketpair()
        dead_right.close()
        junk_left, junk_right = socket.socketpair()
        junk_right.sendall(b"garbage")
        ok_left, ok_right = socket.socketpair()
        bridge._warm[("www.roblox.com", 443)] = [
            (now, ok_left, b""), (now, junk_left, b""), (now, dead_left, b"")]
        try:
            sock, _leftover = bridge._pop_warm("www.roblox.com", 443)
            self.assertIs(sock, ok_left)
        finally:
            for closable in (ok_left, junk_left, dead_left, ok_right, junk_right):
                try:
                    closable.close()
                except OSError:
                    pass

    def test_warm_open_failures_skip_failure_streak(self):
        # Làm ấm hỏng (upstream chết lúc khởi động) không được tính vào
        # bộ đếm hỏng liên tiếp khiến UI dò lại pool vô ích; đường client
        # thật hỏng vẫn phải đếm.
        import ram_app.network_route as nr

        probe = socket.socket()
        probe.bind(("127.0.0.1", 0))
        dead_port = probe.getsockname()[1]
        probe.close()
        bridge = nr.LocalBridgeProxy(f"http://127.0.0.1:{dead_port}")
        with self.assertRaises(nr._UpstreamError):
            bridge._open_with_failover("www.roblox.com", 443, record_failures=False)
        self.assertEqual(bridge.failure_streak, 0)
        with self.assertRaises(nr._UpstreamError):
            bridge._open_with_failover("www.roblox.com", 443)
        self.assertEqual(bridge.failure_streak, 1)


class AutoDiscoveryTests(unittest.TestCase):
    def _patch_discovery(self, fetch_texts, alive_all=True, countries=None,
                         measure=None, route_result=None):
        import ram_app.network_route as nr

        def fake_fetch(url, timeout=12.0):
            for marker, text in fetch_texts:
                if marker in url:
                    return text
            return ""

        def fake_alive(candidates, deadline, workers=48):
            return list(candidates) if alive_all else []

        def fake_geo(ips, timeout=12.0):
            if countries is None:
                return {ip: "SG" for ip in ips}
            return countries

        patches = [
            mock.patch.object(nr, "_fetch_proxy_list", fake_fetch),
            mock.patch.object(nr, "_filter_alive", fake_alive),
            mock.patch.object(nr, "_geolocate_country_codes", fake_geo),
        ]
        if measure is not None:
            patches.append(mock.patch.object(nr, "_measure_roblox_get", measure))
        if route_result is not None:
            patches.append(mock.patch.object(
                nr, "test_proxy_route", return_value=route_result))
        return patches

    def test_verify_finalists_respect_deadline(self):
        # Một finalist treo quá hạn: giai đoạn verifying phải cắt đúng
        # deadline thay vì chờ hết timeout từng lớp (spinner quay mãi).
        import ram_app.network_route as nr

        def _slow(item):
            time.sleep(3.0)

        finalists = [(0.1, 0, parse_proxy_url("socks5://127.0.0.1:1080"))]
        started = time.monotonic()
        with mock.patch.object(nr, "_verify_sg_finalist", side_effect=_slow):
            result = nr._verify_sg_finalists(
                finalists, deadline=time.monotonic() + 0.3)
        self.assertEqual(result, [])
        self.assertLess(time.monotonic() - started, 2.5)

    def test_discovery_picks_fastest_singapore_candidate(self):
        import ram_app.network_route as nr
        from ram_app.network_route import RouteTestResult

        def measure(parsed, timeout=8.0, path="/"):
            # Unique fastest so the winner never depends on thread timing.
            return 0.05 if (parsed.is_socks and parsed.port == 18080) else 0.30

        route_result = RouteTestResult(
            ok=True, exit_ip="203.0.113.1", country_code="SG",
            country="Singapore", roblox_status=200, latency_ms=51,
            message="Singapore route OK")
        patches = self._patch_discovery(
            [("socks5.txt", "203.0.113.1:18080\n203.0.113.2:18081\n"),
             ("http.txt", "203.0.113.1:18080\n198.51.100.9:8080\n")],
            measure=measure, route_result=route_result)
        progress = []
        with patches[0], patches[1], patches[2], patches[3], patches[4]:
            discovered = nr.discover_singapore_proxy(
                progress=lambda stage, count: progress.append((stage, count)))
        self.assertEqual(discovered.url, "socks5://203.0.113.1:18080")
        self.assertEqual(discovered.latency_ms, 50)
        self.assertEqual(discovered.country_code, "SG")
        self.assertTrue(any(stage == "measuring" and count == 4
                            for stage, count in progress))
        self.assertTrue(any(stage == "verifying" for stage, _count in progress))

    def test_discovery_without_singapore_exit_fails_safely(self):
        import ram_app.network_route as nr

        patches = self._patch_discovery(
            [("socks5.txt", "198.51.100.9:1080\n")],
            countries={"198.51.100.9": "US"})
        with patches[0], patches[1], patches[2], \
                self.assertRaises(Exception) as caught:
            nr.discover_singapore_proxy()
        self.assertIn("No Singapore exit", str(caught.exception))

    def test_discovery_without_lists_fails_safely(self):
        import ram_app.network_route as nr

        patches = self._patch_discovery([("socks5.txt", "")])
        with patches[0], patches[1], patches[2], \
                self.assertRaises(Exception) as caught:
            nr.discover_singapore_proxy()
        self.assertIn("proxy list", str(caught.exception))

    def test_discovery_reports_partial_winner_early(self):
        # v1.3.6: ngay khi đợt đầu có proxy đã verify, on_partial phải được
        # gọi (để UI mở bridge/cửa sổ sớm) thay vì chờ pool đủ 5 hay hết hạn.
        import ram_app.network_route as nr
        from ram_app.network_route import RouteTestResult

        def measure(parsed, timeout=8.0, path="/"):
            return 0.05 if parsed.port == 18080 else 0.30

        route_result = RouteTestResult(
            ok=True, exit_ip="203.0.113.1", country_code="SG",
            country="Singapore", roblox_status=200, latency_ms=51,
            message="Singapore route OK")
        patches = self._patch_discovery(
            [("socks5.txt", "203.0.113.1:18080\n203.0.113.2:18081\n")],
            measure=measure, route_result=route_result)
        partials = []
        with patches[0], patches[1], patches[2], patches[3], patches[4]:
            discovered = nr.discover_singapore_proxy(
                on_partial=lambda pool: partials.append(
                    tuple(entry.url for entry in pool)))
        self.assertEqual(discovered.url, "socks5://203.0.113.1:18080")
        self.assertTrue(partials, "on_partial never fired")
        self.assertEqual(partials[-1][0], discovered.url)
        self.assertGreaterEqual(len(partials[-1]), 1)

    def test_discovery_survives_geolocation_outage(self):
        # ip-api sập/rate-limit (countries rỗng) không được bỏ cả đợt:
        # đo trực tiếp mẫu ứng viên; vòng verify vẫn ép exit phải là SG.
        import ram_app.network_route as nr
        from ram_app.network_route import RouteTestResult

        def measure(parsed, timeout=8.0, path="/"):
            return 0.05 if parsed.port == 18080 else 0.30

        route_result = RouteTestResult(
            ok=True, exit_ip="203.0.113.1", country_code="SG",
            country="Singapore", roblox_status=200, latency_ms=51,
            message="Singapore route OK")
        patches = self._patch_discovery(
            [("socks5.txt", "203.0.113.1:18080\n203.0.113.2:18081\n")],
            countries={}, measure=measure, route_result=route_result)
        with patches[0], patches[1], patches[2], patches[3], patches[4]:
            discovered = nr.discover_singapore_proxy()
        self.assertEqual(discovered.url, "socks5://203.0.113.1:18080")

    def test_discovery_measures_extras_when_sg_scarce(self):
        # v1.3.8: geo chỉ gắn SG cho 1 con trong đợt (ảnh người dùng: 2-3 SG
        # candidates) -> mẫu đo được lấp đầy bằng ứng viên sống còn lại thay
        # vì chỉ đo đúng số ít đó; vòng verify vẫn ép exit phải là SG.
        import ram_app.network_route as nr
        from ram_app.network_route import RouteTestResult

        def measure(parsed, timeout=8.0, path="/"):
            return 0.05 if parsed.port == 18082 else 0.30

        route_result = RouteTestResult(
            ok=True, exit_ip="203.0.113.1", country_code="SG",
            country="Singapore", roblox_status=200, latency_ms=51,
            message="Singapore route OK")
        patches = self._patch_discovery(
            [("socks5.txt",
              "203.0.113.1:18080\n203.0.113.2:18081\n203.0.113.3:18082\n")],
            countries={"203.0.113.1": "SG", "203.0.113.2": "US",
                       "203.0.113.3": "US"},
            measure=measure, route_result=route_result)
        progress = []
        with patches[0], patches[1], patches[2], patches[3], patches[4]:
            discovered = nr.discover_singapore_proxy(
                progress=lambda stage, count: progress.append((stage, count)))
        self.assertTrue(any(stage == "measuring" and count == 3
                            for stage, count in progress))
        self.assertEqual(discovered.url, "socks5://203.0.113.3:18082")

    def test_discovery_ranks_by_real_get_and_keeps_pool(self):
        import contextlib

        import ram_app.network_route as nr
        from ram_app.network_route import RouteTestResult

        def measure(parsed, timeout=8.0, path="/"):
            # 18080 is listed first, but its real GET is the slower one.
            return 0.05 if parsed.port == 18081 else 0.30

        def fake_route(url, timeout=10.0):
            return RouteTestResult(
                ok=True, exit_ip="203.0.113.1", country_code="SG",
                country="Singapore", roblox_status=200, latency_ms=100,
                message="ok")

        patches = self._patch_discovery(
            [("socks5.txt", "203.0.113.1:18080\n203.0.113.2:18081\n")],
            measure=measure)
        patches.append(mock.patch.object(nr, "test_proxy_route",
                                        side_effect=fake_route))
        with contextlib.ExitStack() as stack:
            for patch in patches:
                stack.enter_context(patch)
            discovered = nr.discover_singapore_proxy()
        self.assertEqual(discovered.url, "socks5://203.0.113.2:18081")
        self.assertEqual([entry.url for entry in discovered.pool],
                         ["socks5://203.0.113.1:18080"])

    def test_discovery_accepts_slow_but_working_proxy(self):
        import ram_app.network_route as nr
        from ram_app.network_route import RouteTestResult

        def measure(parsed, timeout=8.0, path="/"):
            return 9.0

        route_result = RouteTestResult(
            ok=True, exit_ip="203.0.113.1", country_code="SG",
            country="Singapore", roblox_status=200, latency_ms=9000,
            message="slow but works")
        patches = self._patch_discovery(
            [("socks5.txt", "203.0.113.1:18080\n")],
            measure=measure, route_result=route_result)
        with patches[0], patches[1], patches[2], patches[3], patches[4]:
            discovered = nr.discover_singapore_proxy()
        # No hard latency ceiling: the only working candidate still wins.
        self.assertEqual(discovered.url, "socks5://203.0.113.1:18080")
        self.assertEqual(discovered.latency_ms, 9000)

    def test_read_http_head_parses_status_and_headers(self):
        import io

        import ram_app.network_route as nr

        raw = io.BytesIO(
            b"HTTP/1.1 200 OK\r\nContent-Length: 5\r\nX-Test: yes\r\n\r\nhello")
        status, headers = nr._read_http_head(raw)
        self.assertEqual(status, 200)
        self.assertEqual(headers["content-length"], "5")
        self.assertEqual(headers["x-test"], "yes")

    def test_burst_check_reports_average_latency(self):
        import ram_app.network_route as nr
        parsed = nr.parse_proxy_url("socks5://127.0.0.1:1080")
        values = iter([0.1, 0.2, None, 0.3, None, 0.4])
        with mock.patch.object(
                nr, "_measure_roblox_get",
                side_effect=lambda *args, **kwargs: next(values)):
            successes, avg_ms, jitter_ms = nr._burst_check(parsed)
        self.assertEqual(successes, 4)
        self.assertEqual(avg_ms, 250)
        # Deviations from the 250 ms mean are 150/50/50/150 -> MAD 100 ms.
        self.assertEqual(jitter_ms, 100)

    def test_ui_hands_helper_the_pool_bridge_loopback_url(self):
        # Regression guard: the WebView2 helper must be given the UI pool
        # bridge loopback URL, never the winning upstream URL (that made
        # the helper build a single-upstream bridge with no failover).
        from pathlib import Path

        ui_source = (Path(__file__).resolve().parent.parent
                     / "ram_app" / "ui.py").read_text(encoding="utf-8")
        self.assertIn("self.browser.set_proxy_url(bridge.local_url)",
                      ui_source)
        self.assertIn("bridge.local_url if bridge is not None else proxy_url",
                      ui_source)
        self.assertIn("self.browser.set_proxy_url(_startup_bridge.local_url)",
                      ui_source)
        self.assertNotIn("self.browser.set_proxy_url(proxy_url)", ui_source)

    def test_validate_cached_pool_ranks_by_burst_smoothness(self):
        import ram_app.network_route as nr

        def entry(url, latency):
            return nr.DiscoveredProxy(
                url=url, latency_ms=latency, exit_ip="203.0.113.1",
                country_code="SG", checked_at=1.0)

        jittery = entry("socks5://203.0.113.1:18080", 250)
        steady = entry("socks5://203.0.113.2:18081", 260)
        dead = entry("socks5://203.0.113.3:18082", 999)
        bursts = {jittery.url: (6, 250, 200), steady.url: (6, 260, 10),
                  dead.url: (0, 0, 0)}
        with mock.patch.object(
                nr, "_burst_check",
                side_effect=lambda parsed, **kw: bursts[parsed.url]):
            ranked = nr.validate_cached_pool([jittery, steady, dead],
                                             timeout=6.0)
        self.assertEqual([item.url for item in ranked],
                         [steady.url, jittery.url, dead.url])
        self.assertEqual(ranked[0].latency_ms, 260)

    def test_validate_cached_pool_fallback_single_get(self):
        import ram_app.network_route as nr

        def entry(url):
            return nr.DiscoveredProxy(
                url=url, latency_ms=111, exit_ip="203.0.113.1",
                country_code="SG", checked_at=1.0)

        first = entry("socks5://203.0.113.1:18080")
        second = entry("socks5://203.0.113.2:18081")

        def measure(parsed, timeout=8.0, path="/"):
            return 0.3 if parsed.host == "203.0.113.2" else None

        with mock.patch.object(nr, "_burst_check", return_value=(2, 300, 40)), \
                mock.patch.object(nr, "_measure_roblox_get", side_effect=measure):
            ranked = nr.validate_cached_pool([first, second], timeout=6.0)
        self.assertEqual([item.url for item in ranked], [second.url, first.url])
        self.assertEqual(ranked[0].latency_ms, 300)

    def test_validate_cached_pool_empty_when_nothing_reaches(self):
        import ram_app.network_route as nr

        entry = nr.DiscoveredProxy(
            url="socks5://203.0.113.1:18080", latency_ms=100,
            exit_ip="203.0.113.1", country_code="SG", checked_at=1.0)
        with mock.patch.object(nr, "_burst_check", return_value=(0, 0, 0)), \
                mock.patch.object(
                    nr, "_measure_roblox_get", return_value=None):
            self.assertEqual(nr.validate_cached_pool([entry], timeout=6.0), [])

    def test_finalist_ranking_prefers_smooth_burst(self):
        import ram_app.network_route as nr
        from ram_app.network_route import RouteTestResult

        steady = nr.parse_proxy_url("socks5://203.0.113.2:18081")
        jittery = nr.parse_proxy_url("socks5://203.0.113.1:18080")
        bursts = {jittery.host: (6, 250, 200), steady.host: (6, 260, 10)}
        route_result = RouteTestResult(
            ok=True, exit_ip="203.0.113.9", country_code="SG",
            country="Singapore", roblox_status=200, latency_ms=250,
            message="OK")

        def _rank(jittery_burst):
            bursts[jittery.host] = jittery_burst
            with mock.patch.object(
                    nr, "test_proxy_route", return_value=route_result), \
                    mock.patch.object(
                        nr, "_burst_check",
                        side_effect=lambda parsed, **kw: bursts[parsed.host]):
                first = nr._verify_sg_finalist((0.25, 0, jittery))
                second = nr._verify_sg_finalist((0.26, 1, steady))
            ranked = sorted([first, second], key=lambda item: item[:5])
            return ranked[0][-1].url

        # Same burst count: steady (260 + 10) beats jittery (250 + 200)
        # despite the slightly higher average burst latency.
        self.assertEqual(_rank((6, 250, 200)), steady.url)
        # Burst success count still dominates the smoothness score.
        self.assertEqual(_rank((5, 100, 0)), steady.url)

    def test_discovery_tops_up_pool_across_chunks(self):
        import contextlib

        import ram_app.network_route as nr
        from ram_app.network_route import RouteTestResult

        def measure(parsed, timeout=8.0, path="/"):
            return 0.05

        route_result = RouteTestResult(
            ok=True, exit_ip="203.0.113.1", country_code="SG",
            country="Singapore", roblox_status=200, latency_ms=51,
            message="OK")
        patches = self._patch_discovery(
            [("socks5.txt", "203.0.113.1:18080\n203.0.113.2:18081\n")],
            measure=measure, route_result=route_result)
        patches.append(mock.patch.object(nr, "_SG_DISCOVERY_CHUNK", 1))
        with contextlib.ExitStack() as stack:
            for patch in patches:
                stack.enter_context(patch)
            discovered = nr.discover_singapore_proxy()
        self.assertEqual(discovered.url, "socks5://203.0.113.1:18080")
        self.assertEqual([entry.url for entry in discovered.pool],
                         ["socks5://203.0.113.2:18081"])

    def test_discovery_falls_through_to_second_chunk(self):
        import contextlib

        import ram_app.network_route as nr
        from ram_app.network_route import RouteTestResult

        def measure(parsed, timeout=8.0, path="/"):
            return 0.05

        route_result = RouteTestResult(
            ok=True, exit_ip="203.0.113.2", country_code="SG",
            country="Singapore", roblox_status=200, latency_ms=51,
            message="Singapore route OK")
        patches = self._patch_discovery(
            [("socks5.txt", "203.0.113.1:18080\n203.0.113.2:18081\n")],
            countries={"203.0.113.1": "US", "203.0.113.2": "SG"},
            measure=measure, route_result=route_result)
        patches.append(mock.patch.object(nr, "_SG_DISCOVERY_CHUNK", 1))
        with contextlib.ExitStack() as stack:
            for patch in patches:
                stack.enter_context(patch)
            discovered = nr.discover_singapore_proxy()
        self.assertEqual(discovered.url, "socks5://203.0.113.2:18081")

    def test_proxy_reaches_roblox_uses_real_get_measure(self):
        import ram_app.network_route as nr

        with mock.patch.object(nr, "_measure_roblox_get", return_value=0.25):
            self.assertEqual(
                nr.proxy_reaches_roblox("socks5://203.0.113.1:1080"),
                (True, 250))
        with mock.patch.object(nr, "_measure_roblox_get", return_value=None):
            self.assertEqual(
                nr.proxy_reaches_roblox("socks5://203.0.113.1:1080"),
                (False, 0))

    def test_first_reachable_proxy_races_the_pool(self):
        import time

        import ram_app.network_route as nr

        slow_url = "socks5://203.0.113.1:18080"
        fast_url = "socks5://203.0.113.2:18081"

        def fake_reach(url, timeout=6.0):
            if url == slow_url:
                time.sleep(0.4)
                return True, 400
            time.sleep(0.02)
            return True, 20

        with mock.patch.object(nr, "proxy_reaches_roblox", side_effect=fake_reach):
            started = time.monotonic()
            hit = nr.first_reachable_proxy([slow_url, fast_url], timeout=6.0)
            elapsed = time.monotonic() - started
        self.assertEqual(hit, (fast_url, 20))
        self.assertLess(elapsed, 0.35)

    def test_candidate_parsing_dedupes_and_skips_credentials(self):
        from ram_app.network_route import _parse_proxy_candidates

        text = ("203.0.113.1:1080\n203.0.113.1:1080\n"
                "http://203.0.113.2:8080\nuser:pass@203.0.113.3:1080\n"
                "# comment\nnot a proxy\n")
        candidates = _parse_proxy_candidates(text, "socks5")
        self.assertEqual(
            [(c.scheme, c.port) for c in candidates],
            [("socks5", 1080), ("http", 8080)])


class SgCacheTests(unittest.TestCase):
    def test_cache_round_trip_and_freshness(self):
        from ram_app.network_route import (
            DiscoveredProxy,
            load_sg_cache,
            save_sg_cache,
            sg_cache_is_fresh,
            sg_cache_needs_refresh,
        )

        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "sg-route-cache.json"
            self.assertIsNone(load_sg_cache(path))
            discovered = DiscoveredProxy(
                url="socks5://203.0.113.1:1080", latency_ms=42,
                exit_ip="203.0.113.1", country_code="SG", checked_at=1000.0)
            save_sg_cache(path, discovered)
            loaded = load_sg_cache(path)
            self.assertEqual(loaded["url"], "socks5://203.0.113.1:1080")
            self.assertEqual(loaded["latency_ms"], 42)
            self.assertTrue(sg_cache_is_fresh(loaded, now=1000.0 + 60))
            self.assertFalse(sg_cache_needs_refresh(loaded, now=1000.0 + 60))
            self.assertFalse(sg_cache_is_fresh(loaded, now=1000.0 + 31 * 60))
            self.assertTrue(sg_cache_needs_refresh(loaded, now=1000.0 + 46 * 60))
            path.write_text("{ not json", encoding="utf-8")
            self.assertIsNone(load_sg_cache(path))


    def test_pool_round_trip_and_legacy_format(self):
        from ram_app.network_route import (
            DiscoveredProxy,
            load_sg_cache,
            save_sg_pool,
            sg_cache_pool,
        )

        winner = DiscoveredProxy(
            url="socks5://203.0.113.1:1080", latency_ms=42,
            exit_ip="203.0.113.1", country_code="SG", checked_at=1000.0)
        extra = DiscoveredProxy(
            url="http://203.0.113.2:8080", latency_ms=90,
            exit_ip="203.0.113.2", country_code="SG", checked_at=1000.0)
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "sg-route-cache.json"
            save_sg_pool(path, [winner, extra])
            loaded = load_sg_cache(path)
            self.assertEqual(loaded["url"], winner.url)
            self.assertEqual(
                [entry.url for entry in sg_cache_pool(loaded)],
                [winner.url, extra.url])
            # Legacy cache written before pools existed still loads as [winner].
            path.write_text(json.dumps({
                "url": winner.url, "latency_ms": 42,
                "exit_ip": winner.exit_ip, "country_code": "SG",
                "checked_at": 1000.0,
            }), encoding="utf-8")
            legacy = load_sg_cache(path)
            self.assertEqual(
                [entry.url for entry in sg_cache_pool(legacy)], [winner.url])


class SgModeSettingsTests(unittest.TestCase):
    def test_auto_mode_stays_enabled_without_stored_url(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            store = AccountStore(root, SimpleCrypto())
            (root / "settings.json").write_text(json.dumps({
                "sg_route_enabled": True,
                "sg_route_mode": "auto",
                "sg_proxy_url": "",
            }), encoding="utf-8")
            settings = store.load_settings()
            self.assertTrue(settings["sg_route_enabled"])
            self.assertEqual(settings["sg_route_mode"], "auto")

    def test_invalid_mode_falls_back_to_custom_and_disables_without_url(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            store = AccountStore(root, SimpleCrypto())
            (root / "settings.json").write_text(json.dumps({
                "sg_route_enabled": True,
                "sg_route_mode": "carrier-pigeon",
                "sg_proxy_url": "",
            }), encoding="utf-8")
            settings = store.load_settings()
            self.assertEqual(settings["sg_route_mode"], "custom")
            self.assertFalse(settings["sg_route_enabled"])


if __name__ == "__main__":
    unittest.main()
