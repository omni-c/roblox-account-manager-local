# RAM v1.0.7 — Four files only: run the EXE, skip the clutter

> **Only use the Singapore route feature if you are in Vietnam and Roblox blocks your IP address, or your ISP blocks roblox.com.** It is not for changing your account's country/region or bypassing age verification. RAM has no Singapore server of its own.

The release page used to list nine files. From v1.0.7 there are exactly **four**:

- **Two single-file EXEs** (`windows-x64` and `windows-arm64`) — download and double-click. **No unzip step.** The trade-off: the EXE unpacks itself to a temp folder on every start, so first paint takes a few seconds longer than the ZIP build. Delete the EXE later and nothing else is left behind in your folders (your account data in `%LOCALAPPDATA%\RobloxAccountManager\` is untouched either way).
- **Two onedir ZIPs** (same two architectures) — the classic package: extract once, run `RobloxAccountManager.exe` from the extracted folder with `_internal/` beside it. Starts faster because nothing is unpacked at launch.

Pick by machine: Intel/AMD → `x64`; Snapdragon/Copilot+ PC → `arm64`.

Gone from the release page (nothing functional lost): the source ZIP (use the automatic **Source code** archive GitHub attaches to every tag), the ram-core packages (the Rust core is still in the repo and CI-tested; it is no longer bundled as a release asset), and the loose `.sha256` sidecars (every asset now shows its SHA-256 digest on the release page — compare with `Get-FileHash .\RAM-1.0.7-windows-x64.exe -Algorithm SHA256`).

Everything else is unchanged from v1.0.6: the Singapore route ranked by smoothness score with a fat verified pool and a fast-reacting bridge, native x64/ARM64 builds of everything, fault-tolerant Win32 backend, fast launches, macro presets, upgraded anti-AFK, settings restore, smoother animation.

## Giới thiệu v1.0.7

> **Chỉ sử dụng tính năng đường Singapore nếu bạn đang ở Việt Nam và bị Roblox chặn IP, hoặc ISP của bạn chặn trang roblox.com.** Tính năng này không dùng để đổi quốc gia/vùng tài khoản hay vượt xác minh tuổi. RAM không có máy chủ Singapore riêng.

Trang phát hành trước đây liệt kê chín file. Từ bản 1.0.7 chỉ còn đúng **bốn file**:

- **Hai EXE một file** (`windows-x64` và `windows-arm64`) — tải về và bấm đúp chạy ngay. **Không cần giải nén.** Đổi lại: EXE tự bung ra thư mục tạm mỗi lần khởi động nên lần mở đầu chậm hơn vài giây so với bản ZIP. Xoá EXE là sạch, không sót file phụ trong thư mục của bạn (dữ liệu tài khoản trong `%LOCALAPPDATA%\RobloxAccountManager\` không bị đụng tới ở cả hai cách).
- **Hai ZIP onedir** (cùng hai kiến trúc) — gói cổ điển: giải nén một lần, chạy `RobloxAccountManager.exe` trong thư mục đã giải nén với `_internal/` nằm cạnh. Khởi động nhanh hơn vì không phải bung dữ liệu lúc mở.

Chọn theo máy: Intel/AMD → `x64`; máy Snapdragon/Copilot+ PC → `arm64`.

Không còn trên trang phát hành (không mất chức năng gì): ZIP source (hãy dùng archive **Source code** tự động GitHub gắn kèm mọi tag), gói ram-core (Rust core vẫn nằm trong repo và được CI kiểm tra; chỉ không còn đóng gói phát hành nữa), và các file `.sha256` lẻ (mỗi asset giờ hiện digest SHA-256 ngay trên trang release — đối chiếu bằng `Get-FileHash .\RAM-1.0.7-windows-x64.exe -Algorithm SHA256`).

Mọi thứ còn lại không đổi so với 1.0.6: đường Singapore xếp theo điểm mượt với pool xác minh dày và bridge phản ứng nhanh, build native x64/ARM64 cho mọi thứ, backend Win32 chịu lỗi, launch nhanh, macro preset, anti-AFK nâng cấp, khôi phục file settings, animation mượt hơn.
