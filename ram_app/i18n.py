"""Small, dependency-free UI localization layer.

The source strings are intentionally used as catalog keys.  This keeps the
existing Tk code readable while allowing a widget tree to be localized without
translating account names, cookies, or diagnostic messages.  Missing entries
fall back to English and then to the source string.
"""
from __future__ import annotations

import re
import tkinter as tk
from functools import lru_cache

LANGUAGE_LABELS = {
    "en": "English",
    "vi": "Tiếng Việt",
    "ja": "日本語",
    "ko": "한국어",
    "zh": "中文（简体）",
}
SUPPORTED_LANGUAGES = tuple(LANGUAGE_LABELS)
DEFAULT_LANGUAGE = "en"


def normalize_language(value: object) -> str:
    """Return a supported catalog code, never an arbitrary locale string."""
    code = str(value or "").strip().lower().replace("_", "-")
    code = code.split("-", 1)[0]
    return code if code in LANGUAGE_LABELS else DEFAULT_LANGUAGE


# Vietnamese strings used by the previous UI are aliases, so old saved drafts
# and any not-yet-converted label still have a useful English source key.
SOURCE_ALIASES = {
    "Tài khoản": "Accounts",
    "Hoạt động": "Activity",
    "Cài đặt": "Settings",
    "Thêm tài khoản": "Add account",
    "Đăng nhập Web Roblox": "Roblox Web login",
    "Đăng nhập web": "Web login",
    "Hủy": "Cancel",
    "Huỷ": "Cancel",
    "Đóng": "Close",
    "Xóa": "Remove",
    "Xóa tài khoản": "Remove account",
    "Hợp lệ": "Valid",
    "Hết hạn": "Expired",
    "Chưa kiểm tra": "Not checked",
    "Kiểm tra phiên": "Check session",
    "Kiểm tra tất cả": "Check all",
    "Lưu cài đặt": "Save settings",
    "Chưa có tài khoản": "No accounts yet",
}

# English is also the fallback catalog.  Only strings which need a different
# fallback or contain format placeholders need to be listed here explicitly.
EN = {
    "Theme: {name}": "Theme: {name}",
    "Total accounts   {total}": "Total accounts   {total}",
    "Valid   {valid}": "Valid   {valid}",
    "Expired   {expired}": "Expired   {expired}",
    "{selected} selected   •   {valid} valid   •   {expired} expired   •   v{version}": "{selected} selected   •   {valid} valid   •   {expired} expired   •   v{version}",
    "Launch selected ({selected})": "Launch selected ({selected})",
    "{visible} / {total} accounts": "{visible} / {total} accounts",
    "Last check: {value}": "Last check: {value}",
    "Last launch request: {value}": "Last launch request: {value}",
    "Valid: {name} (ID {user_id})": "Valid: {name} (ID {user_id})",
    "Remove '{name}' and its saved cookie from this app?": "Remove '{name}' and its saved cookie from this app?",
    "Account {outcome}": "Account {outcome}",
    "No valid cookies. {invalid} line(s) were skipped.": "No valid cookies. {invalid} line(s) were skipped.",
    "Importing {processed}/{total}...": "Importing {processed}/{total}...",
    "Processed {processed}/{total}...": "Processed {processed}/{total}...",
    "Finished {processed}/{total}. Added: {added}; unverified: {unverified}; expired skipped: {expired}; inconclusive skipped: {inconclusive}; duplicates: {duplicates}; errors/invalid: {errors}.": "Finished {processed}/{total}. Added: {added}; unverified: {unverified}; expired skipped: {expired}; inconclusive skipped: {inconclusive}; duplicates: {duplicates}; errors/invalid: {errors}.",
    "Settings applied": "Settings applied",
    "Network route — Singapore proxy": "Network route — Singapore proxy",
    "Route Roblox Web login and API checks through my Singapore proxy": "Route Roblox Web login and API checks through my Singapore proxy",
    "Singapore proxy URL (http://host:port or socks5://user:pass@host:port)": "Singapore proxy URL (http://host:port or socks5://user:pass@host:port)",
    "Test route": "Test route",
    "Testing Singapore route...": "Testing Singapore route...",
    "Enter your Singapore proxy URL first, or turn the route off.": "Enter your Singapore proxy URL first, or turn the route off.",
    "RAM has no Singapore server of its own: paste YOUR proxy/VPS in Singapore. When ON, the WebView2 login window and every API check/launch ticket go through it; the Roblox game client itself still connects directly. The proxy password is stored only in settings.json on this PC — never share it, and only use a proxy you trust.": "RAM has no Singapore server of its own: paste YOUR proxy/VPS in Singapore. When ON, the WebView2 login window and every API check/launch ticket go through it; the Roblox game client itself still connects directly. The proxy password is stored only in settings.json on this PC — never share it, and only use a proxy you trust.",
    "Only use this if you are in Vietnam and Roblox blocks your IP, or your ISP blocks roblox.com. Do not use it to change your account country/region or bypass age verification.": "Only use this if you are in Vietnam and Roblox blocks your IP, or your ISP blocks roblox.com. Do not use it to change your account country/region or bypass age verification.",
    "Route mode": "Route mode",
    "My own proxy URL below": "My own proxy URL below",
    "Auto — built-in Singapore list (always updated)": "Auto — built-in Singapore list (always updated)",
    "Finding the fastest Singapore proxy...": "Finding the fastest Singapore proxy...",
    "Searching for a Singapore proxy...": "Searching for a Singapore proxy...",
    "Singapore route is OFF. Only turn it on if you are in Vietnam and Roblox blocks your IP.": "Singapore route is OFF. Only turn it on if you are in Vietnam and Roblox blocks your IP.",
    "Network route: Singapore proxy via {proxy} — exit {ip} ({country}), {ms} ms, updated {time}": "Network route: Singapore proxy via {proxy} — exit {ip} ({country}), {ms} ms, updated {time}",
    "Loading public proxy lists...": "Loading public proxy lists...",
    "Probing {n} proxy candidates...": "Probing {n} proxy candidates...",
    "{n} proxies alive. Checking Singapore exits...": "{n} proxies alive. Checking Singapore exits...",
    "{n} Singapore candidates. Measuring roblox.com speed...": "{n} Singapore candidates. Measuring roblox.com speed...",
    "Verifying the fastest Singapore exits...": "Verifying the fastest Singapore exits...",
    "Roblox is loading through the Singapore route...": "Roblox is loading through the Singapore route...",
    "Roblox page loaded. Sign in and finish 2FA in the WebView2 window.": "Roblox page loaded. Sign in and finish 2FA in the WebView2 window.",
    "The page seems stuck and is reloading automatically...": "The page seems stuck and is reloading automatically...",
    "Singapore route error. Open Settings, then Test route.": "Singapore route error. Open Settings, then Test route.",    'unused {days}d': 'unused {days}d',
    'Vault backup exported ({count} accounts)': 'Vault backup exported ({count} accounts)',
    'Imported {added} account(s) from vault backup': 'Imported {added} account(s) from vault backup',
    'Risk note: anti-AFK, macros and input mirroring send synthetic input into Roblox windows. Roblox and some games treat botting/automation on an account as a violation, and accounts can be banned for it. All three stay OFF unless you enable them — prefer playing manually on accounts you care about.': 'Risk note: anti-AFK, macros and input mirroring send synthetic input into Roblox windows. Roblox and some games treat botting/automation on an account as a violation, and accounts can be banned for it. All three stay OFF unless you enable them — prefer playing manually on accounts you care about.',

}

VI = {
    "Accounts": "Tài khoản",
    "Activity": "Hoạt động",
    "Account Manager": "Trình quản lý tài khoản",
    "WORKSPACE": "KHÔNG GIAN LÀM VIỆC",
    "MULTI-INSTANCE": "ĐA PHIÊN BẢN",
    "Sessions and launches": "Phiên đăng nhập và khởi chạy",
    "Redacted local events": "Sự kiện cục bộ đã được che thông tin",
    "Ready": "Sẵn sàng",
    "Add account": "Thêm tài khoản",
    "Import cookies": "Nhập cookie",
    "Roblox Web login": "Đăng nhập Web Roblox",
    "Web login": "Đăng nhập Web",
    "Re-login": "Đăng nhập lại",
    "Retry mutex": "Thử lại mutex",
    "Settings": "Cài đặt",
    "Theme": "Giao diện",
    "Theme: {name}": "Giao diện: {name}",
    "Launch selected": "Khởi chạy mục đã chọn",
    "Launch selected ({selected})": "Khởi chạy mục đã chọn ({selected})",
    "Cancel": "Hủy",
    "Cancelling...": "Đang hủy...",
    "Select visible": "Chọn các mục hiển thị",
    "Clear visible": "Bỏ chọn các mục hiển thị",
    "Check all": "Kiểm tra tất cả",
    "Export redacted log": "Xuất log đã che thông tin",
    "Clear": "Xóa",
    "LAUNCH TARGET": "MỤC TIÊU KHỞI CHẠY",
    "Place ID or Roblox game URL": "Place ID hoặc URL trò chơi Roblox",
    "Job ID (optional)": "Job ID (tùy chọn)",
    "Launch data (optional)": "Dữ liệu khởi chạy (tùy chọn)",
    "Method": "Phương thức",
    "No accounts yet": "Chưa có tài khoản nào",
    "Add a cookie or sign in through the isolated Roblox WebView2 window.": "Thêm cookie hoặc đăng nhập qua cửa sổ Roblox WebView2 riêng biệt.",
    "No accounts match this filter.": "Không có tài khoản nào khớp bộ lọc.",
    "ACCOUNT DETAILS": "CHI TIẾT TÀI KHOẢN",
    "Select an account to see details.": "Chọn một tài khoản để xem chi tiết.",
    "Alias": "Biệt danh",
    "Description": "Mô tả",
    "Save details": "Lưu chi tiết",
    "Launch": "Khởi chạy",
    "Check session": "Kiểm tra phiên",
    "Relink with Web login": "Liên kết lại bằng đăng nhập Web",
    "Paste new cookie": "Dán cookie mới",
    "Renew current session": "Gia hạn phiên hiện tại",
    "Copy user ID": "Sao chép User ID",
    "Remove": "Xóa",
    "Remove account": "Xóa tài khoản",
    "Valid": "Hợp lệ",
    "Expired": "Hết hạn",
    "Not checked": "Chưa kiểm tra",
    "Check failed": "Kiểm tra thất bại",
    "Valid · last known": "Hợp lệ · lần biết gần nhất",
    "Valid · rechecking": "Hợp lệ · đang kiểm tra lại",
    "Valid session": "Phiên hợp lệ",
    "Expired — relogin required": "Hết hạn — cần đăng nhập lại",
    "Check inconclusive": "Kiểm tra chưa kết luận",
    "Queued": "Đang chờ",
    "Checking": "Đang kiểm tra",
    "Validating": "Đang xác thực",
    "Refreshing": "Đang làm mới",
    "Validating renewal": "Đang xác thực gia hạn",
    "Getting ticket": "Đang lấy ticket",
    "Launching": "Đang khởi chạy",
    "Never": "Chưa bao giờ",
    "No username": "Không có tên người dùng",
    "unknown": "không rõ",
    "Total accounts   {total}": "Tổng tài khoản   {total}",
    "Valid   {valid}": "Hợp lệ   {valid}",
    "Expired   {expired}": "Hết hạn   {expired}",
    "{selected} selected   •   {valid} valid   •   {expired} expired   •   v{version}": "Đã chọn {selected}   •   {valid} hợp lệ   •   {expired} hết hạn   •   v{version}",
    "{visible} / {total} accounts": "{visible} / {total} tài khoản",
    "Last check: {value}": "Kiểm tra lần cuối: {value}",
    "Last launch request: {value}": "Yêu cầu khởi chạy lần cuối: {value}",
    "Account details saved": "Đã lưu chi tiết tài khoản",
    "Settings applied": "Đã áp dụng cài đặt",
    "Language": "Ngôn ngữ",
    "Interface language": "Ngôn ngữ giao diện",
    "Font": "Phông chữ",
    "Font family": "Bộ phông chữ",
    "Font size": "Cỡ chữ",
    "Button style": "Kiểu nút",
    "Button padding": "Khoảng đệm nút",
    "Animation speed": "Tốc độ animation",
    "Logo PNG (optional)": "Ảnh logo PNG (tùy chọn)",
    "Header PNG (optional)": "Ảnh banner PNG (tùy chọn)",
    "Browse": "Chọn file",
    "Auto-detect": "Tự động phát hiện",
    "Open data folder": "Mở thư mục dữ liệu",
    "Save settings": "Lưu cài đặt",
    "Save account": "Lưu tài khoản",
    "Check cookie": "Kiểm tra cookie",
    "Use cookie manually": "Dùng cookie thủ công",
    "Open secure Roblox login": "Mở đăng nhập Roblox an toàn",
    "Sign in with Roblox": "Đăng nhập bằng Roblox",
    "Import multiple cookies": "Nhập nhiều cookie",
    "Start import": "Bắt đầu nhập",
    "Cancel import": "Hủy nhập",
    "Close": "Đóng",
    "Alias / display label (optional)": "Biệt danh / nhãn hiển thị (tùy chọn)",
    ".ROBLOSECURITY cookie value": "Giá trị cookie .ROBLOSECURITY",
    "Cookie giống mật khẩu. Không chia sẻ, không gửi vào chat/log. Có thể dùng Web login để app tự đọc cookie.": "Cookie giống mật khẩu. Không chia sẻ, không gửi vào chat/log. Có thể dùng Web login để app tự đọc cookie.",
    "Checking cookie with Roblox...": "Đang kiểm tra cookie với Roblox...",
    "Save unverified account?": "Lưu tài khoản chưa xác minh?",
    "Roblox not found": "Không tìm thấy Roblox",
    "Invalid delay": "Độ trễ không hợp lệ",
    "Invalid Roblox path": "Đường dẫn Roblox không hợp lệ",
    "Invalid settings": "Cài đặt không hợp lệ",
    "Launch method": "Phương thức khởi chạy",
    "Launch delay between accounts (0–60 seconds)": "Độ trễ giữa các tài khoản (0–60 giây)",
    "When the identity endpoint confirms the session is invalid": "Khi endpoint identity xác nhận phiên không hợp lệ",
    "Enable multi-instance (hold ROBLOX_singletonMutex while app is open)": "Bật đa phiên bản (giữ ROBLOX_singletonMutex khi app mở)",
    "Apply RAM 773 fix (exclusive lock on RobloxCookies.dat)": "Áp dụng RAM 773 fix (khóa độc quyền RobloxCookies.dat)",
    "Check saved cookies on startup (can increase Roblox rate-limit usage)": "Kiểm tra cookie đã lưu khi khởi động (có thể tăng rate-limit Roblox)",
    "Automatically maintain cookie rotation (every 6 hours and before launch when due)": "Tự động duy trì xoay cookie (6 giờ/lần và trước khi khởi chạy khi đến hạn)",
    "Show account details panel": "Hiện bảng chi tiết tài khoản",
    "Interface animations (short hover and toast transitions)": "Animation giao diện (hover và toast ngắn)",
    "Save accounts when validation is inconclusive (network/429)": "Lưu tài khoản khi xác thực chưa kết luận (mạng/429)",
    "Flat": "Phẳng",
    "Outlined": "Có viền",
    "Comfortable": "Thoải mái",
    "Compact": "Gọn",
    "Custom theme file": "File theme tùy chỉnh",
    "Load theme JSON": "Tải theme JSON",
    "Theme JSON is data only; Python files are never executed.": "Theme JSON chỉ chứa dữ liệu; app không bao giờ thực thi file Python.",
    "PNG images are optional and stay on this device.": "Ảnh PNG là tùy chọn và chỉ được lưu trên thiết bị này.",
    "Automatic maintenance is OFF by default for public builds.": "Maintenance tự động mặc định TẮT trong bản public.",
    "Network route — Singapore proxy": "Đường mạng — proxy Singapore",
    "Route Roblox Web login and API checks through my Singapore proxy": "Đi qua proxy Singapore của tôi cho Web login Roblox và các lần kiểm tra API",
    "Singapore proxy URL (http://host:port or socks5://user:pass@host:port)": "URL proxy Singapore (http://host:port hoặc socks5://user:pass@host:port)",
    "Test route": "Kiểm tra đường mạng",
    "Testing Singapore route...": "Đang kiểm tra đường Singapore...",
    "Enter your Singapore proxy URL first, or turn the route off.": "Hãy nhập URL proxy Singapore trước, hoặc tắt đường mạng này.",
    "RAM has no Singapore server of its own: paste YOUR proxy/VPS in Singapore. When ON, the WebView2 login window and every API check/launch ticket go through it; the Roblox game client itself still connects directly. The proxy password is stored only in settings.json on this PC — never share it, and only use a proxy you trust.": "RAM không có máy chủ Singapore riêng: hãy dán proxy/VPS Singapore CỦA BẠN. Khi BẬT, cửa sổ đăng nhập WebView2 và mọi lần kiểm tra API/lấy ticket đều đi qua proxy đó; riêng game client Roblox vẫn kết nối trực tiếp. Mật khẩu proxy chỉ lưu trong settings.json trên máy này — đừng chia sẻ, và chỉ dùng proxy bạn tin cậy.",
    "Only use this if you are in Vietnam and Roblox blocks your IP, or your ISP blocks roblox.com. Do not use it to change your account country/region or bypass age verification.": "Chỉ dùng tính năng này nếu bạn đang ở Việt Nam và bị Roblox chặn IP, hoặc ISP của bạn chặn trang roblox.com. Đừng dùng để đổi quốc gia/vùng tài khoản hay vượt xác minh tuổi.",
    "Route mode": "Chế độ đường mạng",
    "My own proxy URL below": "Proxy của tôi (nhập ở ô dưới)",
    "Auto — built-in Singapore list (always updated)": "Tự động — danh sách Singapore tích hợp (luôn cập nhật)",
    "Finding the fastest Singapore proxy...": "Đang tìm proxy Singapore nhanh nhất...",
    "Searching for a Singapore proxy...": "Đang tìm proxy Singapore...",
    "Singapore route is OFF. Only turn it on if you are in Vietnam and Roblox blocks your IP.": "Đường Singapore đang TẮT. Chỉ bật nếu bạn ở Việt Nam và bị Roblox chặn IP.",
    "Network route: Singapore proxy via {proxy} — exit {ip} ({country}), {ms} ms, updated {time}": "Đường mạng: proxy Singapore qua {proxy} — thoát {ip} ({country}), {ms} ms, cập nhật {time}",
    "Loading public proxy lists...": "Đang tải danh sách proxy public...",
    "Probing {n} proxy candidates...": "Đang dò {n} ứng viên proxy...",
    "{n} proxies alive. Checking Singapore exits...": "{n} proxy còn sống. Đang kiểm tra đường thoát Singapore...",
    "{n} Singapore candidates. Measuring roblox.com speed...": "{n} ứng viên Singapore. Đang đo tốc độ tới roblox.com...",
    "Verifying the fastest Singapore exits...": "Đang xác minh các đường thoát Singapore nhanh nhất...",
    "Roblox is loading through the Singapore route...": "Roblox đang tải qua đường Singapore...",
    "Roblox page loaded. Sign in and finish 2FA in the WebView2 window.": "Trang Roblox đã tải xong. Hãy đăng nhập và hoàn tất 2FA trong cửa sổ WebView2.",
    "The page seems stuck and is reloading automatically...": "Trang có vẻ bị kẹt và đang tự tải lại...",
    "Singapore route error. Open Settings, then Test route.": "Lỗi đường Singapore. Hãy mở Settings rồi bấm Kiểm tra đường mạng.",    'Export vault backup': 'Xuất backup vault mã hoá',
    'Import vault backup': 'Nhập backup vault',
    'Mark as main account': 'Đặt làm tài khoản chính (MAIN)',
    'Main account (protected from bulk select)': 'Tài khoản chính (bảo vệ khỏi chọn hàng loạt)',
    'The main account is skipped by Select visible, so a batch launch/check never takes it by accident. Only one main at a time.': 'Tài khoản chính bị bỏ qua khi Chọn các mục hiển thị, để thao tác hàng loạt không vô tình đụng đến nó. Chỉ có một tài khoản chính tại một thời điểm.',
    'unused {days}d': 'không dùng {days} ngày',
    'Vault backup exported ({count} accounts)': 'Đã xuất backup vault ({count} tài khoản)',
    'Imported {added} account(s) from vault backup': 'Đã nhập {added} tài khoản từ backup vault',
    'No new accounts in backup (duplicates skipped)': 'Không có tài khoản mới trong backup (đã bỏ qua trùng lặp)',
    'Discord alerts (optional)': 'Cảnh báo Discord (tuỳ chọn)',
    'Send session-expired and launch-failure alerts to my Discord webhook': 'Gửi cảnh báo hết phiên / lỗi khởi chạy tới webhook Discord của tôi',
    'Discord webhook URL': 'URL webhook Discord',
    "Opt-in and OFF by default. The URL stays in this app's encrypted settings on this PC; only the event title and account name are sent — never cookies.": 'Tuỳ chọn, tắt mặc định. URL chỉ nằm trong cài đặt của app trên máy này; chỉ tiêu đề sự kiện và tên tài khoản được gửi — không bao giờ gửi cookie.',
    'Risk note: anti-AFK, macros and input mirroring send synthetic input into Roblox windows. Roblox and some games treat botting/automation on an account as a violation, and accounts can be banned for it. All three stay OFF unless you enable them — prefer playing manually on accounts you care about.': 'Lưu ý rủi ro: anti-AFK, macro và nhân bản input gửi input giả lập vào cửa sổ Roblox. Roblox và một số game coi botting/tự động hoá trên tài khoản là vi phạm, tài khoản có thể bị ban vì việc này. Cả ba đều TẮT trừ khi bạn tự bật — hãy chơi tay với tài khoản bạn quan tâm.',

}

