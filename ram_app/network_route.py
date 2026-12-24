"""Đường mạng Singapore qua proxy do người dùng tự cung cấp ("SG route").

RAM không sở hữu máy chủ Singapore và không tự sinh IP Singapore. Khi người
dùng bật route và nhập một proxy HTTP/HTTPS/SOCKS5 đặt tại Singapore của
riêng họ, RAM mở một bridge proxy HTTP thuần cục bộ (127.0.0.1, cổng ngẫu
nhiên) và chuyển mọi CONNECT/absolute-form request tới upstream đó. Cả
WebView2 login (xem web_login_helper.py) lẫn RobloxAPI đều đi qua bridge này,
nên cookies/đăng nhập dùng đúng đường ra Singapore như nhau.

Proxy password không bao giờ nằm trên dòng lệnh của helper (chỉ qua biến môi
trường RAM_SG_PROXY_URL cho process con cùng user) và không xuất hiện trong
log/message (redact_proxy_url). Bridge chỉ nghe loopback; upstream được nối
thẳng (HTTP/SOCKS5) hoặc qua TLS (HTTPS upstream).
"""
from __future__ import annotations

import base64
import json
import socket
import ssl
import threading
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Self

ROUTE_ENV_VAR = "RAM_SG_PROXY_URL"
_PROXY_SCHEMES = {"http": 80, "https": 443, "socks5": 1080, "socks5h": 1080}
_MAX_HEADER_BYTES = 65536
_HANDSHAKE_TIMEOUT = 15.0
_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"
)


class ProxyConfigError(ValueError):
    """Proxy URL không hợp lệ; message an toàn để hiển thị (không chứa password)."""


@dataclass(frozen=True)
class ParsedProxy:
    scheme: str
    host: str
    port: int
    username: str = ""
    password: str = ""

    @property
    def is_socks(self) -> bool:
        return self.scheme.startswith("socks")

    @property
    def url(self) -> str:
        return _build_proxy_url(self)

    @property
    def redacted(self) -> str:
        return _build_proxy_url(self, mask_password=True)


def _build_proxy_url(parsed: ParsedProxy, mask_password: bool = False) -> str:
    host = parsed.host
    if ":" in host and not host.startswith("["):
        host = f"[{host}]"
    userinfo = ""
    if parsed.username:
        userinfo = urllib.parse.quote(parsed.username, safe="")
        if parsed.password:
            secret = "***" if mask_password else urllib.parse.quote(parsed.password, safe="")
            userinfo += f":{secret}"
        userinfo += "@"
    return f"{parsed.scheme}://{userinfo}{host}:{parsed.port}"


def parse_proxy_url(value: object) -> ParsedProxy:
    """Parse/normalize một proxy URL người dùng nhập; raise ProxyConfigError nếu xấu."""
    text = str(value or "").strip()
    if not text:
        raise ProxyConfigError("Proxy URL is empty.")
    if any(ord(char) < 32 or ord(char) == 127 for char in text) or any(
            char.isspace() for char in text):
        raise ProxyConfigError("Proxy URL must not contain spaces or control characters.")
    if "://" not in text:
        # Người dùng thường dán dạng host:port; mặc định là HTTP proxy.
        text = f"http://{text}"
    try:
        parsed = urllib.parse.urlparse(text)
        scheme = parsed.scheme.lower()
        if scheme not in _PROXY_SCHEMES:
            raise ProxyConfigError(
                "Proxy scheme must be http, https, socks5 or socks5h.")
        host = (parsed.hostname or "").strip().rstrip(".")
        if not host:
            raise ProxyConfigError("Proxy host is missing.")
        host.encode("idna")
        port = parsed.port
    except ProxyConfigError:
        raise
    except (ValueError, UnicodeError) as exc:
        raise ProxyConfigError(f"Invalid proxy URL ({exc.__class__.__name__}).") from exc
    if port is None:
        port = _PROXY_SCHEMES[scheme]
    if not (1 <= port <= 65535):
        raise ProxyConfigError("Proxy port must be between 1 and 65535.")
    if parsed.path not in ("", "/") or parsed.query or parsed.fragment:
        raise ProxyConfigError("Proxy URL must not contain a path, query or fragment.")
    return ParsedProxy(
        scheme=scheme,
        host=host,
        port=port,
        username=urllib.parse.unquote(parsed.username or ""),
        password=urllib.parse.unquote(parsed.password or ""),
    )


