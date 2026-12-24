# RAM v1.3.0 — Optional Singapore route for Web login (fixes "must use a VPN to reach roblox.com")

v1.3.0 adds an opt-in **Singapore network route** so users whose ISP blocks the global roblox.com site no longer need a separate system-wide VPN just to sign in from RAM:

- **Settings → Network route — Singapore proxy** (OFF by default): paste your own Singapore proxy (`http://host:port` or `socks5://user:pass@host:port`). RAM routes the WebView2 login window and all API checks/launch tickets through a local loopback bridge to it.
- **Test route** button: shows the exit IP/country (so you can confirm it really exits in Singapore) and whether roblox.com answers, before you rely on it.
- Works for HTTP/HTTPS/SOCKS5 proxies with or without auth. A dead route is a clean transport failure (session stays "unknown", never a false "Session expired"). The proxy password stays on this PC (settings.json) and out of logs; it is never passed on the helper's command line.
- RAM has **no Singapore server of its own** and ships with no proxy — the route uses the proxy/VPS you supply. The Roblox game client itself still connects directly, as before.

Assets:

- `RAM-1.3.0-windows-x64.zip` — the Python/Tk app as an onedir folder. **Extract the zip and run `RobloxAccountManager.exe` from the extracted folder. Keep the `_internal/` folder next to the EXE; do not move the EXE out on its own.**
- `ram-core-1.3.0-windows-x64.zip` — the Rust core binary plus its bundled web UI (`webui/`). Run `ram-core.exe` from the unzipped folder.
- `RAM-1.3.0-source.zip` — source archive of this exact tag (Python + Rust).
- `RAM-1.3.0-windows-x64.zip.sha256` / `ram-core-1.3.0-windows-x64.exe.sha256` — SHA-256 sidecars. Verify the download before running: `Get-FileHash .\RAM-1.3.0-windows-x64.zip -Algorithm SHA256` and compare.

## Giới thiệu v1.3.0

Bản 1.3.0 thêm **đường mạng Singapore tùy chọn** để người dùng bị ISP chặn trang roblox.com toàn cầu không còn phải bật VPN toàn hệ thống chỉ để đăng nhập trong RAM:

- **Settings → Đường mạng — proxy Singapore** (mặc định TẮT): dán proxy Singapore của riêng bạn (`http://host:port` hoặc `socks5://user:pass@host:port`). RAM cho cửa sổ WebView2 login và mọi lần kiểm tra API/lấy ticket khởi chạy đi qua bridge loopback tới proxy đó.
- Nút **Kiểm tra đường mạng**: báo IP/nước thoát ra (để xác nhận đường ra thật sự ở Singapore) và roblox.com có trả lời hay không, trước khi bạn dùng thật.
- Dùng được với proxy HTTP/HTTPS/SOCKS5, có hoặc không có mật khẩu. Route chết thì là lỗi transport sạch (phiên vẫn “chưa kết luận”, không bao giờ thành “Session expired” giả). Mật khẩu proxy chỉ nằm trên máy này (settings.json), không vào log và không nằm trên dòng lệnh của helper.
- RAM **không có máy chủ Singapore riêng** và không kèm proxy nào — đường mạng dùng proxy/VPS do bạn tự cung cấp. Riêng game client Roblox vẫn kết nối trực tiếp như trước.
