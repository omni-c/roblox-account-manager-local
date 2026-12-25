# RAM v1.0.5 — Login pages ride the fastest pooled proxy (2–3× where the pool allows)

> **Only use the Singapore route feature if you are in Vietnam and Roblox blocks your IP address, or your ISP blocks roblox.com.** It is not for changing your account's country/region or bypassing age verification. RAM has no Singapore server of its own.

The login window now opens (v1.0.4) — but through a ~950ms public proxy it loads slowly. v1.0.5 attacks the remaining latency at every layer RAM controls:

- **Traffic follows the fastest measured upstream, live.** The bridge now times every tunnel open and keeps a running average per upstream. Once the preferred proxy measures slow (>0.7s to open — exactly the situation in the field reports), new connections stop waiting for it and **race the whole pool immediately**; whichever upstream is actually fastest right now carries the traffic, and it becomes the new preferred route. A discovery winner that has since slowed down (952ms in the reports) no longer taxes every page load when a 300ms backup sits in the pool — that is the 2–3× speedup, wherever the pool contains a faster member.
- **Discovery picks the winner by real page-load speed.** Finalists that survive the parallel burst test equally are now ranked by their **average burst latency** — how fast a full browser page load through them actually completes — ahead of single-request time.
- **The login dialog stops blocking on discovery.** If route validation runs long, WebView2 now opens on the current bridge pool after **5 seconds** while discovery continues in the background and updates the pool in place (bridge race + error-page watchdog cover a dead cached pool). Previously the browser did not even start until a full discovery round finished — tens of seconds on a bad day.
- Everything since v1.0.0 stays: fat verified pool with background top-ups, bridge refusal retries and second race pass, instant Chromium error-page reloads, fault-tolerant Win32 backend, fast launches after recent validation, macro presets, upgraded anti-AFK, settings restore, smoother animation.

Honest floor, unchanged: the fastest path is bounded by the fastest public proxy your network can actually reach. If every pooled exit measures ~900ms, no client-side trick manufactures speed — and a stable private Singapore proxy in custom mode remains the ceiling-breaker. What v1.0.5 guarantees is that RAM will always ride the best exit currently in the pool instead of the one that won a measurement minutes ago.

Assets:

- `RAM-1.0.5-windows-x64.zip` — the Python/Tk app as an onedir folder. **Extract the zip and run `RobloxAccountManager.exe` from the extracted folder. Keep the `_internal/` folder next to the EXE; do not move the EXE out on its own.**
- `ram-core-1.0.5-windows-x64.zip` — the Rust core binary plus its bundled web UI (`webui/`). Run `ram-core.exe` from the unzipped folder.
- `RAM-1.0.5-source.zip` — source archive of this exact tag (Python + Rust).
- `RAM-1.0.5-windows-x64.zip.sha256` / `ram-core-1.0.5-windows-x64.exe.sha256` — SHA-256 sidecars. Verify the download before running: `Get-FileHash .\RAM-1.0.5-windows-x64.zip -Algorithm SHA256` and compare.

## Giới thiệu v1.0.5

> **Chỉ sử dụng tính năng đường Singapore nếu bạn đang ở Việt Nam và bị Roblox chặn IP, hoặc ISP của bạn chặn trang roblox.com.** Tính năng này không dùng để đổi quốc gia/vùng tài khoản hay vượt xác minh tuổi. RAM không có máy chủ Singapore riêng.

Cửa sổ đăng nhập giờ đã mở được (1.0.4) — nhưng qua proxy public ~950ms thì tải rất chậm. Bản 1.0.5 tấn công độ trễ còn lại ở mọi tầng RAM kiểm soát được:

- **Lưu lượng đi theo upstream nhanh nhất đo được, theo thời gian thực.** Bridge giờ bấm giờ mọi lần mở tunnel và giữ trung bình chạy cho từng upstream. Khi proxy ưu tiên đo được là chậm (>0,7 giây để mở — đúng tình huống trong báo cáo), các kết nối mới ngừng chờ nó và **đua toàn bộ pool ngay lập tức**; upstream nào đang nhanh nhất sẽ mang lưu lượng, và nó trở thành đường ưu tiên mới. Proxy thắng lúc dò tìm mà đã chậm đi (952ms trong báo cáo) không còn bắt mọi lần tải trang trả giá độ trễ đó khi trong pool có đường dự phòng 300ms — đó chính là tốc độ nhanh gấp 2–3 lần, ở những nơi pool có đường nhanh hơn.
- **Dò tìm chọn người thắng theo tốc độ tải trang thật.** Các ứng viên cùng sống qua bài test burst song song giờ được xếp theo **latency trung bình của burst** — tức tải một trang đầy đủ qua chúng nhanh đến đâu — trước thời gian GET đơn.
- **Hộp đăng nhập không còn chặn ở bước dò tìm.** Nếu việc validate route kéo dài, WebView2 giờ mở trên pool bridge hiện tại sau **5 giây** trong khi discovery vẫn chạy nền và cập nhật pool tại chỗ (đua của bridge + watchdog trang lỗi lo phần pool cache đã chết). Trước đây trình duyệt không hề khởi động cho đến khi cả vòng dò tìm xong — tệ nhất là hàng chục giây.
- Mọi thứ từ 1.0.0 đến nay giữ nguyên: pool đã xác minh dày kèm tự dò bổ sung, bridge thử lại khi bị từ chối và đua lượt hai, tải lại tức thì trang lỗi Chromium, backend Win32 chịu lỗi, launch nhanh khi vừa validate, macro preset, anti-AFK nâng cấp, khôi phục file settings, animation mượt hơn.

Giới hạn thật lòng, không đổi: đường nhanh nhất bị giới hạn bởi proxy public nhanh nhất mà mạng của bạn tới được thật. Nếu mọi exit trong pool đều đo ~900ms, không mẹo phía client nào tạo ra tốc độ được — và proxy Singapore riêng ổn định ở chế độ custom vẫn là cách phá trần. Thứ 1.0.5 bảo đảm là RAM luôn đi đường tốt nhất hiện có trong pool thay vì đường thắng một phép đo từ vài phút trước.