def clean_proxy_url(value: object) -> str:
    """Trả URL đã chuẩn hoá, hoặc "" khi trống/sai (settings tải lên phải fail-safe)."""
    try:
        return parse_proxy_url(value).url
    except ProxyConfigError:
        return ""


def redact_proxy_url(value: object) -> str:
    try:
        return parse_proxy_url(value).redacted
    except ProxyConfigError:
        return "<invalid proxy>"


class _UpstreamError(OSError):
    pass


class _BufferedSocket:
    """Đọc socket theo nhu cầu, giữ lại phần dư sau header để relay không mất byte."""

    def __init__(self, sock: socket.socket):
        self.sock = sock
        self.buffer = bytearray()

    def read_until(self, marker: bytes = b"\r\n\r\n", limit: int = _MAX_HEADER_BYTES) -> bytes:
        while marker not in self.buffer:
            if len(self.buffer) > limit:
                raise _UpstreamError("Proxy response headers are too large.")
            chunk = self.sock.recv(16384)
            if not chunk:
                raise _UpstreamError("Connection closed while reading proxy headers.")
            self.buffer.extend(chunk)
        index = self.buffer.index(marker) + len(marker)
        head = bytes(self.buffer[:index])
        del self.buffer[:index]
        return head

    def read_exact(self, count: int) -> bytes:
        while len(self.buffer) < count:
            chunk = self.sock.recv(16384)
            if not chunk:
                raise _UpstreamError("Connection closed by the upstream proxy.")
            self.buffer.extend(chunk)
        data = bytes(self.buffer[:count])
        del self.buffer[:count]
        return data

    def take_buffered(self) -> bytes:
        data = bytes(self.buffer)
        self.buffer.clear()
        return data


def _authority(host: str, port: int) -> str:
    return f"[{host}]:{port}" if ":" in host else f"{host}:{port}"


def _basic_auth(parsed: ParsedProxy) -> str:
    token = base64.b64encode(
        f"{parsed.username}:{parsed.password}".encode()).decode("ascii")
    return f"Proxy-Authorization: Basic {token}\r\n"


def _open_http_tunnel(parsed: ParsedProxy, target_host: str, target_port: int):
    sock = socket.create_connection((parsed.host, parsed.port),
                                    timeout=_HANDSHAKE_TIMEOUT)
    sock.settimeout(_HANDSHAKE_TIMEOUT)
    try:
        if parsed.scheme == "https":
            context = ssl.create_default_context()
            sock = context.wrap_socket(sock, server_hostname=parsed.host)
        authority = _authority(target_host, target_port)
        request = (
            f"CONNECT {authority} HTTP/1.1\r\n"
            f"Host: {authority}\r\n"
            "Proxy-Connection: keep-alive\r\n"
        )
        if parsed.username:
            request += _basic_auth(parsed)
        request += "\r\n"
        sock.sendall(request.encode("utf-8", "ignore"))
        reader = _BufferedSocket(sock)
        head = reader.read_until()
        status_line = head.split(b"\r\n", 1)[0].decode("iso-8859-1", "ignore")
        parts = status_line.split()
        if len(parts) < 2 or parts[1] != "200":
            raise _UpstreamError(f"Upstream proxy refused CONNECT ({status_line[:80]}).")
        return sock, reader.take_buffered()
    except Exception:
        try:
            sock.close()
        except OSError:
            pass
        raise