JA = {
    "Accounts": "アカウント", "Activity": "アクティビティ", "Account Manager": "アカウント管理",
    "WORKSPACE": "ワークスペース", "MULTI-INSTANCE": "マルチインスタンス",
    "Sessions and launches": "セッションと起動", "Redacted local events": "マスク済みのローカルイベント",
    "Ready": "準備完了", "Add account": "アカウントを追加", "Import cookies": "Cookieをインポート",
    "Roblox Web login": "Roblox Webログイン", "Web login": "Webログイン", "Re-login": "再ログイン", "Retry mutex": "ミューテックスを再試行",
    "Settings": "設定", "Theme": "テーマ", "Theme: {name}": "テーマ: {name}",
    "Launch selected": "選択したアカウントを起動", "Launch selected ({selected})": "選択したアカウントを起動（{selected}）",
    "Cancel": "キャンセル", "Cancelling...": "キャンセル中...", "Select visible": "表示中を選択",
    "Clear visible": "表示中の選択を解除", "Check all": "すべて確認", "Export redacted log": "マスク済みログを出力",
    "Clear": "クリア", "LAUNCH TARGET": "起動対象", "Place ID or Roblox game URL": "Place IDまたはRobloxゲームURL",
    "Job ID (optional)": "Job ID（任意）", "Launch data (optional)": "起動データ（任意）", "Method": "方法",
    "No accounts yet": "アカウントがありません", "Add a cookie or sign in through the isolated Roblox WebView2 window.": "Cookieを追加するか、分離されたRoblox WebView2ウィンドウでサインインしてください。",
    "No accounts match this filter.": "条件に一致するアカウントがありません。", "ACCOUNT DETAILS": "アカウント詳細",
    "Select an account to see details.": "アカウントを選択すると詳細が表示されます。", "Alias": "別名", "Description": "説明",
    "Save details": "詳細を保存", "Launch": "起動", "Check session": "セッションを確認",
    "Relink with Web login": "Webログインで再リンク", "Paste new cookie": "新しいCookieを貼り付け",
    "Renew current session": "現在のセッションを更新", "Copy user ID": "ユーザーIDをコピー", "Remove": "削除",
    "Remove account": "アカウントを削除", "Valid": "有効", "Expired": "期限切れ", "Not checked": "未確認",
    "Check failed": "確認失敗", "Valid · last known": "有効・最後に確認済み", "Valid · rechecking": "有効・再確認中", "Valid session": "有効なセッション",
    "Expired — relogin required": "期限切れ・再ログインが必要", "Check inconclusive": "確認結果は不明",
    "Queued": "待機中", "Checking": "確認中", "Validating": "検証中", "Refreshing": "更新中",
    "Validating renewal": "更新を検証中", "Getting ticket": "チケットを取得中", "Launching": "起動中",
    "Never": "未実行", "No username": "ユーザー名なし", "unknown": "不明",
    "Total accounts   {total}": "アカウント合計   {total}", "Valid   {valid}": "有効   {valid}",
    "Expired   {expired}": "期限切れ   {expired}",
    "{selected} selected   •   {valid} valid   •   {expired} expired   •   v{version}": "選択 {selected}   •   有効 {valid}   •   期限切れ {expired}   •   v{version}",
    "{visible} / {total} accounts": "{visible} / {total} アカウント", "Last check: {value}": "最終確認: {value}",
    "Last launch request: {value}": "最終起動要求: {value}", "Account details saved": "アカウント詳細を保存しました",
    "Settings applied": "設定を適用しました", "Language": "言語", "Interface language": "表示言語",
    "Font": "フォント", "Font family": "フォントファミリー", "Font size": "フォントサイズ",
    "Button style": "ボタンスタイル", "Button padding": "ボタンの余白", "Animation speed": "アニメーション速度",
    "Logo PNG (optional)": "ロゴPNG（任意）", "Header PNG (optional)": "ヘッダーPNG（任意）",
    "Browse": "参照", "Auto-detect": "自動検出", "Open data folder": "データフォルダーを開く",
    "Save settings": "設定を保存", "Save account": "アカウントを保存", "Check cookie": "Cookieを確認",
    "Use cookie manually": "Cookieを手動で使用", "Open secure Roblox login": "安全なRobloxログインを開く",
    "Sign in with Roblox": "Robloxでサインイン", "Import multiple cookies": "複数のCookieをインポート",
    "Start import": "インポート開始", "Cancel import": "インポートをキャンセル", "Close": "閉じる",
    "Alias / display label (optional)": "別名／表示名（任意）", ".ROBLOSECURITY cookie value": ".ROBLOSECURITY Cookie値",
    "Checking cookie with Roblox...": "RobloxでCookieを確認しています...", "Save unverified account?": "未検証のアカウントを保存しますか？",
    "Roblox not found": "Robloxが見つかりません", "Invalid delay": "無効な遅延", "Invalid Roblox path": "無効なRobloxパス",
    "Invalid settings": "無効な設定", "Launch method": "起動方法", "Launch delay between accounts (0–60 seconds)": "アカウント間の遅延（0～60秒）",
    "When the identity endpoint confirms the session is invalid": "IDエンドポイントがセッション無効を確認した場合",
    "Enable multi-instance (hold ROBLOX_singletonMutex while app is open)": "マルチインスタンスを有効化（アプリ起動中にROBLOX_singletonMutexを保持）",
    "Apply RAM 773 fix (exclusive lock on RobloxCookies.dat)": "RAM 773修正を適用（RobloxCookies.datを排他ロック）",
    "Check saved cookies on startup (can increase Roblox rate-limit usage)": "起動時に保存済みCookieを確認（レート制限が増える可能性あり）",
    "Automatically maintain cookie rotation (every 6 hours and before launch when due)": "Cookieローテーションを自動保守（6時間ごと、期限前の起動時）",
    "Show account details panel": "アカウント詳細パネルを表示", "Interface animations (short hover and toast transitions)": "UIアニメーション（短いホバーとトースト）",
    "Save accounts when validation is inconclusive (network/429)": "検証結果が不明な場合もアカウントを保存（ネットワーク/429）",
    "Flat": "フラット", "Outlined": "アウトライン", "Comfortable": "標準", "Compact": "コンパクト",
    "Custom theme file": "カスタムテーマファイル", "Load theme JSON": "テーマJSONを読み込む",
    "Theme JSON is data only; Python files are never executed.": "テーマJSONはデータのみです。Pythonファイルは実行しません。",
    "PNG images are optional and stay on this device.": "PNG画像は任意で、このデバイスにのみ保存されます。",
    "Automatic maintenance is OFF by default for public builds.": "公開ビルドでは自動保守はデフォルトでオフです。",
    "Network route — Singapore proxy": "ネットワーク経路 — シンガポール プロキシ",
    "Route Roblox Web login and API checks through my Singapore proxy": "Roblox Web ログインと API チェックをシンガポール プロキシ経由にする",
    "Singapore proxy URL (http://host:port or socks5://user:pass@host:port)": "シンガポール プロキシ URL (http://host:port または socks5://user:pass@host:port)",
    "Test route": "経路をテスト",
    "Testing Singapore route...": "シンガポール経路をテスト中...",
    "Enter your Singapore proxy URL first, or turn the route off.": "先にシンガポール プロキシ URL を入力するか、経路をオフにしてください。",
    "RAM has no Singapore server of its own: paste YOUR proxy/VPS in Singapore. When ON, the WebView2 login window and every API check/launch ticket go through it; the Roblox game client itself still connects directly. The proxy password is stored only in settings.json on this PC — never share it, and only use a proxy you trust.": "RAM 自体にはシンガポール サーバーがありません。あなたのシンガポール プロキシ/VPS を貼り付けてください。オンにすると、WebView2 ログイン ウィンドウとすべての API チェック/起動チケットがそれを経由します。Roblox ゲーム クライアント自体は直接接続します。プロキシ パスワードはこの PC の settings.json にのみ保存されます。共有せず、信頼できるプロキシのみ使用してください。",
    "Only use this if you are in Vietnam and Roblox blocks your IP, or your ISP blocks roblox.com. Do not use it to change your account country/region or bypass age verification.": "フィーチャーは、ベトナムにお住まいで Roblox に IP をブロックされている場合、または ISP が roblox.com をブロックしている場合にのみ使用してください。アカウントの国/地域の変更や年齢確認の回避には使用しないでください。",
    "Route mode": "経路モード",
    "My own proxy URL below": "自分のプロキシ URL（下に入力）",
    "Auto — built-in Singapore list (always updated)": "自動 — 組み込みシンガポール リスト（常時更新）",
    "Finding the fastest Singapore proxy...": "最速のシンガポール プロキシを検索中...",
    "Searching for a Singapore proxy...": "シンガポール プロキシを検索中...",
    "Singapore route is OFF. Only turn it on if you are in Vietnam and Roblox blocks your IP.": "シンガポール経路はオフです。ベトナムにお住まいで Roblox に IP をブロックされている場合にのみオンにしてください。",
    "Network route: Singapore proxy via {proxy} — exit {ip} ({country}), {ms} ms, updated {time}": "ネットワーク経路: シンガポール プロキシ経由 {proxy} — 送出先 {ip} ({country}), {ms} ms, 更新 {time}",
    "Loading public proxy lists...": "公開プロキシリストを読み込んでいます...",
    "Probing {n} proxy candidates...": "{n} 件のプロキシ候補を調査中...",
    "{n} proxies alive. Checking Singapore exits...": "{n} 件のプロキシが稼働中。シンガポール出口を確認しています...",
    "{n} Singapore candidates. Measuring roblox.com speed...": "{n} 件のシンガポール候補。roblox.com への速度を計測中...",
    "Verifying the fastest Singapore exits...": "最速のシンガポール出口を検証しています...",
    "Roblox is loading through the Singapore route...": "シンガポール経由で Roblox を読み込んでいます...",
    "Roblox page loaded. Sign in and finish 2FA in the WebView2 window.": "Roblox ページが読み込まれました。WebView2 ウィンドウでサインインし、2FA を完了してください。",
    "The page seems stuck and is reloading automatically...": "ページが停止しているようで、自動的に再読み込みしています...",
    "Singapore route error. Open Settings, then Test route.": "シンガポール経路エラー。設定を開いて「経路をテスト」を実行してください。",    'Export vault backup': '暗号化バックアップをエクスポート',
    'Import vault backup': 'バックアップをインポート',
    'Mark as main account': 'メインアカウントに設定',
    'Main account (protected from bulk select)': 'メインアカウント（一括選択から保護）',
    'The main account is skipped by Select visible, so a batch launch/check never takes it by accident. Only one main at a time.': 'メインアカウントは一括選択から除外され、誤ってバッチに含まれません。メインは同時に1つだけです。',
    'unused {days}d': '未使用 {days}日',
    'Vault backup exported ({count} accounts)': 'バックアップをエクスポートしました（{count}アカウント）',
    'Imported {added} account(s) from vault backup': 'バックアップから{added}アカウントをインポートしました',
    'No new accounts in backup (duplicates skipped)': '新しいアカウントはありません（重複はスキップ）',
    'Discord alerts (optional)': 'Discordアラート（任意）',
    'Send session-expired and launch-failure alerts to my Discord webhook': 'セッション期限切れと起動失敗の警告をDiscord webhookに送信',
    'Discord webhook URL': 'Discord webhook URL',
    "Opt-in and OFF by default. The URL stays in this app's encrypted settings on this PC; only the event title and account name are sent — never cookies.": '任意・デフォルトOFF。URLはこのPCの暗号化設定内のみ。送信されるのはイベント名とアカウント名のみで、Cookieは決して送信されません。',
    'Risk note: anti-AFK, macros and input mirroring send synthetic input into Roblox windows. Roblox and some games treat botting/automation on an account as a violation, and accounts can be banned for it. All three stay OFF unless you enable them — prefer playing manually on accounts you care about.': '注意: アンチAFK、マクロ、入力ミラーリングはRobloxウィンドウに合成入力を送ります。Robloxや一部のゲームはアカウントでの自動化を違反とみなし、BANの対象になることがあります。いずれも明示的に有効化しない限りOFFです。大切なアカウントでは手動プレイをおすすめします。',

}

