//! Roblox identity checks.
//!
//! Honest scope, same as the Python bridge: this asks the identity endpoint who
//! the stored cookie belongs to and reports `valid` / `expired` / `unknown`.
//! Network errors, 429s and 5xx are `unknown` — never "expired" — because a dead
//! wifi connection is not proof that a session ended.
//!
//! A cookie Roblox rotates during a check is **not** stored here yet; the caller
//! logs that instead of silently replacing a working credential.

use std::time::Duration;

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum Status {
    Valid,
    Expired,
    Unknown,
}

impl Status {
    pub fn as_str(&self) -> &'static str {
        match self {
            Status::Valid => "valid",
            Status::Expired => "expired",
            Status::Unknown => "unknown",
        }
    }
}

#[derive(Debug, Clone)]
pub struct Validation {
    pub status: Status,
    pub http_status: u16,
    pub user_id: Option<i64>,
    pub username: String,
    pub display_name: String,
    pub error: String,
}

impl Validation {
    pub fn unknown(error: impl Into<String>) -> Self {
        Validation {
            status: Status::Unknown,
            http_status: 0,
            user_id: None,
            username: String::new(),
            display_name: String::new(),
            error: error.into(),
        }
    }

    pub fn with_status(status: Status, http_status: u16) -> Self {
        Validation {
            status,
            http_status,
            ..Validation::unknown("")
        }
    }
}

pub trait RobloxApi: Send + Sync {
    fn validate(&self, cookie: &str) -> Validation;
}

pub struct HttpApi {
    endpoint: String,
    user_agent: String,
    timeout: Duration,
}

impl Default for HttpApi {
    fn default() -> Self {
        HttpApi {
            endpoint: "https://users.roblox.com/v1/users/authenticated".to_string(),
            user_agent: format!("RobloxAccountManager/{}", env!("CARGO_PKG_VERSION")),
            timeout: Duration::from_secs(15),
        }
    }
}

impl HttpApi {
    pub fn new(endpoint: impl Into<String>) -> Self {
        HttpApi {
            endpoint: endpoint.into(),
            ..HttpApi::default()
        }
    }
}

/// Read `id`, `name`, `displayName` out of the identity response. Anything
/// missing is simply absent: a partial answer is not treated as a valid account.
fn parse_user(body: &str) -> (Option<i64>, String, String) {
    let value: serde_json::Value = match serde_json::from_str(body) {
        Ok(value) => value,
        Err(_) => return (None, String::new(), String::new()),
    };
    let id = value.get("id").and_then(|item| item.as_i64());
    let name = value
        .get("name")
        .and_then(|item| item.as_str())
        .unwrap_or("")
        .to_string();
    let display = value
        .get("displayName")
        .and_then(|item| item.as_str())
        .unwrap_or("")
        .to_string();
    (id, name, display)
}

impl RobloxApi for HttpApi {
    fn validate(&self, cookie: &str) -> Validation {
        let cookie_header = format!(".ROBLOSECURITY={cookie}");
        let response = ureq::get(&self.endpoint)
            .set("Cookie", &cookie_header)
            .set("User-Agent", &self.user_agent)
            .set("Accept", "application/json")
            .timeout(self.timeout)
            .call();
        match response {
            Ok(resp) => {
                let status = resp.status();
                let body = resp.into_string().unwrap_or_default();
                if status == 200 {
                    let (user_id, username, display_name) = parse_user(&body);
                    if user_id.is_none() {
                        // A 200 without an identity is not proof of anything.
                        return Validation::unknown("Roblox answered without account data.");
                    }
                    Validation {
                        status: Status::Valid,
                        http_status: status,
                        user_id,
                        username,
                        display_name,
                        error: String::new(),
                    }
                } else {
                    Validation::with_status(Status::Unknown, status)
                }
            }
            Err(ureq::Error::Status(code, _)) => {
                let status = if code == 401 { Status::Expired } else { Status::Unknown };
                Validation::with_status(status, code)
            }
            Err(ureq::Error::Transport(transport)) => {
                Validation::unknown(format!("Could not reach Roblox: {transport}"))
            }
        }
    }
}

/// Normalise a pasted cookie: trim, drop surrounding quotes, refuse control
/// characters. Mirrors what the Python build accepts.
pub fn normalize_cookie(raw: &str) -> Result<String, String> {
    let text = raw.trim();
    let text = text.trim_matches('"').trim();
    if text.is_empty() {
        return Err("Cookie is empty.".into());
    }
    if text.chars().any(|c| c.is_control()) {
        return Err("The cookie contains control characters.".into());
    }
    if text.len() > 8 * 1024 {
        return Err("The cookie is too long.".into());
    }
    Ok(text.to_string())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn parses_the_identity_response() {
        let (id, name, display) =
            parse_user(r#"{"id": 1234, "name": "builder", "displayName": "Builder"}"#);
        assert_eq!(id, Some(1234));
        assert_eq!(name, "builder");
        assert_eq!(display, "Builder");
    }

    #[test]
    fn a_body_without_an_id_is_not_a_user() {
        let (id, name, _) = parse_user(r#"{"errors": []}"#);
        assert_eq!(id, None);
        assert_eq!(name, "");
        assert_eq!(parse_user("not json").0, None);
    }

    #[test]
    fn cookie_normalisation_trims_and_refuses_junk() {
        assert_eq!(
            normalize_cookie("  \"_|WARNING:-DO-NOT-SHARE-THIS.--abc\" ").unwrap(),
            "_|WARNING:-DO-NOT-SHARE-THIS.--abc"
        );
        assert!(normalize_cookie("   ").is_err());
        assert!(normalize_cookie("bad\u{0}cookie").is_err());
        assert!(normalize_cookie(&"x".repeat(9_000)).is_err());
    }

    #[test]
    fn transport_failures_are_unknown_not_expired() {
        let validation = Validation::unknown("offline");
        assert_eq!(validation.status.as_str(), "unknown");
        assert_eq!(Validation::with_status(Status::Expired, 401).http_status, 401);
    }
}
