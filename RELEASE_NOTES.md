# RAM v1.0.4 — Login survives a dying proxy: fatter verified pool, bridge retries, instant error-page reloads

> **Only use the Singapore route feature if you are in Vietnam and Roblox blocks your IP address, or your ISP blocks roblox.com.** It is not for changing your account's country/region or bypassing age verification. RAM has no Singapore server of its own.

The reports pinpointed why the login window still died with `ERR_TUNNEL_CONNECTION_FAILED` on v1.0.2/v1.0.3 — and why a submitted password could hang on a spinning 2-Step Verification modal. The discovery phase was stopping at the first batch of candidates even when only **one** proxy survived, so the bridge had nothing healthy to fail over to; and when Chromium did hit an error page, the watchdog waited out a long deadline before reloading. v1.0.4 fixes all three layers:

- **Discovery no longer settles for a pool of one.** It keeps collecting burst-verified Singapore exits across candidate batches until the pool holds at least three paths (up to seven finalists are burst-tested), the on-disk cache keeps up to six backups, and auto mode automatically schedules background top-up searches (capped at three per hour) whenever a finished pool is still thin. The pool the bridge races is now genuinely redundant.
- **Bridge rides out transient refusals.** Public proxies momentarily refuse connections under Chromium's burst load. A single-upstream route now retries with backoff (0.25s / 0.75s), and when every pooled upstream refuses fast the bridge pauses briefly and races a second pass — on top of the parallel race and automatic rediscovery from v1.0.2.
- **The WebView watchdog recognises Chromium error pages.** "Hmmm... can't reach this page" / `ERR_*` pages are detected via JS and reloaded immediately (eight reloads in their own budget) instead of burning the 30-second readiness wait or being misreported as "loaded". A page whose JS never answers is likewise reloaded, not declared loaded. If the bridge has meanwhile switched proxies or rediscovered a fresh pool, the very next reload lands on a working route.
- Route status in custom mode now refreshes its "updated" time whenever the route is applied, instead of displaying a previous test's timestamp indefinitely.
- Everything since v1.0.0 stays: fault-tolerant Win32 backend with honest init errors, faster recently-validated launches, macro presets, upgraded anti-AFK, settings-file restore, smoother animation.

Honest limit, unchanged: public proxies are third-party and die without notice. v1.0.4 makes RAM survive that routinely — bigger verified pool, retries, instant reloads, automatic top-ups — but no software can make a dead public proxy answer. If auto discovery repeatedly finds only one usable exit on your network, using your own stable Singapore SOCKS5/HTTP proxy in custom mode remains the most reliable option.

Assets:

- `RAM-1.0.4-windows-x64.zip` — the Python/Tk app as an onedir folder. **Extract the zip and run `RobloxAccountManager.exe` from the extracted folder. Keep the `_internal/` folder next to the EXE; do not move the EXE out on its own.**
- `ram-core-1.0.4-windows-x64.zip` — the Rust core binary plus its bundled web UI (`webui/`). Run `ram-core.exe` from the unzipped folder.
- `RAM-1.0.4-source.zip` — source archive of this exact tag (Python + Rust).
- `RAM-1.0.4-windows-x64.zip.sha256` / `ram-core-1.0.4-windows-x64.exe.sha256` — SHA-256 sidecars. Verify the download before running: `Get-FileHash .\RAM-1.0.4-windows-x64.zip -Algorithm SHA256` and compare.

## Giới thiệu v1.0.4

> **Chỉ sử dụng tính năng đường Singapore nếu bạn đang ở Việt Nam và bị Roblox chặn IP, hoặc ISP của bạn chặn trang roblox.com.** Tính năng này không dùng để đổi quốc gia/vùng tài khoản hay vượt xác minh tuổi. RAM không có máy chủ Singapore riêng.

Các báo cáo thực tế chỉ rõ vì sao cửa sổ đăng nhập vẫn chết với `ERR_TUNNEL_CONNECTION_FAILED` trên 1.0.2/1.0.3 — và vì sao mật khẩu đã gửi có thể treo ở cửa sổ 2-Step Verification quay vòng vô hạn. Giai đoạn dò tìm dừng ngay ở đợt ứng viên đầu tiên dù chỉ có **một** proxy sống sót, nên bridge không có đường khỏe nào để chuyển sang; còn khi Chromium gặp trang lỗi, watchdog chờ hết hạn dài mới tải lại. Bản 1.0.4 sửa cả ba tầng:

- **Dò tìm không còn chấp nhận pool 1 con.** Nó tiếp tục tích góp các exit Singapore đã qua kiểm tra burst ở các đợt ứng viên tiếp theo cho đến khi pool có ít nhất ba đường (tối đa bảy ứng viên cuối được test burst), cache trên đĩa giữ tối đa sáu đường dự phòng, và chế độ auto tự hẹn các vòng dò bổ sung ở nền (giới hạn ba lần/giờ) mỗi khi pool hoàn thành vẫn mỏng. Pool để bridge đua giờ thật sự có dự phòng.
- **Bridge chịu được từ chối thoáng qua.** Proxy public hay tạm thời từ chối kết nối khi Chromium mở burst. Route một upstream giờ thử lại với nghỉ tăng dần (0,25s / 0,75s), và khi mọi upstream trong pool đều từ chối nhanh, bridge nghỉ ngắn rồi đua lượt hai — cộng thêm đua song song và tự dò lại từ 1.0.2.
- **Watchdog của WebView nhận diện trang lỗi Chromium.** Các trang “Hmmm... can't reach this page” / `ERR_*` được phát hiện qua JS và tải lại ngay (ngân sách riêng tám lần) thay vì đốt 30 giây chờ sẵn sàng hay bị báo nhầm là “đã tải”. Trang mà JS không bao giờ trả lời cũng được tải lại chứ không khai đã tải. Nếu bridge vừa chuyển proxy hoặc dò được pool mới, lần tải lại kế tiếp sẽ đi qua đường đang sống.
- Dòng trạng thái route ở chế độ custom giờ làm tươi mốc “đã cập nhật” mỗi khi route được áp dụng, thay vì hiện mốc của lần kiểm tra cũ vô thời hạn.
- Mọi thứ từ 1.0.0 đến nay giữ nguyên: backend Win32 chịu lỗi với lỗi khởi tạo trung thực, launch nhanh hơn khi vừa validate, macro preset, anti-AFK nâng cấp, khôi phục file settings, animation mượt hơn.

Giới hạn thật lòng, không đổi: proxy public là của bên thứ ba và chết không báo trước. Bản 1.0.4 giúp RAM sống sót qua chuyện đó như thường — pool đã xác minh lớn hơn, có thử lại, tải lại tức thì, tự dò bổ sung — nhưng không phần mềm nào bắt một proxy public đã chết trả lời được. Nếu chế độ auto nhiều lần chỉ tìm thấy một exit dùng được trên mạng của bạn, dùng proxy SOCKS5/HTTP Singapore ổn định của riêng bạn ở chế độ custom vẫn là lựa chọn tin cậy nhất.