KO = {
    "Accounts": "계정", "Activity": "활동", "Account Manager": "계정 관리자", "WORKSPACE": "작업 공간",
    "MULTI-INSTANCE": "다중 인스턴스", "Sessions and launches": "세션 및 실행", "Redacted local events": "민감 정보가 가려진 로컬 이벤트",
    "Ready": "준비됨", "Add account": "계정 추가", "Import cookies": "쿠키 가져오기", "Roblox Web login": "Roblox 웹 로그인",
    "Web login": "웹 로그인", "Re-login": "다시 로그인", "Retry mutex": "뮤텍스 다시 시도", "Settings": "설정", "Theme": "테마",
    "Theme: {name}": "테마: {name}", "Launch selected": "선택한 계정 실행", "Launch selected ({selected})": "선택한 계정 실행({selected})",
    "Cancel": "취소", "Cancelling...": "취소 중...", "Select visible": "표시된 항목 선택", "Clear visible": "표시된 항목 선택 해제",
    "Check all": "모두 확인", "Export redacted log": "가린 로그 내보내기", "Clear": "지우기", "LAUNCH TARGET": "실행 대상",
    "Place ID or Roblox game URL": "Place ID 또는 Roblox 게임 URL", "Job ID (optional)": "Job ID(선택)",
    "Launch data (optional)": "실행 데이터(선택)", "Method": "방식", "No accounts yet": "계정이 없습니다",
    "Add a cookie or sign in through the isolated Roblox WebView2 window.": "쿠키를 추가하거나 분리된 Roblox WebView2 창에서 로그인하세요.",
    "No accounts match this filter.": "필터와 일치하는 계정이 없습니다.", "ACCOUNT DETAILS": "계정 세부 정보",
    "Select an account to see details.": "계정을 선택하면 세부 정보가 표시됩니다.", "Alias": "별칭", "Description": "설명",
    "Save details": "세부 정보 저장", "Launch": "실행", "Check session": "세션 확인", "Relink with Web login": "웹 로그인으로 다시 연결",
    "Paste new cookie": "새 쿠키 붙여넣기", "Renew current session": "현재 세션 갱신", "Copy user ID": "사용자 ID 복사",
    "Remove": "제거", "Remove account": "계정 제거", "Valid": "유효함", "Expired": "만료됨", "Not checked": "확인 안 함",
    "Check failed": "확인 실패", "Valid · last known": "유효함 · 마지막 확인", "Valid · rechecking": "유효함 · 재확인 중", "Valid session": "유효한 세션",
    "Expired — relogin required": "만료됨 — 다시 로그인 필요", "Check inconclusive": "확인 결과 불명확",
    "Queued": "대기 중", "Checking": "확인 중", "Validating": "검증 중", "Refreshing": "새로 고치는 중",
    "Validating renewal": "갱신 검증 중", "Getting ticket": "티켓 가져오는 중", "Launching": "실행 중", "Never": "없음",
    "No username": "사용자 이름 없음", "unknown": "알 수 없음", "Total accounts   {total}": "전체 계정   {total}",
    "Valid   {valid}": "유효함   {valid}", "Expired   {expired}": "만료됨   {expired}",
    "{selected} selected   •   {valid} valid   •   {expired} expired   •   v{version}": "선택 {selected}   •   유효 {valid}   •   만료 {expired}   •   v{version}",
    "{visible} / {total} accounts": "계정 {visible} / {total}", "Last check: {value}": "마지막 확인: {value}",
    "Last launch request: {value}": "마지막 실행 요청: {value}", "Account details saved": "계정 세부 정보를 저장했습니다",
    "Settings applied": "설정을 적용했습니다", "Language": "언어", "Interface language": "인터페이스 언어", "Font": "글꼴",
    "Font family": "글꼴 가족", "Font size": "글꼴 크기", "Button style": "버튼 스타일", "Button padding": "버튼 여백",
    "Animation speed": "애니메이션 속도", "Logo PNG (optional)": "로고 PNG(선택)", "Header PNG (optional)": "헤더 PNG(선택)",
    "Browse": "찾아보기", "Auto-detect": "자동 감지", "Open data folder": "데이터 폴더 열기", "Save settings": "설정 저장",
    "Save account": "계정 저장", "Check cookie": "쿠키 확인", "Use cookie manually": "쿠키 직접 사용",
    "Open secure Roblox login": "안전한 Roblox 로그인 열기", "Sign in with Roblox": "Roblox로 로그인",
    "Import multiple cookies": "여러 쿠키 가져오기", "Start import": "가져오기 시작", "Cancel import": "가져오기 취소", "Close": "닫기",
    "Alias / display label (optional)": "별칭 / 표시 이름(선택)", ".ROBLOSECURITY cookie value": ".ROBLOSECURITY 쿠키 값",
    "Checking cookie with Roblox...": "Roblox에서 쿠키를 확인하는 중...", "Save unverified account?": "검증되지 않은 계정을 저장할까요?",
    "Roblox not found": "Roblox를 찾을 수 없음", "Invalid delay": "잘못된 지연", "Invalid Roblox path": "잘못된 Roblox 경로",
    "Invalid settings": "잘못된 설정", "Launch method": "실행 방식", "Launch delay between accounts (0–60 seconds)": "계정 간 지연(0~60초)",
    "When the identity endpoint confirms the session is invalid": "ID 엔드포인트가 세션 무효를 확인한 경우",
    "Enable multi-instance (hold ROBLOX_singletonMutex while app is open)": "다중 인스턴스 사용(앱이 열려 있는 동안 ROBLOX_singletonMutex 유지)",
    "Apply RAM 773 fix (exclusive lock on RobloxCookies.dat)": "RAM 773 수정 적용(RobloxCookies.dat 배타 잠금)",
    "Check saved cookies on startup (can increase Roblox rate-limit usage)": "시작 시 저장된 쿠키 확인(Roblox 속도 제한 증가 가능)",
    "Automatically maintain cookie rotation (every 6 hours and before launch when due)": "쿠키 순환 자동 유지(6시간마다 및 기한 전 실행 시)",
    "Show account details panel": "계정 세부 정보 패널 표시", "Interface animations (short hover and toast transitions)": "인터페이스 애니메이션(짧은 호버 및 토스트)",
    "Save accounts when validation is inconclusive (network/429)": "검증 결과가 불명확해도 계정 저장(네트워크/429)",
    "Flat": "평면", "Outlined": "윤곽선", "Comfortable": "편안하게", "Compact": "간결하게", "Custom theme file": "사용자 지정 테마 파일",
    "Load theme JSON": "테마 JSON 불러오기", "Theme JSON is data only; Python files are never executed.": "테마 JSON은 데이터만 사용하며 Python 파일은 실행하지 않습니다.",
    "PNG images are optional and stay on this device.": "PNG 이미지는 선택 사항이며 이 기기에만 저장됩니다.",
    "Automatic maintenance is OFF by default for public builds.": "공개 빌드에서는 자동 유지 관리가 기본적으로 꺼져 있습니다.",
    "Network route — Singapore proxy": "네트워크 경로 — 싱가포르 프록시",
    "Route Roblox Web login and API checks through my Singapore proxy": "Roblox 웹 로그인과 API 검사를 내 싱가포르 프록시로 라우팅",
    "Singapore proxy URL (http://host:port or socks5://user:pass@host:port)": "싱가포르 프록시 URL (http://host:port 또는 socks5://user:pass@host:port)",
    "Test route": "경로 테스트",
    "Testing Singapore route...": "싱가포르 경로 테스트 중...",
    "Enter your Singapore proxy URL first, or turn the route off.": "먼저 싱가포르 프록시 URL을 입력하거나 경로를 끄세요.",
    "RAM has no Singapore server of its own: paste YOUR proxy/VPS in Singapore. When ON, the WebView2 login window and every API check/launch ticket go through it; the Roblox game client itself still connects directly. The proxy password is stored only in settings.json on this PC — never share it, and only use a proxy you trust.": "RAM 자체에는 싱가포르 서버가 없습니다. 본인의 싱가포르 프록시/VPS를 붙여넣으세요. 켜면 WebView2 로그인 창과 모든 API 검사/실행 티켓이 그 프록시를 거칩니다. Roblox 게임 클라이언트 자체는 직접 연결됩니다. 프록시 비밀번호는 이 PC의 settings.json에만 저장됩니다. 공유하지 말고 신뢰하는 프록시만 사용하세요.",
    "Only use this if you are in Vietnam and Roblox blocks your IP, or your ISP blocks roblox.com. Do not use it to change your account country/region or bypass age verification.": "이 기능은 베트남에 거주하며 Roblox에 IP가 차단되었거나 ISP가 roblox.com을 차단하는 경우에만 사용하세요. 계정 국가/지역 변경이나 연령 인증 우회에는 사용하지 마세요.",
    "Route mode": "경로 모드",
    "My own proxy URL below": "내 프록시 URL (아래 입력)",
    "Auto — built-in Singapore list (always updated)": "자동 — 내장 싱가포르 목록 (항상 업데이트)",
    "Finding the fastest Singapore proxy...": "가장 빠른 싱가포르 프록시 찾는 중...",
    "Searching for a Singapore proxy...": "싱가포르 프록시 검색 중...",
    "Singapore route is OFF. Only turn it on if you are in Vietnam and Roblox blocks your IP.": "싱가포르 경로가 껓져 있습니다. 베트남에 거주하며 Roblox에 IP가 차단된 경우에만 켜세요.",
    "Network route: Singapore proxy via {proxy} — exit {ip} ({country}), {ms} ms, updated {time}": "네트워크 경로: 싱가포르 프록시 {proxy} 경유 — 출구 {ip} ({country}), {ms} ms, 업데이트 {time}",
    "Loading public proxy lists...": "공개 프록시 목록을 불러오는 중...",
    "Probing {n} proxy candidates...": "프록시 후보 {n}개 탐색 중...",
    "{n} proxies alive. Checking Singapore exits...": "프록시 {n}개 응답 중. 싱가포르 출구 확인 중...",
    "{n} Singapore candidates. Measuring roblox.com speed...": "싱가포르 후보 {n}개. roblox.com 속도 측정 중...",
    "Verifying the fastest Singapore exits...": "가장 빠른 싱가포르 출구를 검증 중...",
    "Roblox is loading through the Singapore route...": "싱가포르 경로로 Roblox를 불러오는 중...",
    "Roblox page loaded. Sign in and finish 2FA in the WebView2 window.": "Roblox 페이지를 불러왔습니다. WebView2 창에서 로그인하고 2FA를 완료하세요.",
    "The page seems stuck and is reloading automatically...": "페이지가 멈춘 것 같아 자동으로 다시 불러오는 중...",
    "Singapore route error. Open Settings, then Test route.": "싱가포르 경로 오류. 설정을 열고 경로 테스트를 실행하세요.",    'Export vault backup': '암호화 백업 내보내기',
    'Import vault backup': '백업 가져오기',
    'Mark as main account': '메인 계정으로 설정',
    'Main account (protected from bulk select)': '메인 계정 (대량 선택에서 보호됨)',
    'The main account is skipped by Select visible, so a batch launch/check never takes it by accident. Only one main at a time.': '메인 계정은 대량 선택에서 제외되어 실수로 배치에 포함되지 않습니다. 메인은 하나만 가능합니다.',
    'unused {days}d': '{days}일 미사용',
    'Vault backup exported ({count} accounts)': '백업을 내보냈습니다 ({count}개 계정)',
    'Imported {added} account(s) from vault backup': '백업에서 {added}개 계정을 가져왔습니다',
    'No new accounts in backup (duplicates skipped)': '새 계정이 없습니다 (중복 건너뜀)',
    'Discord alerts (optional)': 'Discord 알림 (선택)',
    'Send session-expired and launch-failure alerts to my Discord webhook': '세션 만료 및 실행 실패 경고를 내 Discord webhook으로 전송',
    'Discord webhook URL': 'Discord webhook URL',
    "Opt-in and OFF by default. The URL stays in this app's encrypted settings on this PC; only the event title and account name are sent — never cookies.": '선택 사항이며 기본값은 꺼짐입니다. URL은 이 PC의 암호화 설정에만 보관되며, 이벤트 제목과 계정 이름만 전송되고 쿠키는 절대 전송되지 않습니다.',
    'Risk note: anti-AFK, macros and input mirroring send synthetic input into Roblox windows. Roblox and some games treat botting/automation on an account as a violation, and accounts can be banned for it. All three stay OFF unless you enable them — prefer playing manually on accounts you care about.': '주의: 자동대기 방지, 매크로, 입력 미러링은 Roblox 창에 합성 입력을 보냅니다. Roblox와 일부 게임은 계정에서의 자동화를 위반으로 간주하며 계정이 밴될 수 있습니다. 세 기능 모두 켜지 않는 한 꺼져 있습니다. 소중한 계정은 직접 조작하세요.',

}

