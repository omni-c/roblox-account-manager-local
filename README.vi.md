# Roblox Account Manager (RAM) v1.4.1 — Tiếng Việt

Bản **source candidate hiện tại, tăng cứng bảo mật session, parser cookie và storage — v1.4.1**, dành cho Windows x64 và ARM64. Các nhãn làm việc cục bộ trước đây và bản internal 3.x không phải bản phát hành public; tài liệu này không khẳng định đã public release. Gói source **không chứa EXE**, và tài liệu không chứng nhận EXE trên Windows/Roblox.

RAM dùng để quản lý cookie của **chính các tài khoản Roblox của bạn** và không liên kết với Roblox Corporation hoặc VNGGames.

> Cookie tương đương mật khẩu. Không chia sẻ, không đăng lên GitHub, không gửi cho người khác. Bản này chưa được kiểm chứng trên Windows/Roblox thật và **không thể hứa sửa mọi lỗi “Session expired”**. Xem [VERIFICATION.md](VERIFICATION.md).

Tài liệu chính tiếng Anh: [README.md](README.md).

## Nội dung trong v1.4.1

- Hàng **Expired** có nút **Re-login** thay vì Launch mù; mốc thời gian được ghi rõ là **Last check**, không phải hạn cookie do Roblox cấp.
- Duplicate `Set-Cookie` mâu thuẫn, Domain/Path scope không rõ ràng, duplicate security attribute, expiry sai định dạng và cookie bị gộp bằng dấu phảy được xử lý là **inconclusive**, không áp dụng first/last-wins và không tự suy ra cookie hết hạn. Trạng thái ambiguous chặn candidate trong validation/launch/maintenance/renew.
- Backup dùng snapshot đã bảo vệ rõ ràng hoặc bỏ qua khi main không hợp lệ; legacy cookie/metadata được migrate sang DPAPI, unknown account field được giữ nguyên, và backup legacy dùng để recovery được mã hoá trước khi sử dụng. Main hợp lệ nhưng không thể bảo vệ sẽ mở read-only thay vì âm thầm khôi phục backup cũ.
- Kết quả Web login chỉ chấp nhận envelope `dpapi:` hiện tại; decrypt plaintext/base64 legacy chỉ nằm trong migration của AccountStore.
- Callback check/launch mang generation để kết quả/progress/prompt cũ không ghi đè trạng thái mới.
- Các hộp xác nhận refresh/thay thế/lưu unverified/xóa tài khoản mặc định **No**. Redaction phủ các field cookie trong header/JSON và định dạng opaque đã biết; vẫn phải review thủ công log trước khi chia sẻ vì không thể đoán mọi định dạng cookie tương lai trong văn bản tự do.
- Polling cục bộ khi đăng nhập giảm từ 2 giây xuống 0,5 giây và polling kết quả helper từ 500ms xuống 250ms. Vẫn giữ validate đúng cookie, DPAPI, host allowlist, backoff và xóa profile tạm. Đây **không** phải cam kết Roblox đăng nhập nhanh hơn hoặc session không bao giờ hết hạn.
- **Đường mạng Singapore tùy chọn (Settings → Đường mạng, mặc định TẮT — chỉ dành cho người dùng ở Việt Nam bị chặn IP/ISP khỏi roblox.com):** hoặc dán proxy HTTP/SOCKS5 Singapore của riêng bạn, hoặc chuyển **Chế độ đường mạng** sang **Tự động** để RAM tự tìm đường thoát Singapore dùng được chỉ trong vài giây: tải song song các danh sách proxy public, dò ứng viên theo đợt nhanh, chỉ giữ đường thoát được xác nhận ở Singapore, rồi đo **tải thật tới roblox.com dưới tải song song** (các đợt GET đồng thời như trình duyệt tải trang thật, không chỉ một CONNECT) và xếp hạng thấp hơn những proxy “sống nửa vời” tải ì ạch hoặc gục khi tải song song. Đường thắng cùng các đường dự phòng đã xác minh được cache thành một pool nhỏ, đua kiểm tra ngay khi khởi động và tự đổi ngay trong cùng bridge loopback khi chết (không cần mở lại cửa sổ login), để WebView2 login luôn đi qua đường thoát Singapore còn sống và nhanh mà không cần cấu hình tay. Hộp login hiển thị trạng thái trực tiếp ngay bên dưới với tiến trình từng bước (tải danh sách → dò ứng viên → đo tốc độ → xác minh), IP/nước thoát, độ trễ GET thật (ms), trạng thái tải trang và giờ cập nhật; nếu đường lên chậm làm trang kẹt, WebView sẽ chờ form đăng nhập hiện thật và tự tải lại cho đến khi hiện. Nút **Kiểm tra đường mạng** dùng để test proxy tự nhập hoặc buộc dò mới ở chế độ Tự động. RAM không có máy chủ Singapore nào; route chết vẫn chỉ là lỗi transport (chưa kết luận, không bao giờ thành “hết hạn” giả), lỗi chứng chỉ bị chặn khi đi qua proxy, và game client Roblox vẫn kết nối trực tiếp.
- 5 ngôn ngữ: **English, Tiếng Việt, 日本語, 한국어, 中文（简体）**; đổi ngôn ngữ không xóa nội dung đang nhập.
- 5 theme có sẵn: Midnight, Catppuccin, Light, Forest, Sunset.
- Theme tùy chỉnh bằng **JSON dữ liệu** hoặc API trong source; app không chạy file Python từ theme.
- Ảnh PNG logo/header tùy chọn, được kiểm tra chữ ký file, đường dẫn, dung lượng và số pixel.
- Tùy chỉnh màu nhấn, font/cỡ chữ, kiểu/khoảng đệm nút, tốc độ animation.
- Settings được validate, có thanh footer cố định và vùng cuộn trên màn hình nhỏ.
- **Automatic maintenance `/v1` mặc định TẮT** với cài đặt mới/thiếu khóa; lựa chọn bật rõ ràng trước đó vẫn được giữ.
- **Maintenance được xả nhịp theo từng tài khoản (v1.2.0):** các tài khoản không còn cùng đến hạn một lúc — maintenance lần đầu được rải đều trong cửa sổ 6 giờ theo account id, nhịp đến hạn lặp lại có offset cố định riêng từng tài khoản, worker giãn cách ngẫu nhiên giữa các tài khoản, lỗi thì backoff theo loại (429 → 45 phút, mạng → 30 phút, khác → 15 phút), và `Retry-After` (dạng số giây hoặc HTTP-date) được tôn trọng tối đa 15 giây. Độ trễ launch và khoảng giãn anti-AFK cũng được jitter quanh cài đặt của bạn thay vì chạy đúng nhịp đồng hồ. Đánh dấu hết hạn vẫn nghiêm ngặt: chỉ bằng chứng xác thực từ chối đúng cookie đã lưu mới đánh dấu expired — lỗi mạng/429/5xx/timeout luôn inconclusive và giữ nguyên trạng thái cũ, và maintenance inconclusive không còn chặn launch bằng session đã lưu.
- **"Expired" giờ cần hai bằng chứng độc lập (v1.2.1):** tắt VPN giữa lúc kiểm tra từng khiến một khoảnh khắc xui xẻo thành hàng "Expired" vĩnh viễn, dù 9 tài khoản còn lại vẫn bình thường. Một lần bị từ chối duy nhất giờ chỉ là một *strike*: tài khoản giữ trạng thái cũ ("Valid · đang kiểm tra lại") và RAM tự động probe lại trong một cửa sổ mới vài phút sau; chỉ khi bị từ chối lần nữa mới xác nhận hết hạn, và bất kỳ lần kiểm tra/launch thành công nào cũng xóa strike. Launch cũng thử lại ticket vài lần khi identity probe vẫn hợp lệ (đúng mô hình "IP vừa thay đổi") thay vì thất bại hay refresh thành expired giả. Avatar tài khoản giờ hiển thị đúng kích thước ở mọi nơi (danh sách và panel chi tiết) với backoff khi tải hỏng, và Input link thêm khả năng tự lành: phím bấm mà cửa sổ đích nào cũng không nhận sẽ được thử lại ở auto-repeat kế tiếp, khi dừng mirror vẫn thả phím tới các cửa sổ đích đã biết gần nhất, và số event bị drop được hiện ở dòng trạng thái thay vì biến mất lặng lẽ.
- **Hiệu lực session giờ theo ngữ cảnh mạng (v1.3.0):** một cookie có thể hợp lệ hoàn toàn khi qua VPN nhưng bị từ chối từ IP nhà (và ngược lại), vì session Roblox gắn một phần với IP. RAM giờ ghi lại dấu vân tay mạng (giao diện mạng + IP egress công cộng) mà cookie từng validate thành công gần nhất. Bị từ chối từ một mạng *khác* — vừa tắt VPN, đổi ISP/quốc gia, đổi exit VPN — được coi là chưa rõ ràng ("mạng/IP đã đổi" ở panel chi tiết), **không** ghi strike hết hạn, chỉ tự kiểm tra lại định kỳ; ngay khi một probe validate được, mạng đó trở thành "nhà" mới của cookie. Hết hạn giờ chỉ có thể được xác nhận bằng các lần bị từ chối lặp lại ngay trên chính mạng cookie từng validate, nên quy trình kinh điển "đăng nhập bằng VPN, thoát/chơi game khi tắt VPN" không còn làm acc nhảy Expired được nữa. Maintenance nền cũng hoãn các tài khoản khi bạn đang ở mạng khác thay vì đốt các probe chắc chắn không kết luận được.
- **Đăng nhập web qua đường Singapore hết quay vô hạn (v1.3.1):** hạn 60 giây của discovery giờ được áp cả trong bước xác minh ứng viên cuối (trước đây một ứng viên treo có thể kéo dòng "Verifying the fastest Singapore exits..." ra nhiều phút), pool proxy chết thì bridge trả lỗi nhanh trong ngân sách 15 giây cho mỗi CONNECT để WebView hiện trang lỗi tải lại được thay vì cửa sổ đen, tick route mỗi phút có backoff thay vì dò lại toàn bộ vô hạn, trang kẹt thì validate lại pool cache trước khi dò toàn bộ, hộp login hiện trạng thái trang thật (đã tải/kẹt) lên trên spinner dò nền, và cửa sổ không còn mở đường thẳng-rồi-kẹt khi chưa có bridge — chờ route xong hoặc khởi động lại một lần với route thật. Ngữ cảnh mạng của cookie giờ cũng gồm proxy route đang hiệu lực, nên đổi proxy được tính là đổi mạng chứ không phải các lần bị từ chối lặp lại.
- **Tự động chuyển dự phòng khi proxy custom chết (v1.4.1):** nếu proxy Singapore tùy chỉnh liên tục làm rớt tunnel, RAM giờ dò pool SG tự động và tạm thời đi qua pool đó cho phiên này (proxy custom đã lưu giữ nguyên và nằm cuối pool; lưu Settings là quay về nó). Tunnel mới mở cũng được chờ kiểm tra 0.25 giây để proxy accept-rồi-cắt trễ vài trăm ms bị thử lại trong suốt, và nhịp nạp tunnel ấm thất bại sẽ nghỉ 20 giây thay vì dội proxy đang nghẹt.
- **Độ bền của SG route (v1.4.0):** bridge giờ rút cạn response đúng cách sau khi client half-close thay vì giết upstream giữa chừng (nguyên nhân kinh điển của ERR_CONNECTION_CLOSED / UNEXPECTED_EOF), kiểm tra tunnel vừa mở và thử lại tunnel chết ngay, pre-warm dùng TTL chặt hơn 15 giây. Launch giờ thử lại lần mint ticket thất bại thuần vì mạng (tunnel bị cắt) mà không coi đó là lỗi xác thực, các lần proxy custom làm rớt tunnel được báo trong Activity log, và watchdog đăng nhập nghỉ tăng dần giữa các lần tải lại trang lỗi thay vì dội liên tục vào proxy đang hồi.
- **Kiểm tra cấu hình rủi ro + nút cài đặt an toàn một cú nhấp (v1.3.9):** nếu settings.json đã lưu bật multi-instance, anti-AFK, input mirroring, bản sửa 773 hoặc độ ưu tiên CPU cao hơn normal, lúc khởi động và mỗi lần lưu cài đặt RAM đều ghi cảnh báo rủi ro dễ hiểu, và nút **Áp dụng cài đặt an toàn** (Settings → Advanced, hoặc mục Windows) tắt tất cả chỉ bằng một cú nhấp. Tuyến Singapore cố ý giữ nguyên — trên mạng bị chặn không có đường bare-IP; thay vào đó bạn nhận lưu ý rằng exit dùng chung/datacenter có thể liên kết các tài khoản dùng chúng. Tất cả các tùy chọn này vẫn mặc định TẮT/normal.
- **Tunnel ấm được kiểm tra sống trước khi dùng (v1.3.8):** tunnel pre-warm giờ được kiểm tra độ sống lúc lấy ra (tunnel bị proxy cắt idle hoặc lệch giao thức bị bỏ thay vì đưa cho trình duyệt — trước đây hiện thành ERR_CONNECTION_CLOSED ngay giây đầu), TTL rút xuống 30 giây. Discovery cũng lấp đầy mẫu đo bằng ứng viên sống khác khi geolocation chỉ tìm được vài exit SG (vòng xác minh vẫn ép exit thật là SG), và hộp đăng nhập không còn hiện trạng thái đo tốc độ khi chính trang đã đang tải.
- **SG route mượt hơn (v1.3.7):** bridge cục bộ giờ pre-warm sẵn các tunnel CONNECT tới www.roblox.com/auth.roblox.com để đợt kết nối đầu tiên của trang login không phải trả độ trễ bắt tay qua proxy cho từng kết nối, tự nạp lại ở nền (TTL 45 giây, lỗi làm ấm không tính vào bộ đếm hỏng của bridge). Xếp hạng khi dò giờ đo tải thật (thời gian tải 16KB đầu tiên từ roblox.com) chứ không chỉ headers — pool ưu tiên proxy truyền trang nhanh thật. Trần còn lại là bản thân các proxy public; muốn route nhanh thực sự hãy dùng proxy/VPS SG riêng ở chế độ Custom.
- **Singapore route mở sớm (v1.3.6):** cửa sổ đăng nhập không còn phải chờ trọn vòng dò — ngay khi proxy Singapore đầu tiên qua được xác minh thật, bridge được dựng và Web login của RAM mở ngay, các proxy dự phòng vẫn được tìm tiếp ở nền. Discovery cũng sống sót khi ip-api sập (đo trực tiếp ứng viên sống thay vì bỏ đợt; vòng xác minh vẫn ép exit thật là SG), thêm nguồn list thứ sáu, và hộp đăng nhập có nút chủ động **Open without SG route** khi bạn không muốn chờ. Một dòng tổng kết dò (số list/ứng viên sống/SG/đã xác minh) được ghi vào Activity log để chẩn đoán.
- **Sửa lỗi toggle VPN ở Việt Nam (v1.3.5):** panel chi tiết tài khoản giờ ghi rõ phiên đã xác thực trên mạng hiện tại hay trên một mạng khác (VPN/IP đã đổi) — bị từ chối từ mạng khác là chưa kết luận, không phải bằng chứng hết hạn, hãy quay lại đúng mạng đã xác thực (cùng exit VPN hoặc cùng SG route) và kiểm tra lại thay vì đăng nhập lại. Setup ổn định khuyến nghị cho người Việt: VPN hệ thống **tắt**, Settings → Singapore route **bật**, luôn đăng nhập bằng Roblox Web login của RAM (không cần Chrome) — mỗi cookie một ngữ cảnh mạng ổn định. Chính việc bật/tắt VPN giữa đăng nhập và kiểm tra gây ra hầu hết lỗi "Session Expired" giả. Xem CORE_NOTES.md để biết nghiên cứu và cách giảm rủi ro ban đúng nghĩa (không công cụ nào hứa được % miễn ban).
- **Thu hẹp dấu chân tiếp (v1.3.4):** profile đăng nhập WebView2 còn sót lại sau khi app bị tắt đột ngột/crash sẽ được tự động dọn khi khởi động (đóng bình thường vốn đã xoá); bỏ một đường code chết dùng tasklist.exe; trang Windows giờ có ghi chú rủi ro rõ ràng rằng anti-AFK/macro/nhân bản input gửi input giả lập mà Roblox/game có thể coi là botting — cả ba mặc định tắt. Xem mục kiểm kê dấu chân trong CORE_NOTES.md để biết RAM chạm vào những gì ngoài thư mục của chính nó.
- **Học từ các RAM Roblox khác (v1.3.3):** đa phiên bản giờ **mặc định tắt** khi cài mới (bản RAM gốc ic3w0lf22 cũng tắt mặc định sau khi một lập trình viên Byfron cảnh báo nhiều client có thể bị coi là hành vi ác ý — lựa chọn bạn đã bật trước đây vẫn được giữ, kiểm tra Settings → Advanced); bạn có thể **đặt một tài khoản MAIN** trong panel chi tiết và nút chọn hàng loạt sẽ không bao giờ quét nó vào batch một cách vô tình (cách làm của RoALT — bấm tay trực tiếp vẫn được); tài khoản không dùng quá 20 ngày có chấm vàng, quá 40 ngày chấm đỏ; **cảnh báo Discord qua webhook** tuỳ chọn cho hết phiên/lỗi khởi chạy (Settings → Discord alerts, mặc định tắt — chỉ gửi nội dung sự kiện và tên tài khoản, không bao giờ gửi cookie); và **backup vault mã hoá DPAPI** (nút Export/Import vault backup — chỉ dùng lại trên đúng máy, trùng lặp bị bỏ qua, không bao giờ ghi đè âm thầm).
- **Khởi chạy không còn sửa file của Roblox (v1.3.2):** preset/FPS/âm lượng từng được áp lại mỗi lần launch, và file preset đồ họa bị ghi ngay trong thư mục cài đặt client cạnh file exe — đúng kiểu dấu vết trông như can thiệp client. Giờ launch không bao giờ chạm vào file settings của Roblox: preset, giới hạn FPS và âm lượng chỉ áp dụng khi bạn bấm Apply, file preset chỉ nằm ở vị trí người dùng chuẩn `%LOCALAPPDATA%\Roblox\ClientSettings`, nút "Khôi phục file settings RAM đã sửa" cũng dọn luôn các flag bản cũ RAM để lại cạnh exe, và bản sửa 773 (khóa độc quyền RobloxCookies.dat) mặc định tắt — chỉ bật trong Settings khi mở nhiều client thật sự bị lỗi 773.
- Sửa lỗi khôi phục vị trí cuộn của Details sau khi Tk rebuild canvas.
- **Trang Windows (chỉ trên Windows):** bố cục cửa sổ client (tự động/lưới/cố định, đo kích thước tối thiểu Roblox chấp nhận, đa màn hình, không viền/luôn trên cùng), **chống AFK** theo từng cửa sổ (nhịp nudge/space/zoom có jitter, bỏ qua cửa sổ đang dùng, khôi phục focus/con trỏ), độ ưu tiên CPU, giải phóng bộ nhớ, preset đồ họa gộp vào `ClientAppSettings.json` (giữ nguyên khóa riêng của bạn), giới hạn FPS/âm lượng trong `GlobalBasicSettings` (chỉ ghi khi giá trị thật sự thay đổi; backup bản trước khi sửa được lưu trong thư mục của RAM, không nằm trong thư mục Roblox), và theo dõi tự khởi động lại khi crash có giới hạn số lần + cooldown. Chỉ cửa sổ do RAM khởi chạy trong phiên hiện tại mới bị đụng tới; mọi tùy chọn mặc định **TẮT**.
- **Link phím/chuột (trang Windows, mặc định TẮT):** khi có từ hai client do RAM quản lý đang chạy, phím và click bạn thao tác ở cửa sổ Roblox đang focus (WASD, nhảy, phím tắt, click đúng vị trí tương đối) được nhân bản trực tiếp sang mọi cửa sổ còn lại, tự co giãn theo kích thước từng cửa sổ. Nhân bản hoạt động theo **trạng thái giữ phím** (viết lại ở v1.1.0): engine theo dõi phím/nút bạn đang giữ thật và chỉ gửi khi bấm/thả — giữ W là giữ W ở mọi cửa sổ đã link cho tới khi bạn thả tay, phím lặp tự động (auto-repeat) không tốn thêm công việc nào và không chuyển cửa sổ lặp lại, còn click được gửi như một nhịp di chuột + bấm nguyên tử, con trỏ thật được trả về chỗ cũ sau đó. Mặc định **chuyển focus để gửi** chỉ đưa từng cửa sổ lên foreground khi bấm/thả và gửi input thật bằng `SendInput` (di chuột thuần không được nhân bản ở mode này); kiểu **PostMessage** không chuyển cửa sổ nhưng một số game bỏ qua, đổi lại nó nhân bản cả thao tác kéo khi đang giữ nút. Tùy chọn **Làm mới khi giữ phím** (focus mode, mặc định Tắt) sẽ gửi lại các phím đang giữ theo chu kỳ cho client làm rơi trạng thái phím khi mất focus. Dòng trạng thái hiển thị số cửa sổ đã link, số event đã nhân bản và các phím đang giữ; tắt link sẽ xả sạch phím đang giữ để không kẹt phím ở cửa sổ đích. Chỉ cửa sổ RAM track mới được link, thao tác của bạn không bao giờ bị thay đổi, và xung anti-AFK/macro (input tổng hợp) không bị nhân bản lại. Chuyển động camera kiểu pointer-lock không nhân bản được.
- **v1.0.8 sửa gốc rễ lỗi tunnel của cửa sổ đăng nhập:** helper WebView2 giờ nhận URL loopback của bridge pool ở UI process thay vì chỉ URL upstream thắng (trước đây cửa sổ login bị bridge một-proxy, không có failover — cùng proxy 952 ms chết trong mọi báo cáo `ERR_TUNNEL_CONNECTION_FAILED`). Pool cache được validate lại bằng burst song song thay vì một GET đơn, và bridge đua theo đợt tối đa bốn upstream, đua ngay từ đầu cho tới khi có mốc thời gian tunnel đầu tiên.
- **v1.0.7 rút gói phát hành còn bốn file:** EXE một file chạy ngay sau khi tải (không cần giải nén; lúc khởi động tự bung vài giây) và ZIP onedir đầy đủ, cho cả x64 lẫn ARM64. Không còn asset source/ram-core/sha256 lẻ (archive theo tag của GitHub + digest SHA-256 từng asset vẫn còn).
- **v1.0.6 tối ưu đường Singapore theo độ trễ thấp nhất và độ mượt:** dò tìm xác minh tối đa mười ứng viên, gom tới khi có ít nhất năm đường thoát đã qua burst-verify, cache giữ đường thắng + tối đa chín dự phòng, và xếp hạng ứng viên theo điểm mượt (latency burst trung bình + jitter) để đường đều thắng đường xóc; bridge chờ thử nhanh tỉ lệ theo thời gian mở đo được (sàn 0,5 giây), đưa đường dự phòng nhanh hơn >15% lên ưu tiên sớm hơn, và socket tunnel dùng SO_KEEPALIVE cùng TCP_NODELAY.
- **Bản build Windows ARM64 native:** từ bản này phát hành kèm gói `windows-arm64` (app Python + Rust core) build trên ARM64 runner bên cạnh gói x64 — máy Snapdragon/Copilot+ chạy native thay vì mô phỏng x64.
- **v1.0.5 sửa lỗi HTTPS trong bản đóng gói:** EXE bị mất codec `idna` của Python nên mọi lần kiểm tra session/launch đều lỗi `unknown encoding: idna`. Bản build nay đóng gói đầy đủ gói `encodings`, có cổng `--self-check` bắt buộc qua trước khi phát hành, và lỗi transport được báo sạch (không suy ra hết hạn). Bản này cũng chuẩn hoá **Rust core** (`rust/`) vào cây mã nguồn: cùng định dạng lưu trữ, CI chạy `cargo test`, phát hành kèm `ram-core-1.0.5-windows-x64.zip` (binary + web UI) bên cạnh EXE Python chính.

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
- RAM **không có VPN/proxy server hay IP giả nào của riêng mình**. Đường Singapore tùy chọn (trong Settings, mặc định TẮT) chỉ chuyển cửa sổ WebView2 login và các request API của chính RAM qua proxy/VPS tại Singapore **do bạn tự cung cấp**; nó không đổi cài đặt vùng/tuổi tài khoản, không vượt security control của Roblox và không đổi đường kết nối của game client Roblox. Bạn tự chịu trách nhiệm với thông tin proxy của mình và phải tuân theo Terms của Roblox cùng quy định hiện hành; người dùng tại Việt Nam cần xem thêm Terms và kênh Roblox-VNG chính thức.

