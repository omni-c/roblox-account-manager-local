//! Launching a Roblox client.
//!
//! Same shape as `ram_app/core.py`: mint an authentication ticket for the stored
//! cookie, then either hand `roblox-player:` to the shell or start
//! `RobloxPlayerBeta.exe --app -t <ticket> -j <join>` directly.
//!
//! Two rules are copied on purpose, because they are what keeps a working account
//! from being logged out:
//!
//! 1. **A suspicious auth answer never expires a cookie by itself.** A 401 from
//!    the ticket endpoint is a hint; the identity endpoint decides.
//! 2. **No blind retry of a POST.** The CSRF challenge is retried exactly once,
//!    with a fresh token; a timeout, a 429 or a 5xx stops there.
//!
//! Not ported yet: storing a cookie that Roblox rotates during the exchange, and
//! the retry ladder for a rejected ticket. Both are visible in the Python build.

use std::path::{Path, PathBuf};
use std::sync::{Arc, Mutex};
use std::time::Duration;

use crate::rng;

// ---------------------------------------------------------------- validation

/// Tickets go into a `roblox-player:` string, where `+` is the delimiter and
/// whitespace ends the value.
pub fn validate_ticket(ticket: &str) -> Result<String, String> {
    let ticket = ticket.trim();
    let bad = ticket.is_empty()
        || ticket.len() > 4096
        || ticket
            .chars()
            .any(|c| c.is_whitespace() || c.is_control() || c == '+');
    if bad {
        return Err("Invalid authentication ticket.".into());
    }
    Ok(ticket.to_string())
}

pub fn validate_job_id(job: &str) -> Result<String, String> {
    let job = job.trim();
    if job.is_empty() {
        return Ok(String::new());
    }
    let ok = job.len() <= 128
        && job
            .chars()
            .all(|c| c.is_ascii_alphanumeric() || c == '_' || c == '-');
    if !ok {
        return Err(
            "Job ID may contain only letters/numbers, '_' or '-' (maximum 128 characters).".into(),
        );
    }
    Ok(job.to_string())
}

pub fn validate_tracker(tracker: &str) -> Result<String, String> {
    let tracker = tracker.trim();
    if tracker.is_empty() {
        return Ok(String::new());
    }
    let ok = tracker.len() <= 64
        && tracker
            .chars()
            .all(|c| c.is_ascii_alphanumeric() || c == '_' || c == '-');
    if !ok {
        return Err("The browser tracker ID contains invalid characters.".into());
    }
    Ok(tracker.to_string())
}

/// A place ID, or a roblox.com link that contains one. Empty input is `None`;
/// input that is neither is an error, so a typo never launches the home page.
pub fn parse_place(value: &str) -> Result<Option<u64>, String> {
    let text = value.trim();
    if text.is_empty() {
        return Ok(None);
    }
    if text.chars().all(|c| c.is_ascii_digit()) {
        let id: u64 = text
            .parse()
            .map_err(|_| "Place ID must be a positive 64-bit integer.".to_string())?;
        if id == 0 {
            return Err("Place ID must be a positive 64-bit integer.".into());
        }
        return Ok(Some(id));
    }
    let (scheme, rest) = text
        .split_once("://")
        .map(|(scheme, rest)| (scheme.to_ascii_lowercase(), rest))
        .unwrap_or_else(|| ("https".to_string(), text));
    if scheme != "http" && scheme != "https" {
        return Err("The game link must belong to roblox.com.".into());
    }
    let (authority, tail) = rest.split_once('/').unwrap_or((rest, ""));
    let host = authority
        .split('@')
        .next_back()
        .unwrap_or("")
        .split(':')
        .next()
        .unwrap_or("")
        .to_ascii_lowercase();
    if !(host == "roblox.com" || host.ends_with(".roblox.com")) {
        return Err("The game link must belong to roblox.com.".into());
    }
    let (path, query) = tail.split_once('?').unwrap_or((tail, ""));
    for pair in query.split('&') {
        if let Some((key, value)) = pair.split_once('=') {
            if (key == "placeId" || key == "place_id") && !value.is_empty() {
                if value.chars().all(|c| c.is_ascii_digit()) {
                    if let Ok(id) = value.parse::<u64>() {
                        if id > 0 {
                            return Ok(Some(id));
                        }
                    }
                }
            }
        }
    }
    let parts: Vec<&str> = path.split('/').filter(|part| !part.is_empty()).collect();
    for (index, part) in parts.iter().enumerate() {
        if part.eq_ignore_ascii_case("games") {
            if let Some(next) = parts.get(index + 1) {
                if next.chars().all(|c| c.is_ascii_digit()) {
                    if let Ok(id) = next.parse::<u64>() {
                        if id > 0 {
                            return Ok(Some(id));
                        }
                    }
                }
            }
        }
    }
    Err("Place ID not found. Example: 12345 or https://www.roblox.com/games/12345/...".into())
}