ZH = {
    "Accounts": "账户", "Activity": "活动", "Account Manager": "账户管理器", "WORKSPACE": "工作区",
    "MULTI-INSTANCE": "多实例", "Sessions and launches": "会话与启动", "Redacted local events": "已脱敏的本地事件",
    "Ready": "就绪", "Add account": "添加账户", "Import cookies": "导入 Cookie", "Roblox Web login": "Roblox 网页登录",
    "Web login": "网页登录", "Re-login": "重新登录", "Retry mutex": "重试互斥锁", "Settings": "设置", "Theme": "主题", "Theme: {name}": "主题：{name}",
    "Launch selected": "启动所选账户", "Launch selected ({selected})": "启动所选账户（{selected}）", "Cancel": "取消",
    "Cancelling...": "正在取消...", "Select visible": "选择可见项", "Clear visible": "取消选择可见项", "Check all": "全部检查",
    "Export redacted log": "导出脱敏日志", "Clear": "清空", "LAUNCH TARGET": "启动目标", "Place ID or Roblox game URL": "Place ID 或 Roblox 游戏 URL",
    "Job ID (optional)": "Job ID（可选）", "Launch data (optional)": "启动数据（可选）", "Method": "方式", "No accounts yet": "还没有账户",
    "Add a cookie or sign in through the isolated Roblox WebView2 window.": "添加 Cookie，或通过独立的 Roblox WebView2 窗口登录。",
    "No accounts match this filter.": "没有符合筛选条件的账户。", "ACCOUNT DETAILS": "账户详情", "Select an account to see details.": "选择一个账户以查看详情。",
    "Alias": "别名", "Description": "描述", "Save details": "保存详情", "Launch": "启动", "Check session": "检查会话",
    "Relink with Web login": "通过网页登录重新关联", "Paste new cookie": "粘贴新 Cookie", "Renew current session": "续期当前会话",
    "Copy user ID": "复制用户 ID", "Remove": "移除", "Remove account": "移除账户", "Valid": "有效", "Expired": "已过期",
    "Not checked": "未检查", "Check failed": "检查失败", "Valid · last known": "有效 · 上次已知", "Valid · rechecking": "有效 · 正在复检", "Valid session": "会话有效",
    "Expired — relogin required": "已过期 — 需要重新登录", "Check inconclusive": "检查结果不确定", "Queued": "排队中",
    "Checking": "检查中", "Validating": "验证中", "Refreshing": "正在刷新", "Validating renewal": "正在验证续期",
    "Getting ticket": "正在获取票据", "Launching": "正在启动", "Never": "从未", "No username": "无用户名", "unknown": "未知",
    "Total accounts   {total}": "账户总数   {total}", "Valid   {valid}": "有效   {valid}", "Expired   {expired}": "已过期   {expired}",
    "{selected} selected   •   {valid} valid   •   {expired} expired   •   v{version}": "已选 {selected}   •   有效 {valid}   •   过期 {expired}   •   v{version}",
    "{visible} / {total} accounts": "{visible} / {total} 个账户", "Last check: {value}": "上次检查：{value}",
    "Last launch request: {value}": "上次启动请求：{value}", "Account details saved": "账户详情已保存", "Settings applied": "设置已应用",
    "Language": "语言", "Interface language": "界面语言", "Font": "字体", "Font family": "字体族", "Font size": "字体大小",
    "Button style": "按钮样式", "Button padding": "按钮内边距", "Animation speed": "动画速度", "Logo PNG (optional)": "Logo PNG（可选）",
    "Header PNG (optional)": "头部 PNG（可选）", "Browse": "浏览", "Auto-detect": "自动检测", "Open data folder": "打开数据文件夹",
    "Save settings": "保存设置", "Save account": "保存账户", "Check cookie": "检查 Cookie", "Use cookie manually": "手动使用 Cookie",
    "Open secure Roblox login": "打开安全的 Roblox 登录", "Sign in with Roblox": "使用 Roblox 登录", "Import multiple cookies": "导入多个 Cookie",
    "Start import": "开始导入", "Cancel import": "取消导入", "Close": "关闭", "Alias / display label (optional)": "别名 / 显示名称（可选）",
    ".ROBLOSECURITY cookie value": ".ROBLOSECURITY Cookie 值", "Checking cookie with Roblox...": "正在向 Roblox 检查 Cookie...",
    "Save unverified account?": "保存未验证的账户？", "Roblox not found": "找不到 Roblox", "Invalid delay": "无效延迟",
    "Invalid Roblox path": "无效的 Roblox 路径", "Invalid settings": "无效设置", "Launch method": "启动方式",
    "Launch delay between accounts (0–60 seconds)": "账户之间的延迟（0–60 秒）", "When the identity endpoint confirms the session is invalid": "当身份端点确认会话无效时",
    "Enable multi-instance (hold ROBLOX_singletonMutex while app is open)": "启用多实例（应用打开时持有 ROBLOX_singletonMutex）",
    "Apply RAM 773 fix (exclusive lock on RobloxCookies.dat)": "应用 RAM 773 修复（独占锁定 RobloxCookies.dat）",
    "Check saved cookies on startup (can increase Roblox rate-limit usage)": "启动时检查已保存的 Cookie（可能增加 Roblox 速率限制）",
    "Automatically maintain cookie rotation (every 6 hours and before launch when due)": "自动维护 Cookie 轮换（每 6 小时及到期启动前）",
    "Show account details panel": "显示账户详情面板", "Interface animations (short hover and toast transitions)": "界面动画（简短悬停和 toast 过渡）",
    "Save accounts when validation is inconclusive (network/429)": "验证结果不确定时保存账户（网络/429）", "Flat": "扁平", "Outlined": "描边",
    "Comfortable": "舒适", "Compact": "紧凑", "Custom theme file": "自定义主题文件", "Load theme JSON": "加载主题 JSON",
    "Theme JSON is data only; Python files are never executed.": "主题 JSON 仅包含数据，绝不会执行 Python 文件。",
    "PNG images are optional and stay on this device.": "PNG 图片为可选项，仅保存在本设备。",
    "Automatic maintenance is OFF by default for public builds.": "公开版本默认关闭自动维护。",
    "Network route — Singapore proxy": "网络路由 — 新加坡代理",
    "Route Roblox Web login and API checks through my Singapore proxy": "让 Roblox 网页登录和 API 检查走我的新加坡代理",
    "Singapore proxy URL (http://host:port or socks5://user:pass@host:port)": "新加坡代理 URL（http://host:port 或 socks5://user:pass@host:port）",
    "Test route": "测试路由",
    "Testing Singapore route...": "正在测试新加坡路由...",
    "Enter your Singapore proxy URL first, or turn the route off.": "请先填写新加坡代理 URL，或关闭该路由。",
    "RAM has no Singapore server of its own: paste YOUR proxy/VPS in Singapore. When ON, the WebView2 login window and every API check/launch ticket go through it; the Roblox game client itself still connects directly. The proxy password is stored only in settings.json on this PC — never share it, and only use a proxy you trust.": "RAM 没有自己的新加坡服务器：请粘贴你自己的新加坡代理/VPS。开启后，WebView2 登录窗口和所有 API 检查/启动票据都会经过该代理；Roblox 游戏客户端本身仍直接连接。代理密码仅保存在本机 settings.json 中——切勿分享，且只使用可信的代理。",
    "Only use this if you are in Vietnam and Roblox blocks your IP, or your ISP blocks roblox.com. Do not use it to change your account country/region or bypass age verification.": "仅当你身在越南且被 Roblox 屏蔽 IP、或你的 ISP 屏蔽 roblox.com 时才使用此功能。不要用它来更改账户国家/地区或绕过年龄验证。",
    "Route mode": "路由模式",
    "My own proxy URL below": "我自己的代理 URL（在下方填写）",
    "Auto — built-in Singapore list (always updated)": "自动 — 内置新加坂列表（持续更新）",
    "Finding the fastest Singapore proxy...": "正在寻找最快的新加坂代理...",
    "Searching for a Singapore proxy...": "正在搜索新加坂代理...",
    "Singapore route is OFF. Only turn it on if you are in Vietnam and Roblox blocks your IP.": "新加坂路由已关闭。仅当你身在越南且被 Roblox 屏蔽 IP 时才开启。",
    "Network route: Singapore proxy via {proxy} — exit {ip} ({country}), {ms} ms, updated {time}": "网络路由：经新加坂代理 {proxy} — 出口 {ip} ({country})，{ms} ms，更新于 {time}",
    "Loading public proxy lists...": "正在加载公共代理列表...",
    "Probing {n} proxy candidates...": "正在探测 {n} 个代理候选...",
    "{n} proxies alive. Checking Singapore exits...": "{n} 个代理存活。正在确认新加坡出口...",
    "{n} Singapore candidates. Measuring roblox.com speed...": "{n} 个新加坡候选。正在测量到 roblox.com 的速度...",
    "Verifying the fastest Singapore exits...": "正在验证最快的新加坡出口...",
    "Roblox is loading through the Singapore route...": "正在通过新加坡线路加载 Roblox...",
    "Roblox page loaded. Sign in and finish 2FA in the WebView2 window.": "Roblox 页面已加载。请在 WebView2 窗口中登录并完成双重验证。",
    "The page seems stuck and is reloading automatically...": "页面似乎卡住，正在自动重新加载...",
    "Singapore route error. Open Settings, then Test route.": "新加坂路由错误。请打开设置，然后测试路由。",    'Export vault backup': '导出加密备份',
    'Import vault backup': '导入备份',
    'Mark as main account': '设为主账号',
    'Main account (protected from bulk select)': '主账号（不受批量选择影响）',
    'The main account is skipped by Select visible, so a batch launch/check never takes it by accident. Only one main at a time.': '主账号会被批量选择跳过，避免批量启动/检查时误触。同一时间只能有一个主账号。',
    'unused {days}d': '未使用 {days} 天',
    'Vault backup exported ({count} accounts)': '已导出备份（{count} 个账号）',
    'Imported {added} account(s) from vault backup': '已从备份导入 {added} 个账号',
    'No new accounts in backup (duplicates skipped)': '备份中没有新账号（已跳过重复）',
    'Discord alerts (optional)': 'Discord 提醒（可选）',
    'Send session-expired and launch-failure alerts to my Discord webhook': '将会话过期和启动失败提醒发送到我的 Discord webhook',
    'Discord webhook URL': 'Discord webhook URL',
    "Opt-in and OFF by default. The URL stays in this app's encrypted settings on this PC; only the event title and account name are sent — never cookies.": '可选且默认关闭。URL 仅保存在本机应用的加密设置中；只发送事件标题和账号名，绝不发送 Cookie。',
    'Risk note: anti-AFK, macros and input mirroring send synthetic input into Roblox windows. Roblox and some games treat botting/automation on an account as a violation, and accounts can be banned for it. All three stay OFF unless you enable them — prefer playing manually on accounts you care about.': '注意：防挂机、宏和输入镜像会向 Roblox 窗口发送合成输入。Roblox 和某些游戏将账号自动化视为违规，可能导致封号。这三项功能默认关闭，除非您主动启用——珍贵的账号请手动游玩。',

}

