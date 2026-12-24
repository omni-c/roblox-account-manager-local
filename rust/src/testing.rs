//! Test doubles. Compiled into the crate (not behind `cfg(test)`) so the
//! integration tests in `tests/` can use the same fakes as the unit tests.
//!
//! Nothing here touches the network, the registry or a real Roblox client, which
//! is the point: the tests must be able to say exactly what Roblox answered.

#![doc(hidden)]

use serde_json::{Map, Value};
use std::collections::VecDeque;
use std::sync::atomic::{AtomicUsize, Ordering};
use std::sync::{Arc, Mutex};

use crate::crypto::{Crypto, DevCrypto};
use crate::launch::{ExeFinder, HttpReply, Starter, TicketFailure, TicketSource, Transport};
use crate::roblox::{RobloxApi, Status, Validation};
use crate::sessions::{RobloxProcess, SessionBackend};
use std::path::{Path, PathBuf};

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

/// A ticket that never touches the network.
pub struct FakeTickets {
    ticket: Result<String, TicketFailure>,
}

impl FakeTickets {
    pub fn ok(ticket: &str) -> Arc<FakeTickets> {
        Arc::new(FakeTickets {
            ticket: Ok(ticket.to_string()),
        })
    }

    pub fn rejected() -> Arc<FakeTickets> {
        Arc::new(FakeTickets {
            ticket: Err(TicketFailure {
                message: "HTTP 401: Roblox rejected the ticket request.".to_string(),
                auth_rejected: true,
                locked: false,
                status: 401,
            }),
        })
    }
}

impl TicketSource for FakeTickets {
    fn ticket(&self, _cookie: &str) -> Result<String, TicketFailure> {
        self.ticket.clone()
    }
}

/// Records what would have been started instead of starting it.
#[derive(Default)]
pub struct FakeStarter {
    pub protocol_urls: Mutex<Vec<String>>,
    pub direct_args: Mutex<Vec<Vec<String>>>,
    pub fail_protocol: bool,
}

impl FakeStarter {
    pub fn failing_protocol() -> FakeStarter {
        FakeStarter {
            fail_protocol: true,
            ..FakeStarter::default()
        }
    }
}

impl Starter for FakeStarter {
    fn protocol(&self, url: &str) -> Result<u32, String> {
        if self.fail_protocol {
            return Err("Could not open the roblox-player protocol (shell error 2).".into());
        }
        self.protocol_urls.lock().unwrap().push(url.to_string());
        Ok(0)
    }

    fn direct(&self, _exe: &Path, args: &[String]) -> Result<u32, String> {
        self.direct_args.lock().unwrap().push(args.to_vec());
        Ok(4321)
    }
}

/// Pretends the client is installed at a stable path.
pub struct FakeExe;

impl ExeFinder for FakeExe {
    fn find(&self, custom: &str) -> Result<PathBuf, String> {
        if custom.trim().is_empty() {
            return Ok(PathBuf::from("C:/fake/RobloxPlayerBeta.exe"));
        }
        Ok(PathBuf::from(custom))
    }
}

/// Pretends Roblox is not installed at all.
pub struct MissingExe;

impl ExeFinder for MissingExe {
    fn find(&self, _custom: &str) -> Result<PathBuf, String> {
        Err("RobloxPlayerBeta.exe was not found. Select its path in Settings.".into())
    }
}

/// A transport that answers from a script, so the ticket exchange (CSRF retry,
/// fallback shape, locked/rate-limited handling) is tested without a network.
pub struct ScriptedTransport {
    /// Every POST: (url, body, headers).
    pub posts: Mutex<Vec<(String, String, Vec<(String, String)>)>>,
    /// Every GET: (url, headers).
    pub gets: Mutex<Vec<(String, Vec<(String, String)>)>>,
    post_replies: Mutex<VecDeque<HttpReply>>,
    get_replies: Mutex<VecDeque<HttpReply>>,
    failure: Option<String>,
}

impl ScriptedTransport {
    pub fn script(posts: Vec<HttpReply>, gets: Vec<HttpReply>) -> Arc<ScriptedTransport> {
        Arc::new(ScriptedTransport {
            posts: Mutex::new(Vec::new()),
            gets: Mutex::new(Vec::new()),
            post_replies: Mutex::new(posts.into()),
            get_replies: Mutex::new(gets.into()),
            failure: None,
        })
    }

    pub fn failing(message: &str) -> Arc<ScriptedTransport> {
        Arc::new(ScriptedTransport {
            posts: Mutex::new(Vec::new()),
            gets: Mutex::new(Vec::new()),
            post_replies: Mutex::new(VecDeque::new()),
            get_replies: Mutex::new(VecDeque::new()),
            failure: Some(message.to_string()),
        })
    }
}

impl Transport for ScriptedTransport {
    fn post(
        &self,
        url: &str,
        headers: &[(String, String)],
        body: &str,
    ) -> Result<HttpReply, String> {
        self.posts
            .lock()
            .unwrap()
            .push((url.to_string(), body.to_string(), headers.to_vec()));
        if let Some(message) = &self.failure {
            return Err(message.clone());
        }
        self.post_replies
            .lock()
            .unwrap()
            .pop_front()
            .ok_or_else(|| "scripted transport ran out of POST replies".to_string())
    }

    fn get(&self, url: &str, headers: &[(String, String)]) -> Result<HttpReply, String> {
        self.gets
            .lock()
            .unwrap()
            .push((url.to_string(), headers.to_vec()));
        if let Some(message) = &self.failure {
            return Err(message.clone());
        }
        self.get_replies
            .lock()
            .unwrap()
            .pop_front()
            .ok_or_else(|| "scripted transport ran out of GET replies".to_string())
    }
}