## Cài đặt

**Package source không chứa EXE. Nếu dùng candidate v1.4.1 được cung cấp riêng, phải so hash đúng artifact; candidate không phải bản được chứng nhận Windows/Roblox.**

1. Sao lưu `%LOCALAPPDATA%\RobloxAccountManager\` trước khi nâng cấp.
2. Đọc `VERIFICATION.md`, cài Python 3.12 đúng kiến trúc máy (x64 trên Intel/AMD, ARM64 trên máy ARM) và dependencies được pin, rồi chạy các lệnh kiểm tra trong phần **Build và test từ source**.
3. Chạy source đã review bằng `python main.py`. Bản cài mới có maintenance **OFF**.
4. Mở **Settings → Session safety**, đọc cảnh báo trước khi bật maintenance. Nên giữ `/v2` ở chế độ `ask`.
5. Dùng tài khoản disposable để test Web login/launch đầu tiên.

Nếu sau này có EXE Windows, chỉ tải EXE và `.sha256` từ cùng một release rồi so sánh hash trước khi chạy. Không được gọi EXE internal 3.x cũ là v1.4.1.

Yêu cầu: Windows 10/11 x64 hoặc Windows 11 ARM64 (máy Snapdragon/Copilot+ PC — dùng gói windows-arm64; gói x64 chạy qua mô phỏng nhưng chậm hơn); .NET Framework 4.7.2+ và Edge WebView2 Runtime Evergreen cho Web login; Roblox client cho tính năng launch.

## Tùy biến

- Theme JSON: `%LOCALAPPDATA%\RobloxAccountManager\themes\`.
- Ảnh PNG: dùng **Browse** trong Settings để import vào `%LOCALAPPDATA%\RobloxAccountManager\assets\`.
- Trong Settings, bấm **Open themes folder**, thêm file `.json`, rồi **Reload themes**.
- Xem [docs/CUSTOMIZATION.md](docs/CUSTOMIZATION.md) và [docs/custom-theme.example.json](docs/custom-theme.example.json).
- Hướng dẫn đóng góp bản dịch: [docs/I18N.md](docs/I18N.md).

## Build và test từ source

Dùng Python 3.12 đúng kiến trúc máy (x64/ARM64) trên Windows:

```bat
python -m pip install -r requirements.txt
python -m compileall -q main.py web_login_helper.py ram_app tests
python -m ruff check .
python -m unittest discover -s tests
python main.py --version
python main.py
```

Chạy `build_exe.bat` để xóa output `build`/`dist` cũ, compile, lint, test, kiểm tra version source và build onefile bằng `RobloxAccountManager.spec`. Kết quả phiên bản phải là `1.4.1`. Build thành công vẫn chưa phải chứng nhận Windows/Roblox; cần kiểm tra đúng artifact và môi trường Windows thật trước khi phát hành.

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
