//! Test doubles. Compiled into the crate (not behind `cfg(test)`) so the
//! integration tests in `tests/` can use the same fakes as the unit tests.
//!
//! Nothing here touches the network, the registry or a real Roblox client, which
//! is the point: the tests must be able to say exactly what Roblox answered.

#![doc(hidden)]

use serde_json::{Map, Value};
use std::path::PathBuf;
use std::sync::atomic::{AtomicUsize, Ordering};
use std::sync::Mutex;

use crate::crypto::{Crypto, DevCrypto};
use crate::roblox::{RobloxApi, Status, Validation};
use crate::sessions::{RobloxProcess, SessionBackend};

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Answer {
    Valid,
    Expired,
    Offline,
}

pub struct FakeApi {
    answer: Answer,
    pub calls: AtomicUsize,
}

impl FakeApi {
    pub fn valid() -> FakeApi {
        FakeApi::with(Answer::Valid)
    }

    pub fn expired() -> FakeApi {
        FakeApi::with(Answer::Expired)
    }

    pub fn offline() -> FakeApi {
        FakeApi::with(Answer::Offline)
    }

    pub fn with(answer: Answer) -> FakeApi {
        FakeApi {
            answer,
            calls: AtomicUsize::new(0),
        }
    }
}

impl RobloxApi for FakeApi {
    fn validate(&self, cookie: &str) -> Validation {
        self.calls.fetch_add(1, Ordering::SeqCst);
        if cookie.trim().is_empty() {
            return Validation::unknown("empty cookie");
        }
        match self.answer {
            Answer::Valid => Validation {
                status: Status::Valid,
                http_status: 200,
                user_id: Some(1001),
                username: "tester".to_string(),
                display_name: "Tester".to_string(),
                error: String::new(),
            },
            Answer::Expired => Validation::with_status(Status::Expired, 401),
            Answer::Offline => Validation::unknown("Could not reach Roblox: offline"),
        }
    }
}

#[derive(Default)]
pub struct FakeSessions {
    pub processes: Mutex<Vec<RobloxProcess>>,
    pub ended: Mutex<Vec<u32>>,
}

impl FakeSessions {
    pub fn with(processes: Vec<RobloxProcess>) -> FakeSessions {
        FakeSessions {
            processes: Mutex::new(processes),
            ended: Mutex::new(Vec::new()),
        }
    }
}

impl SessionBackend for FakeSessions {
    fn list(&self) -> Result<Vec<RobloxProcess>, String> {
        Ok(self.processes.lock().unwrap().clone())
    }

    fn end(&self, pid: u32) -> Result<String, String> {
        self.ended.lock().unwrap().push(pid);
        self.processes
            .lock()
            .unwrap()
            .retain(|process| process.pid != pid);
        Ok(format!("Ended pid {pid}"))
    }
}

/// Deterministic storage for tests: never DPAPI, never the real profile.
pub fn dev_crypto() -> DevCrypto {
    DevCrypto
}

pub fn crypto_is_dev(crypto: &dyn Crypto) -> bool {
    crypto.name() == "dev"
}

pub fn scratch_dir(name: &str) -> PathBuf {
    let dir = std::env::temp_dir().join(format!(
        "ram-core-{}-{}-{}",
        name,
        std::process::id(),
        crate::rng::hex(4)
    ));
    let _ = std::fs::create_dir_all(&dir);
    dir
}

/// A minimal page tree for routing tests.
pub struct StaticAssets;

impl StaticAssets {
    pub fn write(dir: PathBuf) -> PathBuf {
        let _ = std::fs::create_dir_all(dir.join("css"));
        let _ = std::fs::create_dir_all(dir.join("js"));
        write_file(&dir.join("index.html"), "<!doctype html><title>RAM</title>");
        write_file(&dir.join("css/app.css"), "body{color:#fff}");
        write_file(&dir.join("js/main.js"), "export const ready = true;");
        dir
    }
}

fn write_file(path: &std::path::Path, text: &str) {
    if let Err(error) = std::fs::write(path, text) {
        panic!("could not write {}: {error}", path.display());
    }
}

pub fn json_map(pairs: &[(&str, Value)]) -> Map<String, Value> {
    pairs
        .iter()
        .map(|(key, value)| (key.to_string(), value.clone()))
        .collect()
}
