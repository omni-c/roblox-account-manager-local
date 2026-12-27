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
import queue
import select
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
_FAILOVER_TIMEOUT = 8.0
_PREFERRED_QUICK_TIMEOUT = 3.0
_SLOW_PREFERRED_SECONDS = 0.7
_RACE_WAIT_TIMEOUT = 12.0
# Mỗi đợt đua mở tối đa bấy nhiêu upstream song song: burst kết nối của
# Chromium nhân với pool 10 con sẽ thành bão kết nối dội vào chính các proxy
# public — bão đó làm proxy sống sót gục và refuse hàng loạt.
_RACE_FANOUT = 4
# Trần tổng cho một lần mở tunnel qua bridge: pool chết phải trả 502
# nhanh để WebView2 hiện trang lỗi và watchdog tải lại, thay vì treo
# trắng gần nửa phút cho từng CONNECT như trước.
_FAILOVER_BUDGET_SECONDS = 15.0
_TUNNEL_SETTLE_SECONDS = 0.25
# Pre-warm: giữ sẵn vài tunnel CONNECT tới các host trang login hay dùng nhất
# để burst kết nối đầu tiên của Chromium không phải chờ bắt tay CONNECT qua
# proxy (thường tốn 0.5-3s mỗi tunnel trên proxy public). Tunnel ấm chỉ sống
# ngắn (proxy public hay cắt idle) — quá hạn thì bỏ và đi đường đua thường.
_WARM_TTL_SECONDS = 15.0
_WARM_TARGETS = (("www.roblox.com", 443, 4), ("auth.roblox.com", 443, 2))
_BRIDGE_FAILURE_TRIGGER = 4
_BRIDGE_FAILURE_COOLDOWN_SECONDS = 30.0
_BRIDGE_IDLE_TIMEOUT = 180.0
_RELAY_DRAIN_GRACE_SECONDS = 10.0
_BRIDGE_MAX_CONNECTIONS = 192
_BRIDGE_ALLOWED_METHODS = frozenset(
    {"GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"})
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


class _SchemeMismatchError(_UpstreamError):
    """Endpoint trả lời bằng giao thức khác hẳn giao thức đã cấu hình
    (URL ghi socks5:// nhưng server nói HTTP CONNECT, hoặc ngược lại —
    rất hay gặp với proxy cổng 443). Chỉ mismatch thật mới bắn loại này;
    từ chối xác thực đúng giao thức vẫn là _UpstreamError thường."""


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


def _open_http_tunnel(parsed: ParsedProxy, target_host: str, target_port: int,
                      timeout: float = _HANDSHAKE_TIMEOUT):
    sock = socket.create_connection((parsed.host, parsed.port),
                                    timeout=timeout)
    sock.settimeout(timeout)
    try:
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    except OSError:
        pass
    try:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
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
        if not head.startswith(b"HTTP/"):
            raise _SchemeMismatchError(
                "Upstream endpoint did not speak HTTP CONNECT.")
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


def _open_socks5_tunnel(parsed: ParsedProxy, target_host: str, target_port: int,
                        timeout: float = _HANDSHAKE_TIMEOUT):
    sock = socket.create_connection((parsed.host, parsed.port),
                                    timeout=timeout)
    sock.settimeout(timeout)
    try:
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    except OSError:
        pass
    try:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
    except OSError:
        pass
    try:
        methods = [0x00] + ([0x02] if parsed.username else [])
        sock.sendall(bytes([0x05, len(methods), *methods]))
        reader = _BufferedSocket(sock)
        greeting = reader.read_exact(2)
        if greeting[0] != 0x05:
            raise _SchemeMismatchError("Upstream endpoint did not speak SOCKS5.")
        if greeting[1] == 0xFF:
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
        if head[0] != 0x05:
            raise _SchemeMismatchError("Upstream endpoint did not speak SOCKS5.")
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


def _open_tunnel(parsed: ParsedProxy, target_host: str, target_port: int,
                   timeout: float = _HANDSHAKE_TIMEOUT):
    """Mở tunnel theo giao thức của URL. Endpoint trả lời bằng giao thức
    khác hẳn (mismatch — hay gặp ở proxy cổng 443 ghi sai scheme) thì thử
    lại cùng host:port bằng giao thức còn lại trước khi bỏ cuộc. Chỉ
    mismatch mới thử chéo; refuse/auth đúng giao thức không thử lại."""
    retry_timeout = min(timeout, 4.0)
    if parsed.is_socks:
        try:
            return _open_socks5_tunnel(
                parsed, target_host, target_port, timeout=timeout)
        except _SchemeMismatchError:
            pass
        alt = ParsedProxy(
            "http", parsed.host, parsed.port, parsed.username, parsed.password)
        try:
            return _open_http_tunnel(
                alt, target_host, target_port, timeout=retry_timeout)
        except _SchemeMismatchError:
            alt_tls = ParsedProxy(
                "https", parsed.host, parsed.port,
                parsed.username, parsed.password)
            return _open_http_tunnel(
                alt_tls, target_host, target_port, timeout=retry_timeout)
    try:
        return _open_http_tunnel(parsed, target_host, target_port, timeout=timeout)
    except _SchemeMismatchError:
        pass
    alt_socks = ParsedProxy(
        "socks5", parsed.host, parsed.port, parsed.username, parsed.password)
    return _open_socks5_tunnel(
        alt_socks, target_host, target_port, timeout=retry_timeout)


