# RAM v1.0.1 — Singapore route with stable-port bridge failover (successor to v1.0.0)

> **Only use the Singapore route feature if you are in Vietnam and Roblox blocks your IP address, or your ISP blocks roblox.com.** It is not for changing your account's country/region or bypassing age verification. RAM has no Singapore server of its own.

v1.0.1 is the successor to v1.0.0 (the only earlier public release). It adds the opt-in Singapore network route for RAM's own WebView2 login and API traffic:

- **Custom or Auto route (Settings → Network route, OFF by default).** Paste your own Singapore HTTP/SOCKS5 proxy, or switch to **Auto** and RAM finds a working Singapore exit itself from public proxy lists: parallel list downloads, fast candidate rounds, geolocation-confirmed Singapore exits only, then real roblox.com measurements — including a parallel burst-load test the way a real browser page loads — before ranking. Discovery progress shows live under the login dialog, and slow-but-working proxies are never hard-rejected when they are the only option.
- **Verified pool + stable-port bridge failover.** The winner plus verified backups are cached and raced on startup. The loopback bridge keeps one stable port for the whole session and, when an upstream dies or refuses tunnels mid-session, fails over to the backups **inside the same bridge request** (remembering the last working upstream) — no more `ERR_TUNNEL_CONNECTION_FAILED` stranding the open login window, and API session checks fail over the same way. A login page that still stalls triggers a fresh background discovery that the running window picks up without reopening.
- **Login-form watchdog.** The WebView2 helper waits for the real login form (not just the document loaded event), reloads automatically when the page stalls, and reports honestly instead of a false "page loaded". Certificate errors fail closed while proxied, and a dead route is always a clean transport failure — never a false "Session expired".
- Everything from v1.0.0 stays: session-safety hardening, exact-cookie validation, DPAPI-encrypted storage, fail-closed backups, five UI languages/themes — plus the Windows page (window layout, anti-AFK, graphics/FPS helpers, crash watcher; all OFF by default) and the Rust core (`ram-core`), shipped alongside the Python EXE.

Assets:

- `RAM-1.0.1-windows-x64.zip` — the Python/Tk app as an onedir folder. **Extract the zip and run `RobloxAccountManager.exe` from the extracted folder. Keep the `_internal/` folder next to the EXE; do not move the EXE out on its own.**
- `ram-core-1.0.1-windows-x64.zip` — the Rust core binary plus its bundled web UI (`webui/`). Run `ram-core.exe` from the unzipped folder.
- `RAM-1.0.1-source.zip` — source archive of this exact tag (Python + Rust).
- `RAM-1.0.1-windows-x64.zip.sha256` / `ram-core-1.0.1-windows-x64.exe.sha256` — SHA-256 sidecars. Verify the download before running: `Get-FileHash .\RAM-1.0.1-windows-x64.zip -Algorithm SHA256` and compare.

## Giới thiệu v1.0.1

> **Chỉ sử dụng tính năng đường Singapore nếu bạn đang ở Việt Nam và bị Roblox chặn IP, hoặc ISP của bạn chặn trang roblox.com.** Tính năng này không dùng để đổi quốc gia/vùng tài khoản hay vượt xác minh tuổi. RAM không có máy chủ Singapore riêng.

Bản 1.0.1 là bản kế thừa của 1.0.0 (bản phát hành công khai trước đó duy nhất). Bản này bổ sung đường Singapore tùy chọn cho lưu lượng WebView2 đăng nhập và API của chính RAM:

- **Đường tùy chỉnh hoặc Tự động (Cài đặt → Đường mạng, mặc định TẮT).** Dán proxy HTTP/SOCKS5 Singapore của riêng bạn, hoặc chuyển sang **Tự động** để RAM tự tìm một exit Singapore đang hoạt động từ danh sách proxy công khai: tải danh sách song song, dò ứng viên theo đợt nhanh, chỉ giữ exit được định vị là Singapore, rồi đo tải thật qua roblox.com — kể cả kiểm tra tải burst song song như cách trình duyệt tải trang thật — trước khi xếp hạng. Tiến trình dò hiển thị trực tiếp dưới hộp thoại đăng nhập, và proxy chậm-nhưng-dùng-được không bao giờ bị loại cứng khi đó là lựa chọn duy nhất.
- **Pool đã xác minh + bridge cổng ổn định tự chuyển đường.** Proxy thắng cùng các đường dự phòng đã xác minh được lưu cache và đua kiểm tra khi khởi động. Bridge loopback giữ một cổng ổn định suốt phiên và khi một upstream chết hoặc từ chối mở tunnel giữa phiên, nó chuyển sang dự phòng **ngay trong cùng yêu cầu** (ghi nhớ upstream vừa hoạt động) — không còn lỗi `ERR_TUNNEL_CONNECTION_FAILED` làm kẹt cửa sổ đăng nhập đang mở, và kiểm tra session qua API cũng chuyển đường tương tự. Trang đăng nhập vẫn bị kẹt sẽ tự kích hoạt dò mới ở nền mà cửa sổ đang mở nhận được tại chỗ.
- **Watchdog form đăng nhập.** Helper WebView2 chờ form đăng nhập thật (không chỉ sự kiện tài liệu đã tải), tự tải lại khi trang kẹt và báo cáo trung thực thay vì “trang đã tải” giả. Lỗi chứng chỉ bị chặn khi qua proxy, và route chết luôn là lỗi transport sạch — không bao giờ thành “hết hạn” giả.
- Mọi thứ của 1.0.0 giữ nguyên: tăng cứng bảo mật session, kiểm chứng cookie chính xác, lưu trữ mã hóa DPAPI, backup đóng kín, năm ngôn ngữ/giao diện — cộng thêm trang Windows (bố cục cửa sổ, anti-AFK, trợ thủ đồ họa/FPS, theo dõi crash; tất cả mặc định TẮT) và Rust core (`ram-core`) phát hành kèm EXE Python.
