# Roblox Account Manager (RAM) — Tiếng Việt

**Roblox Account Manager (RAM) là app Windows miễn phí, mã nguồn mở, để quản lý nhiều tài khoản Roblox trên một máy:** giữ cookie mã hoá bằng DPAPI, kiểm tra phiên nào còn sống, đăng nhập lại mà không mất tài khoản, và mở game cho từng account — kể cả khi Roblox chỉ vào được qua VPN và IP đổi liên tục làm phiên bị "đá".

App viết bằng Python + Tk, không kèm asset: tải `RobloxAccountManager.exe` từ trang release, hoặc chạy từ source. Trạng thái phiên được báo thật (`valid` / `expired` / `inconclusive`), Re-login giữ nguyên bí danh, và trang *Phiên chạy* cho biết tiến trình Roblox nào đang thật sự mở. Build thành công là bằng chứng mức mã nguồn, không phải chứng nhận Windows/Roblox cho tài khoản của bạn.

RAM dùng để quản lý cookie của **chính các tài khoản Roblox của bạn** và không liên kết với Roblox Corporation hoặc VNGGames.

> Cookie tương đương mật khẩu. Không chia sẻ, không đăng lên GitHub, không gửi cho người khác. Bản này chưa được kiểm chứng trên Windows/Roblox thật và **không thể hứa sửa mọi lỗi “Session expired”**. Xem [VERIFICATION.md](VERIFICATION.md).

Tài liệu chính tiếng Anh: [README.md](README.md).

## RAM làm được gì

- **Giao diện gọn, không trang trí:** trang Accounts là card nhập mục tiêu launch, một toolbar (*Select visible*, *Check all*, *Re-login expired*, *Session Doctor*), rồi danh sách tài khoản kèm panel chi tiết bên phải; số liệu và mã `net` nằm ở thanh trạng thái. Không có lớp nào vẽ đè lên lớp khác, toàn bộ là Tk thuần — không Pillow, không ảnh, không thêm dependency.
- **Mục Phiên chạy (mới)** trong sidebar: liệt kê tiến trình Roblox đang chạy trên máy — PID, tên file (`RobloxPlayerBeta.exe`), thời gian chạy và RAM — khớp với tài khoản qua `last_pid` đã lưu, kèm nút *Kiểm tra phiên* cho tài khoản khớp và *Kết thúc* (có xác nhận) để đóng một hoặc tất cả tiến trình. Tiến trình đang chạy **không** chứng minh cookie còn hiệu lực; app nói rõ điều đó và *Kiểm tra phiên* mới là bước hỏi Roblox.
- **6 theme có sẵn (Aurora, Midnight, Catppuccin, Light, Forest, Sunset).** *Aurora* là mặc định; nút đổi theme trên header xoay vòng cả 6 theme cùng theme JSON của bạn.
- Hàng **Expired** có nút **Re-login** thay vì Launch mù; mốc thời gian được ghi rõ là **Last check**, không phải hạn cookie do Roblox cấp.
- Duplicate `Set-Cookie` mâu thuẫn, Domain/Path scope không rõ ràng, duplicate security attribute, expiry sai định dạng và cookie bị gộp bằng dấu phảy được xử lý là **inconclusive**, không áp dụng first/last-wins và không tự suy ra cookie hết hạn. Trạng thái ambiguous chặn candidate trong validation/launch/maintenance/renew.
- Backup dùng snapshot đã bảo vệ rõ ràng hoặc bỏ qua khi main không hợp lệ; legacy cookie/metadata được migrate sang DPAPI, unknown account field được giữ nguyên, và backup legacy dùng để recovery được mã hoá trước khi sử dụng. Main hợp lệ nhưng không thể bảo vệ sẽ mở read-only thay vì âm thầm khôi phục backup cũ.
- Kết quả Web login chỉ chấp nhận envelope `dpapi:` hiện tại; decrypt plaintext/base64 legacy chỉ nằm trong migration của AccountStore.
- Callback check/launch mang generation để kết quả/progress/prompt cũ không ghi đè trạng thái mới.
- Các hộp xác nhận refresh/thay thế/lưu unverified/xóa tài khoản mặc định **No**. Redaction phủ các field cookie trong header/JSON và định dạng opaque đã biết; vẫn phải review thủ công log trước khi chia sẻ vì không thể đoán mọi định dạng cookie tương lai trong văn bản tự do.
- Polling cục bộ khi đăng nhập giảm từ 2 giây xuống 0,5 giây và polling kết quả helper từ 500ms xuống 250ms. Vẫn giữ validate đúng cookie, DPAPI, host allowlist, backoff và xóa profile tạm. Đây **không** phải cam kết Roblox đăng nhập nhanh hơn hoặc session không bao giờ hết hạn.
- 5 ngôn ngữ: **English, Tiếng Việt, 日本語, 한국어, 中文（简体）**; đổi ngôn ngữ không xóa nội dung đang nhập.
- 6 theme có sẵn: Aurora, Midnight, Catppuccin, Light, Forest, Sunset.
- Theme tùy chỉnh bằng **JSON dữ liệu** hoặc API trong source; app không chạy file Python từ theme.
- Ảnh PNG logo/header tùy chọn, được kiểm tra chữ ký file, đường dẫn, dung lượng và số pixel.
- Tùy chỉnh màu nhấn, font/cỡ chữ, kiểu/khoảng đệm nút, tốc độ animation.
- Settings được validate, có thanh footer cố định và vùng cuộn trên màn hình nhỏ.
- **Automatic maintenance `/v1` mặc định TẮT** với cài đặt mới/thiếu khóa; lựa chọn bật rõ ràng trước đó vẫn được giữ.
- Sửa lỗi khôi phục vị trí cuộn của Details sau khi Tk rebuild canvas.

