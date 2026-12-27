# Helper/process boundaries intentionally contain and sanitize unexpected failures.
# ruff: noqa: BLE001
"""Process riêng cho Roblox WebView2 login.

Cookie được mã hoá DPAPI trước khi ghi result; profile tạm bị xoá.
Không in cookie ra stdout/log và không truyền cookie qua command line.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import threading
import time
from collections.abc import Iterable
from http.cookies import SimpleCookie
from pathlib import Path

from ram_app.browser_login import PAGE_STATE_ENV_VAR
from ram_app.core import (
    COOKIE_NAME,
    RobloxAPI,
    SimpleCrypto,
    _atomic_write_bytes,
    get_config_dir,
    normalize_cookie,
    redact_text,
    safe_exception,
    validate_latest_cookie,
    validation_covers_cookie,
)
from ram_app.network_route import (
    ROUTE_ENV_VAR,
    clean_proxy_url,
    ensure_bridge,
    stop_route_bridge,
)


def _inside_config(path: Path, prefix: str, suffix: str = "") -> bool:
    try:
        config = get_config_dir().resolve()
        resolved = path.resolve()
        return (
            resolved.parent == config
            and resolved.name.startswith(prefix)
            and (not suffix or resolved.suffix == suffix)
        )
    except Exception:
        return False


def _domain_allowed(domain: str) -> bool:
    domain = (domain or "").lower().lstrip(".")
    # pywebview 6.2.1 EdgeChromium expose Domain; fail closed nếu thiếu/khác Roblox.
    return domain == "roblox.com" or domain.endswith(".roblox.com")


def extract_roblosecurity(cookies: Iterable) -> str | None:
    """Hỗ trợ SimpleCookie của pywebview 6.x và dict/object ở phiên bản khác."""
    for jar in cookies:
        entries = []
        if isinstance(jar, SimpleCookie):
            entries = [(name, jar[name].value, jar[name]["domain"]) for name in jar]
        elif isinstance(jar, dict):
            if "name" in jar:
                entries = [(jar.get("name"), jar.get("value", ""), jar.get("domain", ""))]
            else:
                entries = [(name, value, "") for name, value in jar.items()]
        else:
            entries = [(
                getattr(jar, "name", ""),
                getattr(jar, "value", ""),
                getattr(jar, "domain", ""),
            )]
        for name, value, domain in entries:
            if name != COOKIE_NAME or not _domain_allowed(str(domain or "")):
                continue
            try:
                return normalize_cookie(str(value or ""))
            except Exception:  # noqa: S112
                continue
    return None


def capture_validated_cookie(window, stop: threading.Event, api=None,
                             poll_interval: float = 0.5, captured: list | None = None) -> str | None:
    """Keep WebView open until Roblox validates the exact captured credential.

    A premature/expired cookie is not a successful login and never closes the
    window. Failures back off exponentially to avoid hammering Roblox while the
    user completes password, CAPTCHA or 2FA. Real API results must carry exact
    ``validated_cookie`` provenance; legacy no-provenance fakes are not enough.
    """
    api = api or RobloxAPI(timeout=10.0, attempts=2)
    last_cookie = None
    failures = 0
    while not stop.is_set():
        try:
            cookie = extract_roblosecurity(window.get_cookies())
        except Exception:
            cookie = None
        if not cookie:
            last_cookie = None
            failures = 0
            stop.wait(max(0.0, poll_interval))
            continue
        if cookie != last_cookie:
            last_cookie = cookie
            failures = 0
        try:
            result = validate_latest_cookie(api, cookie)
            candidate = result.rotated_cookie or result.validated_cookie or cookie
            if (result.ok and result.validated_cookie
                    and validation_covers_cookie(result, candidate)):
                candidate = normalize_cookie(candidate)
                # Append before destroy: webview.start() may return immediately,
                # and run() must not race the monitor and miss the capture.
                if captured is not None:
                    captured.append(candidate)
                try:
                    window.destroy()
                except Exception:  # noqa: S110
                    # The capture is already committed; destruction is best-effort.
                    pass
                stop.set()
                return candidate
        except Exception:  # noqa: S110
            # Validation errors use the same bounded backoff as inconclusive results.
            pass
        failures += 1
        exponent = min(max(0, failures - 1), 4)
        delay = min(30.0, max(0.0, poll_interval) * (2 ** exponent))
        stop.wait(delay)
    return None


def _write_result(path: Path, payload: dict) -> None:
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    _atomic_write_bytes(path, data)


def _remove_profile(path: Path) -> None:
    for _ in range(8):
        try:
            shutil.rmtree(str(path), ignore_errors=True)
            if not path.exists():
                return
        except OSError:
            pass
        time.sleep(0.15)


def _page_state_path() -> Path | None:
    """Đường dẫn file trạng thái tải trang từ env; chỉ chấp nhận file nằm
    trực tiếp trong thư mục cấu hình an toàn với tiền tố web-login-."""
    raw = os.environ.get(PAGE_STATE_ENV_VAR, "")
    if not raw:
        return None
    path = Path(raw)
    return path if _inside_config(path, "web-login-", ".txt") else None


def _watch_page_loading(window, loaded: threading.Event, stop: threading.Event,
                        write_state, url: str = "https://www.roblox.com/login",
                        first_wait: float = 20.0, max_reloads: int = 3,
                        ready_wait: float = 30.0, ready_poll: float = 2.0,
                        is_ready=None, is_error=None,
                        max_error_reloads: int = 12, error_reload_delay: float = 0.0) -> None:
    """Tự tải lại trang nếu WebView chưa sẵn sàng để đăng nhập.

    Sự kiện ``loaded`` của pywebview chỉ có nghĩa document đã tải xong. Qua
    proxy public chậm, form đăng nhập (SPA) có thể mãi không hiện dù document
    đã về — khi đó ``is_ready`` (kiểm tra JS: ô mật khẩu tồn tại) là tín hiệu
    thật; watchdog chờ thêm tới ``ready_wait`` giây cho ứng dụng sẵn sàng rồi
    mới ghi "loaded". JS bridge hỏng liên tục thì fallback về tín hiệu
    document. Hết số lần tải lại mà vẫn chưa sẵn sàng thì ghi "stalled".

    Ngoài ra ``is_error`` phát hiện trang lỗi của trình duyệt ("can't reach
    this page" / ERR_* khi CONNECT qua bridge thất bại): watchdog tải lại
    ngay thay vì chờ hết ``ready_wait``, với ngân sách riêng
    ``max_error_reloads`` lần — bridge có thể đã tự chuyển đường/dò lại pool
    trong lúc đó nên lần tải sau thường qua được. JS chết hẳn ngay từ đầu
    (chưa từng thăm dò thành công lần nào) cũng đi đường tải lại này thay
    vì báo "loaded" giả trên một trang lỗi."""
    reloads = 0
    error_reloads = 0
    while not stop.is_set():
        if not loaded.is_set():
            if loaded.wait(first_wait):
                pass  # document xong; xuống kiểm tra ứng dụng sẵn sàng
            elif stop.is_set():
                return
            else:
                if reloads >= max_reloads:
                    write_state("stalled")
                    return
                reloads += 1
                write_state("loading")
                try:
                    window.load_url(url)
                except Exception:  # noqa: S110 - watchdog là best-effort, không được làm hỏng login
                    pass
                continue
        if is_ready is None and is_error is None:
            write_state("loaded")
            return
        deadline = time.monotonic() + max(0.0, ready_wait)
        js_failures = 0
        probe_ok_ever = False
        reload_reason = "not_ready"
        while not stop.is_set() and time.monotonic() < deadline:
            if is_error is not None:
                try:
                    if bool(is_error()):
                        reload_reason = "error_page"
                        break
                    probe_ok_ever = True
                    js_failures = 0
                except Exception:
                    js_failures += 1
                    if js_failures >= 3:
                        if probe_ok_ever:
                            write_state("loaded")
                            return
                        reload_reason = "error_page"
                        break
            if is_ready is not None:
                try:
                    ready = bool(is_ready())
                    js_failures = 0
                    probe_ok_ever = True
                except Exception:
                    ready = False
                    if is_error is None:
                        js_failures += 1
                        if js_failures >= 3:
                            write_state("loaded")
                            return
                if ready:
                    write_state("loaded")
                    return
            if stop.wait(max(0.0, ready_poll)):
                return
        if stop.is_set():
            return
        if reload_reason == "error_page":
            if error_reloads >= max_error_reloads:
                write_state("stalled")
                return
            error_reloads += 1
        else:
            if reloads >= max_reloads:
                write_state("stalled")
                return
            reloads += 1
        write_state("loading")
        loaded.clear()
        try:
            window.load_url(url)
        except Exception:  # noqa: S110 - watchdog là best-effort, không được làm hỏng login
            pass
        if reload_reason == "error_page" and error_reload_delay > 0:
            # Nghỉ tăng dần giữa các lần tải lại trang lỗi: proxy/bridge đang
            # nghẹt hoặc đang dò lại pool — nạp lại ngay chỉ đốt ngân sách
            # tải lại vào cùng một cửa chết. Cơ số, gấp đôi, trần 8 giây.
            delay = min(8.0, error_reload_delay * (2 ** max(0, error_reloads - 1)))
            if stop.wait(delay):
                return


def _install_edgechromium_proxy_args(proxy_arg: str) -> bool:
    """Gắn ``--proxy-server`` vào WebView2 của pywebview 6.2.1 (pinned).

    pywebview 6.2.1 tự đặt ``props.AdditionalBrowserArguments =
    '--disable-features=ElasticOverscroll'`` trong ``EdgeChrome.__init__``
    nên biến môi trường ``WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS`` bị ghi đè
    và vô hiệu. Helper thay thế ``__init__`` bằng bản sao y hệt của 6.2.1,
    chỉ cộng thêm proxy flag; mọi hằng/tham chiếu đều lấy từ module gốc nên
    nếu bản pywebview khác cấu trúc thì hàm trả False (fail-closed) thay vì
    lặng lẽ mở cửa sổ đi đường thẳng.
    """
    try:
        import webview.platforms.edgechromium as edge

        required = (
            "EdgeChrome", "WebView2", "CoreWebView2CreationProperties",
            "webview_settings", "_state", "logger", "get_app_root",
            "Semaphore", "TaskScheduler", "WinForms", "Color", "DEFAULT_HTML",
        )
        if any(not hasattr(edge, name) for name in required):
            return False
        if getattr(edge.EdgeChrome.__init__, "_ram_proxy_patched", False):
            return True

        def patched_init(self, form, window, cache_dir):
            self.pywebview_window = window
            self.webview = edge.WebView2()
            props = edge.CoreWebView2CreationProperties()

            runtime_path = edge.webview_settings["WEBVIEW2_RUNTIME_PATH"]
            if runtime_path:
                if not os.path.isabs(runtime_path):
                    runtime_path = os.path.join(edge.get_app_root(), runtime_path)
                if os.path.exists(runtime_path):
                    props.BrowserExecutableFolder = runtime_path
                    edge.logger.debug(f"Using custom WebView2 runtime: {runtime_path}")
                else:
                    edge.logger.warning(
                        f"Custom WebView2 runtime path does not exist: {runtime_path}. "
                        "Using system WebView2."
                    )

            props.UserDataFolder = cache_dir
            self.user_data_folder = props.UserDataFolder
            props.set_IsInPrivateModeEnabled(edge._state["private_mode"])
            args = f"--disable-features=ElasticOverscroll {proxy_arg}"
            if edge.webview_settings["ALLOW_FILE_URLS"]:
                args += " --allow-file-access-from-files"
            if edge.webview_settings["REMOTE_DEBUGGING_PORT"] is not None:
                args += (
                    f" --remote-debugging-port={edge.webview_settings['REMOTE_DEBUGGING_PORT']}"
                )
            props.AdditionalBrowserArguments = args

            self.webview.CreationProperties = props

            self.form = form
            form.Controls.Add(self.webview)

            self.js_results = {}
            self.js_result_semaphore = edge.Semaphore(0)
            self.webview.Dock = edge.WinForms.DockStyle.Fill
            self.webview.BringToFront()
            self.webview.CoreWebView2InitializationCompleted += self.on_webview_ready
            self.webview.NavigationStarting += self.on_navigation_start
            self.webview.NavigationCompleted += self.on_navigation_completed
            self.webview.WebMessageReceived += self.on_script_notify
            self.syncContextTaskScheduler = (
                edge.TaskScheduler.FromCurrentSynchronizationContext()
            )
            self.webview.DefaultBackgroundColor = edge.Color.FromArgb(
                255,
                int(window.background_color.lstrip("#")[0:2], 16),
                int(window.background_color.lstrip("#")[2:4], 16),
                int(window.background_color.lstrip("#")[4:6], 16),
            )

            if window.transparent:
                self.webview.DefaultBackgroundColor = edge.Color.Transparent

            self.url = None
            self.ishtml = False
            self.html = edge.DEFAULT_HTML

            self.webview.EnsureCoreWebView2Async(None)

        patched_init._ram_proxy_patched = True  # type: ignore[attr-defined]
        edge.EdgeChrome.__init__ = patched_init

        # Fail closed on certificate errors while proxied: pywebview's
        # default handler AlwaysAllow would let an untrusted upstream proxy
        # MITM the login page. Cancel instead (best-effort enum lookup).
        cancel_action = getattr(
            edge, "CoreWebView2ServerCertificateErrorAction", None)
        if cancel_action is not None:
            cancel_value = getattr(cancel_action, "Cancel", None)

            def _reject_certificate(self, _sender, args):
                if cancel_value is not None:
                    try:
                        args.set_Action(cancel_value)
                    except Exception:  # noqa: S110
                        pass

            edge.EdgeChrome.on_certificate_error = _reject_certificate
        return True
    except Exception:
        return False


def run(result_path: Path, profile_path: Path, proxy_url: str | None = None) -> int:
    if not _inside_config(result_path, "web-login-", ".json"):
        raise ValueError("The result path is outside the app safe directory.")
    if not _inside_config(profile_path, "webview-"):
        raise ValueError("The profile path is outside the app safe directory.")

    # Route Singapore đóng gói trong env của process con (không nằm trên argv).
    # Proxy được bật tường minh bởi người dùng; không áp dụng được vào WebView2
    # thì fail-closed (báo lỗi) thay vì lặng lẽ đi đường thẳng từ IP Việt Nam.
    route_proxy = clean_proxy_url(
        os.environ.get(ROUTE_ENV_VAR, "") if proxy_url is None else proxy_url)
    crypto = SimpleCrypto()
    captured = []
    stop = threading.Event()
    profile_path.mkdir(parents=True, exist_ok=False)
    try:
        # Wheel pywebview 6.2.1 đóng gói WebView2 assemblies cho .NET Framework.
        # Phải chọn netfx TRƯỚC khi import clr/webview; Windows 10/11 thường có sẵn 4.8.
        os.environ["PYTHONNET_RUNTIME"] = "netfx"
        import clr  # noqa: F401
        import webview

        api = None
        if route_proxy:
            bridge = ensure_bridge(route_proxy)
            proxy_arg = (
                f"--proxy-server={bridge.local_url} "
                "--proxy-bypass-list=<-loopback>"
            )
            if not _install_edgechromium_proxy_args(proxy_arg):
                raise RuntimeError(
                    "Could not apply the Singapore proxy to WebView2 in this build.")
            api = RobloxAPI(timeout=10.0, attempts=2, proxy_url=route_proxy)

        window = webview.create_window(
            "Roblox Login - Roblox Account Manager",
            "https://www.roblox.com/login",
            width=520,
            height=720,
            min_size=(380, 500),
            background_color="#0B1220",
        )

        # Theo dõi tiến độ tải trang để hộp login hiển thị trực tiếp và tự
        # tải lại khi trang kẹt (thường gặp với proxy public chậm). Mọi lỗi
        # ở phần này đều bị bỏ qua — tuyệt đối không làm hỏng luồng đăng nhập.
        state_path = _page_state_path()
        page_loaded = threading.Event()

        def write_page_state(text: str) -> None:
            if state_path is None:
                return
            try:
                _atomic_write_bytes(state_path, text.encode("utf-8"))
            except Exception:  # noqa: S110 - trạng thái trang chỉ để hiển thị
                pass

        write_page_state("loading")
        try:
            def _on_page_loaded(*_args: object) -> None:
                page_loaded.set()

            window.events.loaded += _on_page_loaded
        except Exception:  # noqa: S110 - thiếu loaded event thì bỏ qua theo dõi
            pass

        def page_ready() -> bool:
            # Form đăng nhập Roblox có ô mật khẩu. HTML về nhưng SPA chưa
            # bootstrap xong (proxy chậm, request song song rớt) thì ô này
            # chưa tồn tại — watchdog coi là chưa sẵn sàng và tự tải lại.
            return bool(window.evaluate_js(
                "!!document.querySelector('input[type=\"password\"]')"))

        def page_is_error() -> bool:
            # Trang lỗi của Chromium khi CONNECT qua bridge thất bại
            # ("Hmmm... can't reach this page" / ERR_TUNNEL_CONNECTION_FAILED).
            # JS vẫn chạy được trên trang lỗi trong WebView2 nên thăm dò được
            # tiêu đề/nội dung nhìn thấy để tải lại ngay, thay vì chờ hết
            # ready_wait rồi mới reload như trang chậm thông thường.
            return bool(window.evaluate_js(
                "new RegExp('ERR_[A-Z_]+|can.t reach this page|"
                "This site can.t be reached','i').test("
                "(document.title||'')+' '+(document.body?document.body.innerText:'')"
                ".slice(0,500))"))

        threading.Thread(
            target=_watch_page_loading,
            args=(window, page_loaded, stop, write_page_state),
            kwargs={"is_ready": page_ready, "is_error": page_is_error,
                    "error_reload_delay": 1.0},
            name="roblox-page-watchdog", daemon=True,
        ).start()

        def monitor() -> None:
            cookie = capture_validated_cookie(window, stop, api=api, captured=captured)
            if cookie:
                # Best-effort second destroy if the first call raced navigation.
                try:
                    window.destroy()
                except Exception:  # noqa: S110
                    pass

        threading.Thread(target=monitor, name="roblox-cookie-monitor", daemon=True).start()
        try:
            webview.start(
                gui="edgechromium",
                private_mode=True,
                storage_path=str(profile_path),
                debug=False,
            )
        finally:
            stop.set()

        if captured:
            _write_result(result_path, {"ok": True, "cookie_enc": crypto.encrypt(captured[0])})
        else:
            _write_result(result_path, {
                "ok": False,
                "cancelled": True,
                "error": "The login window was closed before a cookie was captured.",
            })
        return 0
    except Exception as exc:
        message = safe_exception(exc)
        if "runtime" in message.lower() or "clr" in message.lower() or "dotnet" in message.lower():
            message += ". .NET Framework 4.7.2+ and Microsoft Edge WebView2 Runtime are required."
        try:
            _write_result(result_path, {"ok": False, "error": redact_text(message, 400)})
            return 0
        except Exception:
            return 2
    finally:
        stop.set()
        stop_route_bridge()
        _remove_profile(profile_path)


def main(argv: list | None = None) -> int:
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--result-path", required=True)
    parser.add_argument("--profile-dir", required=True)
    args = parser.parse_args(argv)
    try:
        return run(Path(args.result_path), Path(args.profile_dir))
    except Exception:
        # Không in stack trace vì process được chạy với stdout/stderr DEVNULL.
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