def _pump(source: socket.socket, destination: socket.socket, initial: bytes = b"") -> str:
    """Forward one direction until EOF/error; half-close the destination.

    Returns "eof" when the source closed cleanly (FIN) and "error" on any
    transport failure, so _relay can tell a client that half-closed after
    its request (response may still be draining back) from a dead socket.
    """
    try:
        if initial:
            destination.sendall(initial)
        while True:
            data = source.recv(65536)
            if not data:
                return "eof"
            destination.sendall(data)
    except (OSError, ssl.SSLError):
        return "error"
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

    def __init__(self, proxy_url: str, fallback_urls=()):
        self._upstreams: list[ParsedProxy] = []
        self._upstreams_lock = threading.Lock()
        self._preferred = 0
        self._server: socket.socket | None = None
        self._thread: threading.Thread | None = None
        self._stopped = threading.Event()
        self._conn_semaphore = threading.BoundedSemaphore(_BRIDGE_MAX_CONNECTIONS)
        self._fail_lock = threading.Lock()
        self._fail_streak = 0
        self._last_open_error = ""
        self._last_failure_notify = 0.0
        self._failure_callback = None
        self._open_ema: dict[int, float] = {}
        self._warm: dict[tuple[str, int], list[tuple[float, socket.socket, bytes]]] = {}
        self._warm_lock = threading.Lock()
        self._warm_refilling = False
        self._warm_retry_after = 0.0
        self._warm_enabled = False
        self.WARM_TARGETS = _WARM_TARGETS
        self.set_upstreams([proxy_url, *fallback_urls])

    @property
    def port(self) -> int:
        if self._server is None:
            raise RuntimeError("Bridge proxy is not running.")
        return self._server.getsockname()[1]

    @property
    def local_url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    @property
    def parsed(self) -> ParsedProxy:
        """Upstream đang được ưu tiên dùng cho kết nối mới."""
        with self._upstreams_lock:
            return self._upstreams[self._preferred]

    @property
    def upstream_urls(self) -> tuple[str, ...]:
        with self._upstreams_lock:
            return tuple(proxy.url for proxy in self._upstreams)

    @property
    def failure_streak(self) -> int:
        with self._fail_lock:
            return self._fail_streak

    def set_failure_callback(self, callback) -> None:
        """Đặt callback khi mọi upstream hỏng liên tiếp (gọi từ thread
        bridge — callback chỉ được đặt cờ/việc nền, không đụng Tk thread;
        UI tự dò lại pool mới khi nhận tín hiệu)."""
        with self._fail_lock:
            self._failure_callback = callback

    def _record_tunnel_success(self) -> None:
        with self._fail_lock:
            self._fail_streak = 0
            self._last_open_error = ""

    def _record_tunnel_failure(self) -> None:
        callback = None
        with self._fail_lock:
            self._fail_streak += 1
            now = time.monotonic()
            # Pool một upstream (custom chết hẳn): ngưỡng 2 để fallback kích
            # hoạt trong vài chục giây thay vì chờ đủ 4 vòng hỏng toàn phần
            # (mỗi vòng tốn vài giây — trang login đã chết hẳn trước đó).
            # len() không lấy _upstreams_lock ở đây: đảo thứ tự khóa với
            # _remember (đã giữ _upstreams_lock rồi vào _fail_lock) có thể
            # deadlock; tham chiếu list được thay nguyên tử và đây chỉ là
            # ngưỡng heuristic.
            trigger = 2 if len(self._upstreams) == 1 else _BRIDGE_FAILURE_TRIGGER
            if (self._fail_streak >= trigger
                    and now - self._last_failure_notify >= _BRIDGE_FAILURE_COOLDOWN_SECONDS):
                self._fail_streak = 0
                self._last_failure_notify = now
                callback = self._failure_callback
        if callback is not None:
            try:
                callback()
            except Exception:  # noqa: BLE001, S110 - tín hiệu nền hỏng cũng bỏ qua
                pass

    def set_upstreams(self, urls) -> None:
        """Đặt lại danh sách upstream (winner trước, dự phòng sau) mà không
        đổi cổng loopback — WebView2/API đang dùng cổng này không bị đứt
        giữa chừng khi pool thay đổi."""
        parsed_list: list[ParsedProxy] = []
        seen: set[str] = set()
        for url in urls:
            cleaned = clean_proxy_url(url)
            if not cleaned:
                continue
            parsed = parse_proxy_url(cleaned)
            if parsed.url in seen:
                continue
            seen.add(parsed.url)
            parsed_list.append(parsed)
        if not parsed_list:
            raise ProxyConfigError("Singapore proxy URL is empty or invalid.")
        with self._upstreams_lock:
            previous = (self._upstreams[self._preferred].url
                        if self._upstreams else "")
            self._upstreams = parsed_list
            self._preferred = next(
                (index for index, proxy in enumerate(parsed_list)
                 if proxy.url == previous), 0)
            self._fail_streak = 0
            self._open_ema = {}
        if self._server is not None:
            self._schedule_warm_refill()

    # -- pre-warmed tunnels -------------------------------------------------
    def set_preferred_index(self, index: int) -> None:
        with self._upstreams_lock:
            if self._upstreams:
                self._preferred = max(
                    0, min(int(index), len(self._upstreams) - 1))

    def _warm_fill(self) -> None:
        """Đồng bộ: dựng đủ tunnel ấm cho từng target (gọi từ thread nền)."""
        ok = True
        # Pool một upstream (custom): hỏng nạp ấm cũng tính vào streak hỏng
        # để upstream chết bị phát hiện ngay cả trước khi có client nào mở
        # kết nối. Pool nhiều upstream giữ nguyên tắt-tính vì ấm churn
        # không được phép gây bão dò lại pool.
        with self._upstreams_lock:
            record_failures = len(self._upstreams) <= 1
        for host, port, count in self.WARM_TARGETS:
            while not self._stopped.is_set():
                with self._warm_lock:
                    entries = [e for e in self._warm.get((host, port), [])
                               if time.monotonic() - e[0] <= _WARM_TTL_SECONDS]
                    self._warm[(host, port)] = entries
                    deficit = count - len(entries)
                if deficit <= 0:
                    break
                try:
                    sock, leftover = self._open_with_failover(
                        host, port, record_failures=record_failures)
                except Exception:  # noqa: BLE001 - ấm hỏng thì thôi, đường thường vẫn chạy
                    # Nạp ấm thất bại: hoãn nhịp nạp lại 20s để không dội
                    # proxy đang nghẹt bằng các đợt mở tunnel ấm liên tục
                    # chồng lên lưu lượng thật.
                    ok = False
                    with self._warm_lock:
                        self._warm_retry_after = time.monotonic() + 20.0
                    break
                with self._warm_lock:
                    self._warm.setdefault((host, port), []).append(
                        (time.monotonic(), sock, leftover))
        return ok

    def warm_async(self) -> None:
        """Bật pre-warm và hẹn nạp tunnel ấm ở nền. Chỉ UI gọi khi bridge
        thật được đưa cho WebView/API — bridge dựng trong test loopback
        không bao giờ tự bắn kết nối ấm tới roblox.com thật."""
        self._warm_enabled = True
        self._schedule_warm_refill()

    def _schedule_warm_refill(self) -> None:
        if not self._warm_enabled:
            return
        with self._warm_lock:
            if self._warm_refilling or self._stopped.is_set() \
                    or time.monotonic() < self._warm_retry_after:
                return
            self._warm_refilling = True
        def _run() -> None:
            try:
                self._warm_fill()
            finally:
                with self._warm_lock:
                    self._warm_refilling = False
        threading.Thread(target=_run, name="ram-sg-bridge-warm", daemon=True).start()

    @staticmethod
    def _tunnel_settled_alive(sock: socket.socket) -> bool:
        """Chờ ngắn sau khi mở tunnel rồi mới khẳng định nó sống.

        Origin TLS im lặng tuyệt đối trước ClientHello nên readable trong
        cửa sổ này nghĩa là EOF/chết hoặc rác lệch giao thức. Chờ 0.25s
        bắt được cả proxy accept-rồi-cắt trễ vài trăm ms — loại mà probe
        tức thì (kiểu _warm_socket_alive) bỏ sót và để client thấy
        ERR_CONNECTION_CLOSED sau khi bridge đã trả 200.
        """
        try:
            readable, _, _ = select.select(
                [sock], [], [], _TUNNEL_SETTLE_SECONDS)
        except (OSError, ValueError):
            return False
        return not readable

    @staticmethod
    def _warm_socket_alive(sock: socket.socket) -> bool:
        """Tunnel idle khoẻ là im lặng tuyệt đối (origin TLS không gửi gì
        trước ClientHello): socket readable ngay = EOF/chết hoặc rác lệch
        giao thức — cả hai đều phải bỏ. Không readable = còn sống."""
        try:
            readable, _, _ = select.select([sock], [], [], 0)
        except (OSError, ValueError):
            return False
        return not readable

    def _pop_warm(self, target_host: str, target_port: int):
        """Lấy một tunnel ấm còn hạn và còn sống cho đúng đích, hoặc None.

        Validate sống/chết trước khi đưa cho client là bắt buộc: proxy
        public cắt idle rất nhanh, tunnel chết bị đưa vào relay khiến
        Chromium nhận ERR_CONNECTION_CLOSED ngay giây đầu (v1.3.7 bug
        người dùng gặp: trang báo lỗi ở 0.2s rồi mới hồi bằng đường
        thường). Tunnel chết/không còn hạn bị đóng và bỏ qua.
        """
        key = (target_host.lower(), target_port)
        with self._warm_lock:
            entries = self._warm.get(key, [])
            now = time.monotonic()
            while entries:
                created, sock, leftover = entries.pop()
                if now - created <= _WARM_TTL_SECONDS \
                        and self._warm_socket_alive(sock):
                    return sock, leftover
                try:
                    sock.close()
                except OSError:
                    pass
            self._warm[key] = entries
        return None

    def _open_tunnel_for(self, target_host: str, target_port: int):
        warm = self._pop_warm(target_host, target_port)
        if warm is not None:
            self._schedule_warm_refill()
            return warm
        return self._open_with_failover(target_host, target_port)

    def _clear_warm(self) -> None:
        with self._warm_lock:
            pools = list(self._warm.values())
            self._warm = {}
        for entries in pools:
            for _created, sock, _leftover in entries:
                try:
                    sock.close()
                except OSError:
                    pass

    def _open_with_failover(self, target_host: str, target_port: int,
                            record_failures: bool = True):
        """Mở tunnel tới đích qua pool upstream.

        Pha A: thử nhanh upstream ưu tiên (upstream khỏe thì xong ngay,
        không tốn thêm tunnel nào thừa). Pha B: đua song song mọi upstream
        trong pool — upstream nào nối được trước thì dùng luôn, các tunnel
        thắng muộn tự đóng. Nhờ vậy một upstream treo/chết không bắt các
        upstream khỏe phía sau phải chờ hết thời gian chờ của nó (kiến trúc
        cũ nối tiếp từng con một là nguyên nhân trang login chết dù pool
        còn đường sống). Nếu cả pool bị từ chối nhanh (thường là upstream
        đang nghẹt vì burst kết nối của Chromium), đua thêm lượt hai sau
        khoảng nghỉ ngắn. Pool một upstream thì thử lại vài lần với nghỉ
        tăng dần. Thành công qua upstream nào thì ghi nhớ upstream đó;
        hỏng toàn bộ thì tăng bộ đếm hỏng liên tiếp để UI tự dò pool mới."""
        with self._upstreams_lock:
            upstreams = list(self._upstreams)
            preferred = self._preferred
        last_error: Exception | None = None
        budget_end = time.monotonic() + _FAILOVER_BUDGET_SECONDS

        def _remember(index: int, duration: float = 0.0) -> None:
            with self._upstreams_lock:
                previous = self._open_ema.get(index)
                self._open_ema[index] = (
                    duration if previous is None else previous * 0.7 + duration * 0.3)
                # Ưu tiên bám upstream nhanh nhất đo được gần đây (khi nhanh
                # rõ rệt): proxy thắng lúc dò tìm có thể đã chậm đi, đường dự
                # phòng nhanh hơn sẽ được đưa lên làm mặc định cho các kết nối sau.
                best = min(self._open_ema, key=self._open_ema.get)
                preferred_ema = self._open_ema.get(self._preferred)
                if best != self._preferred and (
                        preferred_ema is None
                        or self._open_ema[best] < preferred_ema * 0.85):
                    self._preferred = best
                else:
                    self._preferred = index
            self._record_tunnel_success()

        if len(upstreams) == 1:
            for attempt in range(3):
                if attempt == 1:
                    time.sleep(0.25)
                elif attempt == 2:
                    time.sleep(0.75)
                remaining = budget_end - time.monotonic()
                if remaining <= 0.3:
                    break
                opened_at = time.monotonic()
                try:
                    sock, leftover = _open_tunnel(
                        upstreams[preferred], target_host, target_port,
                        timeout=min(4.0, remaining))
                except Exception as exc:  # noqa: BLE001 - thử lại upstream duy nhất
                    last_error = exc
                    continue
                if not self._tunnel_settled_alive(sock):
                    # Tunnel chết ngay sau khi mở (proxy accept rồi cắt):
                    # tính là một lần thất bại và thử lại lượt kế tiếp thay
                    # vì đưa một đường chết vào relay cho client.
                    try:
                        sock.close()
                    except OSError:
                        pass
                    last_error = _UpstreamError(
                        "Upstream tunnel closed immediately after opening.")
                    continue
                _remember(preferred, time.monotonic() - opened_at)
                return sock, leftover
            if record_failures:
                self._record_tunnel_failure()
            self._last_open_error = (
                str(last_error)[:240] if last_error is not None else "")
            raise _UpstreamError(
                "All Singapore upstreams failed to open a tunnel.") from last_error

        # Pha A: upstream ưu tiên khỏe thì xong tại đây. Nhưng nếu nó đo được
        # là chậm (>0.7s mở tunnel), bỏ qua pha A và đua ngay: đường nhanh
        # nhất trong pool sẽ mang tunnel cho mọi kết nối (trang login tải
        # nhanh theo đường nhanh nhất, không bám proxy thắng cũ đã chậm).
        with self._upstreams_lock:
            preferred_ema = self._open_ema.get(preferred)
        # Chưa có EMA (mới đặt pool, đúng lúc burst kết nối đầu tiên của
        # Chromium ập vào): đua ngay thay vì chờ Phase A tới 3s ở một upstream
        # chưa biết nhanh hay chậm — kết quả đua đầu tiên sẽ seed EMA.
        skip_phase_a = preferred_ema is None or preferred_ema > _SLOW_PREFERRED_SECONDS
        # Sàn chờ tỉ lệ theo EMA (0.5s): upstream đang nhanh thì phát hiện
        # treo và đua ngay thay vì chờ cứng 1s như trước.
        phase_a_timeout = (
            min(_PREFERRED_QUICK_TIMEOUT, max(0.5, preferred_ema * 2.0))
            if preferred_ema is not None else _PREFERRED_QUICK_TIMEOUT)
        if not skip_phase_a:
            opened_at = time.monotonic()
            try:
                sock, leftover = _open_tunnel(
                    upstreams[preferred], target_host, target_port,
                    timeout=min(phase_a_timeout,
                                max(0.5, budget_end - time.monotonic())))
                if not self._tunnel_settled_alive(sock):
                    try:
                        sock.close()
                    except OSError:
                        pass
                    raise _UpstreamError(
                        "Preferred upstream tunnel closed immediately after opening.")
                _remember(preferred, time.monotonic() - opened_at)
                return sock, leftover
            except Exception as exc:  # noqa: BLE001 - chuyển sang đua cả pool
                last_error = exc

        # Pha B: đua song song toàn bộ pool, cái nào nối được trước dùng luôn.
        order = [preferred] + [
            index for index in range(len(upstreams)) if index != preferred]

        def _race_once(indices):
            """Một lượt đua: trả (winner|None, mọi upstream đã báo cáo)."""
            results: queue.Queue = queue.Queue()
            stop = threading.Event()

            def _worker(index: int) -> None:
                opened_at = time.monotonic()
                try:
                    wsock, wleftover = _open_tunnel(
                        upstreams[index], target_host, target_port,
                        timeout=min(_FAILOVER_TIMEOUT,
                                    max(0.5, budget_end - time.monotonic())))
                except Exception:  # noqa: BLE001 - upstream này thua, báo cáo và thôi
                    results.put((index, None, None, 0.0))
                    return
                duration = time.monotonic() - opened_at
                if not self._tunnel_settled_alive(wsock):
                    try:
                        wsock.close()
                    except OSError:
                        pass
                    results.put((index, None, None, 0.0))
                    return
                if stop.is_set():
                    try:
                        wsock.close()
                    except OSError:
                        pass
                    return
                results.put((index, wsock, wleftover, duration))

            threads = [
                threading.Thread(target=_worker, args=(index,),
                                 name="ram-sg-bridge-race", daemon=True)
                for index in indices
            ]
            for thread in threads:
                thread.start()
            winner = None
            received = 0
            deadline = min(time.monotonic() + _RACE_WAIT_TIMEOUT, budget_end)
            while received < len(threads):
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    break
                try:
                    rindex, rsock, rleftover, rduration = results.get(timeout=remaining)
                except queue.Empty:
                    break
                received += 1
                if rsock is not None:
                    winner = (rindex, rsock, rleftover, rduration)
                    break
            stop.set()
            # Đóng các tunnel thắng muộn đã kịp vào hàng trước khi stop bật.
            while True:
                try:
                    _late_index, late_sock, _late_leftover, _late_dur = results.get_nowait()
                except queue.Empty:
                    break
                if late_sock is not None:
                    try:
                        late_sock.close()
                    except OSError:
                        pass
            return winner, received == len(threads)

        # Đua theo đợt (mỗi đợt tối đa _RACE_FANOUT upstream): đợt sau chỉ
        # chạy khi đợt trước thất bại nhanh toàn bộ. Mọi đợt đều thất bại
        # nhanh thì đua lại toàn pool một lượt sau khoảng nghỉ (proxy từ
        # chối thoáng qua lúc nghẹt); đã chờ hết hạn đua thì thôi.
        stages = [order[:_RACE_FANOUT]]
        if len(order) > _RACE_FANOUT:
            stages.append(order[_RACE_FANOUT:])
        winner = None
        all_fast = True
        for stage_index, stage in enumerate(stages):
            if time.monotonic() >= budget_end:
                all_fast = False
                break
            stage_winner, all_reported = _race_once(stage)
            if stage_winner is not None:
                winner = stage_winner
                break
            if not all_reported:
                all_fast = False
                break
            if stage_index + 1 < len(stages):
                time.sleep(0.25)
        if winner is None and all_fast and time.monotonic() < budget_end:
            time.sleep(0.4)
            winner, _all_reported = _race_once(order)
        if winner is not None:
            _remember(winner[0], winner[3])
            return winner[1], winner[2]
        if record_failures:
            self._record_tunnel_failure()
        self._last_open_error = (
            str(last_error)[:240] if last_error is not None else "")
        raise _UpstreamError(
            "All Singapore upstreams failed to open a tunnel.") from last_error

    def start(self) -> LocalBridgeProxy:
        if self._server is not None:
            return self
        server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        server.bind(("127.0.0.1", 0))
        server.listen(256)
        server.settimeout(0.5)
        self._server = server
        self._stopped.clear()
        self._thread = threading.Thread(
            target=self._accept_loop, name="ram-sg-bridge", daemon=True)
        self._thread.start()
        return self

    def stop(self) -> None:
        self._stopped.set()
        self._clear_warm()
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
            if not self._conn_semaphore.acquire(blocking=False):
                try:
                    client.close()
                except OSError:
                    pass
                continue
            threading.Thread(target=self._client_main, args=(client,),
                             name="ram-sg-bridge-conn", daemon=True).start()

    def _client_main(self, client: socket.socket) -> None:
        try:
            self._handle_client(client)
        finally:
            self._conn_semaphore.release()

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
                upstream, upstream_leftover = self._open_tunnel_for(
                    target_host, target_port)
                client.sendall(b"HTTP/1.1 200 Connection Established\r\n\r\n")
                self._relay(client, upstream, leftover, upstream_leftover)
                return
            if method not in _BRIDGE_ALLOWED_METHODS:
                client.sendall(
                    b"HTTP/1.1 405 Method Not Allowed\r\nContent-Length: 0\r\n\r\n")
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
            upstream, upstream_leftover = self._open_tunnel_for(
                target_host, target_port)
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
                # Idle timeout: tunnel treo quá lâu tự đóng thay vì giữ
                # thread/socket vĩnh viễn. Lưu lượng thật "reset" hẹn giờ
                # ở mỗi lần recv nên tải trang chậm không bị cắt giữa chừng.
                sock.settimeout(_BRIDGE_IDLE_TIMEOUT)
            except OSError:
                pass
        back = threading.Thread(target=_pump, args=(upstream, client, upstream_leftover),
                                name="ram-sg-bridge-back", daemon=True)
        back.start()
        status = _pump(client, upstream, client_leftover)
        if status == "eof" and back.is_alive():
            # Client half-close sạch (FIN) sau khi gửi xong request: response
            # có thể vẫn đang chảy về. Cho luồng về rút cạn tối đa grace thay
            # vì giết upstream ngay — giết ngay cắt cụt response khiến client
            # thấy ERR_CONNECTION_CLOSED / UNEXPECTED_EOF. Client đã đóng hẳn
            # thì luồng về tự chết ở lần sendall kế tiếp, grace hầu như không tốn.
            back.join(timeout=_RELAY_DRAIN_GRACE_SECONDS)
        # Client đóng/hủy hoặc chiều đi lỗi: đóng upstream để luồng chiều về
        # thoát tức thì thay vì treo giữ socket + thread tới idle timeout.
        try:
            upstream.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        back.join(timeout=2)