def _open_socks5_tunnel(parsed: ParsedProxy, target_host: str, target_port: int):
    sock = socket.create_connection((parsed.host, parsed.port),
                                    timeout=_HANDSHAKE_TIMEOUT)
    sock.settimeout(_HANDSHAKE_TIMEOUT)
    try:
        methods = [0x00] + ([0x02] if parsed.username else [])
        sock.sendall(bytes([0x05, len(methods), *methods]))
        reader = _BufferedSocket(sock)
        greeting = reader.read_exact(2)
        if greeting[0] != 0x05 or greeting[1] == 0xFF:
            raise _UpstreamError("Upstream SOCKS5 proxy rejected authentication methods.")
        if greeting[1] == 0x02:
            user = parsed.username.encode("utf-8", "ignore")[:255]
            password = parsed.password.encode("utf-8", "ignore")[:255]
            # RFC 1929 subnegotiation: VER=0x01, then ULEN/UNAME/PLEN/PASSWD.
            sock.sendall(b"\x01" + bytes([len(user)]) + user
                         + bytes([len(password)]) + password)
            reply = reader.read_exact(2)
            if reply[1] != 0x00:
                raise _UpstreamError("Upstream SOCKS5 proxy rejected the credentials.")
        domain = target_host.encode("idna")[:255]
        sock.sendall(b"\x05\x01\x00\x03" + bytes([len(domain)]) + domain
                     + target_port.to_bytes(2, "big"))
        head = reader.read_exact(4)
        if head[1] != 0x00:
            raise _UpstreamError(f"Upstream SOCKS5 proxy refused CONNECT (code {head[1]}).")
        atyp = head[3]
        if atyp == 0x01:
            reader.read_exact(4)
        elif atyp == 0x03:
            length = reader.read_exact(1)[0]
            reader.read_exact(length)
        elif atyp == 0x04:
            reader.read_exact(16)
        else:
            raise _UpstreamError("Upstream SOCKS5 proxy returned an unknown address type.")
        reader.read_exact(2)
        return sock, reader.take_buffered()
    except Exception:
        try:
            sock.close()
        except OSError:
            pass
        raise


def _open_tunnel(parsed: ParsedProxy, target_host: str, target_port: int):
    if parsed.is_socks:
        return _open_socks5_tunnel(parsed, target_host, target_port)
    return _open_http_tunnel(parsed, target_host, target_port)


def _pump(source: socket.socket, destination: socket.socket, initial: bytes = b"") -> None:
    try:
        if initial:
            destination.sendall(initial)
        while True:
            data = source.recv(65536)
            if not data:
                break
            destination.sendall(data)
    except (OSError, ssl.SSLError):
        pass
    finally:
        try:
            destination.shutdown(socket.SHUT_WR)
        except OSError:
            pass


def _parse_authority(authority: str) -> tuple[str, int] | None:
    authority = authority.strip()
    if authority.startswith("["):
        end = authority.find("]")
        if end < 0:
            return None
        host = authority[1:end]
        rest = authority[end + 1:]
        if not rest.startswith(":"):
            return None
        port_text = rest[1:]
    else:
        host, separator, port_text = authority.rpartition(":")
        if not separator:
            return None
    try:
        port = int(port_text)
    except ValueError:
        return None
    if not host or not (1 <= port <= 65535):
        return None
    return host, port


