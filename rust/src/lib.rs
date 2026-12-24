//! Rust core for Roblox Account Manager.
//!
//! The window is the same page the Python build serves; this crate replaces the
//! Python side of it. The storage format is shared (`accounts.json`,
//! `settings.json`, `dpapi:` cookies), so the two builds can be tried side by
//! side on one profile without a migration step.
//!
//! What is here: loading and saving accounts, DPAPI protection, cookie checks,
//! session listing, preferences, and the loopback HTTP bridge the page talks to.
//! What is not here yet: launching a client, Web login and re-login. Those keep
//! answering "not ported" instead of quietly doing nothing.

pub mod account;
pub mod app;
pub mod b64;
pub mod crypto;
pub mod launch;
pub mod netid;
pub mod roblox;
pub mod rng;
pub mod server;
pub mod sessions;
pub mod store;
pub mod testing;
pub mod time;

/// Text that is safe to show or log: secrets are replaced, long text is cut.
///
/// Four things are treated as secrets: `.ROBLOSECURITY` cookies, the `t=` bridge
/// token in a URL, protected cookie envelopes, and anything that looks like a
/// base64 blob over 80 characters (a cookie pasted without a warning prefix).
pub fn redact(text: &str, limit: usize) -> String {
    let mut out = String::with_capacity(text.len().min(limit + 16));
    let mut rest = text;

    while !rest.is_empty() {
        let secret = next_secret(rest);
        match secret {
            Some((start, end, label)) => {
                out.push_str(&rest[..start]);
                out.push_str(label);
                rest = &rest[end..];
            }
            None => {
                out.push_str(rest);
                rest = "";
            }
        }
    }

    if out.chars().count() > limit {
        let mut cut: String = out.chars().take(limit).collect();
        cut.push('…');
        return cut;
    }
    out
}

fn next_secret(text: &str) -> Option<(usize, usize, &'static str)> {
    let mut best: Option<(usize, usize, &'static str)> = None;
    let mut consider = |start: usize, end: usize, label: &'static str| {
        if start >= end || !text.is_char_boundary(start) || !text.is_char_boundary(end) {
            return;
        }
        let candidate = (start, end, label);
        best = match best {
            Some(current) if current.0 <= start => Some(current),
            _ => Some(candidate),
        };
    };

    if let Some(index) = text.find("WARNING:-DO-NOT-SHARE") {
        // The cookie is the run of non-space characters around the marker.
        let start = text[..index].rfind(|c: char| c.is_whitespace()).map_or(0, |i| i + 1);
        let end = text[index..]
            .find(|c: char| c.is_whitespace() || c == '"')
            .map_or(text.len(), |i| index + i);
        consider(start, end, "<cookie hidden>");
    }
    for prefix in ["dpapi:", "dev-only:"] {
        if let Some(index) = text.find(prefix) {
            let end = text[index..]
                .find(|c: char| !(c.is_ascii_alphanumeric() || "+/=_-:".contains(c)))
                .map_or(text.len(), |i| index + i);
            consider(index, end, "<protected cookie hidden>");
        }
    }
    if let Some(index) = text.find("t=") {
        let boundary = index == 0 || text[..index].ends_with('?') || text[..index].ends_with('&');
        if boundary {
            let end = text[index..]
                .find(|c: char| !(c.is_ascii_alphanumeric() || c == '=' || c == '-' || c == '_'))
                .map_or(text.len(), |i| index + i);
            consider(index + 2, end, "<token hidden>");
        }
    }
    for (index, _) in text.char_indices() {
        let run: &str = {
            let tail = &text[index..];
            let length = tail
                .chars()
                .take_while(|c| c.is_ascii_alphanumeric() || "+/=".contains(*c))
                .count();
            &tail[..length]
        };
        // A base64 blob has digits or a `+`/`/`; a run of one letter padded to
        // look long is just text and is left visible (it gets cut by `limit`).
        let looks_secret = run.len() > 80
            && run
                .chars()
                .any(|c| c.is_ascii_digit() || c == '+' || c == '/' || c == '=');
        if looks_secret {
            consider(index, index + run.len(), "<long value hidden>");
            break;
        }
    }
    best
}

#[cfg(test)]
mod redaction_tests {
    use super::redact;

    #[test]
    fn a_cookie_is_never_logged() {
        let text = "add failed for _|WARNING:-DO-NOT-SHARE-THIS.--abc123";
        let cleaned = redact(text, 400);
        assert!(!cleaned.contains("abc123"), "{cleaned}");
        assert!(cleaned.contains("<cookie hidden>"), "{cleaned}");
    }

    #[test]
    fn the_bridge_token_is_hidden_but_the_rest_of_the_url_stays() {
        let cleaned = redact("GET /?t=deadbeefcafe HTTP/1.1", 400);
        assert!(!cleaned.contains("deadbeefcafe"), "{cleaned}");
        assert!(cleaned.starts_with("GET /?t=<token hidden>"), "{cleaned}");
    }

    #[test]
    fn a_protected_envelope_is_hidden() {
        let cleaned = redact("stored dpapi:AQAAANCMnd8BFdERjHoAwE/Cl+sBAAAA as written", 400);
        assert!(!cleaned.contains("AQAAANCMnd8BFdERjHoAwE"), "{cleaned}");
    }

    #[test]
    fn long_text_is_cut_and_marked() {
        let cleaned = redact(&"a".repeat(500), 40);
        assert_eq!(cleaned.chars().count(), 41);
        assert!(cleaned.ends_with('…'));
    }

    #[test]
    fn ordinary_text_is_left_alone() {
        assert_eq!(redact("Main: valid", 400), "Main: valid");
        assert_eq!(redact("", 10), "");
    }
}