_bridge_lock = threading.Lock()
_bridge: LocalBridgeProxy | None = None


def _clean_url_list(proxy_urls) -> list[str]:
    cleaned: list[str] = []
    seen: set[str] = set()
    for url in proxy_urls:
        value = clean_proxy_url(url)
        if value and value not in seen:
            seen.add(value)
            cleaned.append(value)
    return cleaned


def ensure_bridge(proxy_url: str) -> LocalBridgeProxy:
    """Trả bridge loopback dùng chung — một cổng ổn định suốt thời gian route
    bật. Bridge đã có pool chứa proxy_url này thì giữ nguyên pool (RobloxAPI
    gọi lặp lại với URL winner không được xoá các upstream dự phòng); URL nằm
    ngoài pool thì đặt lại upstream thành chỉ URL đó."""
    cleaned = clean_proxy_url(proxy_url)
    if not cleaned:
        raise ProxyConfigError("Singapore proxy URL is empty or invalid.")
    with _bridge_lock:
        global _bridge
        if _bridge is None or _bridge._server is None:
            _bridge = LocalBridgeProxy(cleaned).start()
            return _bridge
        if cleaned not in _bridge.upstream_urls:
            _bridge.set_upstreams([cleaned])
        return _bridge


def ensure_bridge_pool(proxy_urls) -> LocalBridgeProxy:
    """Như ensure_bridge nhưng đặt cả pool upstream (winner trước, dự phòng
    sau): bridge tự failover trong cùng một cổng loopback khi một upstream
    chết, cửa sổ WebView2 đang mở không cần khởi động lại."""
    cleaned = _clean_url_list(proxy_urls)
    if not cleaned:
        raise ProxyConfigError("Singapore proxy URL is empty or invalid.")
    with _bridge_lock:
        global _bridge
        if _bridge is None or _bridge._server is None:
            _bridge = LocalBridgeProxy(cleaned[0], cleaned[1:]).start()
            return _bridge
        _bridge.set_upstreams(cleaned)
        return _bridge


