# RAM v1.2.4 — Tcl startup crash fixed (onedir build)

Roblox Account Manager (RAM) is a local Windows app for juggling multiple Roblox accounts — DPAPI-sealed cookies, session-safety checks, protected backups, and a hard rule of never guessing whether a session is valid or expired.

v1.2.4 fixes a startup crash found in the packaged build:

- **Fixed: `Tcl data directory "..._MEIxxxxx\_tcl_data" not found`.** The onefile EXE extracted itself to `%TEMP%` on every launch; when antivirus or temp cleanup disturbed that extraction, the Tkinter runtime hook died before any window appeared. The app now ships as an **onedir** build — `RobloxAccountManager.exe` plus an `_internal/` folder that stays beside it, nothing extracted at startup. Tcl/Tk data (`_tcl_data`/`_tk_data`) is bundled explicitly, and the release pipeline hard-fails unless those folders are present and the EXE passes `--version` and `--self-check` (now including a real Tcl interpreter probe and a Pillow probe) under a timeout guard.
- Everything else carries over from v1.2.3: the frozen-build `idna` codec fix with its `--self-check` gate, honest expiry classification (transport failure is inconclusive, never proof of expiry), the Windows page (layout, anti-AFK, performance, auto-relaunch), and the Rust core (`ram-core`) with its bundled web UI.

## Download & verify

- `RAM-1.2.4-windows-x64.zip` — the Python/Tk app as an onedir folder. **Extract the zip and run `RobloxAccountManager.exe` from the extracted folder. Keep the `_internal/` folder next to the EXE; do not move the EXE out on its own.**
- `ram-core-1.2.4-windows-x64.zip` — the Rust core binary plus its bundled web UI (`webui/`). Run `ram-core.exe` from the unzipped folder.
- `RAM-1.2.4-source.zip` — source archive of this exact tag (Python + Rust).
- `RAM-1.2.4-windows-x64.zip.sha256` / `ram-core-1.2.4-windows-x64.exe.sha256` — SHA-256 sidecars. Verify the download before running: `Get-FileHash .\RAM-1.2.4-windows-x64.zip -Algorithm SHA256` and compare.
- Web login needs the WebView2 Runtime and .NET Framework 4.7.2+.
- A successful CI build is not Windows/Roblox certification: the first run on your own machine is still the real check. Prefer building from source? Run `build_exe.bat` (Python 3.12 x64) for the app folder, or `cargo build --release` in `rust/` for ram-core.

## Giới thiệu v1.2.4

Bản 1.2.4 sửa lỗi crash lúc khởi động trong file EXE đóng gói (`Tcl data directory "..._MEIxxxxx\_tcl_data" not found`): bản onefile phải tự giải nén ra thư mục Temp mỗi lần mở, và khi antivirus hay dọn dẹp Temp chạm vào, Tkinter chết ngay trước khi cửa sổ hiện ra. Từ bản này app chuyển sang dạng **onedir** — thư mục chứa `RobloxAccountManager.exe` kèm thư mục `_internal/` nằm cạnh, không còn giải nén lúc chạy. Dữ liệu Tcl/Tk được đóng gói tường minh, và pipeline phát hành bắt buộc kiểm tra các thư mục đó tồn tại + EXE vượt qua `--version`/`--self-check` (nay có thêm probe khởi tạo Tcl thật) trong thời gian giới hạn. Cách chạy mới: giải nén file zip rồi mở EXE ngay trong thư mục đó, **đừng tách EXE ra khỏi thư mục `_internal/`**.
