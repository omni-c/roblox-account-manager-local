"""Đường mạng Singapore ("SG route"): proxy của người dùng hoặc tự dò tìm.

RAM không sở hữu máy chủ Singapore. Ở chế độ "custom", người dùng nhập một
proxy HTTP/HTTPS/SOCKS5 tại Singapore của riêng họ. Ở chế độ "auto", RAM tự
tải danh sách proxy public, lọc các đầu ra thật sự ở Singapore (đối chiếu
geolocation), đo tải thật tới roblox.com (CONNECT + TLS + GET) và chọn đường
nhanh nhất còn sống; kết quả được cache kèm pool dự phòng đã xác minh, đua
validate khi khởi động, kiểm tra lại định kỳ và tự đổi khi chết ("luôn cập
nhật"). Cả hai chế độ dùng chung một bridge proxy HTTP thuần cục bộ
(127.0.0.1, cổng ngẫu nhiên): WebView2 login (xem web_login_helper.py) và
RobloxAPI đều đi qua bridge, nên cookies/đăng nhập dùng đúng đường ra
Singapore như nhau.

Tính năng này chỉ dành cho người dùng ở Việt Nam bị chặn IP/trang
roblox.com; nó không đổi vùng/tuổi tài khoản và game client vẫn nối
trực tiếp. Proxy password không bao giờ nằm trên dòng lệnh của helper
(chỉ qua biến môi trường RAM_SG_PROXY_URL cho process con cùng user) và
không xuất hiện trong log/message (redact_proxy_url). Bridge chỉ nghe
loopback; upstream được nối thẳng (HTTP/SOCKS5) hoặc qua TLS (HTTPS).
"""
from __future__ import annotations

import base64
import json
import socket
import ssl
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from pathlib import Path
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
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    except OSError:
        pass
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
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    except OSError:
        pass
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
            try:
                client.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            except OSError:
                pass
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
    latency_ms: int = 0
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
    latency_ms = 0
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
            started = time.monotonic()
            with opener.open(request, timeout=timeout) as response:
                roblox_status = int(getattr(response, "status", 0) or 0)
                response.read(1024)
            latency_ms = int((time.monotonic() - started) * 1000)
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
        roblox_status=roblox_status, latency_ms=latency_ms, message=message)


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


# ---------------------------------------------------------------------------
# Tự dò tìm proxy Singapore còn sống + nhanh nhất ("auto" mode, luôn cập nhật)
# ---------------------------------------------------------------------------

# Danh sách proxy public dạng text (một "ip:port" mỗi dòng), tải trực tiếp
# lúc chạy. Không phụ thuộc vào một nguồn duy nhất: hỏng một nguồn vẫn còn
# nguồn khác. Mọi ứng viên đều phải qua các vòng lọc sống/geolocation/đo
# độ trễ-tới-roblox bên dưới trước khi được dùng.
PROXY_LIST_URLS = (
    "https://raw.githubusercontent.com/monosans/proxy-list/main/proxies/socks5.txt",
    "https://raw.githubusercontent.com/monosans/proxy-list/main/proxies/http.txt",
    "https://raw.githubusercontent.com/TheSpeedX/SOCKS-List/master/socks5.txt",
    "https://raw.githubusercontent.com/proxifly/free-proxy-list/main/proxies/protocols/socks5/data.txt",
    "https://raw.githubusercontent.com/proxifly/free-proxy-list/main/proxies/protocols/http/data.txt",
)
_SG_CACHE_MAX_AGE_SECONDS = 30 * 60
_SG_REFRESH_AGE_SECONDS = 45 * 60
# Discovery v2: quét theo đợt, dừng ở đợt đầu tiên có người thắng; mỗi đợt đo
# tải thật cho tối đa _SG_MEASURE_MAX ứng viên SG rồi xác minh song song
# _SG_VERIFY_MAX ứng viên nhanh nhất. Giới hạn GET của người thắng được áp
# dụng trên kết quả test_proxy_route (latency_ms) để loại proxy "sống nửa vời".
_SG_CANDIDATE_CAP = 1200
_SG_DISCOVERY_CHUNK = 240
_SG_MEASURE_MAX = 20
_SG_VERIFY_MAX = 4
_SG_GET_ACCEPT_MS = 6000
_SG_FETCH_TIMEOUT = 8.0
_SG_MEASURE_TIMEOUT = 6.0
_SG_VERIFY_TIMEOUT = 8.0


