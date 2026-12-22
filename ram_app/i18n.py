"""Small, dependency-free UI localization layer.

The source strings are intentionally used as catalog keys.  This keeps the
existing Tk code readable while allowing a widget tree to be localized without
translating account names, cookies, or diagnostic messages.  Missing entries
fall back to English and then to the source string.
"""
from __future__ import annotations

import re
from functools import lru_cache

try:  # the app always has Tk; headless test runs still need the catalogs
    import tkinter as tk

    TclError = tk.TclError
except ImportError:  # pragma: no cover - exercised only on Tk-less interpreters
    tk = None

    class TclError(Exception):
        """Stand-in so catalog/formatting logic imports without Tk."""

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
    "Check failed": "確認失敗", "Valid · last known": "有効・最後に確認済み", "Valid session": "有効なセッション",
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
    "Check failed": "확인 실패", "Valid · last known": "유효함 · 마지막 확인", "Valid session": "유효한 세션",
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
    "Not checked": "未检查", "Check failed": "检查失败", "Valid · last known": "有效 · 上次已知", "Valid session": "会话有效",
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
        "773 fix does not modify file contents. Disable it or create no773fix.txt if Roblox reports a lock error.": "773 fix không sửa nội dung file. Tắt option hoặc tạo no773fix.txt nếu Roblox báo lỗi lock.",
    },
    "ja": {
        "Changes are validated before saving. Data stays in the local app data folder.": "保存前に変更を検証します。データはアプリのローカルデータフォルダーに保存されます。",
        "Reload themes": "テーマを再読み込み",
        "Refresh replaces the current session and may sign out the browser/tool using the same cookie. It does not call logout-from-all-sessions. Ask mode is recommended.": "更新は現在のセッションを置き換え、同じCookieを使用するブラウザー/ツールをサインアウトさせる可能性があります。全セッションのログアウトは呼び出しません。確認モードを推奨します。",
        "Automatically maintain cookie rotation (OPT-IN; every 6 hours and before launch when due)": "Cookieローテーションを自動保守（オプトイン、6時間ごと・期限前の起動時）",
        "Automatic maintenance is OFF by default. /v1/session/refresh may sign out a browser/tool using the same cookie. Enable only if you accept that risk; network errors remain unknown.": "自動保守はデフォルトでオフです。/v1/session/refreshは同じCookieを使用するブラウザー/ツールをサインアウトさせる可能性があります。リスクを理解した場合のみ有効にしてください。ネットワークエラーは不明のままです。",
        "773 fix does not modify file contents. Disable it or create no773fix.txt if Roblox reports a lock error.": "773修正はファイル内容を変更しません。ロックエラー時は無効化するかno773fix.txtを作成してください。",
    },
    "ko": {
        "Changes are validated before saving. Data stays in the local app data folder.": "저장 전에 변경 사항을 검증합니다. 데이터는 앱의 로컬 데이터 폴더에 저장됩니다.",
        "Reload themes": "테마 다시 불러오기",
        "Refresh replaces the current session and may sign out the browser/tool using the same cookie. It does not call logout-from-all-sessions. Ask mode is recommended.": "새로 고침은 현재 세션을 교체하며 같은 쿠키를 사용하는 브라우저/도구가 로그아웃될 수 있습니다. 모든 세션 로그아웃은 호출하지 않습니다. 확인 모드를 권장합니다.",
        "Automatically maintain cookie rotation (OPT-IN; every 6 hours and before launch when due)": "쿠키 순환 자동 유지(옵트인, 6시간마다 및 기한 전 실행 시)",
        "Automatic maintenance is OFF by default. /v1/session/refresh may sign out a browser/tool using the same cookie. Enable only if you accept that risk; network errors remain unknown.": "자동 유지 관리는 기본적으로 꺼져 있습니다. /v1/session/refresh는 같은 쿠키를 사용하는 브라우저/도구를 로그아웃할 수 있습니다. 위험을 감수하는 경우에만 켜세요. 네트워크 오류는 불명확 상태로 유지됩니다.",
        "773 fix does not modify file contents. Disable it or create no773fix.txt if Roblox reports a lock error.": "773 수정은 파일 내용을 바꾸지 않습니다. 잠금 오류가 있으면 끄거나 no773fix.txt를 만드세요.",
    },
    "zh": {
        "Changes are validated before saving. Data stays in the local app data folder.": "保存前会验证更改，数据保存在应用的本地数据文件夹中。",
        "Reload themes": "重新加载主题",
        "Refresh replaces the current session and may sign out the browser/tool using the same cookie. It does not call logout-from-all-sessions. Ask mode is recommended.": "刷新会替换当前会话，并可能退出使用相同 Cookie 的浏览器/工具，不会调用退出所有会话。建议使用询问模式。",
        "Automatically maintain cookie rotation (OPT-IN; every 6 hours and before launch when due)": "自动维护 Cookie 轮换（需主动启用，每 6 小时及到期启动前）",
        "Automatic maintenance is OFF by default. /v1/session/refresh may sign out a browser/tool using the same cookie. Enable only if you accept that risk; network errors remain unknown.": "自动维护默认关闭。/v1/session/refresh 可能退出使用相同 Cookie 的浏览器/工具。仅在接受风险时启用，网络错误仍标记为未知。",
        "773 fix does not modify file contents. Disable it or create no773fix.txt if Roblox reports a lock error.": "773 修复不会修改文件内容。如 Roblox 报告锁定错误，请禁用它或创建 no773fix.txt。",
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

# Session-health vocabulary (v1.1.0).  Source strings double as keys; long
# advice is translated where it is most useful and falls back to English.
EN.update({
    "Last verified: {value}": "Last verified: {value}",
    "{valid} valid   •   {expired} expired   •   {checked} not checked": (
        "{valid} valid   •   {expired} expired   •   {checked} not checked"
    ),
})

SESSION_TRANSLATIONS = {
    "vi": {
        "Session Doctor": "Bác sĩ phiên",
        "Re-login expired": "Đăng nhập lại phiên hết hạn",
        "Re-login all expired": "Đăng nhập lại tất cả phiên hết hạn",
        "Re-check all": "Kiểm tra lại tất cả",
        "Refresh": "Làm mới",
        "Network changed": "Đã đổi mạng/IP",
        "Session ended — sign in again to continue": (
            "Phiên đã kết thúc — hãy đăng nhập lại để tiếp tục"
        ),
        "No expired account needs a new sign-in": (
            "Không có tài khoản hết hạn nào cần đăng nhập lại"
        ),
        "Session ended": "Phiên đã kết thúc",
        "Roblox already ended the session for: {names}.": (
            "Roblox đã kết thúc phiên của: {names}."
        ),
        "Sign in again now? Alias, description and settings are kept.": (
            "Đăng nhập lại ngay? Bí danh, mô tả và cài đặt được giữ nguyên."
        ),
        "A cookie cannot be revived from another network/IP.": (
            "Cookie không thể được hồi sinh từ một mạng/IP khác."
        ),
        "The network/IP changed since {count} session(s) were verified.": (
            "Mạng/IP đã đổi kể từ lần xác minh {count} phiên."
        ),
        "Roblox can end a session the moment it is used from a new address. Checking now may end those sessions; Re-login is then required for each one.": (
            "Roblox có thể kết thúc phiên ngay khi phiên được dùng từ địa chỉ mới. Kiểm tra "
            "lúc này có thể làm các phiên đó kết thúc; khi đó mỗi tài khoản cần Đăng nhập lại."
        ),
        "Check them anyway?": "Vẫn kiểm tra chứ?",
        "Click here for Session Doctor.": "Bấm vào đây để mở Bác sĩ phiên.",
        "These sessions were verified on a different network: {names}.": (
            "Các phiên này được xác minh trên một mạng khác: {names}."
        ),
        "Roblox usually ended them when the IP changed, so a launch now may fail with 401.": (
            "Roblox thường đã kết thúc chúng khi IP đổi, nên mở game lúc này có thể lỗi 401."
        ),
        "Yes — sign in again first (recommended; the game opens afterwards)\n"
        "No — launch anyway\n"
        "Cancel — do nothing": (
            "Có — đăng nhập lại trước (khuyến nghị; sau đó game tự mở)\n"
            "Không — vẫn mở game\n"
            "Huỷ — không làm gì"
        ),
        "Copy report": "Sao chép báo cáo",
        "Copied the diagnosis report for {count} account(s) to the clipboard.": (
            "Đã sao chép báo cáo chẩn đoán của {count} tài khoản vào clipboard."
        ),
        "Signed in again: {count} account(s)": "Đã đăng nhập lại: {count} tài khoản",
        "Signed in {signed} of {total} — the rest still need a sign-in": (
            "Đã đăng nhập {signed}/{total} — số còn lại vẫn cần đăng nhập"
        ),
        "No account was signed in again": "Chưa tài khoản nào đăng nhập lại thành công",
        "Roblox ended the session for {name} while launching.": (
            "Roblox đã kết thúc phiên của {name} trong lúc mở game."
        ),
        "Sign in again now? The game launches automatically afterwards.": (
            "Đăng nhập lại ngay? Game sẽ tự mở sau khi đăng nhập xong."
        ),
        "The game launches automatically after you sign in.": (
            "Game sẽ tự mở sau khi bạn đăng nhập."
        ),
        "Export report": "Xuất báo cáo",
        "Export diagnosis report": "Xuất báo cáo chẩn đoán",
        "Text file": "Tệp văn bản",
        "Saved diagnosis report: {path}": "Đã lưu báo cáo chẩn đoán: {path}",
        "Checking… this list updates automatically when Roblox answers.": (
            "Đang kiểm tra… danh sách này tự cập nhật khi Roblox trả lời."
        ),
        "Checking every account… results appear here automatically.": (
            "Đang kiểm tra tất cả tài khoản… kết quả hiện ở đây tự động."
        ),
        "Roblox ties every login session to the IP address that created it. Turning a VPN/proxy on or off, or switching network, changes that IP and can end the session. No app can revive it — signing in again on the network you will keep using is the fix. This list refreshes automatically as results arrive.": (
            "Roblox gắn mỗi phiên đăng nhập với địa chỉ IP đã tạo ra nó. Bật/tắt VPN/proxy "
            "hoặc đổi mạng sẽ đổi IP đó và có thể kết thúc phiên. Không app nào hồi sinh "
            "được — đăng nhập lại trên mạng bạn sẽ dùng là cách sửa. Danh sách này tự cập "
            "nhật khi có kết quả."
        ),
        "Last verified: {value}": "Xác minh lần cuối: {value}",
        "{valid} valid   •   {expired} expired   •   {checked} not checked": (
            "{valid} hợp lệ   •   {expired} hết hạn   •   {checked} chưa kiểm tra"
        ),
        "Network changed since these sessions were verified — Roblox may end them. Automatic refresh is paused; sign in again after you settle on one network.": (
            "Mạng/IP đã đổi kể từ lần xác minh các phiên này — Roblox có thể kết thúc "
            "chúng. Tự động làm mới phiên đang tạm dừng; hãy đăng nhập lại sau khi bạn "
            "dùng một mạng cố định."
        ),
        "Roblox ties every login session to the IP address that created it. Turning a VPN/proxy on or off, or switching network, changes that IP and can end the session. No app can revive it — signing in again on the network you will keep using is the fix.": (
            "Roblox gắn mỗi phiên đăng nhập với địa chỉ IP đã tạo ra nó. Bật/tắt VPN "
            "hoặc proxy, hay đổi mạng, sẽ đổi IP đó và có thể làm phiên kết thúc. Không "
            "app nào hồi sinh được phiên đã bị hủy — cách sửa là đăng nhập lại trên "
            "đúng mạng bạn sẽ dùng."
        ),
        "Network: not recorded yet — a verified session records it automatically.": (
            "Mạng: chưa ghi nhận — phiên được xác minh sẽ tự động ghi lại."
        ),
        "Network: the local routing table is unreadable, so change detection is unavailable.": (
            "Mạng: không đọc được bảng định tuyến cục bộ nên không phát hiện được thay đổi."
        ),
        "Network: changed since the last verified session (VPN or network switch).": (
            "Mạng: đã đổi kể từ lần xác minh gần nhất (VPN hoặc đổi mạng)."
        ),
        "Network: unchanged since the last verified session.": (
            "Mạng: không đổi kể từ lần xác minh gần nhất."
        ),
        "Nothing to show yet. Add an account first.": (
            "Chưa có gì để hiển thị. Hãy thêm tài khoản trước."
        ),
        "Showing the first {shown} of {total} accounts.": (
            "Đang hiển thị {shown}/{total} tài khoản đầu tiên."
        ),
        "Checking… the row updates when Roblox answers. Press Refresh to see it here.": (
            "Đang kiểm tra… danh sách sẽ cập nhật khi Roblox trả lời. Bấm Làm mới để xem ở đây."
        ),
        "Checking every account… press Refresh when it finishes.": (
            "Đang kiểm tra tất cả tài khoản… bấm Làm mới khi xong."
        ),
        "Session valid": "Phiên còn hiệu lực",
        "Session ended — sign in again": "Phiên đã kết thúc — hãy đăng nhập lại",
        "Session ended after a network change": "Phiên bị kết thúc sau khi đổi mạng/IP",
        "Session ended shortly after it worked": "Phiên bị kết thúc ngay sau khi vừa hoạt động",
        "Network problem — try again": "Lỗi mạng — hãy thử lại",
        "Roblox rate limit — try again later": "Roblox giới hạn tần suất — thử lại sau",
        "Roblox asked for a challenge — try again": "Roblox yêu cầu xác minh — hãy thử lại",
        "Ambiguous cookie response — nothing was changed": (
            "Phản hồi cookie mâu thuẫn — chưa thay đổi gì"
        ),
        "Cookie rotated; the new value is unverified": (
            "Cookie đã xoay vòng; giá trị mới chưa được xác minh"
        ),
        "Session state is inconclusive": "Chưa xác định được trạng thái phiên",
        "Network changed since this session was verified": (
            "Mạng/IP đã đổi kể từ lần xác minh phiên này"
        ),
        "Roblox ties a login session to the IP address that created it. Turning a VPN/proxy off or on, switching Wi-Fi/hotspot, or a new ISP address changes that IP and can end the session. Keep one network while using the app, or sign in again on the network you will keep using.": (
            "Roblox gắn phiên đăng nhập với địa chỉ IP đã tạo ra nó. Bật/tắt VPN hoặc "
            "proxy, đổi Wi-Fi/điểm phát sóng, hay ISP cấp IP mới đều làm đổi IP đó và có "
            "thể kết thúc phiên. Hãy dùng một mạng cố định khi dùng app, hoặc đăng nhập "
            "lại trên đúng mạng bạn sẽ dùng."
        ),
        "Sign in again with Re-login; the account entry, alias and description are kept.": (
            "Hãy đăng nhập lại bằng nút Đăng nhập lại; tài khoản, bí danh và mô tả được giữ nguyên."
        ),
        "Do not use the same cookie in a browser at the same time: Roblox rotates the newest value and can sign out the older copy.": (
            "Đừng dùng cùng một cookie ở trình duyệt cùng lúc: Roblox xoay vòng giá trị mới "
            "nhất và có thể đăng xuất bản cũ."
        ),
        "Roblox did not answer clearly (network, 429, 5xx or a CSRF challenge). This is not proof that the cookie expired. Try again later.": (
            "Roblox chưa trả lời rõ ràng (mạng, 429, 5xx hoặc thử thách CSRF). Đây không "
            "phải bằng chứng cookie đã hết hạn. Hãy thử lại sau."
        ),
        "Roblox rotated the cookie, but the newest value was not validated, so it was not saved. Check again before launching.": (
            "Roblox đã xoay vòng cookie nhưng giá trị mới chưa được xác minh nên chưa được "
            "lưu. Hãy kiểm tra lại trước khi khởi chạy."
        ),
        "Roblox returned conflicting session-cookie headers. Nothing was saved or marked expired; try again.": (
            "Roblox trả về các header cookie phiên mâu thuẫn. Không có gì được lưu hay bị "
            "đánh dấu hết hạn; hãy thử lại."
        ),
        "No action needed.": "Không cần làm gì.",
        "This session was verified on a different egress address than the current one. Roblox may end the session when it is used from the new address, so automatic session refresh stays paused. Sign in again after you settle on one network to pin the session to that address.": (
            "Phiên này được xác minh trên một địa chỉ mạng khác với hiện tại. Roblox có thể "
            "kết thúc phiên khi nó được dùng từ địa chỉ mới, nên tự động làm mới phiên đang "
            "tạm dừng. Hãy đăng nhập lại sau khi chọn một mạng cố định để gắn phiên với địa "
            "chỉ đó."
        ),
    },
    "ja": {
        "Session Doctor": "セッション診断",
        "Re-login expired": "期限切れを再ログイン",
        "Re-login all expired": "期限切れをすべて再ログイン",
        "Re-check all": "すべて再確認", "Refresh": "更新",
        "Network changed": "ネットワーク変更", "Session valid": "セッション有効",
        "Session ended — sign in again": "セッション終了・再ログインしてください",
        "Session ended after a network change": "ネットワーク変更後にセッションが終了しました",
        "Network changed since this session was verified": "このセッションの確認後にネットワークが変わりました",
        "Last verified: {value}": "最終確認: {value}",
        "Network problem — try again": "ネットワークの問題・再試行してください",
    },
    "ko": {
        "Session Doctor": "세션 진단",
        "Re-login expired": "만료 계정 다시 로그인",
        "Re-login all expired": "만료 계정 모두 다시 로그인",
        "Re-check all": "모두 다시 확인", "Refresh": "새로 고침",
        "Network changed": "네트워크 변경됨", "Session valid": "세션 유효",
        "Session ended — sign in again": "세션 종료 — 다시 로그인하세요",
        "Session ended after a network change": "네트워크 변경 후 세션이 종료되었습니다",
        "Network changed since this session was verified": "이 세션 확인 후 네트워크가 변경되었습니다",
        "Last verified: {value}": "마지막 확인: {value}",
        "Network problem — try again": "네트워크 문제 — 다시 시도하세요",
    },
    "zh": {
        "Session Doctor": "会话诊断",
        "Re-login expired": "重新登录过期账户",
        "Re-login all expired": "重新登录全部过期账户",
        "Re-check all": "全部重新检查", "Refresh": "刷新",
        "Network changed": "网络已更改", "Session valid": "会话有效",
        "Session ended — sign in again": "会话已结束 — 请重新登录",
        "Session ended after a network change": "网络更改后会话被结束",
        "Network changed since this session was verified": "此会话验证后网络已更改",
        "Last verified: {value}": "最后验证：{value}",
        "Network problem — try again": "网络问题 — 请重试",
    },
}

# Running-sessions vocabulary (v1.3.0).  Process names, PIDs and account names
# are data and never pass through the translator.
EN.update({
    "{count} accounts": "{count} accounts",
        "{count} valid": "{count} valid",
        "{count} expired": "{count} expired",
        "{count} running": "{count} running",
        "{total} client(s) · {matched} matched to an account · {memory} RAM": "{total} client(s) · {matched} matched to an account · {memory} RAM",
        "up {value}": "up {value}",
        "Ended the Roblox client (PID {pid})": "Ended the Roblox client (PID {pid})",
})

RUNNING_TRANSLATIONS = {
    "vi": {
        "Sessions": "Phiên chạy",
        "Running sessions": "Phiên Roblox đang chạy",
        "Roblox clients open on this PC": "Ứng dụng Roblox đang mở trên máy này",
        "Roblox clients on this PC": "Ứng dụng Roblox trên máy này",
        "Good morning": "Chào buổi sáng",
        "Good afternoon": "Chào buổi chiều",
        "Good evening": "Chào buổi tối",
        "{count} accounts": "{count} tài khoản",
        "{count} valid": "{count} hợp lệ",
        "{count} expired": "{count} hết hạn",
        "{count} running": "{count} đang chạy",
        "Scanning…": "Đang quét…",
        "Could not list processes": "Không liệt kê được tiến trình",
        "{total} client(s) · {matched} matched to an account · {memory} RAM": "{total} tiến trình · {matched} khớp tài khoản · {memory} RAM",
        "No Roblox client is running. Launch an account and it appears here.": "Không có tiến trình Roblox nào đang chạy. Khởi chạy một tài khoản và nó sẽ hiện ở đây.",
        "Unknown account": "Không rõ tài khoản",
        "matched by last launch": "khớp theo lần khởi chạy cuối",
        "End client": "Kết thúc",
        "End all": "Kết thúc tất cả",
        "Check session": "Kiểm tra phiên",
        "up {value}": "chạy {value}",
        "That account is no longer in the list": "Tài khoản đó không còn trong danh sách",
        "End Roblox client": "Kết thúc tiến trình Roblox",
        "End the Roblox client (PID {pid}) belonging to {name}?\n\nAny unsaved progress in the game is lost, and RAM cannot reopen it for you automatically.": "Kết thúc tiến trình Roblox (PID {pid}) của {name}?\n\nMọi tiến trình chưa lưu trong game sẽ mất và RAM không thể mở lại giúp bạn.",
        "an unknown account": "một tài khoản không rõ",
        "Ended the Roblox client (PID {pid})": "Đã kết thúc tiến trình Roblox (PID {pid})",
        "Could not end that client": "Không kết thúc được tiến trình đó",
        "End all Roblox clients": "Kết thúc tất cả tiến trình Roblox",
        "End {count} Roblox client(s)?\n\nUnsaved game progress is lost.": "Kết thúc {count} tiến trình Roblox?\n\nTiến trình game chưa lưu sẽ mất.",
        "A running client does not prove the cookie is still valid — use Check session to ask Roblox.": "Tiến trình đang chạy không chứng minh cookie còn hiệu lực — hãy dùng Kiểm tra phiên để hỏi Roblox.",
    },
    "ja": {
        "Sessions": "セッション",
        "Running sessions": "実行中のセッション",
        "Roblox clients open on this PC": "このPCで開いているRoblox",
        "Roblox clients on this PC": "このPCのRoblox",
        "Good morning": "おはようございます",
        "Good afternoon": "こんにちは",
        "Good evening": "こんばんは",
        "{count} accounts": "{count} アカウント",
        "{count} valid": "{count} 有効",
        "{count} expired": "{count} 期限切れ",
        "{count} running": "{count} 実行中",
        "Scanning…": "スキャン中…",
        "Could not list processes": "プロセスを一覧できません",
        "Unknown account": "不明なアカウント",
        "matched by last launch": "前回の起動と一致",
        "End client": "終了",
        "End all": "すべて終了",
        "Check session": "セッション確認",
    },
    "ko": {
        "Sessions": "세션",
        "Running sessions": "실행 중인 세션",
        "Roblox clients open on this PC": "이 PC에서 열린 Roblox",
        "Roblox clients on this PC": "이 PC의 Roblox",
        "Good morning": "좋은 아침입니다",
        "Good afternoon": "좋은 오후입니다",
        "Good evening": "좋은 저녁입니다",
        "{count} accounts": "계정 {count}개",
        "{count} valid": "유효 {count}개",
        "{count} expired": "만료 {count}개",
        "{count} running": "실행 중 {count}개",
        "Scanning…": "검색 중…",
        "Could not list processes": "프로세스를 나열할 수 없습니다",
        "Unknown account": "알 수 없는 계정",
        "matched by last launch": "마지막 실행과 일치",
        "End client": "종료",
        "End all": "모두 종료",
        "Check session": "세션 확인",
    },
    "zh": {
        "Sessions": "会话",
        "Running sessions": "正在运行的会话",
        "Roblox clients open on this PC": "此电脑上打开的 Roblox",
        "Roblox clients on this PC": "此电脑上的 Roblox",
        "Good morning": "早上好",
        "Good afternoon": "下午好",
        "Good evening": "晚上好",
        "{count} accounts": "{count} 个账户",
        "{count} valid": "{count} 个有效",
        "{count} expired": "{count} 个已过期",
        "{count} running": "{count} 个运行中",
        "Scanning…": "正在扫描…",
        "Could not list processes": "无法列出进程",
        "Unknown account": "未知账户",
        "matched by last launch": "与上次启动匹配",
        "End client": "结束",
        "End all": "全部结束",
        "Check session": "检查会话",
    },
}

# Welcome card + hero stat vocabulary (v1.4.0).
EN.update({
    "valid": "valid",
        "expired": "expired",
        "open": "open",
})

WELCOME_TRANSLATIONS = {
    "vi": {
        "valid": "hợp lệ",
        "expired": "hết hạn",
        "open": "đang mở",
        "Activity log": "Nhật ký hoạt động",
        "Introducing RAM": "Giới thiệu RAM",
        "One window for every Roblox account on this PC. Check sessions, sign in again without losing your alias, and launch the game while one fixed network keeps your cookies alive.": "Một cửa sổ cho mọi tài khoản Roblox trên máy này. Kiểm tra phiên, đăng nhập lại mà không mất bí danh, và mở game khi một đường mạng cố định giữ cookie sống.",
        "Get started": "Bắt đầu",
        "Sign in": "Đăng nhập",
        "Visit the repo": "Xem mã nguồn",
        "Welcome aboard — pick an account when you are ready": "Chào mừng — chọn một tài khoản khi bạn sẵn sàng",
    },
    "ja": {
        "valid": "有効",
        "expired": "期限切れ",
        "open": "起動中",
        "Activity log": "アクティビティログ",
        "Introducing RAM": "RAMのご紹介",
        "One window for every Roblox account on this PC. Check sessions, sign in again without losing your alias, and launch the game while one fixed network keeps your cookies alive.": "このPCのすべてのRobloxアカウントを1つの画面で。セッション確認、別名を保ったままの再ログイン、固定回線でのゲーム起動。",
        "Get started": "はじめる",
        "Sign in": "サインイン",
        "Visit the repo": "リポジトリを見る",
        "Welcome aboard — pick an account when you are ready": "ようこそ — 準備ができたらアカウントを選択してください",
    },
    "ko": {
        "valid": "유효",
        "expired": "만료",
        "open": "실행 중",
        "Activity log": "활동 로그",
        "Introducing RAM": "RAM 소개",
        "One window for every Roblox account on this PC. Check sessions, sign in again without losing your alias, and launch the game while one fixed network keeps your cookies alive.": "이 PC의 모든 Roblox 계정을 한 창에서. 세션 확인, 별명을 유지한 재로그인, 고정된 네트워크로 게임 실행.",
        "Get started": "시작하기",
        "Sign in": "로그인",
        "Visit the repo": "저장소 보기",
        "Welcome aboard — pick an account when you are ready": "환영합니다 — 준비되면 계정을 선택하세요",
    },
    "zh": {
        "valid": "有效",
        "expired": "已过期",
        "open": "运行中",
        "Activity log": "活动日志",
        "Introducing RAM": "RAM 介绍",
        "One window for every Roblox account on this PC. Check sessions, sign in again without losing your alias, and launch the game while one fixed network keeps your cookies alive.": "一个窗口管理此电脑上的所有 Roblox 账户：检查会话、保留别名的重新登录，并在固定网络下启动游戏。",
        "Get started": "开始使用",
        "Sign in": "登录",
        "Visit the repo": "查看源码",
        "Welcome aboard — pick an account when you are ready": "欢迎 — 准备好后选择一个账户",
    },
}

CATALOGS = {"en": EN, "vi": VI, "ja": JA, "ko": KO, "zh": ZH}
for _code, _entries in EXTRA_TRANSLATIONS.items():
    CATALOGS[_code].update(_entries)
for _code, _entries in DETAIL_TRANSLATIONS.items():
    CATALOGS[_code].update(_entries)
for _code, _entries in DIALOG_TRANSLATIONS.items():
    CATALOGS[_code].update(_entries)
for _code, _entries in SESSION_TRANSLATIONS.items():
    CATALOGS[_code].update(_entries)
for _code, _entries in RUNNING_TRANSLATIONS.items():
    CATALOGS[_code].update(_entries)
for _code, _entries in WELCOME_TRANSLATIONS.items():
    CATALOGS[_code].update(_entries)


def _format_source(text: str, values: dict) -> str:
    """Format a source string with the caller's values, tolerating stray braces."""
    if not values:
        return text
    try:
        return text.format(**values)
    except (KeyError, IndexError, ValueError):
        return text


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
            # English key; use that key as the final fallback as well.  The
            # fallback is still formatted: a template that has no catalog entry
            # yet (a new string) must never leak "{placeholder}" into the UI.
            return prefix + bullet + _format_source(core, values) + suffix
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
    if tk is not None and isinstance(root, tk.Menu):
        _localize_menu(root, translator)
    variable = ""
    try:
        variable = str(root.cget("textvariable") or "")
        is_label = root.winfo_class() in {"Label", "TLabel"}
        current = root.getvar(variable) if variable and is_label else root.cget("text")
    except (TclError, AttributeError, ValueError):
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
        except (TclError, AttributeError, ValueError):
            pass
    try:
        children = list(root.winfo_children())
    except (TclError, AttributeError):
        children = []
    for widget in children:
        localize_tree(widget, translator)


def _localize_menu(menu, translator: Translator) -> None:
    try:
        end = menu.index("end")
    except (TclError, AttributeError):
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
        except (TclError, AttributeError, ValueError):
            continue


def language_values() -> tuple[str, ...]:
    return tuple(LANGUAGE_LABELS[code] for code in SUPPORTED_LANGUAGES)


def language_code(label: str) -> str:
    for code, native in LANGUAGE_LABELS.items():
        if label in {code, native}:
            return code
    return DEFAULT_LANGUAGE