## Dành cho ai, và những câu người ta thật sự tìm

- **“Roblox bị session expired sau khi bật/tắt VPN”** — Roblox gắn phiên với IP đã tạo ra nó; app phát hiện mạng đổi, ngừng tự refresh để không "đá" phiên, và cho Re-login một nút. [Chi tiết](#sự-cố-session-expired-khi-bậttắt-vpn-hoặc-đổi-mạng).
- **“Quản lý nhiều tài khoản Roblox trên một máy”** — một danh sách, cookie riêng từng account, mở nhiều instance, không phải chuyển qua lại trình duyệt.
- **“Roblox account manager cho Windows”** — một file `RobloxAccountManager.exe`, không installer, không cloud, dữ liệu nằm trong `%LOCALAPPDATA%\RobloxAccountManager\`.
- **“Kiểm tra cookie Roblox còn sống không”** — *Check* hỏi Roblox bằng đúng cookie đã lưu và trả về `valid` / `expired` / `inconclusive`, không đoán.
- **“Tiến trình Roblox nào đang dùng tài khoản của tôi?”** — trang *Phiên chạy* liệt kê `RobloxPlayerBeta.exe` đang mở kèm PID, thời gian chạy, RAM và account khớp qua `last_pid`.
- **“Ở Việt Nam phải dùng VPN mới vào Roblox”** — app được làm cho đúng tình huống đó: một exit cố định, mã `net <code>` hiển thị, và Re-login thay vì Launch mù. [Hướng dẫn](#bắt-buộc-phải-dùng-vpn-mới-vào-được-roblox-ví-dụ-ở-việt-nam).

**Từ khoá:** quản lý tài khoản Roblox · nhiều tài khoản Roblox một máy · kiểm tra cookie Roblox ·
session Roblox hết hạn · mở nhiều Roblox cùng lúc · Roblox launcher Windows · app Python Tkinter ·
mã hoá cookie DPAPI · VPN và Roblox.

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

## Sự cố “Session expired” khi bật/tắt VPN hoặc đổi mạng

Đây là hành vi **phía Roblox**, không phải lỗi hiển thị của app:

1. Khi bạn đăng nhập, Roblox gắn phiên với **địa chỉ IP đã tạo ra phiên đó**.
2. Tắt/bật VPN, đổi Wi-Fi, đổi hotspot 4G/5G hoặc ISP cấp IP mới ⇒ IP đổi ⇒ Roblox **có thể kết thúc phiên** ngay từ request kế tiếp (thường là `401` từ `users.roblox.com/v1/users/authenticated`).
3. Phiên đã bị Roblox kết thúc thì **không phần mềm nào hồi sinh được**, kể cả `/v1` refresh hay `/v2` renew. Cách duy nhất là **đăng nhập lại trên đúng mạng bạn sẽ dùng**.

Vì vậy app không hứa “không bao giờ hết hạn” (điều đó là bất khả thi), mà làm đúng sáu việc:

- **Không tự đá phiên của bạn:** app ghi lại dấu vết mạng cục bộ (hash 12 ký tự của địa chỉ egress, **không** gọi dịch vụ IP bên thứ ba, không lưu IP thô). Khi phát hiện mạng/IP đã đổi, app **tạm dừng** refresh `/v1` tự động — vì refresh từ IP mới chính là request dễ làm phiên chết hẳn. Banner đầu danh sách và dòng **Network changed** trên từng tài khoản nói rõ điều này.
- **Không báo “Expired” oan:** nếu một tài khoản vừa hợp lệ gần đây (hoặc vừa đổi mạng) mà bị `401`, app tự kiểm tra lại tối đa 2 lần bằng `GET` chỉ-đọc trước khi gán nhãn `expired`. Lỗi mạng/429/5xx/CSRF vẫn là `unknown`, không bao giờ bị đổi thành `expired`.
- **Đăng nhập lại một cú bấm, báo cáo trung thực:** hàng `Expired` có nút **Re-login**; **Re-login expired** đưa toàn bộ vào hàng đợi, mở lần lượt từng cửa sổ WebView2 và **giữ nguyên tài khoản, bí danh, mô tả, BrowserTrackerID**. Tài khoản đã hợp lệ hoặc đang bận được bỏ qua, cuối đợt báo “đã đăng nhập 2/3” thay vì im lặng dừng. **Session Doctor** giải thích từng tài khoản và bước tiếp theo.
- **Làm nốt việc bạn đã bắt đầu:** nếu hàng đợi bắt đầu từ cú bấm **Launch**, những tài khoản đăng nhập thành công sẽ **tự mở game** khi hàng đợi xong. Nếu phiên chết ngay giữa lúc mở game, app mời đăng nhập lại rồi tự mở tiếp.
- **Launch không tự bắn vào chân:** chỉ thử lại **một lần** với lỗi tạm thời (mạng/5xx/worker); **không bao giờ** thử lại khi Roblox từ chối phiên (401, cookie ambiguous, cookie xoay vòng chưa xác minh, 429). Kiểm tra nhiều tài khoản ngay sau khi đổi mạng sẽ hỏi trước, mặc định **Không**.
- **Tự giải thích:** khi mở app, nếu mạng đã đổi, Activity ghi kèm mã mạng ngắn; Session Doctor tự cập nhật khi có kết quả; **Export report / Copy report** tạo báo cáo chẩn đoán **không chứa cookie** để bạn chia sẻ.

Quy trình khuyến nghị để không gặp lại:

1. Chọn **một mạng cố định** cho Roblox (VPN luôn bật, hoặc luôn tắt) và đăng nhập trên chính mạng đó.
2. Đăng nhập bằng **Web login của app** (profile WebView2 riêng, tự xóa) thay vì copy cookie từ browser đang mở. Nếu vẫn copy tay: **đăng xuất khỏi browser** sau khi copy, vì Roblox xoay vòng giá trị mới nhất và có thể đăng xuất bản cũ.
3. Đừng dùng cùng một cookie ở hai nơi cùng lúc (browser + app, hoặc hai máy).
4. Khi buộc phải đổi mạng: mở **Session Doctor → Re-login all expired**; đăng nhập lại trên mạng sẽ dùng lâu dài.
5. Bật `session_maintenance` chỉ khi bạn hiểu `/v1/session/refresh` **thay thế** phiên hiện tại; app đã tự dừng refresh khi mạng đổi, nhưng request đang bay thì không thu hồi được.

Ghi chú kỹ thuật: dấu vết mạng chỉ đọc **bảng định tuyến cục bộ** (`connect()` UDP không gửi gói tin), nên không có request nào ra ngoài. Nếu ISP đổi IP công khai mà card mạng không đổi, app không phát hiện được — khi đó hãy dựa vào mốc **Last verified** trong Details/Session Doctor.

## Bố cục

Không còn "ngôn ngữ thiết kế" để giải thích, và đó là chủ ý: hero kính xanh phía
trên danh sách đã bị bỏ, vì card + pill + khối số liệu cùng vẽ trên một canvas là
cách nhanh nhất để chữ nọ đè lên chữ kia trong Tk. Thứ còn lại là bố cục phải chạy
được hằng ngày:

| Vùng | Nội dung |
| --- | --- |
| Header | Tiêu đề trang, ô tìm kiếm, chọn ngôn ngữ, nút theme. |
| Trang Accounts | Card nhập mục tiêu launch (Place ID / Job ID / Launch data / phương thức), toolbar, danh sách tài khoản, panel chi tiết. |
| Trang Sessions | Mỗi Roblox client đang chạy là một card: PID, tên file, thời gian chạy, RAM, tài khoản khớp, nút *End client*. |
| Status bar | Số đã chọn / hợp lệ / hết hạn, mã `net` và số version. |

Cửa sổ mở ở 980×620 (hoặc nhỏ hơn nếu màn hình nhỏ) và không thu nhỏ dưới 780×500,
nên vừa trên màn hình có taskbar và còn chỗ cho cửa sổ game bên cạnh. Card bo tròn
và pill được vẽ bằng canvas Tk (`ram_app/ui_kit.py`), theme chỉ là bảng màu dữ
liệu, không phụ thuộc ảnh chụp hay file asset.

## Cửa sổ có animation

Bên cạnh cửa sổ Tk cổ điển giờ có thêm một cửa sổ thứ hai: vẫn là danh sách tài
khoản, check cookie và launch đó, nhưng vẽ bằng HTML/CSS/JS trong WebView2 — trang
trượt, hộp thoại bật lên, bong bóng nổ khi bấm, nền aurora trôi chậm. Chính app phục
vụ trang này qua loopback, nên không có gì rời khỏi máy bạn.

```powershell
python main.py --ui web    # cửa sổ animation
python main.py --ui tk     # cửa sổ cổ điển
python main.py             # auto: thử bản animation, lỗi thì mở Tk
```

Đây là cửa sổ `v1.2.1` mở mặc định. Web login/Re-login, launch hàng loạt, bảo trì
session và việc lưu cookie bị xoay vẫn chỉ có ở cửa sổ Tk — chạy `--ui tk` khi cần
những thứ đó. Bridge **không gửi cookie xuống trang**; xem
[docs/WEBUI.md](docs/WEBUI.md) để biết mô hình bảo mật và giới hạn cụ thể.

### Rust core (chỉ trên nhánh, chưa phát hành)

Thư mục `rust/` là bản Rust của phần đứng sau cửa sổ: lưu tài khoản, DPAPI, kiểm
tra cookie, danh sách phiên, tuỳ chọn, và đúng cầu nối `/api/state` +
`/api/action` — dùng chung một giao diện HTML/CSS/JS. **Đây không phải file bạn
tải về**: nó thêm/kiểm tra tài khoản, kết thúc client và mở được game, nhưng phần
lấy ticket chưa từng chạy với Roblox thật, còn Web login/re-login vẫn chỉ có
trong bản Python — nên EXE phát hành không đổi. Trên `windows-latest` nó build
được, qua 102 test và tạo ra file 1.604.608 byte; xem [docs/RUST_CORE.md](docs/RUST_CORE.md) để biết hợp
đồng dữ liệu và giới hạn thật của con số đó.

## Mục Phiên chạy — xem cái gì đang mở

Bấm **Phiên chạy (Sessions)** ở sidebar để biết tiến trình Roblox nào đang chạy trên máy:

- App đọc `tasklist /fo csv /nh` (Windows) hoặc `ps -eo pid=,etime=,rss=,args=` (Linux/macOS) trong một worker thread; chỉ giữ tiến trình có tên khớp `RobloxPlayerBeta`, `RobloxPlayerLauncher`, `RobloxPlayer` — `RobloxStudioBeta` và tiến trình lạ bị bỏ qua.
- Danh sách tự làm mới mỗi 4 giây khi đang mở trang (rời trang là dừng ngay). Dòng chỉ được dựng lại khi tập PID thay đổi, nên rê chuột và vị trí cuộn không bị nhảy.
- Một dòng chỉ được gán cho tài khoản khi PID trùng `last_pid` mà app đã lưu lúc launch; còn lại hiện *Không rõ tài khoản*, không đoán bừa.
- **Kết thúc (End client)** hỏi trước rồi mới kill PID đó (`taskkill /PID … /T /F`, hoặc `kill -TERM`). Nếu Windows từ chối, app hiện nguyên văn lỗi. Kết thúc tiến trình **không** xoá tài khoản hay cookie; nó chỉ xoá `last_pid` cũ để dòng đó không tiếp tục “nhận vơ” một phiên đã chết.
- **Kiểm tra phiên (Check session)** mới là bước hỏi Roblox xem cookie còn dùng được hay không.

Tên tiến trình, PID và tên tài khoản là dữ liệu: app không dịch và không redact chúng thành nội dung sai, và bước liệt kê này không gửi gì ra khỏi máy.

## Bắt buộc phải dùng VPN mới vào được Roblox (ví dụ ở Việt Nam)

Roblox bị chặn ở một số nơi, nên bạn buộc phải bật VPN để vào `roblox.com` và để Roblox client kết nối được. Điều đó **không** mâu thuẫn với cách app hoạt động — chỉ cần giữ **một đường ra cố định**:

1. **Chọn đúng một server VPN** (cùng quốc gia/thành phố, cùng exit IP) và bật nó **trước khi đăng nhập**. Tránh "random server", "fastest server" hay VPN tự đổi IP mỗi lần kết nối — đó chính là thứ làm phiên chết.
2. **Đăng nhập lại một lần khi VPN đang bật** (Web login của app), rồi **không tắt VPN** trong lúc dùng app và mở game.
3. Code mạng hiện ở thanh dưới cùng: `net 3f9a1c2b7d40`. Nếu VPN ngắt rồi nối lại vào server khác, code đổi và app hiện banner **Network changed** → lúc đó hãy **Re-login**, đừng bấm Launch.
4. Nếu VPN có **split tunneling** (định tuyến theo ứng dụng): cho `RobloxPlayerBeta.exe` và cửa sổ WebView2 của app đi qua VPN. Điểm quan trọng là **IP mà Roblox nhìn thấy** phải giống nhau giữa lúc đăng nhập, kiểm tra và mở game.
5. Exit IP dùng chung (datacenter) có thể bị Roblox hỏi captcha hoặc chặn. Thử server khác thì phải **đăng nhập lại** — đổi server là đổi IP.

App xử lý đúng tình huống này:

- Trước khi mở game, nếu mạng hiện tại khác mạng đã xác minh, app hỏi: **Có** = đăng nhập lại trước (sau đó tự mở game) · **Không** = vẫn mở · **Huỷ** = không làm gì.
- App **không tự gửi** refresh `/v1` khi mạng đã đổi, nên không tự tay "đá" phiên còn sống.
- **Re-login expired** hoặc **Session Doctor** để đăng nhập lại lần lượt, giữ nguyên alias/mô tả/ID.

## Cài đặt

**Hãy tải EXE và file `.sha256` từ cùng một trang release rồi so hash trước khi chạy. Mọi file EXE đưa từ nguồn khác đều chưa được xác minh, và tài liệu này không chứng nhận chúng trên Windows/Roblox.**

1. Sao lưu `%LOCALAPPDATA%\RobloxAccountManager\` trước khi nâng cấp.
2. Đọc `VERIFICATION.md`, cài Python 3.12 x64 và dependencies được pin, rồi chạy các lệnh kiểm tra trong phần **Build và test từ source**.
3. Chạy source đã review bằng `python main.py`. Bản cài mới có maintenance **OFF**.
4. Mở **Settings → Session safety**, đọc cảnh báo trước khi bật maintenance. Nên giữ `/v2` ở chế độ `ask`.
5. Dùng tài khoản disposable để test Web login/launch đầu tiên.

Release được tạo bởi `.github/workflows/release.yml`: build trên `windows-latest`, chạy đúng các gate như CI, đối chiếu `--version` của EXE với version source, rồi phát hành EXE + SHA-256 + ZIP Windows + source archive. Chỉ tải từ cùng một release và so hash trước khi chạy. Không được gọi EXE internal 3.x cũ là bản hiện tại.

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
node --test ram_app/webui/tests/state.test.mjs
python -m unittest discover -s tests
python main.py --version
python main.py
```

Chạy `build_exe.bat` để xóa output `build`/`dist` cũ, compile, lint, test, kiểm tra version source và build onefile bằng `RobloxAccountManager.spec`. Kết quả phiên bản phải là `1.2.1`. Build thành công vẫn chưa phải chứng nhận Windows/Roblox; cần kiểm tra đúng artifact và môi trường Windows thật trước khi phát hành.

Trên Linux có Xvfb:

```bash
python3 -m py_compile main.py web_login_helper.py ram_app/*.py tests/*.py
python3 -m ruff check .
xvfb-run -a python3 -m unittest discover -s tests
```

## Bảo mật và phát hành

- Cookie/metadata được bảo vệ bằng DPAPI của đúng user Windows; frozen build không fallback plaintext. Backup mới phải dùng snapshot đã bảo vệ; main không hợp lệ không được đè backup tốt.
- Log được redact cookie/ticket/CSRF/client assertion theo ngữ cảnh và định dạng đã biết. Không upload telemetry trong source này; vẫn phải kiểm tra thủ công trước khi chia sẻ.
- Không publish thư mục dữ liệu, `accounts.json`, backup, ảnh cá nhân hoặc log chưa kiểm tra.
- Đọc [SECURITY.md](SECURITY.md), [CONTRIBUTING.md](CONTRIBUTING.md), và [docs/RELEASE_CHECKLIST.md](docs/RELEASE_CHECKLIST.md) trước khi chia sẻ.

Giấy phép GPL-3.0; xem [LICENSE](LICENSE) và [THIRD_PARTY_NOTICES.txt](THIRD_PARTY_NOTICES.txt).