#[derive(Debug, Clone, Default)]
pub struct Target {
    pub place_id: Option<u64>,
    pub job_id: String,
    pub launch_data: String,
    pub tracker: String,
}

impl Target {
    pub fn new(
        place: &str,
        job: &str,
        data: &str,
        tracker: &str,
    ) -> Result<Target, String> {
        let place_id = parse_place(place)?;
        if place_id.is_none() {
            return Err("Enter a place ID or a Roblox game URL.".into());
        }
        let job_id = validate_job_id(job)?;
        let launch_data = data.trim().to_string();
        if launch_data.len() > 2048 || launch_data.chars().any(|c| c.is_control()) {
            return Err("Launch data is too long or contains control characters.".into());
        }
        let tracker = validate_tracker(tracker)?;
        Ok(Target {
            place_id,
            job_id,
            launch_data,
            tracker: if tracker.is_empty() {
                generate_tracker_id()
            } else {
                tracker
            },
        })
    }
}

pub fn generate_tracker_id() -> String {
    format!(
        "{:06}{:06}",
        rng::below(75_000) + 100_000,
        rng::below(800_000) + 100_000
    )
}

// ----------------------------------------------------------------- encoding

/// `urllib.parse.quote(value, safe="")`: unreserved characters only.
pub fn percent_encode(value: &str) -> String {
    let mut out = String::with_capacity(value.len());
    for byte in value.bytes() {
        let keep = byte.is_ascii_alphanumeric() || matches!(byte, b'-' | b'_' | b'.' | b'~');
        if keep {
            out.push(byte as char);
        } else {
            out.push_str(&format!("%{byte:02X}"));
        }
    }
    out
}

/// `urllib.parse.urlencode`, which is `quote_plus`: a space becomes `+`.
pub fn form_encode(value: &str) -> String {
    let mut out = String::with_capacity(value.len());
    for byte in value.bytes() {
        match byte {
            b' ' => out.push('+'),
            _ if byte.is_ascii_alphanumeric() || matches!(byte, b'-' | b'_' | b'.' | b'~') => {
                out.push(byte as char);
            }
            _ => out.push_str(&format!("%{byte:02X}")),
        }
    }
    out
}

pub fn place_launcher_url(target: &Target) -> String {
    let place = match target.place_id {
        Some(place) => place,
        None => return String::new(),
    };
    let mut params: Vec<(String, String)> = vec![
        (
            "request".into(),
            if target.job_id.is_empty() {
                "RequestGame".into()
            } else {
                "RequestGameJob".into()
            },
        ),
        ("browserTrackerId".into(), target.tracker.clone()),
        ("placeId".into(), place.to_string()),
    ];
    if !target.job_id.is_empty() {
        params.push(("gameId".into(), target.job_id.clone()));
    }
    params.push(("isPlayTogetherGame".into(), "false".into()));
    if !target.launch_data.is_empty() {
        params.push(("launchData".into(), target.launch_data.clone()));
    }
    let query: Vec<String> = params
        .iter()
        .map(|(key, value)| format!("{}={}", form_encode(key), form_encode(value)))
        .collect();
    format!(
        "https://www.roblox.com/Game/PlaceLauncher.ashx?{}",
        query.join("&")
    )
}