class LocalBridgeProxy:
    """HTTP proxy thuần loopback ('CONNECT' + absolute-form) -> upstream Singapore."""

    def __init__(self, proxy_url: str):
        self.parsed = parse_proxy_url(proxy_url)
        self._server: socket.socket | None = None
        self._thread: threading.Thread | None = None
        self._stopped = threading.Event()

    @property
    def port(self) -> int:
        if self._server is None:
            raise RuntimeError("Bridge proxy is not running.")
        return self._server.getsockname()[1]

    @property
    def local_url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def start(self) -> LocalBridgeProxy:
        if self._server is not None:
            return self
        server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        server.bind(("127.0.0.1", 0))
        server.listen(128)
        server.settimeout(0.5)
        self._server = server
        self._stopped.clear()
        self._thread = threading.Thread(
            target=self._accept_loop, name="ram-sg-bridge", daemon=True)
        self._thread.start()
        return self

    def stop(self) -> None:
        self._stopped.set()
        if self._server is not None:
            try:
                self._server.close()
            except OSError:
                pass
            self._server = None

    def __enter__(self) -> Self:
        return self.start()

    def __exit__(self, *_exc) -> None:
        self.stop()

    def _accept_loop(self) -> None:
        while not self._stopped.is_set():
            try:
                client, _address = self._server.accept()
            except TimeoutError:
                continue
            except OSError:
                break
            threading.Thread(target=self._handle_client, args=(client,),
                             name="ram-sg-bridge-conn", daemon=True).start()

    def _handle_client(self, client: socket.socket) -> None:
        upstream = None
        try:
            client.settimeout(_HANDSHAKE_TIMEOUT)
            reader = _BufferedSocket(client)
            head = reader.read_until()
            leftover = reader.take_buffered()
            lines = head.decode("iso-8859-1", "ignore").split("\r\n")
            request_line = lines[0] if lines else ""
            parts = request_line.split()
            if len(parts) < 3:
                client.sendall(b"HTTP/1.1 400 Bad Request\r\nContent-Length: 0\r\n\r\n")
                return
            method = parts[0].upper()
            target = parts[1]
            version = parts[2]
            headers = lines[1:]
            if method == "CONNECT":
                authority = _parse_authority(target)
                if authority is None:
                    client.sendall(
                        b"HTTP/1.1 400 Bad Request\r\nContent-Length: 0\r\n\r\n")
                    return
                target_host, target_port = authority
                upstream, upstream_leftover = _open_tunnel(
                    self.parsed, target_host, target_port)
                client.sendall(b"HTTP/1.1 200 Connection Established\r\n\r\n")
                self._relay(client, upstream, leftover, upstream_leftover)
                return
            # Absolute-form (http:// qua proxy): mở tunnel tới origin rồi gửi lại
            # request dạng origin-form bên trong tunnel.
            parsed_target = urllib.parse.urlparse(target)
            if parsed_target.scheme not in ("http", "https") or not parsed_target.hostname:
                client.sendall(b"HTTP/1.1 400 Bad Request\r\nContent-Length: 0\r\n\r\n")
                return
            target_host = parsed_target.hostname
            target_port = parsed_target.port or (
                443 if parsed_target.scheme == "https" else 80)
            upstream, upstream_leftover = _open_tunnel(
                self.parsed, target_host, target_port)
            path = parsed_target.path or "/"
            if parsed_target.query:
                path += "?" + parsed_target.query
            forwarded = [f"{method} {path} {version}"]
            for header in headers:
                if not header:
                    continue
                name = header.split(":", 1)[0].strip().lower()
                if name in {"proxy-authorization", "proxy-connection"}:
                    continue
                forwarded.append(header)
            payload = ("\r\n".join(forwarded) + "\r\n\r\n").encode("utf-8", "ignore")
            upstream.sendall(payload)
            self._relay(client, upstream, leftover, upstream_leftover)
        except (OSError, ssl.SSLError, _UpstreamError):
            try:
                client.sendall(b"HTTP/1.1 502 Bad Gateway\r\nContent-Length: 0\r\n\r\n")
            except OSError:
                pass
        finally:
            for sock in (upstream, client):
                if sock is not None:
                    try:
                        sock.close()
                    except OSError:
                        pass

    @staticmethod
    def _relay(client: socket.socket, upstream: socket.socket,
               client_leftover: bytes, upstream_leftover: bytes) -> None:
        for sock in (client, upstream):
            try:
                sock.settimeout(None)
            except OSError:
                pass
        back = threading.Thread(target=_pump, args=(upstream, client, upstream_leftover),
                                name="ram-sg-bridge-back", daemon=True)
        back.start()
        _pump(client, upstream, client_leftover)
        back.join(timeout=30)


_bridge_lock = threading.Lock()
_bridge: LocalBridgeProxy | None = None
_bridge_key = ""


def ensure_bridge(proxy_url: str) -> LocalBridgeProxy:
    """Trả bridge đang chạy cho upstream này (đổi upstream thì khởi động lại)."""
    cleaned = clean_proxy_url(proxy_url)
    if not cleaned:
        raise ProxyConfigError("Singapore proxy URL is empty or invalid.")
    with _bridge_lock:
        global _bridge, _bridge_key
        if _bridge is not None and _bridge_key == cleaned and _bridge._server is not None:
            return _bridge
        if _bridge is not None:
            _bridge.stop()
        _bridge = LocalBridgeProxy(cleaned).start()
        _bridge_key = cleaned
        return _bridge


def stop_route_bridge() -> None:
    global _bridge, _bridge_key
    with _bridge_lock:
        if _bridge is not None:
            _bridge.stop()
        _bridge = None
        _bridge_key = ""


@dataclass(frozen=True)
class RouteTestResult:
    ok: bool
    exit_ip: str = ""
    country_code: str = ""
    country: str = ""
    roblox_status: int = 0
    message: str = ""