@dataclass(frozen=True)
class DiscoveredProxy:
    url: str
    latency_ms: int = 0
    exit_ip: str = ""
    country_code: str = "SG"
    checked_at: float = 0.0
    # Các proxy dự phòng cũng đã xác minh trong cùng lượt dò (nhanh thứ nhì...).
    pool: tuple[DiscoveredProxy, ...] = ()


def _fetch_proxy_list(url: str, timeout: float = 12.0) -> str:
    request = urllib.request.Request(
        url, headers={"User-Agent": _USER_AGENT, "Accept": "text/plain"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return response.read(3_000_001).decode("utf-8", "ignore")


def _parse_proxy_candidates(text: str, scheme: str, cap: int = 4000) -> list[ParsedProxy]:
    candidates: list[ParsedProxy] = []
    seen: set[tuple[str, str, int]] = set()
    for line in text.splitlines():
        entry = line.strip()
        if not entry or entry.startswith("#"):
            continue
        if "://" not in entry:
            entry = f"{scheme}://{entry}"
        try:
            candidate = parse_proxy_url(entry)
        except ProxyConfigError:
            continue
        # List public không có thông tin đăng nhập; bỏ qua ứng viên lạ.
        if candidate.username or candidate.password:
            continue
        key = (candidate.scheme, candidate.host, candidate.port)
        if key in seen:
            continue
        seen.add(key)
        candidates.append(candidate)
        if len(candidates) >= cap:
            break
    return candidates


def _tcp_alive(candidate: ParsedProxy, timeout: float = 1.2) -> bool:
    try:
        with socket.create_connection((candidate.host, candidate.port),
                                      timeout=timeout):
            return True
    except OSError:
        return False


def _filter_alive(candidates: list[ParsedProxy], deadline: float,
                  workers: int = 48) -> list[ParsedProxy]:
    alive: list[ParsedProxy] = []
    with ThreadPoolExecutor(max_workers=workers,
                            thread_name_prefix="ram-sg-probe") as pool:
        futures = {pool.submit(_tcp_alive, candidate): candidate
                   for candidate in candidates}
        for future in as_completed(futures):
            if time.monotonic() > deadline:
                break
            if future.result():
                alive.append(futures[future])
    return alive


def _geolocate_country_codes(ips: list[str], timeout: float = 12.0) -> dict[str, str]:
    """Đối chiếu IP -> countryCode bằng ip-api batch (POST, tối đa 100/lượt)."""
    result: dict[str, str] = {}
    unique = list(dict.fromkeys(ips))
    for start in range(0, len(unique), 100):
        batch = unique[start:start + 100]
        payload = json.dumps(batch).encode()
        request = urllib.request.Request(
            "http://ip-api.com/batch?fields=status,message,country,countryCode,query",
            data=payload,
            headers={"User-Agent": _USER_AGENT, "Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                data = json.loads(response.read(1_000_001).decode("utf-8", "ignore"))
        except Exception:  # noqa: BLE001, S112 - geolocation là bước lọc, hỏng thì bỏ qua lượt này
            continue
        if not isinstance(data, list):
            continue
        for item in data:
            if isinstance(item, dict) and item.get("status") == "success":
                ip = str(item.get("query", ""))
                code = str(item.get("countryCode", "")).upper()
                if ip and code:
                    result[ip] = code
    return result


def _measure_tunnel(parsed: ParsedProxy, target_host: str = "www.roblox.com",
                    target_port: int = 443, timeout: float = 4.0) -> float:
    """Đo giây để mở CONNECT tới roblox.com qua ứng viên; raise khi thất bại."""
    started = time.monotonic()
    sock, _leftover = _open_tunnel(parsed, target_host, target_port)
    try:
        return time.monotonic() - started
    finally:
        sock.close()


def _read_http_head(rfile) -> tuple[int, dict[str, str]]:
    """Đọc status line + headers của một HTTP response; trả (status, headers)."""
    total = 0
    status = 0
    headers: dict[str, str] = {}
    while total <= _MAX_HEADER_BYTES:
        line = rfile.readline(8192)
        total += len(line)
        if not line:
            break
        text = line.decode("iso-8859-1", "ignore").rstrip("\r\n")
        if not text:
            if status:
                break
            continue
        if not status:
            parts = text.split()
            if len(parts) >= 2 and parts[0].startswith("HTTP/"):
                try:
                    status = int(parts[1])
                except ValueError:
                    status = 0
            continue
        name, separator, value = text.partition(":")
        if separator:
            headers[name.strip().lower()] = value.strip()
    return status, headers


def _consume_http_body(rfile, status: int, headers: dict[str, str],
                       cap: int = 65536) -> None:
    """Đọc và bỏ toàn bộ body theo framing (chunked/Content-Length) để tái
    dùng được kết nối cho request kế tiếp trong cùng tunnel."""
    if status in (204, 304) or 100 <= status < 200:
        return

    def _discard(count: int) -> None:
        remaining = count
        while remaining > 0:
            chunk = rfile.read(min(remaining, 65536))
            if not chunk:
                raise _UpstreamError("Upstream closed the tunnel mid-response.")
            remaining -= len(chunk)

    if "chunked" in headers.get("transfer-encoding", "").lower():
        seen = 0
        while True:
            line = rfile.readline(1024)
            if not line:
                raise _UpstreamError("Upstream closed the tunnel mid-response.")
            try:
                size = int(line.split(b";", 1)[0].strip(), 16)
            except ValueError as exc:
                raise _UpstreamError(
                    "Upstream sent a malformed chunked response.") from exc
            if size == 0:
                while True:
                    trailer = rfile.readline(8192)
                    if trailer in (b"", b"\r\n", b"\n"):
                        break
                return
            _discard(size)
            seen += size
            if rfile.read(2) != b"\r\n":
                raise _UpstreamError("Malformed chunk terminator from upstream.")
            if seen > cap * 16:  # bảo vệ: body quá lớn cho một lần đo tải thật
                raise _UpstreamError("Upstream response too large for a probe.")
    length = headers.get("content-length", "")
    if length.isdigit():
        _discard(int(length))
        return
    raise _UpstreamError("Upstream response has no framing to reuse the tunnel.")


def _measure_roblox_get(parsed: ParsedProxy, timeout: float = 6.0) -> float | None:
    """Đo giây để tải thật qua ứng viên: CONNECT + TLS + GET /robots.txt (đọc
    hết body) + GET / tới khi nhận headers.

    Proxy "sống nửa vời" — CONNECT nhanh nhưng tải ì ạch hoặc rớt giữa chừng
    (nguyên nhân điển hình khiến WebView2 mở trang mãi không lên) — bị loại
    tại đây. Trả None khi bất kỳ bước nào thất bại."""
    started = time.monotonic()
    sock = None
    rfile = None
    try:
        sock, leftover = _open_tunnel(parsed, "www.roblox.com", 443)
        if leftover:
            # Origin gửi dữ liệu trước ClientHello là bất thường; bỏ ứng viên.
            return None
        sock.settimeout(timeout)
        context = ssl.create_default_context()
        sock = context.wrap_socket(sock, server_hostname="www.roblox.com")
        sock.settimeout(timeout)
        rfile = sock.makefile("rb")

        def _request(path: str, consume: bool) -> float:
            request = (
                f"GET {path} HTTP/1.1\r\nHost: www.roblox.com\r\n"
                f"User-Agent: {_USER_AGENT}\r\nAccept: */*\r\n\r\n"
            )
            sock.sendall(request.encode("utf-8", "ignore"))
            status, headers = _read_http_head(rfile)
            if not status:
                raise _UpstreamError("Upstream sent no HTTP response.")
            headers_done = time.monotonic() - started
            if consume:
                _consume_http_body(rfile, status, headers)
            return headers_done

        _request("/robots.txt", consume=True)
        return _request("/", consume=False)
    except Exception:  # noqa: BLE001 - ứng viên không đạt thì loại ở vòng đo này
        return None
    finally:
        for closable in (rfile, sock):
            try:
                if closable is not None:
                    closable.close()
            except Exception:  # noqa: BLE001, S110 - đóng socket đo là best-effort
                pass


def proxy_reaches_roblox(proxy_url: str, timeout: float = 6.0) -> tuple[bool, int]:
    """Kiểm tra nhanh một proxy còn tải thật được roblox.com không (ms).

    Dùng cùng phép đo GET thật như discovery để proxy "sống nửa vời" bị loại
    ngay từ vòng validate cache/pool thay vì lọt vào WebView2."""
    try:
        elapsed = _measure_roblox_get(parse_proxy_url(proxy_url), timeout=timeout)
    except Exception:  # noqa: BLE001 - kết quả kiểm tra, không phải lỗi chương trình
        return False, 0
    if elapsed is None:
        return False, 0
    return True, int(elapsed * 1000)


def _load_sg_candidates(progress) -> list[ParsedProxy]:
    """Tải mọi nguồn proxy song song, gộp theo thứ tự nguồn, khử trùng, rồi
    xen kẽ socks/http để không thiên vị một loại khi cắt số lượng."""
    results: list[tuple[int, list[ParsedProxy]]] = []
    loaded = 0
    with ThreadPoolExecutor(max_workers=len(PROXY_LIST_URLS),
                            thread_name_prefix="ram-sg-lists") as pool:
        futures = {}
        for order, url in enumerate(PROXY_LIST_URLS):
            scheme = "socks5" if "socks5" in url else "http"
            futures[pool.submit(_fetch_proxy_list, url,
                                timeout=_SG_FETCH_TIMEOUT)] = (order, scheme)
        for future in as_completed(futures):
            order, scheme = futures[future]
            try:
                text = future.result()
            except Exception:  # noqa: BLE001, S112 - một nguồn chết không chặn các nguồn còn lại
                continue
            parsed = _parse_proxy_candidates(text, scheme)
            results.append((order, parsed))
            loaded += len(parsed)
            if progress is not None:
                progress("lists", loaded)
    results.sort(key=lambda item: item[0])
    candidates: list[ParsedProxy] = []
    seen_keys: set[tuple[str, str, int]] = set()
    for _order, parsed_list in results:
        for candidate in parsed_list:
            key = (candidate.scheme, candidate.host, candidate.port)
            if key not in seen_keys:
                seen_keys.add(key)
                candidates.append(candidate)
    socks = [c for c in candidates if c.is_socks]
    http = [c for c in candidates if not c.is_socks]
    interleaved: list[ParsedProxy] = []
    index = 0
    while len(interleaved) < _SG_CANDIDATE_CAP and (
            index < len(socks) or index < len(http)):
        if index < len(socks):
            interleaved.append(socks[index])
        if index < len(http):
            interleaved.append(http[index])
        index += 1
    return interleaved


def _measure_sg_candidates(candidates: list[ParsedProxy], deadline: float,
                           ) -> list[tuple[float, int, ParsedProxy]]:
    """Đo tải thật tới roblox.com cho các ứng viên SG (song song).

    Trả [(giây, thứ tự trong đợt, ứng viên)] đã sắp xếp tăng dần; hòa thời
    gian thì ứng viên đứng trước trong đợt thắng (xác định, không phụ thuộc
    thứ tự thread hoàn thành)."""
    measured: list[tuple[float, int, ParsedProxy]] = []
    if not candidates:
        return measured
    with ThreadPoolExecutor(max_workers=12,
                            thread_name_prefix="ram-sg-speed") as pool:
        futures = {
            pool.submit(_measure_roblox_get, candidate,
                        timeout=_SG_MEASURE_TIMEOUT): (order, candidate)
            for order, candidate in enumerate(candidates)
        }
        for future in as_completed(futures):
            if time.monotonic() > deadline:
                break
            order, candidate = futures[future]
            try:
                elapsed = future.result()
            except Exception:  # noqa: BLE001, S112 - ứng viên chết/rớt vòng đo này
                continue
            if elapsed is not None:
                measured.append((elapsed, order, candidate))
    measured.sort(key=lambda item: (item[0], item[1]))
    return measured


def _verify_sg_finalists(finalists: list[tuple[float, int, ParsedProxy]],
                         ) -> list[DiscoveredProxy]:
    """Xác minh song song các ứng viên nhanh nhất: đường ra thật phải ở
    Singapore và roblox.com phải trả lời đủ nhanh. Kết quả đã sắp xếp theo
    độ trễ tăng dần (người thắng đầu tiên, còn lại là pool dự phòng)."""
    verified: list[DiscoveredProxy] = []
    if not finalists:
        return verified
    with ThreadPoolExecutor(max_workers=len(finalists),
                            thread_name_prefix="ram-sg-verify") as pool:
        futures = {
            pool.submit(test_proxy_route, candidate.url,
                        timeout=_SG_VERIFY_TIMEOUT): (elapsed, candidate)
            for elapsed, _order, candidate in finalists
        }
        for future in as_completed(futures):
            elapsed, candidate = futures[future]
            try:
                result = future.result()
            except Exception:  # noqa: BLE001, S112 - ứng viên này rớt vòng xác minh
                continue
            if not result.ok or result.country_code.upper() != "SG":
                continue
            if result.latency_ms and result.latency_ms > _SG_GET_ACCEPT_MS:
                continue
            verified.append(DiscoveredProxy(
                url=candidate.url,
                latency_ms=int(elapsed * 1000) or result.latency_ms,
                exit_ip=result.exit_ip,
                country_code="SG",
                checked_at=time.time(),
            ))
    verified.sort(key=lambda item: item.latency_ms)
    return verified


def discover_singapore_proxy(deadline_seconds: float = 40.0,
                             progress=None) -> DiscoveredProxy:
    """Tìm proxy Singapore public còn sống và nhanh nhất tới roblox.com.

    Pipeline theo đợt (mỗi đợt _SG_DISCOVERY_CHUNK ứng viên, dừng ngay ở đợt
    đầu tiên có người thắng): tải list song song -> lọc TCP sống -> đối chiếu
    geolocation SG -> đo tải thật -> xác minh đường ra song song.
    ``progress(stage, count)`` được gọi ở từng bước để UI hiển thị tiến trình
    (stage: lists/probing/geo/measuring/verifying). Ném ProxyConfigError với
    message an toàn khi không tìm được ứng viên nào."""
    deadline = time.monotonic() + max(5.0, deadline_seconds)
    candidates = _load_sg_candidates(progress)
    if not candidates:
        raise ProxyConfigError(
            "Could not load any public proxy list right now. Try again later "
            "or use your own Singapore proxy.")
    failure = (
        "Singapore proxies were found but none stayed up through roblox.com. "
        "Try again later or use your own Singapore proxy.")
    chunk_size = max(1, int(_SG_DISCOVERY_CHUNK))
    for start in range(0, len(candidates), chunk_size):
        if time.monotonic() > deadline:
            break
        chunk = candidates[start:start + chunk_size]
        if progress is not None:
            progress("probing", len(chunk))
        alive = _filter_alive(chunk, deadline, workers=64)
        if not alive:
            continue
        if progress is not None:
            progress("geo", len(alive))
        remaining = deadline - time.monotonic()
        countries = _geolocate_country_codes(
            [c.host for c in alive], timeout=min(12.0, max(3.0, remaining)))
        singapore = [c for c in alive if countries.get(c.host) == "SG"]
        if not singapore:
            failure = (
                "No Singapore exit was confirmed among reachable proxies. "
                "Try again later or use your own Singapore proxy.")
            continue
        if progress is not None:
            progress("measuring", len(singapore))
        measured = _measure_sg_candidates(singapore[:_SG_MEASURE_MAX], deadline)
        if not measured:
            continue
        finalists = measured[:_SG_VERIFY_MAX]
        if progress is not None:
            progress("verifying", len(finalists))
        verified = _verify_sg_finalists(finalists)
        if verified:
            winner = verified[0]
            return DiscoveredProxy(
                url=winner.url,
                latency_ms=winner.latency_ms,
                exit_ip=winner.exit_ip,
                country_code=winner.country_code,
                checked_at=winner.checked_at,
                pool=tuple(verified[1:]),
            )
    raise ProxyConfigError(failure)


def first_reachable_proxy(urls, timeout: float = 6.0) -> tuple[str, int] | None:
    """Đua kiểm tra tải thật nhiều proxy cache song song; trả (url, ms) của
    proxy tới được roblox.com đầu tiên, hoặc None khi không proxy nào đạt."""
    cleaned: list[str] = []
    seen: set[str] = set()
    for url in urls:
        value = clean_proxy_url(url)
        if value and value not in seen:
            seen.add(value)
            cleaned.append(value)
    if not cleaned:
        return None
    pool = ThreadPoolExecutor(max_workers=min(8, len(cleaned)),
                              thread_name_prefix="ram-sg-pool")
    try:
        futures = {
            pool.submit(proxy_reaches_roblox, url, timeout=timeout): url
            for url in cleaned
        }
        for future in as_completed(futures):
            try:
                ok, latency_ms = future.result()
            except Exception:  # noqa: BLE001, S112 - ứng viên này coi như không tới được
                continue
            if ok:
                return futures[future], int(latency_ms)
        return None
    finally:
        pool.shutdown(wait=False, cancel_futures=True)


def load_sg_cache(path: Path) -> dict | None:
    """Đọc cache proxy đã dò (sg-route-cache.json); hỏng/không có -> None.

    Trả dict gồm winner ở các field đầu và "pool": danh sách dict các proxy
    dự phòng đã xác minh (có thể rỗng với cache định dạng cũ)."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001 - cache là dữ liệu phụ trợ
        return None
    if not isinstance(data, dict):
        return None
    url = clean_proxy_url(data.get("url", ""))
    if not url:
        return None

    def _entry(raw: dict, fallback_url: str) -> dict | None:
        try:
            checked_at = float(raw.get("checked_at", 0) or 0)
            latency_ms = int(raw.get("latency_ms", 0) or 0)
        except (TypeError, ValueError):
            return None
        entry_url = clean_proxy_url(raw.get("url", "")) or fallback_url
        return {
            "url": entry_url,
            "latency_ms": latency_ms,
            "exit_ip": str(raw.get("exit_ip", "") or "")[:64],
            "country_code": str(raw.get("country_code", "SG") or "SG").upper()[:8],
            "checked_at": checked_at,
        }

    winner = _entry(data, url)
    if winner is None:
        return None
    pool = []
    raw_pool = data.get("pool")
    if isinstance(raw_pool, list):
        for item in raw_pool:
            if isinstance(item, dict):
                entry = _entry(item, "")
                if entry is not None and entry["url"]:
                    pool.append(entry)
    return {**winner, "pool": pool}


def _sg_cache_entry(proxy: DiscoveredProxy) -> dict:
    return {
        "url": proxy.url,
        "latency_ms": int(proxy.latency_ms),
        "exit_ip": proxy.exit_ip,
        "country_code": proxy.country_code.upper(),
        "checked_at": float(proxy.checked_at or time.time()),
    }


def save_sg_cache(path: Path, discovered: DiscoveredProxy) -> None:
    payload = _sg_cache_entry(discovered)
    payload["pool"] = [
        _sg_cache_entry(proxy) for proxy in discovered.pool[:4]
        if clean_proxy_url(proxy.url)
    ]
    Path(path).write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def save_sg_pool(path: Path, proxies) -> None:
    """Lưu winner + pool dự phòng đã xác minh để lần chạy sau đua validate
    ngay thay vì dò lại từ đầu."""
    cleaned = [proxy for proxy in proxies if clean_proxy_url(proxy.url)]
    if not cleaned:
        return
    payload = _sg_cache_entry(cleaned[0])
    payload["pool"] = [_sg_cache_entry(proxy) for proxy in cleaned[1:5]]
    Path(path).write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def sg_cache_pool(cache: dict | None) -> list[DiscoveredProxy]:
    """Danh sách proxy đã xác minh từ cache (winner trước), khử trùng theo URL."""
    pool: list[DiscoveredProxy] = []
    seen: set[str] = set()

    def _add(raw_url, latency_ms, exit_ip, country_code, checked_at) -> None:
        cleaned = clean_proxy_url(raw_url)
        if not cleaned or cleaned in seen:
            return
        seen.add(cleaned)
        try:
            pool.append(DiscoveredProxy(
                url=cleaned,
                latency_ms=int(latency_ms or 0),
                exit_ip=str(exit_ip or ""),
                country_code=str(country_code or "SG").upper(),
                checked_at=float(checked_at or 0),
            ))
        except (TypeError, ValueError):
            return

    if cache:
        _add(cache.get("url"), cache.get("latency_ms", 0), cache.get("exit_ip", ""),
             cache.get("country_code", "SG"), cache.get("checked_at", 0))
        raw_pool = cache.get("pool")
        if isinstance(raw_pool, list):
            for item in raw_pool:
                if isinstance(item, dict):
                    _add(item.get("url"), item.get("latency_ms", 0),
                         item.get("exit_ip", ""), item.get("country_code", "SG"),
                         item.get("checked_at", 0))
    return pool


def sg_cache_is_fresh(cache: dict | None, max_age_seconds: float = _SG_CACHE_MAX_AGE_SECONDS,
                      now: float | None = None) -> bool:
    if not cache:
        return False
    checked_at = float(cache.get("checked_at", 0) or 0)
    if checked_at <= 0:
        return False
    return (time.time() if now is None else now) - checked_at < max_age_seconds


def sg_cache_needs_refresh(cache: dict | None, now: float | None = None) -> bool:
    return not sg_cache_is_fresh(cache, _SG_REFRESH_AGE_SECONDS, now)