def set_bridge_failure_callback(callback) -> None:
    """Gắn callback hỏng-toàn-pool cho bridge hiện tại (nếu bridge đang chạy)."""
    with _bridge_lock:
        bridge = _bridge
    if bridge is not None:
        bridge.set_failure_callback(callback)


def current_bridge() -> LocalBridgeProxy | None:
    """Bridge loopback dùng chung hiện tại (None nếu route đang tắt)."""
    with _bridge_lock:
        return _bridge


def bridge_last_open_error() -> str:
    """Mô tả lỗi mở tunnel gần nhất của bridge (để hiện trong Activity log)."""
    bridge = current_bridge()
    if bridge is None:
        return ""
    with bridge._fail_lock:
        return bridge._last_open_error


def stop_route_bridge() -> None:
    global _bridge
    with _bridge_lock:
        if _bridge is not None:
            _bridge.stop()
            _bridge = None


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
            latency_ms = int((time.monotonic() - started) * 1000)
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
    "https://raw.githubusercontent.com/TheSpeedX/PROXY-List/master/http.txt",
)
_SG_CACHE_MAX_AGE_SECONDS = 30 * 60
_SG_REFRESH_AGE_SECONDS = 45 * 60
# Discovery v2: quét theo đợt, dừng ở đợt đầu tiên có người thắng; mỗi đợt đo
# tải thật cho tối đa _SG_MEASURE_MAX ứng viên SG rồi xác minh song song
# _SG_VERIFY_MAX ứng viên nhanh nhất. Không áp trần độ trễ cứng: ứng viên
# chậm-nhưng-dùng-được vẫn được dùng khi không có lựa chọn nhanh hơn, chỉ
# bị xếp hạng thấp hơn (mạng thật qua proxy public rất khác phòng lab).
_SG_CANDIDATE_CAP = 1200
_SG_DISCOVERY_CHUNK = 240
_SG_MEASURE_MAX = 20
_SG_VERIFY_MAX = 10
# Ưu tiên độ trễ thấp và tải mượt nhất: chỉ dừng dò khi có ít nhất
# _SG_POOL_TARGET proxy đã qua burst-verify; cache giữ winner + tối đa
# _SG_CACHE_BACKUPS dự phòng để bridge luôn có đường nhanh thay thế.
_SG_POOL_TARGET = 5
_SG_CACHE_BACKUPS = 9
# Tên public cho UI dùng (đồng bộ ngưỡng pool với discovery).
SG_POOL_TARGET = _SG_POOL_TARGET
SG_CACHE_BACKUPS = _SG_CACHE_BACKUPS
# Khi ip-api chết/rate-limit (countries rỗng), đo trực tiếp một mẫu ứng viên
# sống thay vì bỏ cả đợt: vòng verify đã ép exit phải là SG bằng exit-info thật.
_SG_GEO_FALLBACK_SAMPLE = 48
_SG_FETCH_TIMEOUT = 8.0
_SG_MEASURE_TIMEOUT = 8.0
_SG_VERIFY_TIMEOUT = 10.0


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