pub fn protocol_url(ticket: &str, target: &Target, launch_ms: u64) -> Result<String, String> {
    let ticket = validate_ticket(ticket)?;
    if target.place_id.is_none() {
        return Ok(format!(
            "roblox-player:1+launchmode:app+gameinfo:{ticket}+launchtime:{launch_ms}\
             +browsertrackerid:{}",
            target.tracker
        ));
    }
    let join = percent_encode(&place_launcher_url(target));
    Ok(format!(
        "roblox-player:1+launchmode:play+gameinfo:{ticket}+launchtime:{launch_ms}\
         +placelauncherurl:{join}+browsertrackerid:{}\
         +robloxLocale:en_us+gameLocale:en_us+channel:+LaunchExp:InApp",
        target.tracker
    ))
}

/// `["--app", "-t", ticket, "-j", join]`, the argv the Windows client expects.
pub fn direct_args(ticket: &str, target: &Target) -> Result<Vec<String>, String> {
    let ticket = validate_ticket(ticket)?;
    let mut args = vec!["--app".to_string(), "-t".to_string(), ticket];
    let join = place_launcher_url(target);
    if !join.is_empty() {
        args.push("-j".to_string());
        args.push(join);
    }
    Ok(args)
}

pub fn now_millis() -> u64 {
    std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .map(|elapsed| elapsed.as_millis() as u64)
        .unwrap_or(0)
}

// ------------------------------------------------------------------- tickets

#[derive(Debug, Clone)]
pub struct TicketFailure {
    pub message: String,
    /// True only when Roblox itself looks like it rejected the credential. The
    /// caller must confirm it against the identity endpoint before touching an
    /// account's status.
    pub auth_rejected: bool,
    pub status: u16,
}

pub trait TicketSource: Send + Sync {
    fn ticket(&self, cookie: &str) -> Result<String, TicketFailure>;
}

pub struct HttpTickets {
    assertion_url: String,
    ticket_url: String,
    referer: String,
    user_agent: String,
    timeout: Duration,
}

impl Default for HttpTickets {
    fn default() -> Self {
        HttpTickets {
            assertion_url: "https://auth.roblox.com/v1/client-assertion".into(),
            ticket_url: "https://auth.roblox.com/v1/authentication-ticket".into(),
            referer: "https://www.roblox.com/".into(),
            user_agent: format!(
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 \
                 (KHTML, like Gecko) Chrome/131.0 Safari/537.36 RAM/{}",
                crate::app::APP_VERSION
            ),
            timeout: Duration::from_secs(20),
        }
    }
}

impl HttpTickets {
    fn cookie_header(cookie: &str) -> String {
        format!(".ROBLOSECURITY={cookie}")
    }

    /// Best effort, like the Python build: if this fails the ticket request goes
    /// out with `{}`, which is what roblox.com itself does.
    fn assertion(&self, cookie: &str) -> Option<String> {
        let response = ureq::get(&self.assertion_url)
            .set("Cookie", &Self::cookie_header(cookie))
            .set("Referer", &self.referer)
            .set("Accept", "application/json")
            .set("User-Agent", &self.user_agent)
            .timeout(self.timeout)
            .call();
        let body = match response {
            Ok(response) if response.status() == 200 => response.into_string().ok()?,
            _ => return None,
        };
        let value: serde_json::Value = serde_json::from_str(&body).ok()?;
        let assertion = value.get("clientAssertion")?.as_str()?.trim().to_string();
        if assertion.is_empty()
            || assertion.len() > 16_384
            || assertion.chars().any(|c| c.is_control())
        {
            return None;
        }
        Some(assertion)
    }
}

struct TicketResponse {
    status: u16,
    ticket: String,
}

