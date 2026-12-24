//! `accounts.json` and `settings.json`, byte-compatible with the Python build.
//!
//! Accounts are kept as raw JSON maps on purpose: unknown fields written by a
//! newer build must survive a save here instead of being dropped.

use serde_json::{Map, Value};
use std::fs;
use std::path::{Path, PathBuf};

use crate::crypto::{Crypto, SecurityError};

#[derive(Debug)]
pub enum StoreError {
    Io(String),
    Corrupt(String),
    Crypto(String),
    ReadOnly(String),
}

impl std::fmt::Display for StoreError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        match self {
            StoreError::Io(message) | StoreError::Corrupt(message) => f.write_str(message),
            StoreError::Crypto(message) => f.write_str(message),
            StoreError::ReadOnly(message) => f.write_str(message),
        }
    }
}

impl std::error::Error for StoreError {}

impl From<SecurityError> for StoreError {
    fn from(error: SecurityError) -> Self {
        StoreError::Crypto(error.0)
    }
}

pub struct Store {
    pub dir: PathBuf,
    crypto: Box<dyn Crypto>,
    /// Set when the files on disk cannot be used safely; every write is refused.
    pub read_only: bool,
    pub warning: String,
}

impl Store {
    pub fn new(dir: PathBuf, crypto: Box<dyn Crypto>) -> Self {
        Store {
            dir,
            crypto,
            read_only: false,
            warning: String::new(),
        }
    }

    pub fn crypto(&self) -> &dyn Crypto {
        self.crypto.as_ref()
    }

    pub fn accounts_path(&self) -> PathBuf {
        self.dir.join("accounts.json")
    }

    pub fn settings_path(&self) -> PathBuf {
        self.dir.join("settings.json")
    }

    fn backup_path(&self) -> PathBuf {
        self.dir.join("accounts.json.bak")
    }

    /// Read the account list. A missing file is an empty list; a broken file is an
    /// error, because silently starting empty would look like data loss.
    pub fn load_accounts(&mut self) -> Result<Vec<Map<String, Value>>, StoreError> {
        let path = self.accounts_path();
        let text = match fs::read_to_string(&path) {
            Ok(text) => text,
            Err(error) if error.kind() == std::io::ErrorKind::NotFound => return Ok(Vec::new()),
            Err(error) => {
                self.read_only = true;
                self.warning = format!("accounts.json could not be read: {error}");
                return Err(StoreError::Io(self.warning.clone()));
            }
        };
        match serde_json::from_str::<Value>(&text) {
            Ok(Value::Array(items)) => Ok(items
                .into_iter()
                .filter_map(|item| match item {
                    Value::Object(map) => Some(map),
                    _ => None,
                })
                .collect()),
            Ok(_) => {
                self.read_only = true;
                self.warning = "accounts.json does not contain a list; the app opened read-only."
                    .to_string();
                Err(StoreError::Corrupt(self.warning.clone()))
            }
            Err(error) => {
                self.read_only = true;
                self.warning = format!(
                    "accounts.json is not valid JSON ({error}); the app opened read-only."
                );
                Err(StoreError::Corrupt(self.warning.clone()))
            }
        }
    }

    pub fn save_accounts(&self, accounts: &[Map<String, Value>]) -> Result<(), StoreError> {
        if self.read_only {
            return Err(StoreError::ReadOnly(if self.warning.is_empty() {
                "Storage is read-only.".to_string()
            } else {
                self.warning.clone()
            }));
        }
        let payload = Value::Array(accounts.iter().cloned().map(Value::Object).collect());
        let text = serde_json::to_string_pretty(&payload)
            .map_err(|error| StoreError::Io(format!("could not encode accounts: {error}")))?;
        self.write_atomic(&self.accounts_path(), text.as_bytes(), true)
    }

    pub fn load_settings(&self) -> Map<String, Value> {
        let mut settings = Map::new();
        match fs::read_to_string(self.settings_path()) {
            Ok(text) => match serde_json::from_str::<Value>(&text) {
                Ok(Value::Object(map)) => settings = map,
                _ => {}
            },
            Err(_) => {}
        }
        for (key, value) in default_settings() {
            settings.entry(key.to_string()).or_insert(value);
        }
        settings
    }

    pub fn save_settings(&self, settings: &Map<String, Value>) -> Result<(), StoreError> {
        if self.read_only {
            return Err(StoreError::ReadOnly(if self.warning.is_empty() {
                "Storage is read-only.".to_string()
            } else {
                self.warning.clone()
            }));
        }
        let text = serde_json::to_string_pretty(&Value::Object(settings.clone()))
            .map_err(|error| StoreError::Io(format!("could not encode settings: {error}")))?;
        self.write_atomic(&self.settings_path(), text.as_bytes(), false)
    }

    /// Write through a temporary file and a backup, so a crash mid-write cannot
    /// leave a half-written account list behind.
    fn write_atomic(&self, path: &Path, data: &[u8], backup: bool) -> Result<(), StoreError> {
        fs::create_dir_all(&self.dir)
            .map_err(|error| StoreError::Io(format!("could not create the data folder: {error}")))?;
        let temporary = path.with_extension("json.tmp");
        fs::write(&temporary, data)
            .map_err(|error| StoreError::Io(format!("could not write {}: {error}", temporary.display())))?;
        if backup && path.exists() {
            let _ = fs::copy(path, self.backup_path());
        }
        fs::rename(&temporary, path).map_err(|error| {
            StoreError::Io(format!("could not replace {}: {error}", path.display()))
        })?;
        Ok(())
    }
}

