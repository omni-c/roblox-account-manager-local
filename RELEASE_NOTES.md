# RAM v1.6.0 — Singapore bridge now fails over mid-session: no more ERR_TUNNEL_CONNECTION_FAILED when a proxy dies

> **Only use the Singapore route feature if you are in Vietnam and Roblox blocks your IP address, or your ISP blocks roblox.com.** It is not for changing your account's country/region or bypassing age verification. RAM has no Singapore server of its own.

v1.6.0 fixes the failure from the field reports: discovery picks a winner, but minutes later that public proxy dies or starts refusing tunnels, and the already-open WebView2 window dies with `ERR_TUNNEL_CONNECTION_FAILED` (bridge 502) — even though healthy verified backups were sitting in the pool.

- **One stable bridge port, failover inside the bridge.** The loopback bridge now keeps a single stable port for the whole route session and holds the entire verified pool internally. Every CONNECT tries the preferred upstream first, then the backups in order, remembering whichever upstream last worked. When the winner changes, the pool is updated **in place** — previously the bridge restarted on a new port, stranding the running WebView2 window on a dead listener. API session checks share the same bridge and fail over identically.
- **Self-recovery from a stalled page.** If the login page still ends up `stalled` (every pooled proxy struggling), the dialog automatically triggers a fresh background discovery; the running WebView2 window picks up the new pool in place — no need to close and reopen the login window.
- Everything since v1.3.1 stays: staged parallel discovery with live progress, real-GET + burst-load ranking (never hard-rejecting slow-but-working proxies), verified pool caching and startup racing, the login-form readiness watchdog, fail-closed certificate errors while proxied, and dead routes remaining clean transport failures — never false "Session expired".

Assets:

- `RAM-1.6.0-windows-x64.zip` — the Python/Tk app as an onedir folder. **Extract the zip and run `RobloxAccountManager.exe` from the extracted folder. Keep the `_internal/` folder next to the EXE; do not move the EXE out on its own.**
- `ram-core-1.6.0-windows-x64.zip` — the Rust core binary plus its bundled web UI (`webui/`). Run `ram-core.exe` from the unzipped folder.
- `RAM-1.6.0-source.zip` — source archive of this exact tag (Python + Rust).
- `RAM-1.6.0-windows-x64.zip.sha256` / `ram-core-1.6.0-windows-x64.exe.sha256` — SHA-256 sidecars. Verify the download before running: `Get-FileHash .\RAM-1.6.0-windows-x64.zip -Algorithm SHA256` and compare.

## Giới thiệu v1.6.0

> **Chỉ sử dụng tính năng đường Singapore nếu bạn đang ở Việt Nam và bị Roblox chặn IP, hoặc ISP của bạn chặn trang roblox.com.** Tính năng này không dùng để đổi quốc gia/vùng tài khoản hay vượt xác minh tuổi. RAM không có máy chủ Singapore riêng.

Bản 1.6.0 sửa lỗi từ thực tế: dò tìm chọn được proxy thắng, nhưng vài phút sau proxy public đó chết hoặc bắt đầu từ chối mở tunnel, và cửa sổ WebView2 đang mở chết theo với `ERR_TUNNEL_CONNECTION_FAILED` (bridge 502) — dù các đường dự phòng đã xác minh vẫn nằm trong pool.

- **Một cổng bridge ổn định, failover ngay trong bridge.** Bridge loopback giờ giữ một cổng ổn định duy nhất suốt phiên route và chứa toàn bộ pool đã xác minh bên trong. Mỗi CONNECT thử upstream ưu tiên trước, rồi lần lượt các dự phòng, và ghi nhớ upstream nào vừa hoạt động. Khi proxy thắng đổi, pool được cập nhật **tại chỗ** — trước đây bridge khởi động lại ở cổng mới, khiến cửa sổ WebView2 đang mở trỏ vào listener đã chết. Kiểm tra session qua API dùng chung bridge này nên cũng failover tương tự.
- **Tự phục hồi khi trang kẹt.** Nếu trang đăng nhập vẫn rơi vào trạng thái `stalled` (mọi proxy trong pool đều đuối), hộp thoại sẽ tự kích hoạt dò mới ở nền; cửa sổ WebView2 đang mở nhận pool mới tại chỗ — không cần đóng và mở lại cửa sổ đăng nhập.
- Mọi thứ từ 1.3.1 đến nay giữ nguyên: dò theo đợt song song với tiến trình trực tiếp, xếp hạng theo GET thật + tải burst (không bao giờ loại cứng proxy chậm-nhưng-dùng-được), cache pool và đua kiểm tra khi khởi động, watchdog chờ form đăng nhập thật, lỗi chứng chỉ bị chặn khi qua proxy, và route chết vẫn là lỗi transport sạch — không bao giờ thành “hết hạn” giả.