# Additional labels introduced by the public customization/settings dialog.
# Keeping these in a separate block makes it easier for contributors to audit
# new UI strings without disturbing the original catalog.
EXTRA_TRANSLATIONS = {
    "vi": {
        "Language & appearance": "Ngôn ngữ & giao diện",
        "PNG assets (optional, local only)": "Ảnh PNG (tùy chọn, chỉ trên máy)",
        "Roblox launch": "Khởi chạy Roblox",
        "Session safety": "An toàn phiên",
        "Advanced": "Nâng cao",
        "Accent color (optional #RRGGBB)": "Màu nhấn (tùy chọn #RRGGBB)",
        "Font size (7–20)": "Cỡ chữ (7–20)",
        "Button padding (1–16)": "Khoảng đệm nút (1–16)",
        "Animation speed (0.25–3.0)": "Tốc độ animation (0,25–3,0)",
        "Open themes folder": "Mở thư mục theme",
        "Open folder": "Mở thư mục",
        "Invalid PNG": "PNG không hợp lệ",
        "Choose a PNG image": "Chọn ảnh PNG",
        "Launch is running": "Đang khởi chạy",
        "Relink account": "Liên kết lại tài khoản",
        "Disabled by settings": "Đã tắt trong cài đặt",
        "Mutex held — keep app open": "Đang giữ mutex — giữ app mở",
        "Blocked / unavailable": "Bị chặn / không khả dụng",
        "Import finished": "Đã nhập xong",
        "Copied user ID": "Đã sao chép User ID",
        "Activity cleared": "Đã xóa hoạt động",
        "Redacted log exported": "Đã xuất log che thông tin",
    },
    "ja": {
        "Language & appearance": "言語と外観", "PNG assets (optional, local only)": "PNGアセット（任意、このデバイスのみ）",
        "Roblox launch": "Robloxの起動", "Session safety": "セッションの安全性", "Advanced": "詳細",
        "Accent color (optional #RRGGBB)": "アクセント色（任意 #RRGGBB）", "Font size (7–20)": "フォントサイズ（7～20）",
        "Button padding (1–16)": "ボタンの余白（1～16）", "Animation speed (0.25–3.0)": "アニメーション速度（0.25～3.0）",
        "Open themes folder": "テーマフォルダーを開く", "Open folder": "フォルダーを開く", "Invalid PNG": "無効なPNG",
        "Choose a PNG image": "PNG画像を選択", "Launch is running": "起動中", "Relink account": "アカウントを再リンク",
        "Disabled by settings": "設定で無効", "Mutex held — keep app open": "ミューテックス保持中・アプリを開いたままにしてください",
        "Blocked / unavailable": "ブロック/利用不可", "Import finished": "インポート完了", "Copied user ID": "ユーザーIDをコピーしました",
        "Activity cleared": "アクティビティをクリアしました", "Redacted log exported": "マスク済みログを出力しました",
    },
    "ko": {
        "Language & appearance": "언어 및 모양", "PNG assets (optional, local only)": "PNG 자산(선택, 이 기기에만)",
        "Roblox launch": "Roblox 실행", "Session safety": "세션 안전", "Advanced": "고급",
        "Accent color (optional #RRGGBB)": "강조 색상(선택 #RRGGBB)", "Font size (7–20)": "글꼴 크기(7~20)",
        "Button padding (1–16)": "버튼 여백(1~16)", "Animation speed (0.25–3.0)": "애니메이션 속도(0.25~3.0)",
        "Open themes folder": "테마 폴더 열기", "Open folder": "폴더 열기", "Invalid PNG": "잘못된 PNG",
        "Choose a PNG image": "PNG 이미지 선택", "Launch is running": "실행 중", "Relink account": "계정 다시 연결",
        "Disabled by settings": "설정에서 꺼짐", "Mutex held — keep app open": "뮤텍스 보유 중 — 앱을 열어 두세요",
        "Blocked / unavailable": "차단됨 / 사용 불가", "Import finished": "가져오기 완료", "Copied user ID": "사용자 ID를 복사했습니다",
        "Activity cleared": "활동을 지웠습니다", "Redacted log exported": "가린 로그를 내보냈습니다",
    },
    "zh": {
        "Language & appearance": "语言和外观", "PNG assets (optional, local only)": "PNG 资源（可选，仅限本机）",
        "Roblox launch": "Roblox 启动", "Session safety": "会话安全", "Advanced": "高级",
        "Accent color (optional #RRGGBB)": "强调色（可选 #RRGGBB）", "Font size (7–20)": "字体大小（7–20）",
        "Button padding (1–16)": "按钮内边距（1–16）", "Animation speed (0.25–3.0)": "动画速度（0.25–3.0）",
        "Open themes folder": "打开主题文件夹", "Open folder": "打开文件夹", "Invalid PNG": "无效 PNG",
        "Choose a PNG image": "选择 PNG 图片", "Launch is running": "正在启动", "Relink account": "重新关联账户",
        "Disabled by settings": "已在设置中禁用", "Mutex held — keep app open": "已持有互斥锁 — 请保持应用打开",
        "Blocked / unavailable": "已阻止 / 不可用", "Import finished": "导入完成", "Copied user ID": "已复制用户 ID",
        "Activity cleared": "活动已清空", "Redacted log exported": "脱敏日志已导出",
    },
}

DETAIL_TRANSLATIONS = {
    "vi": {
        "Changes are validated before saving. Data stays in the local app data folder.": "Thay đổi được kiểm tra trước khi lưu. Dữ liệu nằm trong thư mục dữ liệu cục bộ của app.",
        "Reload themes": "Tải lại theme",
        "Refresh replaces the current session and may sign out the browser/tool using the same cookie. It does not call logout-from-all-sessions. Ask mode is recommended.": "Refresh thay phiên hiện tại và có thể đăng xuất browser/tool dùng cùng cookie. Không gọi logout-from-all-sessions. Nên chọn chế độ hỏi.",
        "Automatically maintain cookie rotation (OPT-IN; every 6 hours and before launch when due)": "Tự động duy trì xoay cookie (TỰ BẬT; 6 giờ/lần và trước launch khi đến hạn)",
        "Automatic maintenance is OFF by default. /v1/session/refresh may sign out a browser/tool using the same cookie. Enable only if you accept that risk; network errors remain unknown.": "Maintenance tự động mặc định TẮT. /v1/session/refresh có thể đăng xuất browser/tool dùng cùng cookie. Chỉ bật nếu bạn chấp nhận rủi ro; lỗi mạng vẫn là unknown.",
        "773 fix holds an exclusive lock on RobloxCookies.dat without changing its contents. Off by default; enable only if multi-launch fails with error 773.": "Bản sửa 773 giữ khóa độc quyền trên RobloxCookies.dat mà không thay đổi nội dung. Mặc định tắt; chỉ bật khi mở nhiều client bị lỗi 773.",
    },
    "ja": {
        "Changes are validated before saving. Data stays in the local app data folder.": "保存前に変更を検証します。データはアプリのローカルデータフォルダーに保存されます。",
        "Reload themes": "テーマを再読み込み",
        "Refresh replaces the current session and may sign out the browser/tool using the same cookie. It does not call logout-from-all-sessions. Ask mode is recommended.": "更新は現在のセッションを置き換え、同じCookieを使用するブラウザー/ツールをサインアウトさせる可能性があります。全セッションのログアウトは呼び出しません。確認モードを推奨します。",
        "Automatically maintain cookie rotation (OPT-IN; every 6 hours and before launch when due)": "Cookieローテーションを自動保守（オプトイン、6時間ごと・期限前の起動時）",
        "Automatic maintenance is OFF by default. /v1/session/refresh may sign out a browser/tool using the same cookie. Enable only if you accept that risk; network errors remain unknown.": "自動保守はデフォルトでオフです。/v1/session/refreshは同じCookieを使用するブラウザー/ツールをサインアウトさせる可能性があります。リスクを理解した場合のみ有効にしてください。ネットワークエラーは不明のままです。",
        "773 fix holds an exclusive lock on RobloxCookies.dat without changing its contents. Off by default; enable only if multi-launch fails with error 773.": "773修正は内容を変更せず RobloxCookies.dat を排他的にロックします。既定ではオフです。マルチ起動でエラー773が出る場合のみ有効にしてください。",
    },
    "ko": {
        "Changes are validated before saving. Data stays in the local app data folder.": "저장 전에 변경 사항을 검증합니다. 데이터는 앱의 로컬 데이터 폴더에 저장됩니다.",
        "Reload themes": "테마 다시 불러오기",
        "Refresh replaces the current session and may sign out the browser/tool using the same cookie. It does not call logout-from-all-sessions. Ask mode is recommended.": "새로 고침은 현재 세션을 교체하며 같은 쿠키를 사용하는 브라우저/도구가 로그아웃될 수 있습니다. 모든 세션 로그아웃은 호출하지 않습니다. 확인 모드를 권장합니다.",
        "Automatically maintain cookie rotation (OPT-IN; every 6 hours and before launch when due)": "쿠키 순환 자동 유지(옵트인, 6시간마다 및 기한 전 실행 시)",
        "Automatic maintenance is OFF by default. /v1/session/refresh may sign out a browser/tool using the same cookie. Enable only if you accept that risk; network errors remain unknown.": "자동 유지 관리는 기본적으로 꺼져 있습니다. /v1/session/refresh는 같은 쿠키를 사용하는 브라우저/도구를 로그아웃할 수 있습니다. 위험을 감수하는 경우에만 켜세요. 네트워크 오류는 불명확 상태로 유지됩니다.",
        "773 fix holds an exclusive lock on RobloxCookies.dat without changing its contents. Off by default; enable only if multi-launch fails with error 773.": "773 수정은 내용을 변경하지 않고 RobloxCookies.dat를 배타적으로 잠급니다. 기본값은 꺼짐이며, 다중 실행 시 오류 773이 발생할 때만 켜세요.",
    },
    "zh": {
        "Changes are validated before saving. Data stays in the local app data folder.": "保存前会验证更改，数据保存在应用的本地数据文件夹中。",
        "Reload themes": "重新加载主题",
        "Refresh replaces the current session and may sign out the browser/tool using the same cookie. It does not call logout-from-all-sessions. Ask mode is recommended.": "刷新会替换当前会话，并可能退出使用相同 Cookie 的浏览器/工具，不会调用退出所有会话。建议使用询问模式。",
        "Automatically maintain cookie rotation (OPT-IN; every 6 hours and before launch when due)": "自动维护 Cookie 轮换（需主动启用，每 6 小时及到期启动前）",
        "Automatic maintenance is OFF by default. /v1/session/refresh may sign out a browser/tool using the same cookie. Enable only if you accept that risk; network errors remain unknown.": "自动维护默认关闭。/v1/session/refresh 可能退出使用相同 Cookie 的浏览器/工具。仅在接受风险时启用，网络错误仍标记为未知。",
        "773 fix holds an exclusive lock on RobloxCookies.dat without changing its contents. Off by default; enable only if multi-launch fails with error 773.": "773 修复不会更改 RobloxCookies.dat 的内容，而是独占锁定该文件。默认关闭；仅当多开启动出现错误 773 时才启用。",
    },
}

