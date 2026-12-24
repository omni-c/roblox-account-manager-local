# RAM v1.2.3 — frozen-build HTTPS fix, honest expiry, and the Rust core lands

Roblox Account Manager (RAM) is a local Windows app for juggling multiple Roblox accounts — DPAPI-sealed cookies, session-safety checks, protected backups, and a hard rule of never guessing whether a session is valid or expired.

v1.2.3 is a fix-and-foundation release:

- **Fixed: every HTTPS request failed in the packaged EXE.** The frozen build was missing Python's `idna` codec, so session checks, ticket fetches, and refreshes all died with `unknown encoding: idna` while running from source looked perfectly fine. Accounts could never revalidate, launches failed instantly, and rows sat on stale Expired/last-known states. The build now bundles the full `encodings` package, and releases must pass a new `RobloxAccountManager.exe --self-check` gate (idna/utf-8/ascii codec probes) before anything is published.
- **Expiry stays honest.** A transport failure is inconclusive — last-known status is preserved — and only the identity endpoint's authoritative rejection (401 / cookie invalidation, with provenance) marks a session expired. With transport working again, stuck accounts settle conclusively on the next check.
- **The Rust core is in.** `rust/` (crate `ram-core` 1.2.3) is standardized into this tree: the same on-disk format (`accounts.json`, `settings.json`, `dpapi:` cookies — no migration), DPAPI protection, cookie/session logic, and a loopback bridge serving the bundled web UI (`ram_app/webui/`). It is built and tested in CI (`cargo test`, release build) and ships beside the Python EXE as `ram-core-1.2.3-windows-x64.zip`. Client launching and Web login are not ported to Rust yet — they answer "not ported" instead of silently doing nothing — so the Python/Tk app remains the primary executable this release.
- Everything from v1.2.2 carries over: the Windows page (layout, anti-AFK, performance, auto-relaunch), session-safety hardening, five UI languages, five themes.

## Download & verify

- `RobloxAccountManager.exe` — Windows x64 onefile (Python/Tk app), built by GitHub Actions from this tag after compile, Ruff, the full test suite, the version gate, and the EXE `--self-check` passed.
- `RAM-1.2.3-windows-x64.zip` — the EXE bundled with the release docs.
- `ram-core-1.2.3-windows-x64.zip` — the Rust core binary plus its bundled web UI (`webui/`). Run `ram-core.exe` from the unzipped folder.
- `RAM-1.2.3-source.zip` — source archive of this exact tag (Python + Rust).
- `RAM-1.2.3-windows-x64.exe.sha256` / `ram-core-1.2.3-windows-x64.exe.sha256` — SHA-256 sidecars. Verify before running: `Get-FileHash .\RobloxAccountManager.exe -Algorithm SHA256` and compare.
- Web login needs the WebView2 Runtime and .NET Framework 4.7.2+.
- A successful CI build is not Windows/Roblox certification: the first run on your own machine is still the real check. Prefer building from source? Run `build_exe.bat` (Python 3.12 x64) for the EXE, or `cargo build --release` in `rust/` for ram-core.

## Giới thiệu v1.2.3

Bản 1.2.3 sửa lỗi nghiêm trọng nhất của 1.2.2: file EXE đóng gói bị mất codec `idna` nên mọi kết nối HTTPS (kiểm tra session, lấy ticket, refresh) đều sập với lỗi `unknown encoding: idna` trong khi chạy từ source lại bình thường — khiến tài khoản không bao giờ kiểm chứng lại được và kẹt ở trạng thái Expired/last-known. Bản build nay đóng gói đầy đủ gói `encodings` và bắt buộc vượt qua cổng `--self-check` trước khi phát hành. Lỗi mạng vẫn chỉ là "chưa kết luận" chứ không bao giờ bị tính là hết hạn; chỉ Roblox từ chối dứt khoát mới đánh dấu Expired. Đồng thời, Rust core (`rust/`) được chuẩn hoá vào cây mã nguồn: cùng định dạng dữ liệu với bản Python, có test tự động trên CI, phát hành kèm file zip `ram-core-1.2.3-windows-x64.zip`. Tính năng còn thiếu trong Rust core (mở client, đăng nhập Web) sẽ báo "not ported" thay vì làm thinh — EXE Python/Tk vẫn là bản chính trong lần phát hành này.
