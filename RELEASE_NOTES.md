# RAM v1.4.0 — Singapore route, rebuilt for speed: seconds to connect, pages that actually load

> **Only use the Singapore route feature if you are in Vietnam and Roblox blocks your IP address, or your ISP blocks roblox.com.** It is not for changing your account's country/region or bypassing age verification. RAM has no Singapore server of its own.

v1.4.0 is a full upgrade of the Auto Singapore route after reports that finding a proxy was slow and that some discovered proxies accepted the connection but could not load the Roblox login page:

- **Seconds, not minutes, to connect.** Proxy lists download in parallel, candidates are scanned in fast 240-proxy rounds that stop at the first working round, and finalists are verified concurrently. Discovery starts in the background at app launch, and the login dialog shows live per-stage progress underneath (loading lists → probing → measuring roblox.com speed → verifying).
- **Only proxies that can really load Roblox win.** Candidates are now ranked by an actual roblox.com download through the tunnel (TLS + real GETs), and any finalist whose real GET is slower than 6 seconds is rejected — the "half-dead" public proxies that CONNECT quickly but then crawl or stall mid-page no longer get picked.
- **Verified pool + instant failover.** The winner and up to three verified backups are cached; startup and refreshes race the whole pool in parallel and switch to a backup immediately when the current exit dies, instead of rescanning from scratch.
- **Self-healing WebView2.** The login dialog now shows whether the Roblox page is loading/loaded/stalled, and the WebView automatically reloads up to three times if a slow upstream stalls the first load — no more silently blank login windows.
- Custom mode from v1.3.0 (paste your own proxy) is unchanged; the route is still OFF by default, certificate errors fail closed while proxied, and a dead route stays a clean transport failure — never a false "Session expired".

Assets:

- `RAM-1.4.0-windows-x64.zip` — the Python/Tk app as an onedir folder. **Extract the zip and run `RobloxAccountManager.exe` from the extracted folder. Keep the `_internal/` folder next to the EXE; do not move the EXE out on its own.**
- `ram-core-1.4.0-windows-x64.zip` — the Rust core binary plus its bundled web UI (`webui/`). Run `ram-core.exe` from the unzipped folder.
- `RAM-1.4.0-source.zip` — source archive of this exact tag (Python + Rust).
- `RAM-1.4.0-windows-x64.zip.sha256` / `ram-core-1.4.0-windows-x64.exe.sha256` — SHA-256 sidecars. Verify the download before running: `Get-FileHash .\RAM-1.4.0-windows-x64.zip -Algorithm SHA256` and compare.

## Giới thiệu v1.4.0

> **Chỉ sử dụng tính năng đường Singapore nếu bạn đang ở Việt Nam và bị Roblox chặn IP, hoặc ISP của bạn chặn trang roblox.com.** Tính năng này không dùng để đổi quốc gia/vùng tài khoản hay vượt xác minh tuổi. RAM không có máy chủ Singapore riêng.

Bản 1.4.0 nâng cấp toàn diện đường Singapore chế độ Tự động sau khi có phản hồi rằng dò proxy quá lâu và một số proxy dò được nhận kết nối nhưng không tải nổi trang đăng nhập Roblox:

- **Kết nối trong vài giây thay vì vài phút.** Danh sách proxy được tải song song, ứng viên được quét theo đợt 240 proxy nhanh và dừng ngay ở đợt đầu tiên thành công, các ứng viên cuối được xác minh song song. Việc dò bắt đầu ở nền ngay khi mở ứng dụng, và hộp đăng nhập hiển thị tiến trình trực tiếp theo từng bước ngay bên dưới (tải danh sách → dò ứng viên → đo tốc độ tới roblox.com → xác minh).
- **Chỉ proxy tải thật được Roblox mới thắng.** Ứng viên giờ được xếp hạng bằng lượt tải roblox.com thật qua tunnel (TLS + GET thật), và ứng viên cuối nào có GET thật chậm quá 6 giây sẽ bị loại — những proxy public “sống nửa vời” CONNECT nhanh nhưng tải ì ạch/rớt giữa chừng không còn được chọn nữa.
- **Pool dự phòng đã xác minh + tự đổi tức thì.** Đường thắng và tối đa ba đường dự phòng đã xác minh được cache lại; lúc khởi động và làm mới, RAM đua kiểm tra cả pool song song và chuyển ngay sang đường dự phòng khi đường hiện tại chết, thay vì dò lại từ đầu.
- **WebView2 tự phục hồi.** Hộp đăng nhập giờ hiện trạng thái trang Roblox (đang tải/đã tải/bị kẹt), và WebView sẽ tự tải lại tối đa ba lần nếu đường lên chậm làm trang kẹt lần đầu — không còn cửa sổ đăng nhập trống im lặng.
- Chế độ tự nhập proxy từ 1.3.0 không thay đổi; route vẫn mặc định TẮT, lỗi chứng chỉ bị chặn khi đi qua proxy, và route chết vẫn là lỗi transport sạch — không bao giờ thành “Session expired” giả.