impl HttpTickets {
    fn post_ticket(&self, cookie: &str, body: &str, csrf: &str) -> Result<TicketResponse, String> {
        let mut request = ureq::post(&self.ticket_url)
            .set("Cookie", &Self::cookie_header(cookie))
            .set("Referer", &self.referer)
            .set("RBXAuthenticationNegotiation", "1")
            .set("Content-Type", "application/json")
            .set("Accept", "application/json")
            .set("User-Agent", &self.user_agent)
            .timeout(self.timeout);
        if !csrf.is_empty() {
            request = request.set("X-CSRF-TOKEN", csrf);
        }
        match request.send_string(body) {
            Ok(response) => Ok(TicketResponse {
                status: response.status(),
                ticket: response
                    .header("rbx-authentication-ticket")
                    .unwrap_or("")
                    .trim()
                    .to_string(),
            }),
            Err(ureq::Error::Status(code, response)) => {
                let fresh = response.header("x-csrf-token").unwrap_or("").trim().to_string();
                let challenge = response
                    .header("rblx-challenge-type")
                    .unwrap_or("")
                    .trim()
                    .to_string();
                let ticket = response
                    .header("rbx-authentication-ticket")
                    .unwrap_or("")
                    .trim()
                    .to_string();
                if code == 403 && challenge.is_empty() && !fresh.is_empty() && fresh != csrf {
                    // Exactly one retry, with the token Roblox just handed out.
                    return self
                        .post_ticket(cookie, body, &fresh)
                        .map_err(|error| format!("{error} (after a CSRF challenge)"));
                }
                Ok(TicketResponse { status: code, ticket })
            }
            Err(ureq::Error::Transport(transport)) => {
                Err(format!("Could not reach Roblox: {transport}"))
            }
        }
    }
}

impl TicketSource for HttpTickets {
    fn ticket(&self, cookie: &str) -> Result<String, TicketFailure> {
        let body = match self.assertion(cookie) {
            Some(assertion) => serde_json::json!({ "clientAssertion": assertion }).to_string(),
            None => "{}".to_string(),
        };
        let response = match self.post_ticket(cookie, &body, "") {
            Ok(response) => response,
            Err(message) => {
                return Err(TicketFailure {
                    message,
                    auth_rejected: false,
                    status: 0,
                })
            }
        };
        let auth_rejected = response.status == 401 || response.status == 403;
        if (200..300).contains(&response.status) && !response.ticket.is_empty() {
            return match validate_ticket(&response.ticket) {
                Ok(ticket) => Ok(ticket),
                Err(message) => Err(TicketFailure {
                    message,
                    auth_rejected: false,
                    status: response.status,
                }),
            };
        }
        let message = if (200..300).contains(&response.status) {
            format!(
                "HTTP {}: Roblox response is missing rbx-authentication-ticket.",
                response.status
            )
        } else {
            format!("HTTP {}: Roblox rejected the ticket request.", response.status)
        };
        Err(TicketFailure {
            message,
            auth_rejected,
            status: response.status,
        })
    }
}

// -------------------------------------------------------------- exe + start

pub fn normalize_exe(custom: &str) -> Option<PathBuf> {
    let text = custom.trim().trim_matches('"');
    if text.is_empty() {
        return None;
    }
    let path = PathBuf::from(text);
    if path.is_file()
        && path
            .file_name()
            .map(|name| name.to_string_lossy().eq_ignore_ascii_case("RobloxPlayerBeta.exe"))
            .unwrap_or(false)
    {
        return Some(path);
    }
    if path.is_dir() {
        let direct = path.join("RobloxPlayerBeta.exe");
        if direct.is_file() {
            return Some(direct);
        }
        let mut best: Option<(std::time::SystemTime, PathBuf)> = None;
        for root in [path.clone(), path.join("Versions")] {
            let entries = match std::fs::read_dir(&root) {
                Ok(entries) => entries,
                Err(_) => continue,
            };
            for entry in entries.flatten() {
                let candidate = entry.path().join("RobloxPlayerBeta.exe");
                if !candidate.is_file() {
                    continue;
                }
                let stamp = entry
                    .metadata()
                    .and_then(|meta| meta.modified())
                    .unwrap_or(std::time::UNIX_EPOCH);
                if best.as_ref().map(|(best, _)| stamp > *best).unwrap_or(true) {
                    best = Some((stamp, candidate));
                }
            }
        }
        return best.map(|(_, path)| path);
    }
    None
}

pub trait ExeFinder: Send + Sync {
    fn find(&self, custom: &str) -> Result<PathBuf, String>;
}