def _measure_roblox_get(parsed: ParsedProxy, timeout: float = 8.0,
                        path: str = "/") -> float | None:
    """Đo giây để tải thật trang chủ roblox.com qua ứng viên trên MỘT tunnel:
    CONNECT + TLS + GET / tới khi đọc xong headers và đoạn body đầu tiên.

    Chỉ một GET duy nhất giống lần điều hướng đầu của trình duyệt — không
    phụ thuộc keep-alive hay endpoint phụ nào (điều kiện mạng thật ở Việt
    Nam qua proxy public làm các phép đo đa-request dễ gãy oan). Proxy "sống
    nửa vời" (CONNECT nhanh nhưng tải ì ạch/rớt giữa chừng) cho thời gian đo
    lớn hoặc None và bị xếp hạng thấp/loại ở vòng xác minh. Trả None khi
    thất bại."""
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
        safe_path = path if path.startswith("/") else "/"
        request = (
            f"GET {safe_path} HTTP/1.1\r\nHost: www.roblox.com\r\n"
            f"User-Agent: {_USER_AGENT}\r\nAccept: text/html\r\n\r\n"
        )
        sock.sendall(request.encode("utf-8", "ignore"))
        status, _headers = _read_http_head(rfile)
        if not status:
            return None
        # Đo tới khi tải thật được một đoạn body đủ lớn (16KB) hoặc hết
        # response: proxy "sống nửa vời" (headers nhanh nhưng body ì/rớt)
        # bị xếp dưới proxy tải trang thật nhanh — yếu tố quyết định độ
        # mượt của trang login hơn latency bắt tay thuần tuý (v1.3.7).
        received = 0
        deadline = started + timeout
        while received < 16384:
            if time.monotonic() > deadline:
                return (time.monotonic() - started) if received else None
            try:
                chunk = rfile.read1(8192) if hasattr(rfile, "read1") else rfile.read(8192)
            except Exception:  # noqa: BLE001 - rớt giữa body = proxy nửa vời
                return (time.monotonic() - started) if received else None
            if not chunk:
                break  # EOF: response hoàn tất dù nhỏ hơn 16KB
            received += len(chunk)
        return time.monotonic() - started
    except Exception:  # noqa: BLE001 - ứng viên không đạt thì loại ở vòng đo này
        return None
    finally:
        for closable in (rfile, sock):
            try:
                if closable is not None:
                    closable.close()
            except Exception:  # noqa: BLE001, S110 - đóng socket đo là best-effort
                pass



