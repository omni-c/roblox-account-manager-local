# Roblox Account Manager (RAM) v1.0.0 — Tiếng Việt

Bản **source candidate đầu tiên phát hành public — v1.0.0**, dành cho Windows x64. Phiên bản public bắt đầu từ `1.0.0`; các bản internal 3.x có trước repository GitHub và không phải bản phát hành public. Gói này **chỉ chứa mã nguồn, không có EXE đã được kiểm chứng**.

RAM dùng để quản lý cookie của **chính các tài khoản Roblox của bạn** và không liên kết với Roblox Corporation hoặc VNGGames.

> Cookie tương đương mật khẩu. Không chia sẻ, không đăng lên GitHub, không gửi cho người khác. Bản này chưa được kiểm chứng trên Windows/Roblox thật và **không thể hứa sửa mọi lỗi “Session expired”**. Xem [VERIFICATION.md](VERIFICATION.md).

Tài liệu chính tiếng Anh: [README.md](README.md).

## Nội dung trong v1.0.0

- 5 ngôn ngữ: **English, Tiếng Việt, 日本語, 한국어, 中文（简体）**; đổi ngôn ngữ không xóa nội dung đang nhập.
- 5 theme có sẵn: Midnight, Catppuccin, Light, Forest, Sunset.
- Theme tùy chỉnh bằng **JSON dữ liệu** hoặc API trong source; app không chạy file Python từ theme.
- Ảnh PNG logo/header tùy chọn, được kiểm tra chữ ký file, đường dẫn, dung lượng và số pixel.
- Tùy chỉnh màu nhấn, font/cỡ chữ, kiểu/khoảng đệm nút, tốc độ animation.
- Settings được validate, có thanh footer cố định và vùng cuộn trên màn hình nhỏ.
- **Automatic maintenance `/v1` mặc định TẮT** với cài đặt mới/thiếu khóa; lựa chọn bật rõ ràng trước đó vẫn được giữ.
- Sửa lỗi khôi phục vị trí cuộn của Details sau khi Tk rebuild canvas.

## Cảnh báo session

| Trạng thái | Ý nghĩa |
| --- | --- |
| `valid` | Đúng cookie hiệu lực được identity chấp nhận. |
| `expired` | Có bằng chứng identity từ chối/vô hiệu đúng credential đang lưu. |
| `unknown` / `Not checked` | Mạng, 429/5xx, CSRF, rotation hoặc validation chưa kết luận; **không đồng nghĩa cookie chết**. |

- Maintenance `/v1` chỉ chạy khi bạn **tự bật**. Khi bật, app có thể gửi `POST https://auth.roblox.com/v1/session/refresh` sau 6 giờ khi đến hạn và trước launch khi đến hạn; timer kiểm tra mỗi 15 phút.
- Khi tắt maintenance, app không bắt đầu các lời gọi `/v1` định kỳ hoặc đang xếp hàng mới. Một request mạng đã đang chạy không thể thu hồi; request đó có thể hoàn tất và kết quả đã validate vẫn có thể được lưu.
- Endpoint này **có thể thay session hiện tại và đăng xuất browser/tool dùng cùng cookie**. Không phải probe read-only, không phải logout-all.
- **Renew current session** dùng `/v2/session/refresh` riêng; mặc định hỏi trước. Cookie mới phải được validate đúng trước khi tự động lưu/launch.
- Chỉ replacement được validate chính xác mới được DPAPI-lưu tự động. Add/Import có opt-in lưu unverified riêng, nhưng không override rejection chính thức.
- RAM **không** cung cấp VPN/proxy/giả IP hoặc cách vượt region/age/security control của Roblox. Người dùng tại Việt Nam cần tuân theo Terms và kênh Roblox-VNG chính thức hiện hành.

## Cài đặt

**Package hiện tại chỉ chứa source; chưa có EXE v1.0.0 hoặc file SHA-256 đi kèm.**

1. Sao lưu `%LOCALAPPDATA%\RobloxAccountManager\` trước khi nâng cấp.
2. Đọc `VERIFICATION.md`, cài Python 3.12 x64 và dependencies được pin, rồi chạy các lệnh kiểm tra trong phần **Build và test từ source**.
3. Chạy source đã review bằng `python main.py`. Bản cài mới có maintenance **OFF**.
4. Mở **Settings → Session safety**, đọc cảnh báo trước khi bật maintenance. Nên giữ `/v2` ở chế độ `ask`.
5. Dùng tài khoản disposable để test Web login/launch đầu tiên.

Nếu sau này có EXE Windows, chỉ tải EXE và `.sha256` từ cùng một release rồi so sánh hash trước khi chạy. Không được gọi EXE internal 3.x cũ là v1.0.0.

Yêu cầu: Windows 10/11 x64; .NET Framework 4.7.2+ và Edge WebView2 Runtime Evergreen cho Web login; Roblox client cho tính năng launch.

## Tùy biến

- Theme JSON: `%LOCALAPPDATA%\RobloxAccountManager\themes\`.
- Ảnh PNG: dùng **Browse** trong Settings để import vào `%LOCALAPPDATA%\RobloxAccountManager\assets\`.
- Trong Settings, bấm **Open themes folder**, thêm file `.json`, rồi **Reload themes**.
- Xem [docs/CUSTOMIZATION.md](docs/CUSTOMIZATION.md) và [docs/custom-theme.example.json](docs/custom-theme.example.json).
- Hướng dẫn đóng góp bản dịch: [docs/I18N.md](docs/I18N.md).

## Build và test từ source

Dùng Python 3.12 x64 trên Windows:

```bat
python -m pip install -r requirements.txt
python -m compileall -q main.py web_login_helper.py ram_app tests
python -m ruff check .
python -m unittest discover -s tests
python main.py --version
python main.py
```

Chạy `build_exe.bat` để xóa output `build`/`dist` cũ, compile, lint, test, kiểm tra version source và build onefile bằng `RobloxAccountManager.spec`. Kết quả phiên bản phải là `1.0.0`. Build thành công vẫn chưa phải chứng nhận Windows/Roblox; cần kiểm tra đúng artifact và môi trường Windows thật trước khi phát hành.

Trên Linux có Xvfb:

```bash
python3 -m py_compile main.py web_login_helper.py ram_app/*.py tests/*.py
python3 -m ruff check .
xvfb-run -a python3 -m unittest discover -s tests
```

## Bảo mật và phát hành

- Cookie/metadata được bảo vệ bằng DPAPI của đúng user Windows; frozen build không fallback plaintext.
- Log được redact cookie/ticket/CSRF/client assertion. Không upload telemetry trong source này.
- Không publish thư mục dữ liệu, `accounts.json`, backup, ảnh cá nhân hoặc log chưa kiểm tra.
- Đọc [SECURITY.md](SECURITY.md), [CONTRIBUTING.md](CONTRIBUTING.md), và [docs/RELEASE_CHECKLIST.md](docs/RELEASE_CHECKLIST.md) trước khi chia sẻ.

Giấy phép GPL-3.0; xem [LICENSE](LICENSE) và [THIRD_PARTY_NOTICES.txt](THIRD_PARTY_NOTICES.txt).
