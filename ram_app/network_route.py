"""Đường mạng Singapore ("SG route"): proxy của người dùng hoặc tự dò tìm.

RAM không sở hữu máy chủ Singapore. Ở chế độ "custom", người dùng nhập một
proxy HTTP/HTTPS/SOCKS5 tại Singapore của riêng họ. Ở chế độ "auto", RAM tự
tải danh sách proxy public, lọc các đầu ra thật sự ở Singapore (đối chiếu
geolocation), đo độ trễ tới roblox.com và chọn đường nhanh nhất còn sống;
kết quả được cache, kiểm tra lại định kỳ và tự đổi khi chết ("luôn cập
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
)
_SG_CACHE_MAX_AGE_SECONDS = 30 * 60
_SG_REFRESH_AGE_SECONDS = 45 * 60


@dataclass(frozen=True)
class DiscoveredProxy:
    url: str
    latency_ms: int = 0
    exit_ip: str = ""
    country_code: str = "SG"
    checked_at: float = 0.0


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


def proxy_reaches_roblox(proxy_url: str, timeout: float = 6.0) -> tuple[bool, int]:
    """Kiểm tra nhanh một proxy còn nối được tới roblox.com:443 không (ms)."""
    try:
        elapsed = _measure_tunnel(parse_proxy_url(proxy_url), timeout=timeout)
        return True, int(elapsed * 1000)
    except Exception:  # noqa: BLE001 - kết quả kiểm tra, không phải lỗi chương trình
        return False, 0


def discover_singapore_proxy(deadline_seconds: float = 35.0,
                             progress=None) -> DiscoveredProxy:
    """Tìm proxy Singapore public còn sống và nhanh nhất tới roblox.com.

    Các bước: tải list -> lọc TCP sống -> đối chiếu geolocation SG -> đo
    CONNECT -> xác minh đường ra bằng test_proxy_route. Ném ProxyConfigError
    với message an toàn khi không tìm được ứng viên nào.
    """
    deadline = time.monotonic() + max(5.0, deadline_seconds)
    candidates: list[ParsedProxy] = []
    for url in PROXY_LIST_URLS:
        if "socks5" in url:
            scheme = "socks5"
        else:
            scheme = "http"
        try:
            text = _fetch_proxy_list(url)
        except Exception:  # noqa: BLE001, S112 - một nguồn chết không chặn các nguồn còn lại
            continue
        candidates.extend(_parse_proxy_candidates(text, scheme))
        if progress is not None:
            progress(f"Loaded {len(candidates)} proxy candidates...")
    seen_keys: set[tuple[str, str, int]] = set()
    unique_candidates: list[ParsedProxy] = []
    for candidate in candidates:
        key = (candidate.scheme, candidate.host, candidate.port)
        if key not in seen_keys:
            seen_keys.add(key)
            unique_candidates.append(candidate)
    candidates = unique_candidates
    # Xoay vòng để không thiên vị nguồn đầu tiên khi cắt cap.
    socks = [c for c in candidates if c.is_socks]
    http = [c for c in candidates if not c.is_socks]
    interleaved: list[ParsedProxy] = []
    index = 0
    while len(interleaved) < 600 and (index < len(socks) or index < len(http)):
        if index < len(socks):
            interleaved.append(socks[index])
        if index < len(http):
            interleaved.append(http[index])
        index += 1
    if not interleaved:
        raise ProxyConfigError(
            "Could not load any public proxy list right now. Try again later "
            "or use your own Singapore proxy.")
    if progress is not None:
        progress("Probing candidates...")
    alive = _filter_alive(interleaved, deadline)
    if not alive:
        raise ProxyConfigError(
            "No reachable proxy candidates right now. Try again later.")
    if progress is not None:
        progress(f"{len(alive)} proxies alive. Checking Singapore exits...")
    countries = _geolocate_country_codes([c.host for c in alive])
    singapore = [c for c in alive if countries.get(c.host) == "SG"]
    if not singapore:
        raise ProxyConfigError(
            "No Singapore exit was confirmed among reachable proxies. "
            "Try again later or use your own Singapore proxy.")
    if progress is not None:
        progress(f"{len(singapore)} Singapore exits. Measuring speed to roblox.com...")
    measured: list[tuple[float, int, ParsedProxy]] = []
    with ThreadPoolExecutor(max_workers=16, thread_name_prefix="ram-sg-speed") as pool:
        futures = {
            pool.submit(_measure_tunnel, c): (order, c)
            for order, c in enumerate(singapore[:48])
        }
        for future in as_completed(futures):
            if time.monotonic() > deadline:
                break
            try:
                order, candidate = futures[future]
                measured.append((future.result(), order, candidate))
            except Exception:  # noqa: BLE001, S112 - ứng viên chết/rớt vòng đo này
                continue
    # Tie-break equal latencies by list order so the winner is deterministic
    # instead of depending on thread completion order.
    measured.sort(key=lambda item: (item[0], item[1]))
    for elapsed, _order, candidate in measured[:4]:
        result = test_proxy_route(candidate.url, timeout=10.0)
        if result.ok and result.country_code.upper() == "SG":
            if progress is not None:
                progress("Fastest Singapore proxy verified.")
            return DiscoveredProxy(
                url=candidate.url,
                latency_ms=int(elapsed * 1000) or result.latency_ms,
                exit_ip=result.exit_ip,
                country_code="SG",
                checked_at=time.time(),
            )
    raise ProxyConfigError(
        "Singapore proxies were found but none stayed up through roblox.com. "
        "Try again later or use your own Singapore proxy.")


def load_sg_cache(path: Path) -> dict | None:
    """Đọc cache proxy đã dò (sg-route-cache.json); hỏng/không có -> None."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001 - cache là dữ liệu phụ trợ
        return None
    if not isinstance(data, dict):
        return None
    url = clean_proxy_url(data.get("url", ""))
    if not url:
        return None
    try:
        checked_at = float(data.get("checked_at", 0) or 0)
        latency_ms = int(data.get("latency_ms", 0) or 0)
    except (TypeError, ValueError):
        return None
    return {
        "url": url,
        "latency_ms": latency_ms,
        "exit_ip": str(data.get("exit_ip", "") or "")[:64],
        "country_code": str(data.get("country_code", "SG") or "SG").upper()[:8],
        "checked_at": checked_at,
    }


def save_sg_cache(path: Path, discovered: DiscoveredProxy) -> None:
    payload = {
        "url": discovered.url,
        "latency_ms": int(discovered.latency_ms),
        "exit_ip": discovered.exit_ip,
        "country_code": discovered.country_code.upper(),
        "checked_at": float(discovered.checked_at or time.time()),
    }
    Path(path).write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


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