DIALOG_TRANSLATIONS = {
    "vi": {
        "Valid: {name} (ID {user_id})": "Hợp lệ: {name} (ID {user_id})",
        "Cookie rotated; the replacement still needs validation.": "Cookie đã xoay; cookie thay thế vẫn cần được xác thực.",
        "Expired: User is not authenticated. Use Web login to sign in again.": "Hết hạn: người dùng chưa được xác thực. Dùng Web login để đăng nhập lại.",
        "Could not verify the cookie because of network/rate-limiting.": "Không thể xác minh cookie do mạng/rate-limit.",
        "The cookie is checked with Roblox before saving and encrypted with DPAPI on Windows.": "Cookie được kiểm tra với Roblox trước khi lưu và mã hoá DPAPI trên Windows.",
        "A cookie is like a password. Never share it or paste it into chat/logs. Web login can read it for you.": "Cookie giống mật khẩu. Không chia sẻ hoặc dán vào chat/log. Web login có thể đọc cookie giúp bạn.",
        "The cookie changed; please check it again.": "Cookie đã thay đổi; hãy kiểm tra lại.",
        "Roblox rejected/invalidated this cookie; it will not be saved.": "Roblox đã từ chối/vô hiệu cookie này; cookie sẽ không được lưu.",
        "Cancelled; the cookie was not saved.": "Đã hủy; cookie chưa được lưu.",
        "This account already exists; no duplicate was created.": "Tài khoản này đã tồn tại; không tạo bản trùng.",
        "Could not save the file. See Activity for details.": "Không lưu được file. Xem Activity để biết chi tiết.",
        "The login window has not been opened.": "Chưa mở cửa sổ đăng nhập.",
        "Opening WebView2... Complete login and 2FA in the new window.": "Đang mở WebView2... Hoàn tất đăng nhập và 2FA trong cửa sổ mới.",
        "Cookie captured. Checking it with Roblox...": "Đã lấy cookie. Đang kiểm tra với Roblox...",
        "Web login did not return a cookie.": "Web login không trả về cookie.",
        "The account was not saved. See Activity for details.": "Chưa lưu được tài khoản. Xem Activity để biết chi tiết.",
        "One cookie per line. Duplicates are skipped; expired cookies are not saved.": "Mỗi dòng một cookie. Dòng trùng được bỏ qua; cookie hết hạn không được lưu.",
        "Import has not started.": "Chưa bắt đầu import.",
        "Cancelling after the current network operation...": "Đang hủy sau thao tác mạng hiện tại...",
        "No valid cookies. {invalid} line(s) were skipped.": "Không có cookie hợp lệ. {invalid} dòng bị bỏ qua.",
        "Importing {processed}/{total}...": "Đang import {processed}/{total}...",
        "Processed {processed}/{total}...": "Đã xử lý {processed}/{total}...",
        "Finished {processed}/{total}. Added: {added}; unverified: {unverified}; expired skipped: {expired}; inconclusive skipped: {inconclusive}; duplicates: {duplicates}; errors/invalid: {errors}.": "Xong {processed}/{total}. Đã thêm: {added}; chưa xác minh: {unverified}; hết hạn đã bỏ qua: {expired}; chưa kết luận: {inconclusive}; trùng: {duplicates}; lỗi/không hợp lệ: {errors}.",
    },
    "ja": {
        "Valid: {name} (ID {user_id})": "有効: {name}（ID {user_id}）",
        "Cookie rotated; the replacement still needs validation.": "Cookieがローテーションしました。置き換え後も検証が必要です。",
        "Expired: User is not authenticated. Use Web login to sign in again.": "期限切れ: ユーザーが認証されていません。Webログインで再度サインインしてください。",
        "Could not verify the cookie because of network/rate-limiting.": "ネットワーク/レート制限のためCookieを検証できませんでした。",
        "The cookie is checked with Roblox before saving and encrypted with DPAPI on Windows.": "保存前にRobloxでCookieを確認し、WindowsではDPAPIで暗号化します。",
        "A cookie is like a password. Never share it or paste it into chat/logs. Web login can read it for you.": "Cookieはパスワードと同じです。共有したりチャット/ログに貼ったりしないでください。Webログインが読み取れます。",
        "The cookie changed; please check it again.": "Cookieが変更されました。もう一度確認してください。",
        "Roblox rejected/invalidated this cookie; it will not be saved.": "RobloxがこのCookieを拒否/無効化したため保存しません。",
        "Cancelled; the cookie was not saved.": "キャンセルしました。Cookieは保存されていません。",
        "This account already exists; no duplicate was created.": "このアカウントは既に存在するため、重複を作成しませんでした。",
        "Could not save the file. See Activity for details.": "ファイルを保存できませんでした。詳細はアクティビティをご覧ください。",
        "The login window has not been opened.": "ログインウィンドウは開いていません。",
        "Opening WebView2... Complete login and 2FA in the new window.": "WebView2を開いています...新しいウィンドウでログインと2FAを完了してください。",
        "Cookie captured. Checking it with Roblox...": "Cookieを取得しました。Robloxで確認しています...",
        "Web login did not return a cookie.": "WebログインがCookieを返しませんでした。",
        "The account was not saved. See Activity for details.": "アカウントを保存できませんでした。詳細はアクティビティをご覧ください。",
        "One cookie per line. Duplicates are skipped; expired cookies are not saved.": "1行に1つのCookieを入力してください。重複はスキップし、期限切れは保存しません。",
        "Import has not started.": "インポートは開始されていません。",
        "Cancelling after the current network operation...": "現在のネットワーク処理の後にキャンセルします...",
        "No valid cookies. {invalid} line(s) were skipped.": "有効なCookieがありません。{invalid}行をスキップしました。",
        "Importing {processed}/{total}...": "インポート中 {processed}/{total}...",
        "Processed {processed}/{total}...": "処理済み {processed}/{total}...",
        "Finished {processed}/{total}. Added: {added}; unverified: {unverified}; expired skipped: {expired}; inconclusive skipped: {inconclusive}; duplicates: {duplicates}; errors/invalid: {errors}.": "完了 {processed}/{total}。追加: {added}、未検証: {unverified}、期限切れスキップ: {expired}、不明スキップ: {inconclusive}、重複: {duplicates}、エラー/無効: {errors}。",
    },
    "ko": {
        "Valid: {name} (ID {user_id})": "유효함: {name}(ID {user_id})",
        "Cookie rotated; the replacement still needs validation.": "쿠키가 순환되었습니다. 교체된 쿠키는 여전히 검증이 필요합니다.",
        "Expired: User is not authenticated. Use Web login to sign in again.": "만료됨: 사용자가 인증되지 않았습니다. 웹 로그인으로 다시 로그인하세요.",
        "Could not verify the cookie because of network/rate-limiting.": "네트워크/속도 제한으로 쿠키를 검증할 수 없습니다.",
        "The cookie is checked with Roblox before saving and encrypted with DPAPI on Windows.": "저장 전 Roblox에서 쿠키를 확인하고 Windows에서는 DPAPI로 암호화합니다.",
        "A cookie is like a password. Never share it or paste it into chat/logs. Web login can read it for you.": "쿠키는 비밀번호와 같습니다. 공유하거나 채팅/로그에 붙여넣지 마세요. 웹 로그인이 읽을 수 있습니다.",
        "The cookie changed; please check it again.": "쿠키가 변경되었습니다. 다시 확인하세요.",
        "Roblox rejected/invalidated this cookie; it will not be saved.": "Roblox가 이 쿠키를 거부/무효화했으므로 저장하지 않습니다.",
        "Cancelled; the cookie was not saved.": "취소했습니다. 쿠키가 저장되지 않았습니다.",
        "This account already exists; no duplicate was created.": "이미 있는 계정이므로 중복을 만들지 않았습니다.",
        "Could not save the file. See Activity for details.": "파일을 저장할 수 없습니다. 자세한 내용은 활동을 보세요.",
        "The login window has not been opened.": "로그인 창을 열지 않았습니다.",
        "Opening WebView2... Complete login and 2FA in the new window.": "WebView2를 여는 중... 새 창에서 로그인과 2FA를 완료하세요.",
        "Cookie captured. Checking it with Roblox...": "쿠키를 가져왔습니다. Roblox에서 확인하는 중...",
        "Web login did not return a cookie.": "웹 로그인에서 쿠키를 반환하지 않았습니다.",
        "The account was not saved. See Activity for details.": "계정을 저장하지 못했습니다. 자세한 내용은 활동을 보세요.",
        "One cookie per line. Duplicates are skipped; expired cookies are not saved.": "한 줄에 쿠키 하나씩 입력하세요. 중복은 건너뛰고 만료된 쿠키는 저장하지 않습니다.",
        "Import has not started.": "가져오기를 시작하지 않았습니다.",
        "Cancelling after the current network operation...": "현재 네트워크 작업 후 취소하는 중...",
        "No valid cookies. {invalid} line(s) were skipped.": "유효한 쿠키가 없습니다. {invalid}줄을 건너뛰었습니다.",
        "Importing {processed}/{total}...": "가져오는 중 {processed}/{total}...",
        "Processed {processed}/{total}...": "처리됨 {processed}/{total}...",
        "Finished {processed}/{total}. Added: {added}; unverified: {unverified}; expired skipped: {expired}; inconclusive skipped: {inconclusive}; duplicates: {duplicates}; errors/invalid: {errors}.": "완료 {processed}/{total}. 추가: {added}, 미검증: {unverified}, 만료 건너뜀: {expired}, 불명확 건너뜀: {inconclusive}, 중복: {duplicates}, 오류/잘못됨: {errors}.",
    },
    "zh": {
        "Valid: {name} (ID {user_id})": "有效：{name}（ID {user_id}）",
        "Cookie rotated; the replacement still needs validation.": "Cookie 已轮换，替换后的 Cookie 仍需验证。",
        "Expired: User is not authenticated. Use Web login to sign in again.": "已过期：用户未通过身份验证，请使用网页登录重新登录。",
        "Could not verify the cookie because of network/rate-limiting.": "因网络或速率限制无法验证 Cookie。",
        "The cookie is checked with Roblox before saving and encrypted with DPAPI on Windows.": "保存前会通过 Roblox 检查 Cookie，并在 Windows 上使用 DPAPI 加密。",
        "A cookie is like a password. Never share it or paste it into chat/logs. Web login can read it for you.": "Cookie 相当于密码，切勿分享或粘贴到聊天/日志中；网页登录可以代为读取。",
        "The cookie changed; please check it again.": "Cookie 已更改，请重新检查。",
        "Roblox rejected/invalidated this cookie; it will not be saved.": "Roblox 已拒绝/作废此 Cookie，因此不会保存。",
        "Cancelled; the cookie was not saved.": "已取消，Cookie 未保存。",
        "This account already exists; no duplicate was created.": "该账户已存在，未创建重复项。",
        "Could not save the file. See Activity for details.": "无法保存文件，请查看“活动”了解详情。",
        "The login window has not been opened.": "尚未打开登录窗口。",
        "Opening WebView2... Complete login and 2FA in the new window.": "正在打开 WebView2...请在新窗口中完成登录和 2FA。",
        "Cookie captured. Checking it with Roblox...": "已获取 Cookie，正在向 Roblox 检查...",
        "Web login did not return a cookie.": "网页登录未返回 Cookie。",
        "The account was not saved. See Activity for details.": "账户未保存，请查看“活动”了解详情。",
        "One cookie per line. Duplicates are skipped; expired cookies are not saved.": "每行一个 Cookie；跳过重复项，不保存已过期的 Cookie。",
        "Import has not started.": "尚未开始导入。",
        "Cancelling after the current network operation...": "将在当前网络操作后取消...",
        "No valid cookies. {invalid} line(s) were skipped.": "没有有效的 Cookie，已跳过 {invalid} 行。",
        "Importing {processed}/{total}...": "正在导入 {processed}/{total}...",
        "Processed {processed}/{total}...": "已处理 {processed}/{total}...",
        "Finished {processed}/{total}. Added: {added}; unverified: {unverified}; expired skipped: {expired}; inconclusive skipped: {inconclusive}; duplicates: {duplicates}; errors/invalid: {errors}.": "已完成 {processed}/{total}。添加：{added}；未验证：{unverified}；跳过过期：{expired}；跳过不确定：{inconclusive}；重复：{duplicates}；错误/无效：{errors}。",
    },
}

