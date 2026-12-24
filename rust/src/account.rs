//! Account records: the same keys the Python build writes, kept as raw JSON so
//! fields this build does not know about survive a save.

use serde_json::{Map, Value};

use crate::time::now_iso;

pub const VALID_STATUSES: [&str; 4] = ["valid", "expired", "unknown", "checking"];

pub fn text(account: &Map<String, Value>, key: &str) -> String {
    match account.get(key) {
        Some(Value::String(value)) => value.clone(),
        Some(Value::Number(number)) => number.to_string(),
        _ => String::new(),
    }
}

/// `alias` → `label` → `display_name` → `username` → "Account", like the Python
/// build, so the same account reads the same way in both windows.
pub fn display_name(account: &Map<String, Value>) -> String {
    for key in ["alias", "label", "display_name", "username"] {
        let value = text(account, key);
        if !value.trim().is_empty() {
            return value;
        }
    }
    "Account".to_string()
}

pub fn status(account: &Map<String, Value>) -> String {
    let value = text(account, "status");
    if VALID_STATUSES.contains(&value.as_str()) {
        value
    } else {
        "unknown".to_string()
    }
}

/// The same shape of tracker id the Python build generates: twelve digits made
/// of a 6-digit and a 6-digit range, so Roblox treats it like a browser.
pub fn generate_tracker_id() -> String {
    format!(
        "{:06}{:06}",
        crate::rng::below(75_000) + 100_000,
        crate::rng::below(800_000) + 100_000
    )
}

pub fn new_account(
    label: &str,
    cookie_enc: &str,
    user: Option<(i64, String, String)>,
) -> Map<String, Value> {
    let mut account = Map::new();
    account.insert("id".into(), Value::from(crate::rng::hex(8)));
    account.insert("label".into(), Value::from(label.trim()));
    account.insert("cookie_enc".into(), Value::from(cookie_enc));
    account.insert("cookie_meta_enc".into(), Value::from(""));
    account.insert("alias".into(), Value::from(""));
    account.insert(
        "browser_tracker_id".into(),
        Value::from(generate_tracker_id()),
    );
    let (user_id, username, display_name) = match user {
        Some((id, name, display)) => (Value::from(id), name, display),
        None => (Value::Null, String::new(), String::new()),
    };
    let verified = user_id.is_number() || !username.is_empty();
    account.insert("user_id".into(), user_id);
    account.insert("username".into(), Value::from(username));
    account.insert("display_name".into(), Value::from(display_name));
    account.insert(
        "status".into(),
        Value::from(if verified { "valid" } else { "unknown" }),
    );
    account.insert(
        "last_check".into(),
        Value::from(if verified { now_iso() } else { String::new() }),
    );
    account.insert("last_error".into(), Value::from(""));
    account.insert("last_launch".into(), Value::from(""));
    account.insert("last_pid".into(), Value::from(0));
    account.insert("description".into(), Value::from(""));
    account.insert("selected".into(), Value::from(false));
    account.insert("last_valid_at".into(), Value::from(""));
    account.insert("valid_network".into(), Value::from(""));
    account.insert("session_note".into(), Value::from(""));
    account.insert("session_note_at".into(), Value::from(""));
    fill_defaults(&mut account);
    account
}

/// Make a record from disk safe to use without inventing data: an id, a status
/// and the fields the UI reads, nothing else.
pub fn fill_defaults(account: &mut Map<String, Value>) {
    if text(account, "id").is_empty() {
        account.insert("id".into(), Value::from(crate::rng::hex(8)));
    }
    let current = text(account, "status");
    if !VALID_STATUSES.contains(&current.as_str()) {
        account.insert("status".into(), Value::from("unknown"));
    }
    for key in [
        "label",
        "username",
        "display_name",
        "description",
        "last_check",
        "last_launch",
        "cookie_enc",
        "cookie_meta_enc",
        "alias",
        "last_error",
        "last_valid_at",
        "valid_network",
        "session_note",
        "session_note_at",
    ] {
        if !account.contains_key(key) {
            account.insert(key.into(), Value::from(""));
        }
    }
    if !account.contains_key("last_pid") {
        account.insert("last_pid".into(), Value::from(0));
    }
}

/// Everything the page may know about an account. The cookie is not in here, and
/// neither is the encrypted envelope.
pub fn view(account: &Map<String, Value>, busy: &str) -> Value {
    let mut out = Map::new();
    out.insert("id".into(), Value::from(text(account, "id")));
    out.insert("label".into(), Value::from(display_name(account)));
    out.insert("username".into(), Value::from(text(account, "username")));
    out.insert("description".into(), Value::from(text(account, "description")));
    out.insert("status".into(), Value::from(status(account)));
    out.insert("last_check".into(), Value::from(text(account, "last_check")));
    out.insert("last_launch".into(), Value::from(text(account, "last_launch")));
    let pid = account
        .get("last_pid")
        .and_then(Value::as_i64)
        .unwrap_or(0);
    out.insert("last_pid".into(), Value::from(pid));
    out.insert("busy".into(), Value::from(busy));
    Value::Object(out)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn the_display_name_falls_back_in_order() {
        let mut account = Map::new();
        assert_eq!(display_name(&account), "Account");
        account.insert("username".into(), Value::from("builder"));
        assert_eq!(display_name(&account), "builder");
        account.insert("label".into(), Value::from("Main"));
        assert_eq!(display_name(&account), "Main");
        account.insert("alias".into(), Value::from("Alt"));
        assert_eq!(display_name(&account), "Alt");
    }

    #[test]
    fn an_unknown_status_becomes_unknown_not_valid() {
        let mut account = Map::new();
        account.insert("status".into(), Value::from("something-new"));
        assert_eq!(status(&account), "unknown");
        account.insert("status".into(), Value::from("expired"));
        assert_eq!(status(&account), "expired");
    }

    #[test]
    fn a_new_account_has_an_id_and_no_cookie_in_its_view() {
        let account = new_account("Main", "dpapi:AAAA", None);
        assert_eq!(text(&account, "id").len(), 16);
        let view = view(&account, "");
        let json = serde_json::to_string(&view).unwrap();
        assert!(!json.contains("dpapi"), "{json}");
        assert!(!json.contains("cookie"), "{json}");
        assert_eq!(view.get("status").unwrap(), "unknown");
    }

    #[test]
    fn a_tracker_id_matches_the_python_format() {
        let tracker = generate_tracker_id();
        assert_eq!(tracker.len(), 12, "{tracker}");
        assert!(tracker.chars().all(|c| c.is_ascii_digit()), "{tracker}");
        let first: u32 = tracker[..6].parse().unwrap();
        let second: u32 = tracker[6..].parse().unwrap();
        assert!((100_000..175_000).contains(&first), "{tracker}");
        assert!((100_000..900_000).contains(&second), "{tracker}");
    }

    #[test]
    fn a_new_account_carries_every_key_the_python_build_expects() {
        let account = new_account("Main", "", None);
        for key in [
            "id", "label", "cookie_enc", "cookie_meta_enc", "user_id", "username",
            "display_name", "status", "last_check", "last_error", "selected",
            "browser_tracker_id", "alias", "description", "last_valid_at",
            "valid_network", "session_note", "session_note_at", "last_launch", "last_pid",
        ] {
            assert!(account.contains_key(key), "missing {key}");
        }
    }

    #[test]
    fn defaults_never_fill_in_a_fake_identity() {
        let mut account = Map::new();
        fill_defaults(&mut account);
        assert_eq!(text(&account, "username"), "");
        assert_eq!(status(&account), "unknown");
        assert_eq!(account.get("last_pid").unwrap(), 0);
    }
}
