//! Launching a Roblox client.
//!
//! The exchange is the documented one: mint an authentication ticket for the
//! stored cookie, then either hand `roblox-player:` to the shell or start
//! `RobloxPlayerBeta.exe --app -t <ticket> -j <join> ...` directly.
//!
//! The exact wire shape was cross-checked against two independent working
//! implementations — this project's own Python build and Roblox MultiHub
//! (GPL-3.0, see `THIRD_PARTY_NOTICES.txt`). Where they disagree, both shapes are
//! tried, in order, and the code says which one produced the ticket.
//!
//! Rules kept on purpose, because they are what stops a working account from
//! being logged out:
//!
//! 1. **A suspicious auth answer never expires a cookie by itself.** A 401 or a
//!    403 from the ticket endpoint is a hint; the identity endpoint decides.
//! 2. **No blind retry of a POST.** The CSRF challenge is retried exactly once
//!    with a fresh token; a timeout, a 429 or a 5xx stops there.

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
            if (key == "placeId" || key == "place_id")
                && !value.is_empty()
                && value.chars().all(|c| c.is_ascii_digit())
            {
                if let Ok(id) = value.parse::<u64>() {
                    if id > 0 {
                        return Ok(Some(id));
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
    pub fn new(place: &str, job: &str, data: &str, tracker: &str) -> Result<Target, String> {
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

/// The argv the Windows client understands, with the tracking id and the launch
/// time the client itself uses.
pub fn direct_args(ticket: &str, target: &Target, launch_ms: u64) -> Result<Vec<String>, String> {
    let ticket = validate_ticket(ticket)?;
    let mut args = vec!["--app".to_string(), "-t".to_string(), ticket];
    let join = place_launcher_url(target);
    if !join.is_empty() {
        args.push("-j".to_string());
        args.push(join);
    }
    if !target.tracker.is_empty() {
        args.push("-b".to_string());
        args.push(target.tracker.clone());
    }
    args.push(format!("--launchtime={launch_ms}"));
    args.push("--rloc".to_string());
    args.push("en_us".to_string());
    args.push("--gloc".to_string());
    args.push("en_us".to_string());
    Ok(args)
}

pub fn now_millis() -> u64 {
    std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .map(|elapsed| elapsed.as_millis() as u64)
        .unwrap_or(0)
}

// ----------------------------------------------------------------- transport

/// One response, reduced to what the ticket exchange needs to know.
#[derive(Debug, Clone, Default)]
pub struct HttpReply {
    pub status: u16,
    pub ticket: String,
    pub csrf: String,
    pub challenge: bool,
    pub body: String,
}

pub trait Transport: Send + Sync {
    fn post(&self, url: &str, headers: &[(String, String)], body: &str) -> Result<HttpReply, String>;
    fn get(&self, url: &str, headers: &[(String, String)]) -> Result<HttpReply, String>;
}

pub struct UreqTransport {
    user_agent: String,
    timeout: Duration,
}

impl Default for UreqTransport {
    fn default() -> Self {
        UreqTransport {
            user_agent: format!(
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 \
                 (KHTML, like Gecko) Chrome/131.0 Safari/537.36 RAM/{}",
                crate::app::APP_VERSION
            ),
            timeout: Duration::from_secs(20),
        }
    }
}

fn reply_from(status: u16, response: ureq::Response) -> HttpReply {
    let ticket = response
        .header("rbx-authentication-ticket")
        .unwrap_or("")
        .trim()
        .to_string();
    let csrf = response
        .header("x-csrf-token")
        .unwrap_or("")
        .trim()
        .to_string();
    let challenge = !response
        .header("rblx-challenge-type")
        .unwrap_or("")
        .trim()
        .is_empty();
    let body = response.into_string().unwrap_or_default();
    HttpReply {
        status,
        ticket,
        csrf,
        challenge,
        body,
    }
}

impl Transport for UreqTransport {
    fn post(&self, url: &str, headers: &[(String, String)], body: &str) -> Result<HttpReply, String> {
        let mut request = ureq::post(url)
            .set("User-Agent", &self.user_agent)
            .timeout(self.timeout);
        for (key, value) in headers {
            request = request.set(key, value);
        }
        match request.send_string(body) {
            Ok(response) => Ok(reply_from(response.status(), response)),
            Err(ureq::Error::Status(code, response)) => Ok(reply_from(code, response)),
            Err(ureq::Error::Transport(transport)) => {
                Err(format!("Could not reach Roblox: {transport}"))
            }
        }
    }

    fn get(&self, url: &str, headers: &[(String, String)]) -> Result<HttpReply, String> {
        let mut request = ureq::get(url)
            .set("User-Agent", &self.user_agent)
            .timeout(self.timeout);
        for (key, value) in headers {
            request = request.set(key, value);
        }
        match request.call() {
            Ok(response) => Ok(reply_from(response.status(), response)),
            Err(ureq::Error::Status(code, response)) => Ok(reply_from(code, response)),
            Err(ureq::Error::Transport(transport)) => {
                Err(format!("Could not reach Roblox: {transport}"))
            }
        }
    }
}

// ------------------------------------------------------------------- tickets

#[derive(Debug, Clone)]
pub struct TicketFailure {
    pub message: String,
    /// True only when Roblox itself looks like it rejected the credential. The
    /// caller must confirm it against the identity endpoint before touching an
    /// account's status.
    pub auth_rejected: bool,
    /// A 403 that says "blocked", not "expired": the user has to unlock the
    /// account on roblox.com, a new cookie will not help.
    pub locked: bool,
    pub status: u16,
}

impl TicketFailure {
    fn from(reply: &HttpReply, message: String) -> TicketFailure {
        TicketFailure {
            message,
            auth_rejected: reply.status == 401 || reply.status == 403,
            locked: reply.status == 403,
            status: reply.status,
        }
    }
}

pub trait TicketSource: Send + Sync {
    fn ticket(&self, cookie: &str) -> Result<String, TicketFailure>;
}

pub struct HttpTickets {
    transport: Arc<dyn Transport>,
    ticket_url: String,
    assertion_url: String,
    /// A game page, not the root: this is the shape the ticket endpoint expects.
    referer: String,
}

impl Default for HttpTickets {
    fn default() -> Self {
        HttpTickets::new()
    }
}

impl HttpTickets {
    pub fn new() -> Self {
        HttpTickets::with_transport(Arc::new(UreqTransport::default()))
    }

    pub fn with_transport(transport: Arc<dyn Transport>) -> Self {
        HttpTickets {
            transport,
            ticket_url: "https://auth.roblox.com/v1/authentication-ticket/".into(),
            assertion_url: "https://auth.roblox.com/v1/client-assertion".into(),
            referer: "https://www.roblox.com/games/4924922222/Brookhaven-RP".into(),
        }
    }

    fn cookie_header(cookie: &str) -> (String, String) {
        ("Cookie".to_string(), format!(".ROBLOSECURITY={cookie}"))
    }

    /// One POST, retried exactly once when Roblox answers 403 with a fresh CSRF
    /// token and no challenge. Everything else is returned as it came back.
    fn post_with_csrf(
        &self,
        headers: &[(String, String)],
        body: &str,
    ) -> Result<HttpReply, String> {
        let first = self.transport.post(&self.ticket_url, headers, body)?;
        if first.status != 403 || first.challenge || first.csrf.is_empty() {
            return Ok(first);
        }
        let mut retry: Vec<(String, String)> = headers.to_vec();
        retry.push(("X-CSRF-TOKEN".to_string(), first.csrf.clone()));
        self.transport.post(&self.ticket_url, &retry, body)
    }

    fn simple_shape(&self, cookie: &str) -> Result<String, TicketFailure> {
        let headers = vec![
            Self::cookie_header(cookie),
            ("Referer".to_string(), self.referer.clone()),
            ("Accept".to_string(), "application/json".to_string()),
        ];
        let reply = self
            .post_with_csrf(&headers, "")
            .map_err(|message| TicketFailure {
                message,
                auth_rejected: false,
                locked: false,
                status: 0,
            })?;
        classify(&reply)
    }

    /// The shape the Python build uses: a client assertion when one can be had,
    /// then the same POST with negotiation enabled.
    fn assertion_shape(&self, cookie: &str) -> Result<String, TicketFailure> {
        let get_headers = vec![
            Self::cookie_header(cookie),
            ("Referer".to_string(), "https://www.roblox.com/".to_string()),
            ("Accept".to_string(), "application/json".to_string()),
        ];
        let assertion = self
            .transport
            .get(&self.assertion_url, &get_headers)
            .ok()
            .filter(|reply| reply.status == 200)
            .and_then(|reply| {
                let value: serde_json::Value = serde_json::from_str(&reply.body).ok()?;
                let text = value.get("clientAssertion")?.as_str()?.trim().to_string();
                if text.is_empty() || text.len() > 16_384 || text.chars().any(|c| c.is_control()) {
                    return None;
                }
                Some(text)
            });
        let body = match &assertion {
            Some(assertion) => serde_json::json!({ "clientAssertion": assertion }).to_string(),
            None => "{}".to_string(),
        };
        let headers = vec![
            Self::cookie_header(cookie),
            ("Referer".to_string(), "https://www.roblox.com/".to_string()),
            ("RBXAuthenticationNegotiation".to_string(), "1".to_string()),
            ("Content-Type".to_string(), "application/json".to_string()),
        ];
        let reply = self
            .post_with_csrf(&headers, &body)
            .map_err(|message| TicketFailure {
                message,
                auth_rejected: false,
                locked: false,
                status: 0,
            })?;
        classify(&reply)
    }
}

fn classify(reply: &HttpReply) -> Result<String, TicketFailure> {
    if (200..300).contains(&reply.status) && !reply.ticket.is_empty() {
        return validate_ticket(&reply.ticket)
            .map_err(|message| TicketFailure::from(reply, message));
    }
    let message = if (200..300).contains(&reply.status) {
        format!(
            "HTTP {}: Roblox response is missing rbx-authentication-ticket.",
            reply.status
        )
    } else if reply.status == 403 {
        "HTTP 403: this account looks locked or blocked. Unlock it on roblox.com; a new cookie will not help.".to_string()
    } else if reply.status == 401 {
        "HTTP 401: Roblox rejected this cookie.".to_string()
    } else if reply.status == 429 {
        "HTTP 429: rate limited by Roblox. Wait a minute and try again.".to_string()
    } else {
        format!("HTTP {}: Roblox rejected the ticket request.", reply.status)
    };
    Err(TicketFailure::from(reply, message))
}

impl TicketSource for HttpTickets {
    fn ticket(&self, cookie: &str) -> Result<String, TicketFailure> {
        // Order: the simplest shape first. If Roblox answers "no" with an auth
        // status, the richer shape gets one chance; a locked or rate-limited
        // answer is final, because retrying cannot fix either.
        match self.simple_shape(cookie) {
            Ok(ticket) => Ok(ticket),
            Err(first) if first.auth_rejected && !first.locked => match self.assertion_shape(cookie) {
                Ok(ticket) => Ok(ticket),
                Err(second) => Err(if second.status == 0 { first } else { second }),
            },
            Err(failure) => Err(failure),
        }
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
        return newest_version_exe(&path.join("Versions")).or_else(|| newest_version_exe(&path));
    }
    None
}

fn newest_version_exe(root: &Path) -> Option<PathBuf> {
    let mut best: Option<(std::time::SystemTime, PathBuf)> = None;
    for entry in std::fs::read_dir(root).ok()?.flatten() {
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
    best.map(|(_, path)| path)
}

/// Pull the executable out of a protocol handler command line, quoted or not.
pub fn exe_from_command(command: &str) -> Option<PathBuf> {
    let text = command.trim();
    let path = if let Some(rest) = text.strip_prefix('"') {
        let end = rest.find('"')?;
        rest[..end].to_string()
    } else {
        text.split_whitespace().next()?.to_string()
    };
    let path = PathBuf::from(path);
    if path.is_file() {
        Some(path)
    } else {
        None
    }
}

pub trait RegistryProbe: Send + Sync {
    /// The command a machine uses to open `roblox-player:` links.
    fn protocol_command(&self) -> Option<String>;
}

pub struct WindowsRegistry;

impl RegistryProbe for WindowsRegistry {
    fn protocol_command(&self) -> Option<String> {
        #[cfg(windows)]
        {
            use std::process::Command;
            for key in [
                r"HKCU\Software\Classes\roblox-player\shell\open\command",
                r"HKCR\roblox-player\shell\open\command",
            ] {
                let output = Command::new("reg")
                    .args(["query", key, "/ve"])
                    .output()
                    .ok()?;
                if !output.status.success() {
                    continue;
                }
                let text = String::from_utf8_lossy(&output.stdout).to_string();
                if let Some(line) = text.lines().find(|line| line.contains("REG_SZ")) {
                    if let Some((_, value)) = line.split_once("REG_SZ") {
                        return Some(value.trim().to_string());
                    }
                }
            }
            None
        }
        #[cfg(not(windows))]
        {
            None
        }
    }
}

pub trait ExeFinder: Send + Sync {
    fn find(&self, custom: &str) -> Result<PathBuf, String>;
}

/// Setting first, then the protocol handler, then every place Roblox installs.
pub struct WindowsExeFinder {
    registry: Arc<dyn RegistryProbe>,
}

impl Default for WindowsExeFinder {
    fn default() -> Self {
        WindowsExeFinder {
            registry: Arc::new(WindowsRegistry),
        }
    }
}

impl WindowsExeFinder {
    pub fn with_registry(registry: Arc<dyn RegistryProbe>) -> Self {
        WindowsExeFinder { registry }
    }
}

impl ExeFinder for WindowsExeFinder {
    fn find(&self, custom: &str) -> Result<PathBuf, String> {
        if let Some(path) = normalize_exe(custom) {
            return Ok(path);
        }
        if let Some(command) = self.registry.protocol_command() {
            if let Some(handler) = exe_from_command(&command) {
                if let Some(folder) = handler.parent() {
                    if let Some(beta) = normalize_exe(&folder.display().to_string()) {
                        return Ok(beta);
                    }
                }
            }
        }
        let mut roots: Vec<PathBuf> = Vec::new();
        for key in ["LOCALAPPDATA", "PROGRAMFILES", "PROGRAMFILES(X86)"] {
            if let Ok(base) = std::env::var(key) {
                if !base.trim().is_empty() {
                    roots.push(PathBuf::from(base).join("Roblox").join("Versions"));
                }
            }
        }
        for root in roots {
            if let Some(path) = newest_version_exe(&root) {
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
            command
                .spawn()
                .map(|child| child.id())
                .map_err(|error| format!("Could not start Roblox: {error}"))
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

/// Holds both of the client's single-instance objects: the named event and the
/// named mutex, with the mutex actually acquired. Creating the event alone, or
/// holding an unowned mutex handle, is not enough to start a second client.
#[derive(Default)]
pub struct MultiInstanceGuard {
    handles: Mutex<Option<SingletonHandles>>,
    error: Mutex<String>,
}

impl MultiInstanceGuard {
    pub fn ensure(&self) -> Result<(), String> {
        let mut handles = self.handles.lock().unwrap();
        if handles.is_some() {
            return Ok(());
        }
        match acquire_singleton() {
            Ok(value) => {
                *handles = Some(value);
                Ok(())
            }
            Err(message) => {
                *self.error.lock().unwrap() = message.clone();
                Err(message)
            }
        }
    }

    pub fn active(&self) -> bool {
        self.handles
            .lock()
            .map(|value| value.is_some())
            .unwrap_or(false)
    }

    pub fn last_error(&self) -> String {
        self.error.lock().map(|value| value.clone()).unwrap_or_default()
    }
}

#[cfg(windows)]
pub struct SingletonHandles {
    event: isize,
    mutex: isize,
    owned: bool,
}

#[cfg(not(windows))]
pub struct SingletonHandles;

#[cfg(windows)]
impl Drop for SingletonHandles {
    fn drop(&mut self) {
        #[link(name = "kernel32")]
        extern "system" {
            fn ReleaseMutex(handle: *mut std::ffi::c_void) -> i32;
            fn CloseHandle(handle: *mut std::ffi::c_void) -> i32;
        }
        if self.owned {
            unsafe {
                ReleaseMutex(self.mutex as *mut std::ffi::c_void);
            }
        }
        unsafe {
            CloseHandle(self.mutex as *mut std::ffi::c_void);
            CloseHandle(self.event as *mut std::ffi::c_void);
        }
    }
}

#[cfg(not(windows))]
fn acquire_singleton() -> Result<SingletonHandles, String> {
    Err("Multi-instance is supported only on Windows.".into())
}

#[cfg(windows)]
fn acquire_singleton() -> Result<SingletonHandles, String> {
    use std::ffi::c_void;

    #[link(name = "kernel32")]
    extern "system" {
        fn CreateEventW(
            attributes: *mut c_void,
            manual_reset: i32,
            initial_state: i32,
            name: *const u16,
        ) -> *mut c_void;
        fn CreateMutexW(attributes: *mut c_void, owner: i32, name: *const u16) -> *mut c_void;
        fn WaitForSingleObject(handle: *mut c_void, millis: u32) -> u32;
        fn GetLastError() -> u32;
        fn CloseHandle(handle: *mut c_void) -> i32;
    }

    fn wide(text: &str) -> Vec<u16> {
        text.encode_utf16().chain(std::iter::once(0)).collect()
    }

    let event_name = wide("ROBLOX_singletonEvent");
    let mutex_name = wide("ROBLOX_singletonMutex");
    let event = unsafe { CreateEventW(std::ptr::null_mut(), 1, 0, event_name.as_ptr()) };
    if event.is_null() {
        let code = unsafe { GetLastError() };
        return Err(format!(
            "Could not create ROBLOX_singletonEvent (Windows error {code})."
        ));
    }
    let mutex = unsafe { CreateMutexW(std::ptr::null_mut(), 0, mutex_name.as_ptr()) };
    if mutex.is_null() {
        let code = unsafe { GetLastError() };
        unsafe {
            CloseHandle(event);
        }
        return Err(format!(
            "Could not create ROBLOX_singletonMutex (Windows error {code})."
        ));
    }
    // The client releases the mutex when it closes; wait a moment for that, then
    // report instead of pretending multi-instance is ready.
    const WAIT_OBJECT_0: u32 = 0;
    const WAIT_ABANDONED: u32 = 0x80;
    let mut owned = false;
    for _ in 0..8 {
        let result = unsafe { WaitForSingleObject(mutex, 400) };
        if result == WAIT_OBJECT_0 || result == WAIT_ABANDONED {
            owned = true;
            break;
        }
    }
    if !owned {
        unsafe {
            CloseHandle(mutex);
            CloseHandle(event);
        }
        return Err(
            "Roblox still holds ROBLOX_singletonMutex. Close Roblox and Roblox Tray, then launch \
             again."
                .into(),
        );
    }
    Ok(SingletonHandles {
        event: event as isize,
        mutex: mutex as isize,
        owned,
    })
}

/// The 773 fix: keep `RobloxCookies.dat` open with share mode 0 so a second
/// client cannot rewrite it. The file is never modified.
#[derive(Default)]
pub struct CookieLock {
    handle: Mutex<Option<isize>>,
    error: Mutex<String>,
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
            return Err("RobloxCookies.dat does not exist; the 773 fix was not applied.".into());
        }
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

    pub fn active(&self) -> bool {
        self.handle
            .lock()
            .map(|value| value.is_some())
            .unwrap_or(false)
    }
}

#[cfg(not(windows))]
fn open_exclusive(_path: &Path) -> Result<isize, String> {
    Err("The 773 fix is supported only on Windows.".into())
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
    if handle as isize == -1 || handle.is_null() {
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
            // Direct first: a `roblox-player:` handler that points at the old
            // bootstrapper closes the other clients, which is the one failure a
            // user notices immediately.
            mode: "direct".into(),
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

    /// Notes worth logging before a launch. None of them stops it.
    pub fn preflight(&self, settings: &LaunchSettings, other_clients: usize) -> Vec<String> {
        let mut notes = Vec::new();
        if settings.multi_instance && !self.multi.active() && other_clients > 0 {
            notes.push(format!(
                "{other_clients} Roblox client(s) are already open and multi-instance is not \
                 active, so this launch may close them."
            ));
        }
        if settings.apply_773_fix && !self.cookies.active() {
            notes.push("The 773 cookie lock is not held; a second client may rewrite the cookie store.".into());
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
            // Optional: a failure is reported by the caller, not fatal.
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
        let launch_ms = now_millis();
        let exe = match self.exe.find(&settings.custom_exe) {
            Ok(path) => Some(path),
            Err(message) => {
                if settings.mode == "direct" {
                    return Err(message);
                }
                None
            }
        };

        // `direct` and `auto` start the executable; `auto` only falls back to the
        // protocol when there is no executable to start.
        if settings.mode != "protocol" {
            if let Some(exe) = exe {
                let args = direct_args(ticket, target, launch_ms)?;
                let pid = self.starter.direct(&exe, &args)?;
                return Ok(LaunchOutcome {
                    method: "direct",
                    pid,
                    detail: "Roblox process started directly.".into(),
                });
            }
        }

        let url = protocol_url(ticket, target, launch_ms)?;
        match self.starter.protocol(&url) {
            Ok(_) => Ok(LaunchOutcome {
                method: "protocol",
                pid: 0,
                detail: "Command sent through the roblox-player protocol.".into(),
            }),
            Err(message) if settings.mode == "auto" => {
                // Auto mode still has the executable path to try.
                let exe = self.exe.find(&settings.custom_exe)?;
                let args = direct_args(ticket, target, launch_ms)?;
                let pid = self.starter.direct(&exe, &args).map_err(|direct_error| {
                    format!("{message} | {direct_error}")
                })?;
                Ok(LaunchOutcome {
                    method: "direct",
                    pid,
                    detail: "Roblox process started directly, after the protocol failed.".into(),
                })
            }
            Err(message) => Err(message),
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn target(place: &str) -> Target {
        Target::new(place, "", "", "123456789012").unwrap()
    }

    fn scripted(posts: Vec<HttpReply>, gets: Vec<HttpReply>) -> Arc<crate::testing::ScriptedTransport> {
        crate::testing::ScriptedTransport::script(posts, gets)
    }

    fn ok_ticket(ticket: &str) -> HttpReply {
        HttpReply {
            status: 200,
            ticket: ticket.to_string(),
            ..HttpReply::default()
        }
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
    fn the_direct_arguments_match_what_a_client_accepts() {
        let target = target("12345");
        let args = direct_args("ticket-1", &target, 1_700_000_000_000).unwrap();
        assert_eq!(
            &args[..3],
            &["--app".to_string(), "-t".to_string(), "ticket-1".to_string()]
        );
        assert_eq!(args[3], "-j");
        assert!(args[4].starts_with("https://www.roblox.com/Game/PlaceLauncher.ashx?"));
        assert_eq!(args[5], "-b");
        assert_eq!(args[6], "123456789012");
        assert_eq!(args[7], "--launchtime=1700000000000");
        assert_eq!(args[8..].to_vec(), vec!["--rloc", "en_us", "--gloc", "en_us"]);
        assert!(direct_args("bad ticket", &target, 0).is_err());
    }

    #[test]
    fn every_launch_needs_a_place() {
        assert!(Target::new("", "", "", "").is_err());
        assert!(Target::new("12345", "", "", "not a tracker").is_err());
        assert!(Target::new("12345", "", &"x".repeat(3000), "").is_err());
        let ok = Target::new("12345", "", "", "").unwrap();
        assert_eq!(ok.tracker.len(), 12);
    }

    // ------------------------------------------------------------ tickets

    #[test]
    fn the_simplest_ticket_shape_is_tried_first_and_keeps_its_trailing_slash() {
        let transport = scripted(vec![ok_ticket("ticket-1")], vec![]);
        let tickets = HttpTickets::with_transport(transport.clone());
        assert_eq!(tickets.ticket("cookie").unwrap(), "ticket-1");
        let calls = transport.posts.lock().unwrap().clone();
        assert_eq!(calls.len(), 1);
        assert_eq!(calls[0].0, "https://auth.roblox.com/v1/authentication-ticket/");
        assert_eq!(calls[0].1, "", "the simple shape sends an empty body");
        assert!(!calls[0].2.iter().any(|(key, _)| key == "X-CSRF-TOKEN"));
        let headers: Vec<&str> = calls[0].2.iter().map(|(key, _)| key.as_str()).collect();
        assert!(headers.contains(&"Referer"));
        assert!(!headers.contains(&"Origin"), "no Origin on the ticket request");
    }

    #[test]
    fn a_csrf_challenge_is_retried_exactly_once_with_the_new_token() {
        let challenge = HttpReply {
            status: 403,
            csrf: "fresh-token".into(),
            ..HttpReply::default()
        };
        let transport = scripted(vec![challenge, ok_ticket("ticket-2")], vec![]);
        let tickets = HttpTickets::with_transport(transport.clone());
        assert_eq!(tickets.ticket("cookie").unwrap(), "ticket-2");
        let calls = transport.posts.lock().unwrap().clone();
        assert_eq!(calls.len(), 2);
        assert!(calls[1]
            .2
            .iter()
            .any(|(key, value)| key == "X-CSRF-TOKEN" && value == "fresh-token"));
    }

    #[test]
    fn a_challenge_page_is_not_treated_as_a_csrf_question() {
        let reply = HttpReply {
            status: 403,
            csrf: "fresh-token".into(),
            challenge: true,
            ..HttpReply::default()
        };
        let transport = scripted(vec![reply], vec![]);
        let tickets = HttpTickets::with_transport(transport.clone());
        let failure = tickets.ticket("cookie").unwrap_err();
        assert!(failure.locked);
        assert_eq!(transport.posts.lock().unwrap().len(), 1);
    }

    #[test]
    fn a_401_falls_back_to_the_assertion_shape_once() {
        let unauthorized = HttpReply {
            status: 401,
            ..HttpReply::default()
        };
        let assertion = HttpReply {
            status: 200,
            body: r#"{"clientAssertion":"assert-1"}"#.into(),
            ..HttpReply::default()
        };
        let transport = scripted(vec![unauthorized, ok_ticket("ticket-3")], vec![assertion]);
        let tickets = HttpTickets::with_transport(transport.clone());
        assert_eq!(tickets.ticket("cookie").unwrap(), "ticket-3");
        let posts = transport.posts.lock().unwrap().clone();
        assert_eq!(posts.len(), 2);
        assert_eq!(posts[1].1, r#"{"clientAssertion":"assert-1"}"#);
        assert!(posts[1]
            .2
            .iter()
            .any(|(key, value)| key == "RBXAuthenticationNegotiation" && value == "1"));
    }

    #[test]
    fn a_locked_account_is_reported_as_locked_not_expired() {
        let forbidden = HttpReply {
            status: 403,
            ..HttpReply::default()
        };
        let transport = scripted(vec![forbidden.clone()], vec![]);
        let tickets = HttpTickets::with_transport(transport);
        let failure = tickets.ticket("cookie").unwrap_err();
        assert!(failure.locked, "a 403 is a locked account, not an expired cookie");
        assert!(failure.auth_rejected);
        assert!(failure.message.contains("locked"));
        assert_eq!(failure.status, 403);
    }

    #[test]
    fn rate_limiting_is_not_an_auth_rejection() {
        let limited = HttpReply {
            status: 429,
            ..HttpReply::default()
        };
        let transport = scripted(vec![limited], vec![]);
        let tickets = HttpTickets::with_transport(transport.clone());
        let failure = tickets.ticket("cookie").unwrap_err();
        assert!(!failure.auth_rejected);
        assert!(!failure.locked);
        assert!(failure.message.contains("429"));
        // A 429 is not retried: one request, then stop.
        assert_eq!(transport.posts.lock().unwrap().len(), 1);
    }

    #[test]
    fn a_network_error_says_so_instead_of_blaming_the_cookie() {
        let transport = crate::testing::ScriptedTransport::failing("Could not reach Roblox: offline");
        let tickets = HttpTickets::with_transport(transport);
        let failure = tickets.ticket("cookie").unwrap_err();
        assert!(!failure.auth_rejected);
        assert!(failure.message.contains("Could not reach Roblox"));
    }

    #[test]
    fn a_200_without_a_ticket_is_an_error_not_a_success() {
        let empty = HttpReply {
            status: 200,
            ..HttpReply::default()
        };
        let transport = scripted(vec![empty], vec![]);
        let tickets = HttpTickets::with_transport(transport);
        let failure = tickets.ticket("cookie").unwrap_err();
        assert!(failure.message.contains("missing rbx-authentication-ticket"));
    }
}