/// Settings path first, then the newest install under `%LOCALAPPDATA%\Roblox`.
/// The registry lookup the Python build also tries is not ported: this finds the
/// same file through the version folders, and the setting overrides it anyway.
pub struct WindowsExeFinder;

impl ExeFinder for WindowsExeFinder {
    fn find(&self, custom: &str) -> Result<PathBuf, String> {
        if let Some(path) = normalize_exe(custom) {
            return Ok(path);
        }
        let base = std::env::var("LOCALAPPDATA").unwrap_or_default();
        if !base.trim().is_empty() {
            if let Some(path) = normalize_exe(&PathBuf::from(base).join("Roblox").display().to_string())
            {
                return Ok(path);
            }
        }
        Err("RobloxPlayerBeta.exe was not found. Select its path in Settings.".into())
    }
}

pub trait Starter: Send + Sync {
    /// `0` means "handed to the shell", so the pid is unknown.
    fn protocol(&self, url: &str) -> Result<u32, String>;
    fn direct(&self, exe: &Path, args: &[String]) -> Result<u32, String>;
}

pub struct WindowsStarter;

impl Starter for WindowsStarter {
    fn protocol(&self, url: &str) -> Result<u32, String> {
        #[cfg(windows)]
        {
            shell_open(url)
        }
        #[cfg(not(windows))]
        {
            let _ = url;
            Err("Protocol launch is supported only on Windows.".into())
        }
    }

    fn direct(&self, exe: &Path, args: &[String]) -> Result<u32, String> {
        #[cfg(windows)]
        {
            use std::os::windows::process::CommandExt;
            const CREATE_NO_WINDOW: u32 = 0x0800_0000;
            let mut command = std::process::Command::new(exe);
            command
                .args(args)
                .stdin(std::process::Stdio::null())
                .stdout(std::process::Stdio::null())
                .stderr(std::process::Stdio::null())
                .creation_flags(CREATE_NO_WINDOW);
            if let Some(folder) = exe.parent() {
                command.current_dir(folder);
            }
            return command
                .spawn()
                .map(|child| child.id())
                .map_err(|error| format!("Could not start Roblox: {error}"));
        }
        #[cfg(not(windows))]
        {
            let _ = (exe, args);
            Err("Starting Roblox directly is supported only on Windows.".into())
        }
    }
}

#[cfg(windows)]
fn shell_open(url: &str) -> Result<u32, String> {
    use std::ffi::c_void;

    #[link(name = "shell32")]
    extern "system" {
        fn ShellExecuteW(
            window: *mut c_void,
            operation: *const u16,
            file: *const u16,
            parameters: *const u16,
            directory: *const u16,
            show: i32,
        ) -> *mut c_void;
    }

    fn wide(text: &str) -> Vec<u16> {
        text.encode_utf16().chain(std::iter::once(0)).collect()
    }

    let operation = wide("open");
    let file = wide(url);
    // SW_SHOWNORMAL = 1; a return value above 32 means success.
    let result = unsafe {
        ShellExecuteW(
            std::ptr::null_mut(),
            operation.as_ptr(),
            file.as_ptr(),
            std::ptr::null(),
            std::ptr::null(),
            1,
        )
    };
    let code = result as isize;
    if code <= 32 {
        return Err(format!(
            "Could not open the roblox-player protocol (shell error {code})."
        ));
    }
    Ok(0)
}

// --------------------------------------------------- multi-instance + 773 fix

/// Holds `ROBLOX_singletonMutex` so a second client can start.
pub struct MultiInstanceGuard {
    handle: Mutex<Option<isize>>,
    error: Mutex<String>,
}

impl Default for MultiInstanceGuard {
    fn default() -> Self {
        MultiInstanceGuard {
            handle: Mutex::new(None),
            error: Mutex::new(String::new()),
        }
    }
}

