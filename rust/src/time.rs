//! UTC timestamps in the same shape the Python build writes
//! (`2026-12-23T11:00:00+00:00`), without pulling in a date library.

use std::time::{SystemTime, UNIX_EPOCH};

/// Days since 1970-01-01 to a civil date (Howard Hinnant's algorithm).
fn civil_from_days(days: i64) -> (i64, u32, u32) {
    let z = days + 719_468;
    let era = if z >= 0 { z } else { z - 146_096 } / 146_097;
    let doe = (z - era * 146_097) as u64; // [0, 146096]
    let yoe = (doe - doe / 1460 + doe / 36_524 - doe / 146_096) / 365; // [0, 399]
    let year = yoe as i64 + era * 400;
    let doy = doe - (365 * yoe + yoe / 4 - yoe / 100); // [0, 365]
    let mp = (5 * doy + 2) / 153; // [0, 11]
    let day = (doy - (153 * mp + 2) / 5 + 1) as u32; // [1, 31]
    let month = (if mp < 10 { mp + 3 } else { mp - 9 }) as u32; // [1, 12]
    (if month <= 2 { year + 1 } else { year }, month, day)
}

pub fn iso_from_unix(seconds: i64) -> String {
    let days = seconds.div_euclid(86_400);
    let rest = seconds.rem_euclid(86_400);
    let (year, month, day) = civil_from_days(days);
    let hour = rest / 3600;
    let minute = (rest % 3600) / 60;
    let second = rest % 60;
    format!("{year:04}-{month:02}-{day:02}T{hour:02}:{minute:02}:{second:02}+00:00")
}

pub fn now_iso() -> String {
    let seconds = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|elapsed| elapsed.as_secs() as i64)
        .unwrap_or(0);
    iso_from_unix(seconds)
}

/// Short clock used by the Activity page (`HH:MM` in UTC).
pub fn short_clock(iso: &str) -> String {
    // The stored shape is fixed width, so slicing beats parsing.
    iso.get(11..16).unwrap_or("--:--").to_string()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn known_epochs_format_correctly() {
        assert_eq!(iso_from_unix(0), "1970-01-01T00:00:00+00:00");
        // 2026-12-22T00:00:00Z
        assert_eq!(iso_from_unix(1_797_897_600), "2026-12-22T00:00:00+00:00");
        // A leap day, to catch a broken civil conversion.
        assert_eq!(iso_from_unix(1_709_164_800), "2024-02-29T00:00:00+00:00");
    }

    #[test]
    fn now_is_inside_sanity() {
        let value = now_iso();
        assert_eq!(value.len(), 25, "{value}");
        assert!(value.starts_with("20"), "{value}");
        assert!(value.ends_with("+00:00"), "{value}");
        assert_eq!(short_clock(&value).len(), 5);
        assert_eq!(short_clock("nonsense"), "--:--");
    }
}
