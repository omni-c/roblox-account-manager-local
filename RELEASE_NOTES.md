# RAM v1.2.2 — Windows page: layout, anti-AFK, performance, auto-relaunch

Roblox Account Manager (RAM) is a local Windows app for juggling multiple Roblox accounts — DPAPI-sealed cookies, session-safety checks, protected backups, and a hard rule of never guessing whether a session is valid or expired.

v1.2.2 adds a third workspace page, **Windows**, built for people who run several clients at once:

- **Window layout** — arrange clients in auto/grid/fixed layouts with measured Roblox minimum sizes, gap/margin/scale, multi-monitor and work-area support, borderless and always-on-top options, and account-named titles.
- **Anti-AFK** — per-client jittered pulses (nudge/space/zoom) that keep clients awake without stealing your focus: the window you are using is skipped, and focus/cursor are restored afterwards. Only clients RAM launched are ever touched.
- **Performance** — CPU priority and memory trimming per client, graphics presets merged into `ClientAppSettings.json` (your other keys are preserved), and FPS-cap / in-game-volume controls with backup copies.
- **Auto-relaunch** — opt-in crash watcher with bounded retries, cooldowns, and a mass-exit pause, so a Roblox update does not trigger a relaunch storm.

Everything on the Windows page defaults to OFF. The session-safety behavior from v1.0.0 is unchanged.

## Download & verify

- `RobloxAccountManager.exe` — Windows x64 onefile, built by GitHub Actions from this tag after compile, Ruff, the full test suite, and the version gate passed.
- `RAM-1.2.2-windows-x64.zip` — the EXE bundled with the release docs (README EN/VI, CHANGELOG, VERIFICATION, CORE_NOTES, SECURITY, these notes).
- `RAM-1.2.2-source.zip` — source archive of this exact tag.
- `RAM-1.2.2-windows-x64.exe.sha256` — SHA-256 of the EXE. Verify before running: `Get-FileHash .\RobloxAccountManager.exe -Algorithm SHA256` and compare with the `.sha256` asset.
- Web login needs the WebView2 Runtime and .NET Framework 4.7.2+.
- A successful CI build is not Windows/Roblox certification: the first run on your own machine is still the real check. Prefer building from source? Run `build_exe.bat` (Python 3.12 x64).

## Giới thiệu v1.2.2

RAM v1.2.2 thêm trang **Windows** để quản lý nhiều client Roblox cùng lúc: sắp xếp cửa sổ tự động/lưới/cố định theo kích thước tối thiểu thật của Roblox, chống AFK theo từng cửa sổ (không giật focus, chỉ đụng client do RAM mở), chỉnh hiệu năng (ưu tiên CPU, giải phóng bộ nhớ, preset đồ họa, giới hạn FPS/âm lượng) và tự khởi động lại khi crash có giới hạn số lần. Mọi tùy chọn mới mặc định TẮT; cơ chế an toàn session của v1.0.0 giữ nguyên. File EXE đi kèm được build bởi GitHub Actions từ chính tag này — hãy đối chiếu SHA-256 trước khi chạy.