impl MultiInstanceGuard {
    pub fn ensure(&self) -> Result<(), String> {
        let mut handle = self.handle.lock().unwrap();
        if handle.is_some() {
            return Ok(());
        }
        #[cfg(windows)]
        {
            match create_singleton_mutex() {
                Ok(value) => {
                    *handle = Some(value);
                    Ok(())
                }
                Err(message) => {
                    *self.error.lock().unwrap() = message.clone();
                    Err(message)
                }
            }
        }
        #[cfg(not(windows))]
        {
            Err("Multi-instance is supported only on Windows.".into())
        }
    }

    pub fn active(&self) -> bool {
        self.handle.lock().map(|value| value.is_some()).unwrap_or(false)
    }
}

#[cfg(windows)]
fn create_singleton_mutex() -> Result<isize, String> {
    use std::ffi::c_void;

    #[link(name = "kernel32")]
    extern "system" {
        fn CreateMutexW(
            attributes: *mut c_void,
            initial_owner: i32,
            name: *const u16,
        ) -> *mut c_void;
        fn GetLastError() -> u32;
    }

    let name: Vec<u16> = "ROBLOX_singletonMutex"
        .encode_utf16()
        .chain(std::iter::once(0))
        .collect();
    let handle = unsafe { CreateMutexW(std::ptr::null_mut(), 0, name.as_ptr()) };
    if handle.is_null() {
        let code = unsafe { GetLastError() };
        return Err(format!(
            "Could not hold ROBLOX_singletonMutex (Windows error {code}). Close Roblox and \
             Roblox Tray, then retry."
        ));
    }
    // ERROR_ALREADY_EXISTS is fine: holding a handle is the whole trick.
    Ok(handle as isize)
}

/// The 773 fix: keep `RobloxCookies.dat` open with share mode 0 so a second
/// client cannot rewrite it. The file is never modified.
pub struct CookieLock {
    handle: Mutex<Option<isize>>,
    error: Mutex<String>,
}

impl Default for CookieLock {
    fn default() -> Self {
        CookieLock {
            handle: Mutex::new(None),
            error: Mutex::new(String::new()),
        }
    }
}

impl CookieLock {
    pub fn ensure(&self) -> Result<(), String> {
        let mut handle = self.handle.lock().unwrap();
        if handle.is_some() {
            return Ok(());
        }
        let base = std::env::var("LOCALAPPDATA").unwrap_or_default();
        if base.trim().is_empty() {
            return Err("LOCALAPPDATA is not set, so RobloxCookies.dat cannot be locked.".into());
        }
        let path = PathBuf::from(base)
            .join("Roblox")
            .join("LocalStorage")
            .join("RobloxCookies.dat");
        if !path.is_file() {
            return Err(
                "RobloxCookies.dat does not exist; the 773 fix was not applied.".into(),
            );
        }
        #[cfg(windows)]
        {
            match open_exclusive(&path) {
                Ok(value) => {
                    *handle = Some(value);
                    Ok(())
                }
                Err(message) => {
                    *self.error.lock().unwrap() = message.clone();
                    Err(message)
                }
            }
        }
        #[cfg(not(windows))]
        {
            let _ = path;
            Err("The 773 fix is supported only on Windows.".into())
        }
    }

    pub fn active(&self) -> bool {
        self.handle.lock().map(|value| value.is_some()).unwrap_or(false)
    }
}

#[cfg(windows)]
fn open_exclusive(path: &Path) -> Result<isize, String> {
    use std::ffi::c_void;

    #[link(name = "kernel32")]
    extern "system" {
        fn CreateFileW(
            path: *const u16,
            access: u32,
            share: u32,
            security: *mut c_void,
            disposition: u32,
            flags: u32,
            template: *mut c_void,
        ) -> *mut c_void;
        fn GetLastError() -> u32;
    }

    let wide: Vec<u16> = path
        .display()
        .to_string()
        .encode_utf16()
        .chain(std::iter::once(0))
        .collect();
    // GENERIC_READ | GENERIC_WRITE, share mode 0, OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL
    let handle = unsafe {
        CreateFileW(
            wide.as_ptr(),
            0x8000_0000 | 0x4000_0000,
            0,
            std::ptr::null_mut(),
            3,
            0x80,
            std::ptr::null_mut(),
        )
    };
    let invalid = handle as isize == -1 || handle.is_null();
    if invalid {
        let code = unsafe { GetLastError() };
        return Err(format!(
            "Could not lock RobloxCookies.dat (Windows error {code})."
        ));
    }
    Ok(handle as isize)
}