def _fetch_exit_info(opener, timeout: float) -> tuple[str, str, str]:
    attempts = (
        ("https://ipwho.is/", lambda data: (
            str(data.get("ip", "")), str(data.get("country_code", "")).upper(),
            str(data.get("country", "")))),
        ("http://ip-api.com/json/?fields=status,message,country,countryCode,query",
         lambda data: (
             str(data.get("query", "")), str(data.get("countryCode", "")).upper(),
             str(data.get("country", "")))),
    )
    last_error: Exception | None = None
    for url, extract in attempts:
        try:
            request = urllib.request.Request(
                url, headers={"User-Agent": _USER_AGENT, "Accept": "application/json"})
            with opener.open(request, timeout=timeout) as response:
                data = json.loads(response.read(65537).decode("utf-8", "ignore"))
            if isinstance(data, dict):
                exit_ip, country_code, country = extract(data)
                if exit_ip:
                    return exit_ip, country_code, country
        except Exception as exc:  # noqa: BLE001 - thử endpoint dự phòng kế tiếp
            last_error = exc
    raise OSError(f"exit-IP lookup failed ({last_error.__class__.__name__ if last_error else 'empty'})")


def test_proxy_route(proxy_url: str, timeout: float = 15.0,
                     roblox_url: str = "https://www.roblox.com/",
                     _exit_fetcher=_fetch_exit_info) -> RouteTestResult:
    """Kiểm tra upstream: ra IP nước nào + có nối tới roblox.com được không.

    Mọi HTTP response từ roblox.com (kể cả 403/429 của Cloudflare) đều tính là
    "tới được"; chỉ lỗi transport mới tính là không tới được. Không chứa password
    trong message.
    """
    parsed = parse_proxy_url(proxy_url)
    bridge = LocalBridgeProxy(parsed.url).start()
    exit_ip = country_code = country = ""
    roblox_status = 0
    notes: list[str] = []
    try:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler(
            {"http": bridge.local_url, "https": bridge.local_url}))
        try:
            exit_ip, country_code, country = _exit_fetcher(opener, timeout)
        except OSError as exc:
            notes.append(str(exc))
        try:
            request = urllib.request.Request(
                roblox_url,
                headers={"User-Agent": _USER_AGENT, "Accept": "text/html"})
            with opener.open(request, timeout=timeout) as response:
                roblox_status = int(getattr(response, "status", 0) or 0)
                response.read(1024)
        except urllib.error.HTTPError as exc:
            roblox_status = int(exc.code)
        except Exception as exc:  # noqa: BLE001 - transport failure là kết quả kiểm tra
            notes.append(f"roblox.com transport failed ({exc.__class__.__name__})")
    finally:
        bridge.stop()
    if country_code and country:
        where = f"{country} ({country_code})"
    elif country_code:
        where = country_code
    else:
        where = "unknown country"
    if exit_ip:
        notes.append(f"exit IP {exit_ip} via {where}")
    if roblox_status:
        notes.append(f"roblox.com answered HTTP {roblox_status}")
    is_sg = country_code.upper() == "SG"
    ok = bool(exit_ip) and roblox_status != 0
    if ok and is_sg:
        message = (
            f"Singapore route OK: exit {exit_ip} ({where}); "
            f"roblox.com HTTP {roblox_status}.")
    elif ok:
        message = (
            f"Proxy works but exit is {where} ({exit_ip}), not Singapore; "
            f"roblox.com HTTP {roblox_status}.")
    else:
        message = (
            f"Singapore route failed for {parsed.redacted}: "
            + ("; ".join(notes) or "no response"))
    return RouteTestResult(
        ok=ok, exit_ip=exit_ip, country_code=country_code, country=country,
        roblox_status=roblox_status, message=message)


def bridge_self_check() -> tuple[bool, str]:
    """Probe khởi động bridge loopback (không nối upstream nào)."""
    try:
        bridge = LocalBridgeProxy("socks5://127.0.0.1:9").start()
        try:
            if not bridge.local_url.startswith("http://127.0.0.1:"):
                return False, "bridge bound to an unexpected address"
        finally:
            bridge.stop()
        return True, "local SG bridge OK"
    except Exception as exc:  # noqa: BLE001 - self-check boundary
        return False, f"local SG bridge failed ({exc.__class__.__name__})"
