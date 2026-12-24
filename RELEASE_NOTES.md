# RAM v1.4.1 — Fix: Auto Singapore discovery no longer rejects every proxy on slow networks

> **Only use the Singapore route feature if you are in Vietnam and Roblox blocks your IP address, or your ISP blocks roblox.com.** It is not for changing your account's country/region or bypassing age verification. RAM has no Singapore server of its own.

v1.4.1 is a focused fix release for the v1.4.0 Auto discovery overhaul:

- **Discovery accepts slow-but-working proxies again.** v1.4.0 measured each candidate with two keep-alive GETs and hard-rejected any finalist whose real roblox.com GET took over 6 seconds. On real-world Vietnamese connections to public Singapore proxies that rejected *everything* ("Singapore proxies were found but none stayed up through roblox.com"), even though the same proxies worked — slowly — in v1.3.1. Verification now uses a single browser-like GET and **ranks** candidates by real download time instead of rejecting slow ones: the fastest working exit wins, slower verified exits stay in the pool as fallbacks, and timeouts are back to generous values (10 s verify, 60 s overall).
- **The login dialog now updates live while searching.** Progress refreshes every 300 ms with the current discovery stage, the stale cached proxy is no longer shown as if active during a search, and opening Web login revalidates the cached pool first whenever the last check is over 10 minutes old — so you no longer open WebView2 against a possibly-dead cached exit.
- Everything else from v1.4.0 stays: staged parallel discovery, verified pool failover, WebView2 page-load watchdog with automatic reloads, fail-closed certificate errors while proxied, and a dead route remaining a clean transport failure — never a false "Session expired".

Assets:

- `RAM-1.4.1-windows-x64.zip` — the Python/Tk app as an onedir folder. **Extract the zip and run `RobloxAccountManager.exe` from the extracted folder. Keep the `_internal/` folder next to the EXE; do not move the EXE out on its own.**
- `ram-core-1.4.1-windows-x64.zip` — the Rust core binary plus its bundled web UI (`webui/`). Run `ram-core.exe` from the unzipped folder.
- `RAM-1.4.1-source.zip` — source archive of this exact tag (Python + Rust).
- `RAM-1.4.1-windows-x64.zip.sha256` / `ram-core-1.4.1-windows-x64.exe.sha256` — SHA-256 sidecars. Verify the download before running: `Get-FileHash .\RAM-1.4.1-windows-x64.zip -Algorithm SHA256` and compare.

## Giới thiệu v1.4.1

> **Chỉ sử dụng tính năng đường Singapore nếu bạn đang ở Việt Nam và bị Roblox chặn IP, hoặc ISP của bạn chặn trang roblox.com.** Tính năng này không dùng để đổi quốc gia/vùng tài khoản hay vượt xác minh tuổi. RAM không có máy chủ Singapore riêng.

Bản 1.4.1 là bản sửa tập trung cho đợt nâng cấp dò proxy ở 1.4.0:

- **Dò proxy chấp nhận lại cả proxy chậm-nhưng-dùng-được.** Bản 1.4.0 đo mỗi ứng viên bằng hai GET trên cùng một kết nối và loại cứng mọi ứng viên có GET thật tới roblox.com quá 6 giây. Trên mạng Việt Nam thật qua proxy Singapore public, cách này loại **hết mọi ứng viên** ("Singapore proxies were found but none stayed up through roblox.com"), dù các proxy đó vẫn dùng được — chậm — như ở bản 1.3.1. Việc xác minh giờ dùng một GET duy nhất kiểu trình duyệt và **xếp hạng** ứng viên theo thời gian tải thật thay vì loại bỏ ứng viên chậm: đường ra dùng được nhanh nhất thắng, các đường chậm hơn đã xác minh vẫn ở lại pool để dự phòng, timeout nới lại rộng rãi (xác minh 10 giây, tổng thể 60 giây).
- **Hộp đăng nhập cập nhật trực tiếp trong lúc dò.** Tiến trình làm mới mỗi 300 ms kèm bước đang chạy, proxy cache cũ không còn bị hiển thị như đang hiệu lực trong lúc tìm mới, và mở Web login sẽ đua kiểm tra lại pool cache trước nếu lần kiểm tra cuối đã quá 10 phút — không còn mở WebView2 bằng proxy cache có thể đã chết.
- Mọi thứ còn lại của 1.4.0 giữ nguyên: dò theo đợt song song, pool dự phòng tự đổi, watchdog tải trang WebView2 với tự tải lại, lỗi chứng chỉ bị chặn khi qua proxy, và route chết vẫn là lỗi transport sạch — không bao giờ thành “Session expired” giả.