WINDOW_TRANSLATIONS = {
    "en": {
        "Anti-AFK pulse sent to {count} client(s)": "Anti-AFK pulse sent to {count} client(s)",
    },
    "vi": {
        "Windows": "Cửa sổ",
        "Layout, anti-AFK and performance for running clients": "Bố cục, chống AFK và hiệu năng cho client đang chạy",
        "Window management (layout, anti-AFK, memory trim) is available on Windows only.": "Quản lý cửa sổ (bố cục, chống AFK, giải phóng bộ nhớ) chỉ khả dụng trên Windows.",
        "Anti-AFK is on but window control is available on Windows only.": "Chống AFK đang bật nhưng điều khiển cửa sổ chỉ khả dụng trên Windows.",
        "Window management is available on Windows only.": "Quản lý cửa sổ chỉ khả dụng trên Windows.",
        "Anti-AFK": "Chống AFK",
        "Keep clients awake (anti-AFK)": "Giữ client luôn hoạt động (chống AFK)",
        "Input link (mirror)": "Link phím/chuột (nhân bản)",
        "Mirror keyboard + clicks to all linked Roblox windows": "Nhân bản phím + click sang mọi cửa sổ Roblox đã link",
        "Focus-switch delivery (recommended)": "Gửi theo kiểu chuyển focus (khuyên dùng)",
        "PostMessage delivery (no window switching)": "Gửi bằng PostMessage (không chuyển cửa sổ)",
        "Hold refresh (focus mode)": "Làm mới khi giữ phím (chuyển focus)",
        "Keys and buttons are mirrored as held state: holding W keeps W pressed in every linked window until you release it, without repeated window switching. Clicks are sent as one move+press at the same relative position and your cursor returns to where it was. If a linked window only taps a held key instead of keeping it held, set Hold refresh to 150 ms (focus mode).": "Phím và nút chuột được nhân bản theo trạng thái đang giữ: giữ W sẽ giữ W ở mọi cửa sổ đã link cho tới khi bạn thả ra, không chuyển cửa sổ lặp lại. Click được gửi như một nhịp di chuột + bấm đúng vị trí và con trỏ trở về chỗ cũ. Nếu cửa sổ được link chỉ nhấp phím một lần thay vì giữ, hãy đặt Làm mới khi giữ phím thành 150 ms (focus-switch).",
        "Focus-switch delivery briefly switches to each linked window to send real keystrokes and clicks (some games ignore posted messages, so the screen flickers while mirroring). PostMessage delivery does not switch windows.": "Chế độ chuyển focus sẽ tạm chuyển sang từng cửa sổ đã link để gửi phím/chuột thật (một số game bỏ qua PostMessage nên màn hình nhấp nháy khi nhân bản). Chế độ PostMessage không chuyển cửa sổ.",
        "When a tracked Roblox window is focused, its key presses (WASD, jump, shortcuts) and clicks are mirrored to every other tracked Roblox window at the same relative position. Only windows RAM launched are linked, and your own input in the focused window is never altered. Turn this off when you do not want to drive every client at once.": "Khi một cửa sổ Roblox do RAM quản lý đang được focus, phím bấm (WASD, nhảy, phím tắt) và click của nó được nhân bản sang mọi cửa sổ Roblox còn lại ở đúng vị trí tương đối. Chỉ các cửa sổ do RAM khởi chạy mới được link, và thao tác của bạn ở cửa sổ đang focus không bao giờ bị thay đổi. Tắt tính năng này khi không muốn điều khiển mọi client cùng lúc.",
        "Pulse every (minutes; Roblox kicks idle clients at about 20)": "Nhịp mỗi (phút; Roblox đá client nhàn rỗi sau khoảng 20 phút)",
        "Pulse action": "Hành động nhịp",
        "nudge = tiny mouse move at the window centre (cursor restored afterwards; no gameplay effect). space = jump. zoom = press I then O (camera zoom). The window you are currently using is skipped.": "nudge = di chuột nhẹ ở tâm cửa sổ (khôi phục con trỏ sau đó; không ảnh hưởng gameplay). space = nhảy. zoom = nhấn I rồi O (zoom camera). Cửa sổ bạn đang dùng sẽ được bỏ qua.",
        "Pulse all clients now": "Nhịp tất cả client ngay",
        "Window layout": "Bố cục cửa sổ",
        "Layout mode": "Chế độ bố cục",
        "Columns (0 = auto)": "Số cột (0 = tự động)",
        "Rows (0 = auto)": "Số hàng (0 = tự động)",
        "Fixed window width (px)": "Chiều rộng cửa sổ cố định (px)",
        "Fixed window height (px)": "Chiều cao cửa sổ cố định (px)",
        "Gap between windows (px)": "Khoảng cách giữa các cửa sổ (px)",
        "Margin around the screen (px)": "Lề quanh màn hình (px)",
        "Window size (% of its cell)": "Kích thước cửa sổ (% ô)",
        "Stretch the last row to fill the width": "Giãn hàng cuối cho đầy chiều rộng",
        "Borderless windows (original borders are restored when RAM closes)": "Cửa sổ không viền (viền gốc được khôi phục khi RAM đóng)",
        "Always on top": "Luôn trên cùng",
        "Use work area (leave the taskbar alone)": "Dùng vùng làm việc (chừa thanh tác vụ)",
        "Name windows after their accounts": "Đặt tên cửa sổ theo tài khoản",
        "Monitor": "Màn hình",
        "Order windows by": "Sắp xếp cửa sổ theo",
        "Auto picks a grid whose cells stay close to a 3:2 shape and at least as large as the smallest window Roblox accepts. When too many clients fit, they overlap so every corner stays reachable.": "Tự động chọn lưới có ô gần tỷ lệ 3:2 và không nhỏ hơn cửa sổ tối thiểu Roblox chấp nhận. Khi quá nhiều client, chúng chồng lên nhau để mọi góc đều chạm tới được.",
        "Arrange windows": "Sắp xếp cửa sổ",
        "Minimize all": "Thu nhỏ tất cả",
        "Restore all": "Khôi phục tất cả",
        "Close all clients": "Đóng tất cả client",
        "Performance": "Hiệu năng",
        "Client CPU priority": "Ưu tiên CPU của client",
        "Graphics preset": "Cấu hình đồ họa",
        "Apply graphics preset now": "Áp dụng cấu hình đồ họa ngay",
        "Apply priority now": "Áp dụng ưu tiên ngay",
        "FPS cap (0 = Roblox default)": "Giới hạn FPS (0 = mặc định Roblox)",
        "Apply FPS cap now": "Áp dụng giới hạn FPS ngay",
        "In-game volume % (-1 = restore)": "Âm lượng trong game % (-1 = khôi phục)",
        "Apply volume now": "Áp dụng âm lượng ngay",
        "Trim client memory": "Giải phóng bộ nhớ client",
        "Graphics preset, FPS cap and volume apply only when you click Apply. Launching never modifies Roblox's files; backups of original settings are kept in RAM's own folder.": "Preset đồ họa, giới hạn FPS và âm lượng chỉ được áp dụng khi bạn bấm Apply. Việc khởi chạy không bao giờ sửa file của Roblox; bản sao settings gốc được giữ trong thư mục riêng của RAM.",
        "Auto-relaunch": "Tự khởi động lại",
        "Automatically relaunch crashed clients": "Tự khởi động lại client bị crash",
        "Max relaunches per account": "Số lần khởi động lại tối đa mỗi tài khoản",
        "Cooldown after giving up (minutes)": "Thời gian chờ sau khi bỏ cuộc (phút)",
        "Relaunching stops after repeated quick exits and cools down. If several clients exit at once, relaunching pauses for 60 seconds because a Roblox update closes every client.": "Việc khởi động lại dừng sau nhiều lần thoát nhanh và chuyển sang chờ. Nếu nhiều client thoát cùng lúc, việc khởi động lại tạm dừng 60 giây vì bản cập nhật Roblox đóng mọi client.",
        "Tracked clients": "Client đang theo dõi",
        "Refresh list": "Làm mới danh sách",
        "Restore window borders": "Khôi phục viền cửa sổ",
        "Clear always-on-top": "Tắt luôn trên cùng",
        "No tracked client windows to arrange.": "Chưa có cửa sổ client nào để sắp xếp.",
        "No tracked client windows for anti-AFK.": "Chưa có cửa sổ client nào cho chống AFK.",
        "No tracked clients to trim.": "Chưa có client nào để giải phóng bộ nhớ.",
        "An anti-AFK pulse is already running": "Một nhịp chống AFK đang chạy",
        "Anti-AFK pulse sent to {count} client(s)": "Đã gửi nhịp chống AFK tới {count} client",
        "Graphics preset applied": "Đã áp dụng cấu hình đồ họa",
        "Graphics preset could not be applied": "Không áp dụng được cấu hình đồ họa",
        "Client memory trimmed": "Đã giải phóng bộ nhớ client",
        "Windows arranged": "Đã sắp xếp cửa sổ",
        "Not confirmed expired — rechecking automatically. A network/IP change can cause a temporary 401.": "Chưa xác nhận hết hạn — đang tự động kiểm tra lại. Thay đổi mạng/IP có thể gây 401 tạm thời.",
    },
    "ja": {
        "Windows": "ウィンドウ",
        "Layout, anti-AFK and performance for running clients": "実行中クライアントのレイアウト、AFK防止、パフォーマンス",
        "Window management (layout, anti-AFK, memory trim) is available on Windows only.": "ウィンドウ管理（レイアウト、AFK防止、メモリ解放）は Windows のみで利用できます。",
        "Anti-AFK is on but window control is available on Windows only.": "AFK防止はオンですが、ウィンドウ制御は Windows のみで利用できます。",
        "Window management is available on Windows only.": "ウィンドウ管理は Windows のみで利用できます。",
        "Anti-AFK": "AFK防止",
        "Keep clients awake (anti-AFK)": "クライアントを起き続ける（AFK防止）",
        "Input link (mirror)": "入力リンク（ミラー）",
        "Mirror keyboard + clicks to all linked Roblox windows": "キーボードとクリックをリンク済みのすべての Roblox ウィンドウにミラーリング",
        "Focus-switch delivery (recommended)": "フォーカス切替で送信（推奨）",
        "PostMessage delivery (no window switching)": "PostMessageで送信（ウィンドウ切替なし）",
        "Hold refresh (focus mode)": "長押しリフレッシュ（フォーカス切替）",
        "Keys and buttons are mirrored as held state: holding W keeps W pressed in every linked window until you release it, without repeated window switching. Clicks are sent as one move+press at the same relative position and your cursor returns to where it was. If a linked window only taps a held key instead of keeping it held, set Hold refresh to 150 ms (focus mode).": "キーとボタンは押下状態としてミラーリングされます。Wを押し続けると、離すまでリンクされたすべてのウィンドウでWが押された状態が保たれ、ウィンドウの繰り返し切り替えは発生しません。クリックは同じ相対位置への移動+押下として送信され、カーソルは元の位置に戻ります。リンク先が長押しキーを保持せず一回タップする場合、長押しリフレッシュを150msに設定してください（フォーカス切替）。",
        "Focus-switch delivery briefly switches to each linked window to send real keystrokes and clicks (some games ignore posted messages, so the screen flickers while mirroring). PostMessage delivery does not switch windows.": "フォーカス切替方式では、リンクされた各ウィンドウに一時的に切り替えて実際のキー入力とクリックを送信します（一部のゲームはPostMessageを無視するため、ミラーリング中は画面がちらつきます）。PostMessage方式ではウィンドウを切り替えません。",
        "When a tracked Roblox window is focused, its key presses (WASD, jump, shortcuts) and clicks are mirrored to every other tracked Roblox window at the same relative position. Only windows RAM launched are linked, and your own input in the focused window is never altered. Turn this off when you do not want to drive every client at once.": "RAM が管理する Roblox ウィンドウにフォーカスがあるとき、そのキー入力（WASD、ジャンプ、ショートカット）とクリックが、他のすべての Roblox ウィンドウにも同じ相対位置でミラーリングされます。リンクされるのは RAM が起動したウィンドウのみで、フォーカス中のウィンドウへのあなたの入力が変更されることはありません。全クライアントを同時に操作したくないときはオフにしてください。",
        "Pulse every (minutes; Roblox kicks idle clients at about 20)": "間隔（分。Roblox は約20分のアイドルでキックします）",
        "Pulse action": "パルス動作",
        "nudge = tiny mouse move at the window centre (cursor restored afterwards; no gameplay effect). space = jump. zoom = press I then O (camera zoom). The window you are currently using is skipped.": "nudge = ウィンドウ中央でマウスを少し動かす（カーソルは元に戻ります。ゲームプレイへの影響なし）。space = ジャンプ。zoom = I の後に O（カメラズーム）。使用中のウィンドウはスキップされます。",
        "Pulse all clients now": "すべてのクライアントを今すぐパルス",
        "Window layout": "ウィンドウレイアウト",
        "Layout mode": "レイアウトモード",
        "Columns (0 = auto)": "列数（0 = 自動）",
        "Rows (0 = auto)": "行数（0 = 自動）",
        "Fixed window width (px)": "固定ウィンドウ幅 (px)",
        "Fixed window height (px)": "固定ウィンドウ高さ (px)",
        "Gap between windows (px)": "ウィンドウ間の間隔 (px)",
        "Margin around the screen (px)": "画面周りのマージン (px)",
        "Window size (% of its cell)": "ウィンドウサイズ（セルの %）",
        "Stretch the last row to fill the width": "最後の行を幅いっぱいに伸ばす",
        "Borderless windows (original borders are restored when RAM closes)": "ボーダーレスウィンドウ（RAM 終了時に元の枠を復元）",
        "Always on top": "常に最前面",
        "Use work area (leave the taskbar alone)": "作業領域を使用（タスクバーを避ける）",
        "Name windows after their accounts": "ウィンドウ名をアカウント名にする",
        "Monitor": "モニター",
        "Order windows by": "ウィンドウの並び順",
        "Auto picks a grid whose cells stay close to a 3:2 shape and at least as large as the smallest window Roblox accepts. When too many clients fit, they overlap so every corner stays reachable.": "自動ではセルが 3:2 に近く、Roblox の最小ウィンドウ以上になるグリッドを選びます。入りきらない場合は重ねて配置します。",
        "Arrange windows": "ウィンドウを整列",
        "Minimize all": "すべて最小化",
        "Restore all": "すべて復元",
        "Close all clients": "すべてのクライアントを閉じる",
        "Performance": "パフォーマンス",
        "Client CPU priority": "クライアントの CPU 優先度",
        "Graphics preset": "グラフィックスプリセット",
        "Apply graphics preset now": "グラフィックスプリセットを今すぐ適用",
        "Apply priority now": "優先度を今すぐ適用",
        "FPS cap (0 = Roblox default)": "FPS上限（0 = Roblox のデフォルト）",
        "Apply FPS cap now": "FPS上限を今すぐ適用",
        "In-game volume % (-1 = restore)": "ゲーム内音量 %（-1 = 復元）",
        "Apply volume now": "音量を今すぐ適用",
        "Trim client memory": "クライアントメモリを解放",
        "Graphics preset, FPS cap and volume apply only when you click Apply. Launching never modifies Roblox's files; backups of original settings are kept in RAM's own folder.": "グラフィックスプリセット、FPS上限、音量は「Apply」をクリックしたときにのみ適用されます。起動時に Roblox のファイルを変更することはありません。元の設定のバックアップは RAM 自身のフォルダに保持されます。",
        "Auto-relaunch": "自動再起動",
        "Automatically relaunch crashed clients": "クラッシュしたクライアントを自動再起動",
        "Max relaunches per account": "アカウントあたりの最大再起動回数",
        "Cooldown after giving up (minutes)": "諦めた後のクールダウン（分）",
        "Relaunching stops after repeated quick exits and cools down. If several clients exit at once, relaunching pauses for 60 seconds because a Roblox update closes every client.": "短時間の終了が続くと再起動を止めてクールダウンします。複数が同時に終了した場合は、Roblox のアップデートで全クライアントが閉じるため、再起動を60秒一時停止します。",
        "Tracked clients": "追跡中のクライアント",
        "Refresh list": "一覧を更新",
        "Restore window borders": "ウィンドウ枠を復元",
        "Clear always-on-top": "常に最前面を解除",
        "No tracked client windows to arrange.": "整列する追跡中ウィンドウがありません。",
        "No tracked client windows for anti-AFK.": "AFK防止対象の追跡中ウィンドウがありません。",
        "No tracked clients to trim.": "解放する追跡中クライアントがありません。",
        "An anti-AFK pulse is already running": "AFK防止パルスが実行中です",
        "Anti-AFK pulse sent to {count} client(s)": "{count} 件のクライアントに AFK防止パルスを送信しました",
        "Graphics preset applied": "グラフィックスプリセットを適用しました",
        "Graphics preset could not be applied": "グラフィックスプリセットを適用できませんでした",
        "Client memory trimmed": "クライアントメモリを解放しました",
        "Windows arranged": "ウィンドウを整列しました",
        "Not confirmed expired — rechecking automatically. A network/IP change can cause a temporary 401.": "期限切れは未確定です — 自動で再確認しています。ネットワーク/IPの変更により一時的な401が発生することがあります。",
    },
    "ko": {
        "Windows": "창",
        "Layout, anti-AFK and performance for running clients": "실행 중인 클라이언트의 레이아웃, 자리 비움 방지, 성능",
        "Window management (layout, anti-AFK, memory trim) is available on Windows only.": "창 관리(레이아웃, 자리 비움 방지, 메모리 정리)는 Windows에서만 사용할 수 있습니다.",
        "Anti-AFK is on but window control is available on Windows only.": "자리 비움 방지는 켜져 있지만 창 제어는 Windows에서만 사용할 수 있습니다.",
        "Window management is available on Windows only.": "창 관리는 Windows에서만 사용할 수 있습니다.",
        "Anti-AFK": "자리 비움 방지",
        "Keep clients awake (anti-AFK)": "클라이언트 유지(자리 비움 방지)",
        "Input link (mirror)": "입력 링크(미러링)",
        "Mirror keyboard + clicks to all linked Roblox windows": "키보드와 클릭을 연결된 모든 Roblox 창에 미러링",
        "Focus-switch delivery (recommended)": "포커스 전환 전송 (권장)",
        "PostMessage delivery (no window switching)": "PostMessage 전송 (창 전환 없음)",
        "Hold refresh (focus mode)": "홀드 새로고침 (포커스 전환)",
        "Keys and buttons are mirrored as held state: holding W keeps W pressed in every linked window until you release it, without repeated window switching. Clicks are sent as one move+press at the same relative position and your cursor returns to where it was. If a linked window only taps a held key instead of keeping it held, set Hold refresh to 150 ms (focus mode).": "키와 버튼은 누른 상태로 미러링됩니다. W를 계속 누르면 놓을 때까지 링크된 모든 창에서 W가 눌린 상태를 유지하며 창 전환이 반복되지 않습니다. 클릭은 같은 상대 위치로 이동+누름으로 전송되고 커서는 원래 자리로 돌아옵니다. 링크된 창이 길게 누른 키를 유지하지 않고 한 번만 누르는 경우 홀드 새로고침을 150ms로 설정하세요(포커스 전환).",
        "Focus-switch delivery briefly switches to each linked window to send real keystrokes and clicks (some games ignore posted messages, so the screen flickers while mirroring). PostMessage delivery does not switch windows.": "포커스 전환 방식은 링크된 각 창에 잠시 전환하여 실제 키 입력과 클릭을 전송합니다(일부 게임은 PostMessage를 무시하므로 미러링 중 화면이 깜박입니다). PostMessage 방식은 창을 전환하지 않습니다.",
        "When a tracked Roblox window is focused, its key presses (WASD, jump, shortcuts) and clicks are mirrored to every other tracked Roblox window at the same relative position. Only windows RAM launched are linked, and your own input in the focused window is never altered. Turn this off when you do not want to drive every client at once.": "RAM이 관리하는 Roblox 창에 포커스가 있을 때 키 입력(WASD, 점프, 바로 가기)과 클릭이 다른 모든 Roblox 창에도 동일한 상대 위치로 미러링됩니다. 링크되는 창은 RAM이 실행한 창뿐이며, 포커스된 창의 입력은 절대 변경되지 않습니다. 모든 클라이언트를 동시에 조작하고 싶지 않을 때는 꺼 두세요.",
        "Pulse every (minutes; Roblox kicks idle clients at about 20)": "간격(분; Roblox는 약 20분 유휴 시 추방합니다)",
        "Pulse action": "펄스 동작",
        "nudge = tiny mouse move at the window centre (cursor restored afterwards; no gameplay effect). space = jump. zoom = press I then O (camera zoom). The window you are currently using is skipped.": "nudge = 창 중앙에서 마우스를 살짝 움직임(커서는 복원됨; 게임 플레이 영향 없음). space = 점프. zoom = I 다음 O(카메라 줌). 사용 중인 창은 건너뜁니다.",
        "Pulse all clients now": "모든 클라이언트 지금 펄스",
        "Window layout": "창 레이아웃",
        "Layout mode": "레이아웃 모드",
        "Columns (0 = auto)": "열 수(0 = 자동)",
        "Rows (0 = auto)": "행 수(0 = 자동)",
        "Fixed window width (px)": "고정 창 너비(px)",
        "Fixed window height (px)": "고정 창 높이(px)",
        "Gap between windows (px)": "창 간격(px)",
        "Margin around the screen (px)": "화면 여백(px)",
        "Window size (% of its cell)": "창 크기(셀의 %)",
        "Stretch the last row to fill the width": "마지막 행을 너비에 맞게 확장",
        "Borderless windows (original borders are restored when RAM closes)": "테두리 없는 창(RAM 종료 시 원래 테두리 복원)",
        "Always on top": "항상 위에 표시",
        "Use work area (leave the taskbar alone)": "작업 영역 사용(작업 표시줄 제외)",
        "Name windows after their accounts": "창 이름을 계정 이름으로 지정",
        "Monitor": "모니터",
        "Order windows by": "창 정렬 기준",
        "Auto picks a grid whose cells stay close to a 3:2 shape and at least as large as the smallest window Roblox accepts. When too many clients fit, they overlap so every corner stays reachable.": "자동은 3:2에 가까운 셀 모양이며 Roblox 최소 크기 이상인 격자를 선택합니다. 클라이언트가 너무 많으면 겹쳐 배치해 모든 창 모서리에 닿을 수 있게 합니다.",
        "Arrange windows": "창 정렬",
        "Minimize all": "모두 최소화",
        "Restore all": "모두 복원",
        "Close all clients": "모든 클라이언트 닫기",
        "Performance": "성능",
        "Client CPU priority": "클라이언트 CPU 우선순위",
        "Graphics preset": "그래픽 프리셋",
        "Apply graphics preset now": "그래픽 프리셋 지금 적용",
        "Apply priority now": "우선순위 지금 적용",
        "FPS cap (0 = Roblox default)": "FPS 제한(0 = Roblox 기본값)",
        "Apply FPS cap now": "FPS 제한 지금 적용",
        "In-game volume % (-1 = restore)": "인게임 볼륨 %(-1 = 복원)",
        "Apply volume now": "볼륨 지금 적용",
        "Trim client memory": "클라이언트 메모리 정리",
        "Graphics preset, FPS cap and volume apply only when you click Apply. Launching never modifies Roblox's files; backups of original settings are kept in RAM's own folder.": "그래픽 프리셋, FPS 제한, 볼륨은 '적용'을 클릭할 때만 적용됩니다. 실행 시 Roblox 파일을 수정하지 않으며, 원본 설정 백업은 RAM 자체 폴더에 보관됩니다.",
        "Auto-relaunch": "자동 재실행",
        "Automatically relaunch crashed clients": "충돌한 클라이언트 자동 재실행",
        "Max relaunches per account": "계정당 최대 재실행 횟수",
        "Cooldown after giving up (minutes)": "포기 후 쿨다운(분)",
        "Relaunching stops after repeated quick exits and cools down. If several clients exit at once, relaunching pauses for 60 seconds because a Roblox update closes every client.": "짧은 종료가 반복되면 재실행을 멈추고 쿨다운합니다. 여러 클라이언트가 동시에 종료하면 Roblox 업데이트로 모두 닫힌 것이므로 60초간 재실행을 일시 중지합니다.",
        "Tracked clients": "추적 중인 클라이언트",
        "Refresh list": "목록 새로고침",
        "Restore window borders": "창 테두리 복원",
        "Clear always-on-top": "항상 위 해제",
        "No tracked client windows to arrange.": "정렬할 추적 중인 창이 없습니다.",
        "No tracked client windows for anti-AFK.": "자리 비움 방지 대상 추적 창이 없습니다.",
        "No tracked clients to trim.": "정리할 추적 중인 클라이언트가 없습니다.",
        "An anti-AFK pulse is already running": "자리 비움 방지 펄스가 실행 중입니다",
        "Anti-AFK pulse sent to {count} client(s)": "{count}개 클라이언트에 자리 비움 방지 펄스를 보냈습니다",
        "Graphics preset applied": "그래픽 프리셋이 적용되었습니다",
        "Graphics preset could not be applied": "그래픽 프리셋을 적용할 수 없습니다",
        "Client memory trimmed": "클라이언트 메모리를 정리했습니다",
        "Windows arranged": "창을 정렬했습니다",
        "Not confirmed expired — rechecking automatically. A network/IP change can cause a temporary 401.": "만료 확정 아님 — 자동으로 재확인 중입니다. 네트워크/IP 변경으로 일시적인 401이 발생할 수 있습니다.",
    },
    "zh": {
        "Windows": "窗口",
        "Layout, anti-AFK and performance for running clients": "运行中客户端的布局、防挂机与性能",
        "Window management (layout, anti-AFK, memory trim) is available on Windows only.": "窗口管理（布局、防挂机、内存释放）仅适用于 Windows。",
        "Anti-AFK is on but window control is available on Windows only.": "防挂机已开启，但窗口控制仅适用于 Windows。",
        "Window management is available on Windows only.": "窗口管理仅适用于 Windows。",
        "Anti-AFK": "防挂机",
        "Keep clients awake (anti-AFK)": "保持客户端在线（防挂机）",
        "Input link (mirror)": "输入链接（镜像）",
        "Mirror keyboard + clicks to all linked Roblox windows": "将键盘和点击镜像到所有已链接的 Roblox 窗口",
        "Focus-switch delivery (recommended)": "焦点切换发送（推荐）",
        "PostMessage delivery (no window switching)": "PostMessage 发送（不切换窗口）",
        "Hold refresh (focus mode)": "长按刷新（焦点切换）",
        "Keys and buttons are mirrored as held state: holding W keeps W pressed in every linked window until you release it, without repeated window switching. Clicks are sent as one move+press at the same relative position and your cursor returns to where it was. If a linked window only taps a held key instead of keeping it held, set Hold refresh to 150 ms (focus mode).": "按键和按钮按按住状态镜像：按住 W 会在每个已链接窗口中保持 W 按下状态直到松开，不会反复切换窗口。点击以移动+按下一次性发送到相同相对位置，鼠标随后返回原位置。如果被链接窗口只是短按长按键而非保持，请将长按刷新设置为 150 ms（焦点切换模式）。",
        "Focus-switch delivery briefly switches to each linked window to send real keystrokes and clicks (some games ignore posted messages, so the screen flickers while mirroring). PostMessage delivery does not switch windows.": "焦点切换模式会短暂切换到每个已链接窗口，发送真实按键和点击（某些游戏会忽略 PostMessage，因此镜像时屏幕会闪烁）。PostMessage 模式不会切换窗口。",
        "When a tracked Roblox window is focused, its key presses (WASD, jump, shortcuts) and clicks are mirrored to every other tracked Roblox window at the same relative position. Only windows RAM launched are linked, and your own input in the focused window is never altered. Turn this off when you do not want to drive every client at once.": "当某个由 RAM 管理的 Roblox 窗口处于焦点时，它的按键（WASD、跳跃、快捷键）和点击会以相同的相对位置镜像到其他每个 Roblox 窗口。仅 RAM 启动的窗口会被链接，且当前焦点窗口中的输入永远不会被更改。不想同时操控所有客户端时请关闭此功能。",
        "Pulse every (minutes; Roblox kicks idle clients at about 20)": "间隔（分钟；Roblox 约 20 分钟踢出空闲客户端）",
        "Pulse action": "脉冲动作",
        "nudge = tiny mouse move at the window centre (cursor restored afterwards; no gameplay effect). space = jump. zoom = press I then O (camera zoom). The window you are currently using is skipped.": "nudge = 在窗口中央轻微移动鼠标（随后恢复光标位置；不影响游戏）。space = 跳跃。zoom = 先按 I 再按 O（相机缩放）。你正在使用的窗口会跳过。",
        "Pulse all clients now": "立即脉冲所有客户端",
        "Window layout": "窗口布局",
        "Layout mode": "布局模式",
        "Columns (0 = auto)": "列数（0 = 自动）",
        "Rows (0 = auto)": "行数（0 = 自动）",
        "Fixed window width (px)": "固定窗口宽（像素）",
        "Fixed window height (px)": "固定窗口高（像素）",
        "Gap between windows (px)": "窗口间距（像素）",
        "Margin around the screen (px)": "屏幕边距（像素）",
        "Window size (% of its cell)": "窗口大小（占单元格 %）",
        "Stretch the last row to fill the width": "拉伸最后一行填满宽度",
        "Borderless windows (original borders are restored when RAM closes)": "无边框窗口（RAM 关闭时恢复原始边框）",
        "Always on top": "窗口置顶",
        "Use work area (leave the taskbar alone)": "使用工作区（避开任务栏）",
        "Name windows after their accounts": "用账号名称命名窗口",
        "Monitor": "显示器",
        "Order windows by": "窗口排序方式",
        "Auto picks a grid whose cells stay close to a 3:2 shape and at least as large as the smallest window Roblox accepts. When too many clients fit, they overlap so every corner stays reachable.": "自动会选择单元格接近 3:2 且不小于 Roblox 最小窗口尺寸的网格。客户端太多时窗口会重叠，保证每个角落可见。",
        "Arrange windows": "排列窗口",
        "Minimize all": "全部最小化",
        "Restore all": "全部还原",
        "Close all clients": "关闭所有客户端",
        "Performance": "性能",
        "Client CPU priority": "客户端 CPU 优先级",
        "Graphics preset": "图形预设",
        "Apply graphics preset now": "立即应用图形预设",
        "Apply priority now": "立即应用优先级",
        "FPS cap (0 = Roblox default)": "FPS 上限（0 = Roblox 默认）",
        "Apply FPS cap now": "立即应用 FPS 上限",
        "In-game volume % (-1 = restore)": "游戏内音量 %（-1 = 恢复）",
        "Apply volume now": "立即应用音量",
        "Trim client memory": "释放客户端内存",
        "Graphics preset, FPS cap and volume apply only when you click Apply. Launching never modifies Roblox's files; backups of original settings are kept in RAM's own folder.": "图形预设、FPS 上限和音量仅在您点击“应用”时才会应用。启动时绝不会修改 Roblox 的文件；原始设置的备份保存在 RAM 自己的文件夹中。",
        "Auto-relaunch": "自动重启",
        "Automatically relaunch crashed clients": "自动重启崩溃的客户端",
        "Max relaunches per account": "每账号最大重启次数",
        "Cooldown after giving up (minutes)": "放弃后的冷却（分钟）",
        "Relaunching stops after repeated quick exits and cools down. If several clients exit at once, relaunching pauses for 60 seconds because a Roblox update closes every client.": "短时间内多次退出后会停止重启并冷却。若多个客户端同时退出，重启将暂停 60 秒（Roblox 更新会关闭所有客户端）。",
        "Tracked clients": "已跟踪的客户端",
        "Refresh list": "刷新列表",
        "Restore window borders": "恢复窗口边框",
        "Clear always-on-top": "取消窗口置顶",
        "No tracked client windows to arrange.": "没有可排列的已跟踪客户端窗口。",
        "No tracked client windows for anti-AFK.": "没有可防挂机的已跟踪客户端窗口。",
        "No tracked clients to trim.": "没有可释放内存的已跟踪客户端。",
        "An anti-AFK pulse is already running": "防挂机脉冲正在运行",
        "Anti-AFK pulse sent to {count} client(s)": "已向 {count} 个客户端发送防挂机脉冲",
        "Graphics preset applied": "图形预设已应用",
        "Graphics preset could not be applied": "无法应用图形预设",
        "Client memory trimmed": "客户端内存已释放",
        "Windows arranged": "窗口已排列",
        "Not confirmed expired — rechecking automatically. A network/IP change can cause a temporary 401.": "尚未确认过期 — 正在自动复检。网络/IP 变更可能导致临时 401。",
    },
}