// ------------------------------------------------------------------- launcher

#[derive(Debug, Clone)]
pub struct LaunchSettings {
    pub mode: String,
    pub custom_exe: String,
    pub multi_instance: bool,
    pub apply_773_fix: bool,
}

impl Default for LaunchSettings {
    fn default() -> Self {
        LaunchSettings {
            mode: "auto".into(),
            custom_exe: String::new(),
            multi_instance: true,
            apply_773_fix: true,
        }
    }
}

#[derive(Debug, Clone)]
pub struct LaunchOutcome {
    pub method: &'static str,
    pub pid: u32,
    pub detail: String,
}

pub struct Launcher {
    tickets: Arc<dyn TicketSource>,
    starter: Arc<dyn Starter>,
    exe: Arc<dyn ExeFinder>,
    multi: MultiInstanceGuard,
    cookies: CookieLock,
}

impl Launcher {
    pub fn new(
        tickets: Arc<dyn TicketSource>,
        starter: Arc<dyn Starter>,
        exe: Arc<dyn ExeFinder>,
    ) -> Launcher {
        Launcher {
            tickets,
            starter,
            exe,
            multi: MultiInstanceGuard::default(),
            cookies: CookieLock::default(),
        }
    }

    /// Notes from the guards, for the log: an unavailable optional fix is a
    /// warning, not a reason to refuse the launch.
    pub fn warnings(&self, settings: &LaunchSettings) -> Vec<String> {
        let mut notes = Vec::new();
        if settings.multi_instance && !self.multi.active() {
            notes.push(
                "Multi-instance mutex is not held yet; it is taken with the first launch.".into(),
            );
        }
        if settings.apply_773_fix && !self.cookies.active() {
            notes.push("The 773 cookie lock is not held yet.".into());
        }
        notes
    }

    pub fn launch(
        &self,
        cookie: &str,
        target: &Target,
        settings: &LaunchSettings,
    ) -> Result<LaunchOutcome, String> {
        if settings.multi_instance {
            // Optional: the web bridge launches with multi_required=False, so a
            // failure here is logged by the caller and the launch continues.
            let _ = self.multi.ensure();
        }
        if settings.apply_773_fix {
            let _ = self.cookies.ensure();
        }
        let ticket = self
            .tickets
            .ticket(cookie)
            .map_err(|failure| failure.message)?;
        self.start(&ticket, target, settings)
    }

