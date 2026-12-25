# RAM v1.0.3 — Window control fixed on Windows, faster launches

> **Only use the Singapore route feature if you are in Vietnam and Roblox blocks your IP address, or your ISP blocks roblox.com.** It is not for changing your account's country/region or bypassing age verification. RAM has no Singapore server of its own.

Field reports showed three things at once: the log claiming window control is "available on Windows only" while running on Windows, anti-AFK/priority silently dead, and launches feeling slow. v1.0.3 fixes the first two at the root and cuts the redundant network wait out of the third.

- **Win32 backend rebuilt fault-tolerant.** Previously every API function was configured in one all-or-nothing block: one missing export (or one DLL hiccup) killed the whole backend, taking layout, anti-AFK, CPU priority, memory trim and macro down with it — and the log blamed the OS. Now each DLL (user32/kernel32/dwmapi/ntdll) and each function is configured independently: a missing export degrades only its own feature, and the real init error (DLL name + exception) is recorded and shown in the log instead of the misleading "Windows only" message. If you still see a window-control warning after this update, it will now tell you the exact reason — please send that line when reporting.
- **Faster launches.** If your cookie validated successfully within the last 15 minutes, launch now skips the redundant pre-launch maintenance network round-trip entirely (the background maintenance timer still runs on schedule). Combined with a working backend, your configured CPU priority is now actually applied to clients by the watcher.
- **What the other startup warnings mean (unchanged, by design):** "Automatic session maintenance is ON" warns that `/v1/session/refresh` can sign out a browser session using the same cookie — turn it off in Settings → Session safety if you log in through a browser at the same time. "session valid; rotation maintenance unconfirmed" means the cookie is valid right now, but RAM could not confirm token rotation this round — inconclusive, never treated as expired.
- Everything from v1.0.2 stays: bridge pool racing with automatic rediscovery, macro presets, upgraded anti-AFK (`rotate` + capped jitter), settings-file restore, smoother animation, and the SG-route protections.

Honest note on in-game load times: once the client is launched, asset/server loading happens between Roblox's servers and your connection (the game client always connects directly, never through RAM's Singapore bridge). RAM can remove its own delays — redundant checks, missing CPU priority — but cannot speed up Roblox's servers or your ISP route. For the fastest joins: Windows page → CPU priority **High**, graphics preset **Lowest**, wired connection if possible.

Assets:

- `RAM-1.0.3-windows-x64.zip` — the Python/Tk app as an onedir folder. **Extract the zip and run `RobloxAccountManager.exe` from the extracted folder. Keep the `_internal/` folder next to the EXE; do not move the EXE out on its own.**
- `ram-core-1.0.3-windows-x64.zip` — the Rust core binary plus its bundled web UI (`webui/`). Run `ram-core.exe` from the unzipped folder.
- `RAM-1.0.3-source.zip` — source archive of this exact tag (Python + Rust).
- `RAM-1.0.3-windows-x64.zip.sha256` / `ram-core-1.0.3-windows-x64.exe.sha256` — SHA-256 sidecars. Verify the download before running: `Get-FileHash .\RAM-1.0.3-windows-x64.zip -Algorithm SHA256` and compare.

## Giới thiệu v1.0.3

> **Chỉ sử dụng tính năng đường Singapore nếu bạn đang ở Việt Nam và bị Roblox chặn IP, hoặc ISP của bạn chặn trang roblox.com.** Tính năng này không dùng để đổi quốc gia/vùng tài khoản hay vượt xác minh tuổi. RAM không có máy chủ Singapore riêng.

Báo cáo từ thực tế cho thấy ba điều cùng lúc: log báo điều khiển cửa sổ “chỉ có trên Windows” trong khi đang chạy Windows, anti-AFK/priority chết âm thầm, và launch cảm giác chậm. Bản 1.0.3 sửa hai điểm đầu từ gốc và cắt bước chờ mạng thừa trong điểm thứ ba.

- **Backend Win32 làm lại theo kiểu chịu lỗi.** Trước đây mọi hàm API được cấu hình trong một khối tất-cả-hoặc-không: thiếu một export (hay một DLL trục trặc) là cả backend chết, kéo theo layout, anti-AFK, ưu tiên CPU, trim bộ nhớ và macro — và log đổ lỗi cho hệ điều hành. Giờ mỗi DLL (user32/kernel32/dwmapi/ntdll) và mỗi hàm được cấu hình độc lập: thiếu một export chỉ làm suy yếu đúng tính năng đó, và lỗi khởi tạo thật (tên DLL + ngoại lệ) được ghi lại và hiển thị trong log thay cho thông báo “chỉ có trên Windows” gây hiểu lầm. Nếu sau bản này bạn vẫn thấy cảnh báo điều khiển cửa sổ, nó sẽ ghi đúng nguyên nhân — hãy gửi lại đúng dòng đó khi báo lỗi.
- **Launch nhanh hơn.** Nếu cookie vừa được validate thành công trong 15 phút qua, launch giờ bỏ qua bước maintenance mạng thừa trước khi vào game (bộ hẹn giờ maintenance nền vẫn chạy đúng lịch). Khi backend cửa sổ hoạt động, mức ưu tiên CPU bạn cấu hình cũng được watcher áp dụng thật cho client.
- **Ý nghĩa các cảnh báo khởi động còn lại (giữ nguyên, theo thiết kế):** “Automatic session maintenance is ON” cảnh báo rằng `/v1/session/refresh` có thể đăng xuất phiên trình duyệt dùng cùng cookie — tắt trong Cài đặt → An toàn phiên nếu bạn đăng nhập trình duyệt cùng lúc. “session valid; rotation maintenance unconfirmed” nghĩa là cookie đang hợp lệ, nhưng RAM chưa xác nhận được việc xoay token ở lượt này — chỉ là chưa kết luận, không bao giờ bị coi là hết hạn.
- Mọi thứ của 1.0.2 giữ nguyên: bridge đua pool với tự dò lại, macro preset, anti-AFK nâng cấp (`rotate` + jitter chặn cứng), khôi phục file settings, animation mượt hơn, và các bảo vệ của đường Singapore.

Lưu ý thật lòng về thời gian vào game: sau khi client đã khởi chạy, việc tải tài nguyên/máy chủ diễn ra giữa máy chủ Roblox và kết nối của bạn (game client luôn nối trực tiếp, không bao giờ qua bridge Singapore của RAM). RAM chỉ có thể loại bỏ độ trễ của chính nó — kiểm tra thừa, thiếu ưu tiên CPU — chứ không tăng tốc được máy chủ Roblox hay đường truyền ISP của bạn. Để vào game nhanh nhất: trang Windows → ưu tiên CPU **High**, preset đồ họa **Lowest**, cắm dây mạng nếu có thể.
