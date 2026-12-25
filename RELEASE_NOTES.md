# RAM v1.0.6 — Lowest-latency, smoothest Singapore route + native Windows ARM64 builds

> **Only use the Singapore route feature if you are in Vietnam and Roblox blocks your IP address, or your ISP blocks roblox.com.** It is not for changing your account's country/region or bypassing age verification. RAM has no Singapore server of its own.

v1.0.5 made login traffic ride the fastest pooled proxy. v1.0.6 goes after the two things that still made pages feel slow — **worst-case latency** and **uneven, stalling loads** — and adds native **Windows ARM64** builds:

- **Fastest *and* smoothest exit wins.** Discovery's burst test now also measures **jitter** (how uneven the parallel GET latencies are). Finalists are ranked by a smoothness score — average burst latency + jitter — so a steady exit beats a spiky one with the same average. That "steady" property is exactly what makes a browser page load feel smooth instead of stalling in bursts.
- **A fatter pool to choose the best exit from.** Discovery verifies up to **10** finalists per round (was 7), keeps collecting until at least **5** burst-verified exits exist (was 3), and the cache now keeps the winner plus up to **9** backups (was 6). More verified exits measured side by side means the pool is far more likely to actually contain a genuinely fast, smooth Singapore exit for the bridge to ride.
- **The bridge reacts sooner.** When the preferred upstream stalls, the quick-try timeout now scales with its measured open time (**0.5s floor**, was a hard 1s) before the whole pool is raced; a backup measured >15% faster is promoted sooner; and upstream tunnel sockets now enable **SO_KEEPALIVE** alongside TCP_NODELAY so dead idle tunnels are detected instead of hanging mid-load.
- **Native Windows ARM64 builds.** Releases are now built on both x64 and ARM64 runners: pick `windows-arm64` on Snapdragon/Copilot+ PCs and RAM (Python app and Rust core) runs natively instead of under x64 emulation. The x64 package still works on ARM via emulation, just slower.
- Everything since v1.0.0 stays: fastest-upstream bridge routing with the 0.7s race trigger, 5-second dialog open cap, fat verified pool with background top-ups, bridge refusal retries and second race pass, instant Chromium error-page reloads, fault-tolerant Win32 backend, fast launches after recent validation, macro presets, upgraded anti-AFK, settings restore, smoother animation.

Honest floor, unchanged: the fastest path is bounded by the fastest public proxy your network can actually reach. If every pooled exit measures ~900ms, no client-side trick manufactures speed — and a stable private Singapore proxy in custom mode remains the ceiling-breaker. What v1.0.6 guarantees is that RAM measures **more** exits, picks the **fastest-and-smoothest** of them, and switches to it sooner when the current one degrades.

Assets (pick the architecture that matches your machine):

- `RAM-1.0.6-windows-x64.zip` / `RAM-1.0.6-windows-arm64.zip` — the Python/Tk app as an onedir folder. **Extract the zip and run `RobloxAccountManager.exe` from the extracted folder. Keep the `_internal/` folder next to the EXE; do not move the EXE out on its own.**
- `ram-core-1.0.6-windows-x64.zip` / `ram-core-1.0.6-windows-arm64.zip` — the Rust core binary plus its bundled web UI (`webui/`). Run `ram-core.exe` from the unzipped folder.
- `RAM-1.0.6-source.zip` — source archive of this exact tag (Python + Rust).
- `RAM-1.0.6-windows-x64.zip.sha256`, `RAM-1.0.6-windows-arm64.zip.sha256`, `ram-core-1.0.6-windows-x64.exe.sha256`, `ram-core-1.0.6-windows-arm64.exe.sha256` — SHA-256 sidecars. Verify the download before running: `Get-FileHash .\RAM-1.0.6-windows-x64.zip -Algorithm SHA256` and compare.

## Giới thiệu v1.0.6

> **Chỉ sử dụng tính năng đường Singapore nếu bạn đang ở Việt Nam và bị Roblox chặn IP, hoặc ISP của bạn chặn trang roblox.com.** Tính năng này không dùng để đổi quốc gia/vùng tài khoản hay vượt xác minh tuổi. RAM không có máy chủ Singapore riêng.

Bản 1.0.5 đã cho lưu lượng đăng nhập đi theo proxy nhanh nhất trong pool. Bản 1.0.6 xử lý hai thứ còn khiến trang tải chậm — **độ trễ trường hợp xấu nhất** và **tải không đều, khựng** — đồng thời thêm bản build **Windows ARM64** native:

- **Đường thoát nhanh nhất *và* mượt nhất sẽ thắng.** Bài test burst của discovery giờ đo thêm **jitter** (mức không đều của latency các GET song song). Ứng viên được xếp theo điểm mượt — latency burst trung bình + jitter — nên đường đều thắng đường xóc dù trung bình bằng nhau. Chính độ "đều" này làm trang tải mượt thay vì khựng từng đợt.
- **Pool dày hơn để chọn đường thoát tốt nhất.** Discovery xác minh tối đa **10** ứng viên mỗi vòng (trước là 7), gom tiếp tới khi có ít nhất **5** đường thoát qua burst-verify (trước là 3), và cache giữ đường thắng + tối đa **9** dự phòng (trước là 6). Nhiều đường thoát đã xác minh được đo cạnh nhau giúp pool có nhiều khả năng chứa thật một đường thoát Singapore nhanh và mượt cho bridge bám theo.
- **Bridge phản ứng sớm hơn.** Khi upstream ưu tiên bị treo, thời gian chờ thử nhanh giờ tỉ lệ theo thời gian mở đo được (**sàn 0,5 giây**, trước là cứng 1 giây) trước khi đua toàn pool; đường dự phòng nhanh hơn >15% được đưa lên ưu tiên sớm hơn; socket tunnel upstream bật thêm **SO_KEEPALIVE** cùng TCP_NODELAY để tunnel chết lúc rảnh được phát hiện thay vì treo giữa chừng khi tải.
- **Build Windows ARM64 native.** Phát hành giờ build trên cả runner x64 lẫn ARM64: hãy chọn gói `windows-arm64` trên máy Snapdragon/Copilot+ PC để RAM (app Python và Rust core) chạy native thay vì mô phỏng x64. Gói x64 vẫn chạy trên ARM qua mô phỏng, chỉ chậm hơn.
- Mọi thứ từ 1.0.0 đến nay giữ nguyên: bridge bám upstream nhanh nhất với ngưỡng đua 0,7 giây, mở dialog tối đa 5 giây, pool xác minh dày kèm tự dò bổ sung, bridge thử lại khi bị từ chối và đua lượt hai, tải lại tức thì trang lỗi Chromium, backend Win32 chịu lỗi, launch nhanh khi vừa validate, macro preset, anti-AFK nâng cấp, khôi phục file settings, animation mượt hơn.

Giới hạn thật lòng, không đổi: đường nhanh nhất bị giới hạn bởi proxy public nhanh nhất mà mạng của bạn tới được thật. Nếu mọi exit trong pool đều đo ~900ms, không mẹo phía client nào tạo ra tốc độ được — và proxy Singapore riêng ổn định ở chế độ custom vẫn là cách phá trần. Thứ 1.0.6 bảo đảm là RAM đo **nhiều** đường thoát hơn, chọn đường **nhanh-và-mượt nhất** trong số đó, và chuyển sang nó sớm hơn khi đường hiện tại xuống cấp.