    fn start(
        &self,
        ticket: &str,
        target: &Target,
        settings: &LaunchSettings,
    ) -> Result<LaunchOutcome, String> {
        if !matches!(settings.mode.as_str(), "auto" | "protocol" | "direct") {
            return Err("Invalid launch mode.".into());
        }
        let mut protocol_error = String::new();
        if settings.mode == "auto" || settings.mode == "protocol" {
            match protocol_url(ticket, target, now_millis()) {
                Ok(url) => match self.starter.protocol(&url) {
                    Ok(_) => {
                        return Ok(LaunchOutcome {
                            method: "protocol",
                            pid: 0,
                            detail: "Command sent through the roblox-player protocol.".into(),
                        })
                    }
                    Err(message) => {
                        if settings.mode == "protocol" {
                            return Err(message);
                        }
                        protocol_error = message;
                    }
                },
                Err(message) => return Err(message),
            }
        }
        let exe = self.exe.find(&settings.custom_exe)?;
        let args = direct_args(ticket, target)?;
        let pid = self.starter.direct(&exe, &args)?;
        let mut detail = "Roblox process started directly.".to_string();
        if !protocol_error.is_empty() {
            detail.push_str(" Fell back from protocol.");
        }
        Ok(LaunchOutcome {
            method: "direct",
            pid,
            detail,
        })
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn target(place: &str) -> Target {
        Target::new(place, "", "", "123456789012").unwrap()
    }

    #[test]
    fn a_place_id_or_a_link_is_read_strictly() {
        assert_eq!(parse_place("12345").unwrap(), Some(12345));
        assert_eq!(
            parse_place("https://www.roblox.com/games/920587237/Adopt-Me").unwrap(),
            Some(920587237)
        );
        assert_eq!(
            parse_place("roblox.com/games/920587237").unwrap(),
            Some(920587237)
        );
        assert_eq!(
            parse_place("https://www.roblox.com/discover?placeId=123").unwrap(),
            Some(123)
        );
        assert_eq!(parse_place("   ").unwrap(), None);
        // Wrong host, no id, and junk must all be errors: never a silent home page.
        assert!(parse_place("https://evil.example/games/123").is_err());
        assert!(parse_place("https://www.roblox.com/discover").is_err());
        assert!(parse_place("0").is_err());
        assert!(parse_place("abc").is_err());
    }

    #[test]
    fn a_ticket_cannot_break_the_protocol_url() {
        assert_eq!(validate_ticket(" abc ").unwrap(), "abc");
        assert!(validate_ticket("").is_err());
        assert!(validate_ticket("a b").is_err());
        assert!(validate_ticket("a+b").is_err());
        assert!(validate_ticket("a\nb").is_err());
        assert!(validate_ticket(&"x".repeat(5000)).is_err());
    }

    #[test]
    fn job_and_tracker_are_restricted() {
        assert_eq!(validate_job_id("abc-DEF_1").unwrap(), "abc-DEF_1");
        assert!(validate_job_id("abc def").is_err());
        assert!(validate_job_id(&"a".repeat(200)).is_err());
        assert_eq!(validate_tracker("144109255445").unwrap(), "144109255445");
        assert!(validate_tracker("bad tracker").is_err());
    }

    #[test]
    fn the_join_url_carries_the_place_the_job_and_the_data() {
        let with_job = Target::new("12345", "job-1", "hello world", "999888777666").unwrap();
        let url = place_launcher_url(&with_job);
        assert!(url.starts_with("https://www.roblox.com/Game/PlaceLauncher.ashx?"));
        assert!(url.contains("request=RequestGameJob"));
        assert!(url.contains("placeId=12345"));
        assert!(url.contains("gameId=job-1"));
        assert!(url.contains("browserTrackerId=999888777666"));
        assert!(url.contains("launchData=hello+world"));
        assert!(url.contains("isPlayTogetherGame=false"));

        let plain = place_launcher_url(&target("12345"));
        assert!(plain.contains("request=RequestGame"));
        assert!(!plain.contains("gameId="));
    }

    #[test]
    fn the_protocol_url_is_one_line_and_escaped() {
        let target = target("12345");
        let url = protocol_url("ticket-1", &target, 1_700_000_000_000).unwrap();
        assert!(url.starts_with("roblox-player:1+launchmode:play+gameinfo:ticket-1"));
        assert!(url.contains("+launchtime:1700000000000"));
        assert!(url.contains("+browsertrackerid:123456789012"));
        assert!(url.contains("+placelauncherurl:https%3A%2F%2Fwww.roblox.com%2FGame"));
        assert!(!url.contains('\n'));
        assert!(!url.contains(' '));
        assert!(url.ends_with("+LaunchExp:InApp"));
    }

    #[test]
    fn the_direct_arguments_are_the_ones_the_client_expects() {
        let target = target("12345");
        let args = direct_args("ticket-1", &target).unwrap();
        assert_eq!(args[0], "--app");
        assert_eq!(args[1], "-t");
        assert_eq!(args[2], "ticket-1");
        assert_eq!(args[3], "-j");
        assert!(args[4].starts_with("https://www.roblox.com/Game/PlaceLauncher.ashx?"));
        assert!(direct_args("bad ticket", &target).is_err());
    }

    #[test]
    fn every_launch_needs_a_place() {
        assert!(Target::new("", "", "", "").is_err());
        assert!(Target::new("12345", "", "", "not a tracker").is_err());
        assert!(Target::new("12345", "", &"x".repeat(3000), "").is_err());
        let ok = Target::new("12345", "", "", "").unwrap();
        assert_eq!(ok.tracker.len(), 12);
    }
}