def _burst_check(parsed: ParsedProxy, timeout: float = 8.0) -> tuple[int, int, int]:
    """Đua tải song song 6 GET tới roblox.com qua cùng một proxy (mỗi GET một
    tunnel riêng) như lúc trình duyệt tải trang login thật; trả (số GET thành
    công, latency trung bình ms của các GET thành công, 0 nếu không có GET
    nào thành công). Proxy chỉ chịu nổi một GET lẻ sẽ gục ở đây — nguyên nhân
    điển hình của hiện tượng WebView2 nhận đủ HTML mà form đăng nhập không
    bao giờ hiện vì các request song song bị treo/rớt. Latency trung bình
    dùng để chọn đường nhanh nhất trong số các proxy cùng đạt full burst."""
    paths = ("/", "/login", "/favicon.ico", "/robots.txt", "/login", "/")
    with ThreadPoolExecutor(max_workers=len(paths),
                            thread_name_prefix="ram-sg-burst") as pool:
        results = list(pool.map(
            lambda path: _measure_roblox_get(parsed, timeout=timeout, path=path),
            paths))
    successes = [elapsed for elapsed in results if elapsed is not None]
    if not successes:
        return 0, 0, 0
    avg_s = sum(successes) / len(successes)
    # Jitter = độ lệch tuyệt đối trung bình của các GET quanh mức trung bình:
    # thấp là đường đều/"muot", trang tải ít khựng dù latency trung bình bằng nhau.
    jitter_ms = int(
        sum(abs(elapsed - avg_s) for elapsed in successes) / len(successes) * 1000)
    return len(successes), int(avg_s * 1000), jitter_ms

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
    thứ tự thread hoàn thành). Quá deadline thì dừng chờ ngay — các future
    chậm bị huỷ/lờ đi thay vì giữ worker chờ hết timeout của chúng.
    """
    measured: list[tuple[float, int, ParsedProxy]] = []
    if not candidates:
        return measured
    executor = ThreadPoolExecutor(
        max_workers=12, thread_name_prefix="ram-sg-speed")
    futures = {
        executor.submit(_measure_roblox_get, candidate,
                        timeout=_SG_MEASURE_TIMEOUT): (order, candidate)
        for order, candidate in enumerate(candidates)
    }
    try:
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
    finally:
        executor.shutdown(wait=False, cancel_futures=True)
    measured.sort(key=lambda item: (item[0], item[1]))
    return measured
def _verify_sg_finalist(item: tuple[float, int, ParsedProxy],
                        ) -> tuple[int, int, int, int, int, DiscoveredProxy] | None:
    """Xác minh một ứng viên: đường ra thật phải ở Singapore, roblox.com trả
    lời được, và chịu nổi đợt tải song song. Trả khóa xếp hạng
    (-burst_successes, burst_avg_ms, latency_ms, thứ tự đợt, proxy) hoặc None."""
    elapsed, order, candidate = item
    try:
        result = test_proxy_route(candidate.url, timeout=_SG_VERIFY_TIMEOUT)
    except Exception:  # noqa: BLE001 - ứng viên này rớt vòng xác minh
        return None
    if not result.ok or result.country_code.upper() != "SG":
        return None
    burst_successes, burst_avg_ms, burst_jitter_ms = _burst_check(candidate)
    proxy = DiscoveredProxy(
        url=candidate.url,
        latency_ms=int(elapsed * 1000) or result.latency_ms,
        exit_ip=result.exit_ip,
        country_code="SG",
        checked_at=time.time(),
    )
    # Điểm mượt = burst trung bình + jitter: đường nhanh nhưng đều thắng
    # đường nhanh-xóc (latency lúc cao lúc thấp làm trang khựng khi tải).
    smooth_score = (burst_avg_ms or 10**9) + burst_jitter_ms
    return -burst_successes, smooth_score, burst_avg_ms or 10**9, proxy.latency_ms, order, proxy


def _verify_sg_finalists(finalists: list[tuple[float, int, ParsedProxy]],
                         deadline: float | None = None,
                         ) -> list[DiscoveredProxy]:
    """Xác minh song song các ứng viên nhanh nhất và xếp hạng theo khả năng
    tải trang thật: càng nhiều GET song song thành công càng tốt, rồi tới
    latency trung bình của đợt burst (tốc độ tải trang thật), rồi thời gian
    GET đơn. Không loại ứng viên chậm-nhưng-dùng-được — chúng chỉ xếp sau;
    người thắng đầu danh sách, còn lại là pool dự phòng.

    ``deadline`` (monotonic) là trần cứng cho cả giai đoạn: trước đây một
    finalist treo tới hết timeout từng lớp (route test 2 chặng + burst) có
    thể giữ bước "verifying" chạy nhiều phút vượt xa ngân sách discovery —
    đúng hiện tượng spinner quay mãi của người dùng. Quá hạn thì trả về
    những ứng viên đã xác minh xong trong hạn.
    """
    if not finalists:
        return []
    ranked: list[tuple[int, int, int, int, int, DiscoveredProxy]] = []
    executor = ThreadPoolExecutor(
        max_workers=len(finalists), thread_name_prefix="ram-sg-verify")
    futures = {executor.submit(_verify_sg_finalist, item): item for item in finalists}
    try:
        remaining = (
            None if deadline is None
            else max(0.0, deadline - time.monotonic()))
        try:
            completed = (as_completed(futures, timeout=remaining)
                         if remaining is not None else as_completed(futures))
            for future in completed:
                try:
                    outcome = future.result()
                except Exception:  # noqa: BLE001, S112 - ứng viên này rớt vòng xác minh
                    continue
                if outcome is not None:
                    ranked.append(outcome)
        except TimeoutError:
            pass  # hết ngân sách: giữ những gì đã xác minh kịp
    finally:
        executor.shutdown(wait=False, cancel_futures=True)
    ranked.sort(key=lambda item: item[:5])
    return [entry for *_rank, entry in ranked]
def discover_singapore_proxy(deadline_seconds: float = 60.0,
                             progress=None, on_partial=None) -> DiscoveredProxy:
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
    collected: list[DiscoveredProxy] = []
    collected_urls: set[str] = set()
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
        if not singapore and not countries:
            # ip-api không trả lời được gì (sập/rate-limit): đừng bỏ đợt.
            # Đo trực tiếp mẫu ứng viên sống; _verify_sg_finalist vẫn ép
            # exit thật phải ở SG nên không lọt đường sai quốc gia.
            singapore = alive[:_SG_GEO_FALLBACK_SAMPLE]
        if not singapore:
            failure = (
                "No Singapore exit was confirmed among reachable proxies. "
                "Try again later or use your own Singapore proxy.")
            continue
        # SG theo geo khan hiếm (thường chỉ vài con trong đợt, như ảnh người
        # dùng gặp): lấp đầy mẫu đo bằng ứng viên sống khác. Geo đối chiếu
        # IP proxy chứ không phải exit thật nên có thể sót SG; vòng verify
        # vẫn ép exit-info phải là SG nên không lọt đường sai quốc gia.
        measure_pool = list(singapore[:_SG_MEASURE_MAX])
        if len(measure_pool) < _SG_MEASURE_MAX:
            extras = [c for c in alive
                      if countries.get(c.host) != "SG"][:_SG_MEASURE_MAX - len(measure_pool)]
            measure_pool.extend(extras)
        if progress is not None:
            progress("measuring", len(measure_pool))
        measured = _measure_sg_candidates(measure_pool, deadline)
        if not measured:
            continue
        finalists = measured[:_SG_VERIFY_MAX]
        if progress is not None:
            progress("verifying", len(finalists))
        verified = _verify_sg_finalists(finalists, deadline=deadline)
        for entry in verified:
            if entry.url not in collected_urls:
                collected_urls.add(entry.url)
                collected.append(entry)
        if on_partial is not None and collected:
            # Có winner đầu tiên verify xong: báo sớm để UI mở bridge +
            # cửa sổ login ngay, thay vì bắt người dùng chờ cả vòng dò
            # (đúng hiện tượng "quay mãi không lên web").
            try:
                on_partial(tuple(collected))
            except Exception:  # noqa: BLE001, S110 - callback UI là best-effort
                pass
        if len(collected) >= _SG_POOL_TARGET:
            break
        if collected and deadline - time.monotonic() < 15.0:
            # Đã có đường thắng trong tay mà ngân sách sắp cạn: dừng ngay
            # thay vì đốt nốt thời gian tìm thêm dự phòng.
            break
        # Pool còn mỏng (<_SG_POOL_TARGET đường đã burst-verify): còn đợt ứng
        # viên và thời gian thì dò tiếp để tích thêm dự phòng nhanh/mượt, thay
        # vì dừng lại với một proxy duy nhất — pool 1 con là nguyên nhân login
        # chết khi con đó hỏng giữa phiên dù bridge failover hoạt động đúng.
    if collected:
        winner = collected[0]
        return DiscoveredProxy(
            url=winner.url,
            latency_ms=winner.latency_ms,
            exit_ip=winner.exit_ip,
            country_code=winner.country_code,
            checked_at=winner.checked_at,
            pool=tuple(collected[1:]),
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


def validate_cached_pool(pool, timeout: float = 6.0,
                         limit: int = 6) -> list[DiscoveredProxy]:
    """Xác minh lại pool cache bằng burst song song như lúc dò tìm thật.

    Validate cũ chỉ đua một GET đơn: proxy "sống nửa vời" qua được một GET
    lẻ nhưng gục ngay dưới burst kết nối của Chromium, khiến trang login
    chết dù trạng thái hiện "ready". Ở đây tối đa ``limit`` proxy đầu được
    burst-check song song; proxy đạt >=4/6 GET xếp theo điểm mượt (trung
    bình burst + jitter), các entry còn lại giữ phía sau làm dự phòng.
    Không proxy nào đạt burst thì hạ xuống tiêu chí GET đơn như cũ (không
    bao giờ loại lựa chọn sống-duy-nhất); không proxy nào tới được
    roblox.com thì trả [] để caller dò tìm mới toàn bộ."""
    entries = [entry for entry in pool
               if clean_proxy_url(getattr(entry, "url", ""))][:limit]
    if not entries:
        return []

    def _check(entry):
        try:
            parsed = parse_proxy_url(entry.url)
        except Exception:  # noqa: BLE001 - entry cache hỏng thì bỏ qua
            return None
        successes, avg_ms, jitter_ms = _burst_check(parsed, timeout=timeout)
        return successes, avg_ms, jitter_ms, entry

    with ThreadPoolExecutor(max_workers=min(6, len(entries)),
                            thread_name_prefix="ram-sg-cacheval") as executor:
        outcomes = [item for item in executor.map(_check, entries) if item]
    good = [item for item in outcomes if item[0] >= 4]
    if good:
        good.sort(key=lambda item: (-item[0], item[1] + item[2], item[1],
                                    item[3].latency_ms))
        ranked: list[DiscoveredProxy] = [
            DiscoveredProxy(
                url=entry.url,
                latency_ms=avg_ms or entry.latency_ms,
                exit_ip=entry.exit_ip,
                country_code=entry.country_code,
                checked_at=entry.checked_at,
            )
            for _successes, avg_ms, _jitter_ms, entry in good
        ]
        good_urls = {entry.url for entry in ranked}
        ranked.extend(entry for entry in pool if entry.url not in good_urls)
        return ranked
    hit = first_reachable_proxy([entry.url for entry in entries],
                                timeout=timeout)
    if hit is None:
        return []
    url, latency_ms = hit
    head = next(entry for entry in entries if entry.url == url)
    return [
        DiscoveredProxy(
            url=head.url,
            latency_ms=latency_ms,
            exit_ip=head.exit_ip,
            country_code=head.country_code,
            checked_at=head.checked_at,
        ),
        *(entry for entry in entries if entry.url != url),
    ]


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
        _sg_cache_entry(proxy) for proxy in discovered.pool[:_SG_CACHE_BACKUPS]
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
    payload["pool"] = [_sg_cache_entry(proxy) for proxy in cleaned[1:_SG_CACHE_BACKUPS + 1]]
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
        # Cache chỉ chứa proxy public không thông tin đăng nhập; URL có
        # tài khoản/mật khẩu trong cache là bị sửa tay -> bỏ qua.
        try:
            parsed_entry = parse_proxy_url(cleaned)
        except ProxyConfigError:
            return
        if parsed_entry.username or parsed_entry.password:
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
