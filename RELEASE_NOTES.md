# RAM v1.5.0 — Singapore route: proxies must survive a real page load, WebView waits for the actual login form

> **Only use the Singapore route feature if you are in Vietnam and Roblox blocks your IP address, or your ISP blocks roblox.com.** It is not for changing your account's country/region or bypassing age verification. RAM has no Singapore server of its own.

v1.5.0 attacks the remaining failure mode from the field: discovery succeeds and the document arrives, but the WebView2 window stays a dark shell — the login form never appears because public proxies collapse under the dozens of parallel requests a real Chromium page load makes.

- **Burst-load ranking.** Finalists are now tested with six concurrent roblox.com GETs (one tunnel each), mirroring how Chromium loads the login page. Proxies that pass a single GET but die under parallel load are ranked below proxies that sustain full loads — while still never hard-rejecting a slow-but-working exit when it is the only option (the v1.4.1 lesson).
- **Readiness watchdog.** The login helper no longer trusts the document `loaded` event alone: it waits (via JS) for the actual password field before reporting "loaded", automatically reloading up to three times while the SPA stalls, and falls back to the document signal if the JS bridge is unavailable. The dialog therefore no longer claims "page loaded" over a blank window.
- **Bridge churn fix.** When Chromium cancels requests during heavy page loads, the loopback bridge now closes the upstream socket immediately instead of leaving pump threads blocked for up to 30 s, with a doubled listen backlog.

Everything else stays: staged parallel discovery with live stage progress, verified pool failover, custom-proxy mode, fail-closed certificate errors while proxied, and dead routes remaining clean transport failures — never false expiries.

Assets:

- `RAM-1.5.0-windows-x64.zip` — the Python/Tk app as an onedir folder. **Extract the zip and run `RobloxAccountManager.exe` from the extracted folder. Keep the `_internal/` folder next to the EXE; do not move the EXE out on its own.**
- `ram-core-1.5.0-windows-x64.zip` — the Rust core binary plus its bundled web UI (`webui/`). Run `ram-core.exe` from the unzipped folder.
- `RAM-1.5.0-source.zip` — source archive of this exact tag (Python + Rust).
- `RAM-1.5.0-windows-x64.zip.sha256` / `ram-core-1.5.0-windows-x64.exe.sha256` — SHA-256 sidecars. Verify the download before running: `Get-FileHash .\RAM-1.5.0-windows-x64.zip -Algorithm SHA256` and compare.

## Giới thiệu v1.5.0

> **Chỉ sử dụng tính năng đường Singapore nếu bạn đang ở Việt Nam và bị Roblox chặn IP, hoặc ISP của bạn chặn trang roblox.com.** Tính năng này không dùng để đổi quốc gia/vùng tài khoản hay vượt xác minh tuổi. RAM không có máy chủ Singapore riêng.

Bản 1.5.0 xử lý lỗi còn lại ngoài thực tế: dò proxy thành công, HTML đã về, nhưng cửa sổ WebView2 vẫn là khung tối trống — form đăng nhập không bao giờ hiện vì proxy public gục trước hàng chục request song song mà một lần tải trang Chromium thật tạo ra.

- **Xếp hạng theo tải song song (burst).** Ứng viên cuối giờ được kiểm tra bằng sáu GET roblox.com đồng thời (mỗi GET một tunnel riêng), mô phỏng cách Chromium tải trang đăng nhập. Proxy qua được một GET lẻ nhưng chết khi tải song song sẽ bị xếp hạng dưới proxy chịu tải được trang đầy đủ — đồng thời vẫn không loại cứng proxy chậm-nhưng-dùng-được khi đó là lựa chọn duy nhất (bài học từ 1.4.1).
- **Watchdog chờ sẵn sàng thật.** Helper đăng nhập không còn tin riêng sự kiện `loaded` của document: nó chờ (qua JS) ô mật khẩu xuất hiện thật rồi mới báo "đã tải", tự tải lại tối đa ba lần trong lúc SPA bị kẹt, và fallback về tín hiệu document nếu JS bridge không sẵn sàng. Hộp thoại vì thế không còn báo "page loaded" trên một cửa sổ trống.
- **Sửa nghẽn tài nguyên bridge.** Khi Chromium hủy request trong lúc tải trang nặng, bridge loopback giờ đóng socket upstream ngay lập tức thay vì để luồng bơm chiều về treo tới 30 giây, kèm backlog gấp đôi.

Mọi thứ còn lại giữ nguyên: dò theo đợt song song với tiến trình trực tiếp, pool dự phòng tự đổi, chế độ proxy tự nhập, lỗi chứng chỉ bị chặn khi qua proxy, và route chết vẫn là lỗi transport sạch — không bao giờ thành “hết hạn” giả.