fn defaults() -> Vec<(&'static str, Value)> {
    vec![
        ("launch_delay", Value::from(2.0)),
        ("auto_refresh", Value::from("ask")),
        ("multi_instance", Value::from(true)),
        ("launch_mode", Value::from("auto")),
        ("session_maintenance", Value::from(false)),
        ("sg_route_enabled", Value::from(false)),
        ("sg_route_mode", Value::from("custom")),
        ("sg_proxy_url", Value::from("")),
        ("theme", Value::from("midnight")),
        ("animations", Value::from(true)),
        ("language", Value::from("en")),
        ("roblox_exe", Value::from("")),
    ]
}

pub fn default_settings() -> Vec<(&'static str, Value)> {
    defaults()
}

/// `%LOCALAPPDATA%\RobloxAccountManager` on Windows, `~/.robloxaccountmanager`
/// elsewhere. Both are what `ram_app.core.get_config_dir()` returns, so the two
/// builds open the same profile instead of quietly keeping two.
pub fn default_data_dir() -> PathBuf {
    #[cfg(windows)]
    {
        if let Ok(base) = std::env::var("LOCALAPPDATA") {
            if !base.trim().is_empty() {
                return PathBuf::from(base).join("RobloxAccountManager");
            }
        }
    }
    if let Ok(home) = std::env::var("USERPROFILE").or_else(|_| std::env::var("HOME")) {
        if !home.trim().is_empty() {
            return PathBuf::from(home).join(".robloxaccountmanager");
        }
    }
    std::env::temp_dir().join("RobloxAccountManager")
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::crypto::DevCrypto;

    fn scratch(name: &str) -> PathBuf {
        let dir = std::env::temp_dir().join(format!(
            "ram-core-store-{}-{}-{}",
            name,
            std::process::id(),
            crate::rng::hex(4)
        ));
        fs::create_dir_all(&dir).unwrap();
        dir
    }

    #[test]
    fn accounts_round_trip_and_keep_unknown_fields() {
        let dir = scratch("round-trip");
        let store = Store::new(dir.clone(), Box::new(DevCrypto));
        let mut account = Map::new();
        account.insert("id".into(), Value::from("abc123"));
        account.insert("label".into(), Value::from("Main"));
        account.insert("cookie_enc".into(), Value::from("dev-only:YQ=="));
        account.insert("future_field".into(), Value::from("kept"));
        store.save_accounts(&[account.clone()]).unwrap();

        let mut reloaded = Store::new(dir.clone(), Box::new(DevCrypto));
        let accounts = reloaded.load_accounts().unwrap();
        assert_eq!(accounts.len(), 1);
        assert_eq!(accounts[0].get("future_field").unwrap(), "kept");
        assert_eq!(accounts[0].get("label").unwrap(), "Main");
        let _ = fs::remove_dir_all(&dir);
    }

    #[test]
    fn a_missing_file_is_an_empty_list_not_an_error() {
        let dir = scratch("missing");
        let mut store = Store::new(dir.clone(), Box::new(DevCrypto));
        assert!(store.load_accounts().unwrap().is_empty());
        let _ = fs::remove_dir_all(&dir);
    }

    #[test]
    fn a_corrupt_file_puts_the_store_in_read_only() {
        let dir = scratch("corrupt");
        fs::write(dir.join("accounts.json"), "{ not a list }").unwrap();
        let mut store = Store::new(dir.clone(), Box::new(DevCrypto));
        assert!(store.load_accounts().is_err());
        assert!(store.read_only, "a corrupt file must not be overwritten");
        assert!(!store.warning.is_empty());
        assert!(store.save_accounts(&[]).is_err());
        let _ = fs::remove_dir_all(&dir);
    }

    #[test]
    fn a_backup_is_written_before_the_replacement() {
        let dir = scratch("backup");
        let store = Store::new(dir.clone(), Box::new(DevCrypto));
        let mut first = Map::new();
        first.insert("id".into(), Value::from("one"));
        store.save_accounts(&[first]).unwrap();
        let mut second = Map::new();
        second.insert("id".into(), Value::from("two"));
        store.save_accounts(&[second]).unwrap();
        let backup = fs::read_to_string(dir.join("accounts.json.bak")).unwrap();
        assert!(backup.contains("one"));
        let current = fs::read_to_string(dir.join("accounts.json")).unwrap();
        assert!(current.contains("two"));
        let _ = fs::remove_dir_all(&dir);
    }

    #[test]
    fn the_default_folder_is_the_one_the_python_build_uses() {
        let dir = default_data_dir();
        let name = dir
            .file_name()
            .map(|name| name.to_string_lossy().to_string())
            .unwrap_or_default();
        if cfg!(windows) {
            assert_eq!(name, "RobloxAccountManager", "{}", dir.display());
        } else {
            assert_eq!(name, ".robloxaccountmanager", "{}", dir.display());
        }
    }

    #[test]
    fn settings_keep_their_defaults() {
        let dir = scratch("settings");
        let store = Store::new(dir.clone(), Box::new(DevCrypto));
        let settings = store.load_settings();
        assert_eq!(settings.get("theme").unwrap(), "midnight");
        assert_eq!(settings.get("auto_refresh").unwrap(), "ask");
        let _ = fs::remove_dir_all(&dir);
    }
}
