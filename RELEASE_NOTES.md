# RAM v1.3.1 — Auto Singapore route (always updated) + live status under WebView2

> **Only use the Singapore route feature if you are in Vietnam and Roblox blocks your IP address, or your ISP blocks roblox.com.** It is not for changing your account's country/region or bypassing age verification. RAM has no Singapore server of its own.

v1.3.1 makes the Singapore route effortless:

- **New Auto mode (Settings → Network route → Route mode → Auto):** RAM finds a working Singapore proxy by itself — it loads public proxy lists, probes candidates, keeps only exits confirmed in Singapore, measures speed to roblox.com and picks the fastest. The winner is cached, rechecked/refreshed in the background and swapped automatically when it dies, so the WebView2 login always uses a live, fast Singapore exit with no manual setup. (Custom mode from v1.3.0 — paste your own proxy — is still there.)
- **Live status under the WebView2 login dialog:** proxy, exit IP/country, latency (ms) and last-updated time, refreshed while the dialog is open. In Auto mode, opening Web login first finds the fastest proxy if none is fresh, with progress shown in the dialog.
- While a route is active, certificate errors in the WebView fail closed, and a dead route stays a clean transport failure — never a false "Session expired".

Assets:

- `RAM-1.3.1-windows-x64.zip` — the Python/Tk app as an onedir folder. **Extract the zip and run `RobloxAccountManager.exe` from the extracted folder. Keep the `_internal/` folder next to the EXE; do not move the EXE out on its own.**
- `ram-core-1.3.1-windows-x64.zip` — the Rust core binary plus its bundled web UI (`webui/`). Run `ram-core.exe` from the unzipped folder.
- `RAM-1.3.1-source.zip` — source archive of this exact tag (Python + Rust).
- `RAM-1.3.1-windows-x64.zip.sha256` / `ram-core-1.3.1-windows-x64.exe.sha256` — SHA-256 sidecars. Verify the download before running: `Get-FileHash .\RAM-1.3.1-windows-x64.zip -Algorithm SHA256` and compare.

## Giới thiệu v1.3.1

> **Chỉ sử dụng tính năng đường Singapore nếu bạn đang ở Việt Nam và bị Roblox chặn IP, hoặc ISP của bạn chặn trang roblox.com.** Tính năng này không dùng để đổi quốc gia/vùng tài khoản hay vượt xác minh tuổi. RAM không có máy chủ Singapore riêng.

Bản 1.3.1 giúp đường Singapore vận hành gần như tự động:

- **Chế độ Tự động mới (Settings → Đường mạng → Chế độ đường mạng → Tự động):** RAM tự tìm proxy Singapore dùng được — tải các danh sách proxy public, dò các ứng viên, chỉ giữ đường thoát được xác nhận ở Singapore, đo tốc độ tới roblox.com và chọn đường nhanh nhất. Đường thắng được cache, kiểm tra/làm mới ở nền và tự đổi khi chết, để WebView2 login luôn đi qua đường thoát Singapore còn sống và nhanh, không cần cấu hình tay. (Chế độ tùy chỉnh từ 1.3.0 — dán proxy của riêng bạn — vẫn giữ nguyên.)
- **Trạng thái trực tiếp ngay dưới hộp đăng nhập WebView2:** proxy, IP/nước thoát, độ trễ (ms) và giờ cập nhật cuối, luôn làm mới khi hộp đang mở. Ở chế độ Tự động, nếu chưa có proxy đủ mới thì mở Web login sẽ tìm đường nhanh nhất trước và báo tiến trình ngay trong hộp.
- Khi route đang bật, lỗi chứng chỉ trong WebView sẽ bị chặn (fail-closed), và route chết vẫn là lỗi transport sạch — không bao giờ thành “Session expired” giả.
