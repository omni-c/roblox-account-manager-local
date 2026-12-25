# RAM v1.0.2 — Bridge races the whole proxy pool, macro presets, upgraded anti-AFK

> **Only use the Singapore route feature if you are in Vietnam and Roblox blocks your IP address, or your ISP blocks roblox.com.** It is not for changing your account's country/region or bypassing age verification. RAM has no Singapore server of its own.

v1.0.2 (successor to v1.0.1 and v1.0.0) attacks the remaining login failure head-on: the winning proxy looking fine at discovery, then hanging or dying minutes later while the WebView2 window shows `ERR_TUNNEL_CONNECTION_FAILED` — even though healthy backups were in the pool.

- **Bridge failover is now a race, plus automatic rediscovery.** When the preferred upstream is dead or hangs, the loopback bridge races the entire verified pool in parallel — whichever upstream connects first carries the tunnel, latecomers are closed immediately. One hung proxy can no longer make healthy backups wait through its timeout. If the whole pool fails repeatedly, the bridge signals the app to search for a fresh pool in the background; the already-open login window picks it up in place on the same stable loopback port — no reopening, no `ERR_TUNNEL_CONNECTION_FAILED` page.
- **Macro presets (Windows page).** Three repeating input sequences for your tracked clients — `idle`, `wander`, `jump_loop` — run with the same safety rules as anti-AFK (only windows RAM launched are touched, the previously focused window and your cursor are respected, Stop reacts within one step).
- **Anti-AFK upgraded.** Pulse timing now jitters proportionally to your setting and is hard-capped at 17 minutes, so a 19-minute setting can no longer drift past Roblox's ~20-minute idle kick. New `rotate` pulse action cycles nudge → space → zoom per client.
- **Restore RAM-modified settings files (Windows page → Performance).** One click copies your original `GlobalBasicSettings` back from RAM's `.ram-backup` and removes RAM-managed graphics flags from `ClientAppSettings.json` — your other keys stay untouched. (This restores files RAM itself edited; it does not hide anything from Roblox.)
- **Smoother animation.** Button hover transitions are now 8 eased steps instead of 3 chunky ones, and the Singapore route line in the login dialog spins smoothly with live discovery progress (both honour Settings → animations).
- **Bridge hardening.** Concurrent-connection cap, idle timeout on relayed tunnels, an HTTP method allowlist, and credentialed URLs are dropped when loading the route cache. Passwords stay masked everywhere.

Assets:

- `RAM-1.0.2-windows-x64.zip` — the Python/Tk app as an onedir folder. **Extract the zip and run `RobloxAccountManager.exe` from the extracted folder. Keep the `_internal/` folder next to the EXE; do not move the EXE out on its own.**
- `ram-core-1.0.2-windows-x64.zip` — the Rust core binary plus its bundled web UI (`webui/`). Run `ram-core.exe` from the unzipped folder.
- `RAM-1.0.2-source.zip` — source archive of this exact tag (Python + Rust).
- `RAM-1.0.2-windows-x64.zip.sha256` / `ram-core-1.0.2-windows-x64.exe.sha256` — SHA-256 sidecars. Verify the download before running: `Get-FileHash .\RAM-1.0.2-windows-x64.zip -Algorithm SHA256` and compare.

## Giới thiệu v1.0.2

> **Chỉ sử dụng tính năng đường Singapore nếu bạn đang ở Việt Nam và bị Roblox chặn IP, hoặc ISP của bạn chặn trang roblox.com.** Tính năng này không dùng để đổi quốc gia/vùng tài khoản hay vượt xác minh tuổi. RAM không có máy chủ Singapore riêng.

Bản 1.0.2 (kế thừa 1.0.1 và 1.0.0) xử lý triệt để lỗi đăng nhập còn lại: proxy thắng trông ổn lúc dò tìm, rồi treo/chết vài phút sau trong khi cửa sổ WebView2 báo `ERR_TUNNEL_CONNECTION_FAILED` — dù pool vẫn còn đường dự phòng khỏe.

- **Chuyển đường trong bridge giờ là đua song song, cộng tự dò lại.** Khi upstream ưu tiên chết hoặc treo, bridge loopback đua toàn bộ pool đã xác minh song song — upstream nào nối được trước mang tunnel, các tunnel thắng muộn đóng ngay. Một proxy treo không còn bắt các dự phòng khỏe chờ hết thời gian chờ của nó. Nếu cả pool hỏng lặp lại, bridge báo cho ứng dụng tự dò pool mới ở nền; cửa sổ đăng nhập đang mở nhận pool mới tại chỗ trên cùng cổng loopback ổn định — không cần mở lại, không còn trang `ERR_TUNNEL_CONNECTION_FAILED`.
- **Macro preset (trang Windows).** Ba chuỗi thao tác lặp lại cho các client được theo dõi — `idle`, `wander`, `jump_loop` — chạy với cùng quy tắc an toàn như anti-AFK (chỉ đụng cửa sổ RAM đã khởi chạy, khôi phục cửa sổ đang focus, Dừng phản hồi ngay trong một bước).
- **Anti-AFK nâng cấp.** Nhịp pulse giờ jitter theo tỉ lệ với mức cài đặt và bị chặn cứng ở 17 phút, nên mức 19 phút không còn trôi qua ngưỡng đá idle ~20 phút của Roblox. Thêm hành động pulse `rotate`: xoay vòng nudge → space → zoom theo từng client.
- **Khôi phục file settings RAM đã sửa (trang Windows → Hiệu năng).** Một nút bấm chép `GlobalBasicSettings` gốc của bạn trở lại từ `.ram-backup` của RAM và gỡ các cờ đồ họa do RAM quản lý khỏi `ClientAppSettings.json` — các khóa khác của bạn giữ nguyên. (Tính năng này khôi phục file do chính RAM sửa; nó không che giấu bất cứ thứ gì với Roblox.)
- **Animation mượt hơn.** Hiệu ứng hover nút giờ là 8 bước có nới mềm thay vì 3 bước giật, và dòng trạng thái đường Singapore trong hộp thoại đăng nhập có spinner quay mượt kèm tiến trình dò trực tiếp (cả hai đều tôn trọng cài đặt animation).
- **Tăng cứng bridge.** Giới hạn kết nối đồng thời, timeout idle cho tunnel, danh sách method HTTP được phép, và URL có thông tin đăng nhập bị loại khi nạp cache route. Mật khẩu luôn được che trong mọi dòng hiển thị.
