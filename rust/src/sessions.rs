//! Which Roblox clients are running on this PC.
//!
//! Same approach as the Python build: ask `tasklist` and `taskkill` instead of
//! linking against the Windows toolhelp API, because the output is easy to test
//! and the error text from the OS is worth showing verbatim.

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct RobloxProcess {
    pub pid: u32,
    pub image: String,
    pub memory_kb: u64,
    pub uptime: String,
}

pub trait SessionBackend: Send + Sync {
    fn list(&self) -> Result<Vec<RobloxProcess>, String>;
    fn end(&self, pid: u32) -> Result<String, String>;
}

pub struct WindowsSessions;

impl SessionBackend for WindowsSessions {
    fn list(&self) -> Result<Vec<RobloxProcess>, String> {
        #[cfg(windows)]
        {
            use std::process::Command;
            let output = Command::new("tasklist")
                .args(["/FO", "CSV", "/NH", "/FI", "IMAGENAME eq RobloxPlayerBeta.exe"])
                .output()
                .map_err(|error| format!("tasklist failed: {error}"))?;
            let text = String::from_utf8_lossy(&output.stdout).to_string();
            Ok(parse_tasklist(&text))
        }
        #[cfg(not(windows))]
        {
            Ok(Vec::new())
        }
    }

    fn end(&self, pid: u32) -> Result<String, String> {
        if pid == 0 {
            return Err("Invalid PID".into());
        }
        #[cfg(windows)]
        {
            use std::process::Command;
            let output = Command::new("taskkill")
                .args(["/PID", &pid.to_string(), "/F"])
                .output()
                .map_err(|error| format!("taskkill failed: {error}"))?;
            if output.status.success() {
                Ok(format!("Ended pid {pid}"))
            } else {
                let error = String::from_utf8_lossy(&output.stderr).trim().to_string();
                Err(if error.is_empty() {
                    format!("taskkill exited with {}", output.status)
                } else {
                    error
                })
            }
        }
        #[cfg(not(windows))]
        {
            Err("Ending a client is Windows-only.".into())
        }
    }
}

/// Parse `tasklist /FO CSV /NH` output:
/// `"RobloxPlayerBeta.exe","8420","Console","1","768,432 K"`
pub fn parse_tasklist(text: &str) -> Vec<RobloxProcess> {
    let mut rows = Vec::new();
    for line in text.lines() {
        let fields = split_csv(line);
        if fields.len() < 5 {
            continue;
        }
        if !fields[0].to_ascii_lowercase().contains("robloxplayerbeta") {
            continue;
        }
        let pid = match fields[1].parse::<u32>() {
            Ok(pid) => pid,
            Err(_) => continue,
        };
        let memory = fields[4]
            .chars()
            .filter(|c| c.is_ascii_digit())
            .collect::<String>()
            .parse::<u64>()
            .unwrap_or(0);
        rows.push(RobloxProcess {
            pid,
            image: fields[0].clone(),
            memory_kb: memory,
            // tasklist does not report uptime; the UI shows a dash until a
            // session row comes back from a platform that does.
            uptime: String::new(),
        });
    }
    rows
}

fn split_csv(line: &str) -> Vec<String> {
    let mut fields = Vec::new();
    let mut current = String::new();
    let mut quoted = false;
    for character in line.chars() {
        match character {
            '"' => quoted = !quoted,
            ',' if !quoted => {
                fields.push(current.trim().to_string());
                current = String::new();
            }
            _ => current.push(character),
        }
    }
    fields.push(current.trim().to_string());
    fields
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn parses_tasklist_rows_and_ignores_other_processes() {
        let text = "\"RobloxPlayerBeta.exe\",\"8420\",\"Console\",\"1\",\"768,432 K\"\r\n\
                    \"notepad.exe\",\"1234\",\"Console\",\"1\",\"12,000 K\"\r\n";
        let rows = parse_tasklist(text);
        assert_eq!(rows.len(), 1);
        assert_eq!(rows[0].pid, 8420);
        assert_eq!(rows[0].memory_kb, 768_432);
        assert_eq!(rows[0].image, "RobloxPlayerBeta.exe");
    }

    #[test]
    fn an_empty_answer_is_an_empty_list() {
        assert!(parse_tasklist("INFO: No tasks are running which match the specified criteria.").is_empty());
        assert!(parse_tasklist("").is_empty());
    }

    #[test]
    fn a_pid_of_zero_is_refused() {
        assert!(WindowsSessions.end(0).is_err());
    }
}