CATALOGS = {"en": EN, "vi": VI, "ja": JA, "ko": KO, "zh": ZH}
for _code, _entries in EXTRA_TRANSLATIONS.items():
    CATALOGS[_code].update(_entries)
for _code, _entries in DETAIL_TRANSLATIONS.items():
    CATALOGS[_code].update(_entries)
for _code, _entries in DIALOG_TRANSLATIONS.items():
    CATALOGS[_code].update(_entries)
for _code, _entries in WINDOW_TRANSLATIONS.items():
    CATALOGS[_code].update(_entries)


@lru_cache(maxsize=512)
def _template_pattern(template: str):
    names = re.findall(r"\{([A-Za-z_][A-Za-z0-9_]*)\}", template)
    if not names:
        return None
    parts = re.split(r"(\{[A-Za-z_][A-Za-z0-9_]*\})", template)
    pattern = "".join("(.*?)" if part.startswith("{") else re.escape(part) for part in parts)
    return re.compile(f"^{pattern}$"), names


class Translator:
    """Translate source strings with safe formatting and English fallback."""

    def __init__(self, language: str = DEFAULT_LANGUAGE):
        self.language = normalize_language(language)
        self.catalog = CATALOGS[self.language]

    def set_language(self, language: str) -> str:
        self.language = normalize_language(language)
        self.catalog = CATALOGS[self.language]
        return self.language

    def tr(self, text: object, **values: object) -> str:
        source = str(text if text is not None else "")
        if not source:
            return source
        # Preserve indentation and the status-pill bullet while translating the
        # human-readable portion.  Unknown strings are returned byte-for-byte.
        prefix = source[: len(source) - len(source.lstrip())]
        suffix = source[len(source.rstrip()):]
        core = source.strip()
        bullet = ""
        if core.startswith("● "):
            bullet, core = "● ", core[2:]
        core = SOURCE_ALIASES.get(core, core)
        template = self.catalog.get(core, EN.get(core))
        captured: dict[str, object] = {}
        if template is None:
            # Match dynamic labels such as "Total accounts   3" against the
            # English template, then format the selected language's template.
            for source_template in EN:
                compiled = _template_pattern(source_template)
                if not compiled:
                    continue
                pattern, names = compiled
                match = pattern.fullmatch(core)
                if match:
                    captured = dict(zip(names, match.groups(), strict=True))
                    template = self.catalog.get(source_template, source_template)
                    break
        if template is None:
            # SOURCE_ALIASES may have mapped a legacy Vietnamese label to its
            # English key; use that key as the final fallback as well.
            return prefix + bullet + core + suffix
        format_values = {**captured, **values}
        try:
            rendered = str(template).format(**format_values)
        except (KeyError, IndexError, ValueError):
            rendered = str(template)
        return prefix + bullet + rendered + suffix

    translate = tr


def localize_tree(root, translator: Translator) -> None:
    """Localize a Tk widget and its descendants, retaining source text.

    Source tracking makes language changes idempotent and lets dynamically
    updated labels be translated on the next tree pass. Menus are handled
    separately because their entries are not ordinary child widgets. Leaf
    widgets marked ``_ram_i18n_skip`` contain account/diagnostic data and must
    remain byte-for-byte unchanged; their callers translate static fragments.
    """
    if getattr(root, "_ram_i18n_skip", False):
        return
    if isinstance(root, tk.Menu):
        _localize_menu(root, translator)
    variable = ""
    try:
        variable = str(root.cget("textvariable") or "")
        is_label = root.winfo_class() in {"Label", "TLabel"}
        current = root.getvar(variable) if variable and is_label else root.cget("text")
    except (tk.TclError, AttributeError, ValueError):
        current = None
    if isinstance(current, str) and current:
        previous = getattr(root, "_ram_i18n_rendered", None)
        source = getattr(root, "_ram_i18n_source", None)
        cached_language = getattr(root, "_ram_i18n_language", None)
        if current == previous and cached_language == translator.language:
            rendered = current
        else:
            if source is None or current != previous:
                source = current
            rendered = translator.tr(source)
        try:
            root._ram_i18n_source = source
            root._ram_i18n_rendered = rendered
            root._ram_i18n_language = translator.language
            if current != rendered:
                if variable and is_label:
                    root.setvar(variable, rendered)
                else:
                    root.configure(text=rendered)
        except (tk.TclError, AttributeError, ValueError):
            pass
    try:
        children = list(root.winfo_children())
    except (tk.TclError, AttributeError):
        children = []
    for widget in children:
        localize_tree(widget, translator)


def _localize_menu(menu: tk.Menu, translator: Translator) -> None:
    try:
        end = menu.index("end")
    except (tk.TclError, AttributeError):
        return
    if end is None:
        return
    for index in range(end + 1):
        try:
            if menu.type(index) == "separator":
                continue
            label = menu.entrycget(index, "label")
            if label:
                menu.entryconfigure(index, label=translator.tr(label))
        except (tk.TclError, AttributeError, ValueError):
            continue


def language_values() -> tuple[str, ...]:
    return tuple(LANGUAGE_LABELS[code] for code in SUPPORTED_LANGUAGES)


def language_code(label: str) -> str:
    for code, native in LANGUAGE_LABELS.items():
        if label in {code, native}:
            return code
    return DEFAULT_LANGUAGE
