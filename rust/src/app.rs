//! The bridge behind the page: one snapshot, a fixed set of actions.
//!
//! This mirrors `ram_app/webbridge.py` field for field, so the same HTML/CSS/JS
//! runs against either backend. Anything this build cannot do yet answers with an
//! explicit error instead of pretending:
//!
//! * launch is not ported (the ticket protocol is still Python-only),
//! * web login / re-login is not ported,
//! * a cookie rotated by Roblox during a check is logged, not stored.

use serde_json::{Map, Value};
use std::collections::{HashMap, VecDeque};
use std::sync::{Arc, Mutex};
use std::thread;
use std::time::{Duration, Instant};

use crate::account;
use crate::launch::{LaunchOutcome, LaunchSettings, Launcher, Target};
use crate::netid;
use crate::roblox::{normalize_cookie, RobloxApi, Status, Validation};
use crate::sessions::SessionBackend;
use crate::store::Store;
use crate::time::now_iso;
use crate::redact;

pub const APP_VERSION: &str = "1.3.5";
const LOG_LIMIT: usize = 200;

#[derive(Debug, Clone)]
pub struct LogEntry {
    pub stamp: String,
    pub level: String,
    pub text: String,
}

impl LogEntry {
    fn to_value(&self) -> Value {
        let mut out = Map::new();
        out.insert("stamp".into(), Value::from(self.stamp.clone()));
        out.insert("level".into(), Value::from(self.level.clone()));
        out.insert("text".into(), Value::from(self.text.clone()));
        Value::Object(out)
    }
}

#[derive(Debug, Clone)]
pub struct SessionRow {
    pub pid: u32,
    pub image: String,
    pub memory_kb: u64,
    pub uptime: String,
    pub account_id: String,
    pub account_label: String,
}

impl SessionRow {
    fn to_value(&self) -> Value {
        let mut out = Map::new();
        out.insert("pid".into(), Value::from(self.pid));
        out.insert("image".into(), Value::from(self.image.clone()));
        out.insert("memory_kb".into(), Value::from(self.memory_kb));
        out.insert("uptime".into(), Value::from(self.uptime.clone()));
        out.insert("account_id".into(), Value::from(self.account_id.clone()));
        out.insert("account_label".into(), Value::from(self.account_label.clone()));
        Value::Object(out)
    }
}

struct Inner {
    accounts: Vec<Map<String, Value>>,
    settings: Map<String, Value>,
    log: VecDeque<LogEntry>,
    sessions: Vec<SessionRow>,
    busy: HashMap<String, String>,
    checking: bool,
}

pub struct App {
    inner: Mutex<Inner>,
    store: Store,
    api: Arc<dyn RobloxApi>,
    sessions: Arc<dyn SessionBackend>,
    /// `None` on a build without a launcher: the page is told so through `caps`.
    launcher: Option<Arc<Launcher>>,
    egress: Mutex<(String, Option<Instant>)>,
    network_lock: Mutex<()>,
}

fn ok() -> Value {
    let mut map = Map::new();
    map.insert("ok".into(), Value::from(true));
    Value::Object(map)
}

fn ok_with(pairs: Vec<(&str, Value)>) -> Value {
    let mut map = Map::new();
    map.insert("ok".into(), Value::from(true));
    for (key, value) in pairs {
        map.insert(key.to_string(), value);
    }
    Value::Object(map)
}

fn failure(message: impl Into<String>) -> Value {
    let mut map = Map::new();
    map.insert("ok".into(), Value::from(false));
    map.insert("error".into(), Value::from(message.into()));
    Value::Object(map)
}

impl App {
    pub fn new(
        mut store: Store,
        api: Arc<dyn RobloxApi>,
        sessions: Arc<dyn SessionBackend>,
        launcher: Option<Arc<Launcher>>,
    ) -> Arc<App> {
        let mut log = VecDeque::new();
        let accounts = match store.load_accounts() {
            Ok(mut accounts) => {
                for account in accounts.iter_mut() {
                    account::fill_defaults(account);
                }
                accounts
            }
            Err(error) => {
                log.push_back(LogEntry {
                    stamp: now_iso(),
                    level: "error".into(),
                    text: format!("Could not load accounts: {error}"),
                });
                Vec::new()
            }
        };
        let settings = store.load_settings();
        Arc::new(App {
            inner: Mutex::new(Inner {
                accounts,
                settings,
                log,
                sessions: Vec::new(),
                busy: HashMap::new(),
                checking: false,
            }),
            store,
            api,
            sessions,
            launcher,
            egress: Mutex::new((String::new(), None)),
            network_lock: Mutex::new(()),
        })
    }

    // -- helpers -------------------------------------------------------

    pub fn log(&self, level: &str, text: &str) {
        let level = match level {
            "error" | "warning" | "success" => level,
            _ => "info",
        };
        let entry = LogEntry {
            stamp: now_iso(),
            level: level.to_string(),
            text: redact(text, 400),
        };
        let mut inner = self.inner.lock().unwrap();
        inner.log.push_back(entry);
        while inner.log.len() > LOG_LIMIT {
            inner.log.pop_front();
        }
    }

    fn cached_fingerprint(&self, force: bool) -> String {
        let mut cache = self.egress.lock().unwrap();
        let fresh = match cache.1 {
            Some(stamp) => stamp.elapsed() < Duration::from_secs(45),
            None => false,
        };
        if force || !fresh {
            cache.0 = netid::fingerprint();
            cache.1 = Some(Instant::now());
        }
        cache.0.clone()
    }

    fn index_of(accounts: &[Map<String, Value>], id: &str) -> Option<usize> {
        accounts
            .iter()
            .position(|account| account::text(account, "id") == id)
    }

    /// Persist the list; an empty string means it worked.
    fn save_accounts(&self, accounts: &[Map<String, Value>]) -> String {
        match self.store.save_accounts(accounts) {
            Ok(()) => String::new(),
            Err(error) => {
                self.log("error", &format!("Could not save accounts: {error}"));
                format!("Could not save accounts: {error}")
            }
        }
    }

    fn save_settings(&self, settings: &Map<String, Value>) -> String {
        match self.store.save_settings(settings) {
            Ok(()) => String::new(),
            Err(error) => {
                self.log("error", &format!("Could not save settings: {error}"));
                format!("Could not save settings: {error}")
            }
        }
    }

    fn cookie_of(&self, account: &Map<String, Value>) -> Result<String, String> {
        let stored = account::text(account, "cookie_enc");
        if stored.is_empty() {
            return Err("That account has no stored cookie.".into());
        }
        self.store
            .crypto()
            .unprotect(&stored)
            .map_err(|error| error.to_string())
    }

    fn accounts_snapshot(&self) -> Vec<Map<String, Value>> {
        self.inner.lock().unwrap().accounts.clone()
    }

    // -- snapshot ------------------------------------------------------

    pub fn state(&self) -> Value {
        let fingerprint = self.cached_fingerprint(false);
        let (accounts, sessions, log, busy, checking, settings) = {
            let inner = self.inner.lock().unwrap();
            (
                inner.accounts.clone(),
                inner.sessions.clone(),
                inner.log.iter().cloned().collect::<Vec<_>>(),
                inner.busy.clone(),
                inner.checking,
                inner.settings.clone(),
            )
        };
        let network_changed = accounts
            .iter()
            .any(|account| network_changed_since_valid(account, &fingerprint));

        let mut view = Map::new();
        view.insert(
            "version".into(),
            Value::from(format!("{} (rust core 0.1)", APP_VERSION)),
        );
        view.insert("net".into(), Value::from(fingerprint));
        view.insert("network_changed".into(), Value::from(network_changed));
        view.insert(
            "accounts".into(),
            Value::Array(
                accounts
                    .iter()
                    .map(|account| {
                        let id = account::text(account, "id");
                        account::view(account, busy.get(&id).map(String::as_str).unwrap_or(""))
                    })
                    .collect(),
            ),
        );
        view.insert(
            "sessions".into(),
            Value::Array(sessions.iter().map(SessionRow::to_value).collect()),
        );
        let logs: Vec<Value> = log
            .iter()
            .rev()
            .take(80)
            .rev()
            .map(LogEntry::to_value)
            .collect();
        view.insert("log".into(), Value::Array(logs));
        let mut busy_map = Map::new();
        busy_map.insert("check".into(), Value::from(checking));
        view.insert("busy".into(), Value::Object(busy_map));
        // The page hides what this build cannot do instead of offering a button
        // that answers "not built yet".
        let mut caps = Map::new();
        caps.insert("launch".into(), Value::from(self.launcher.is_some()));
        caps.insert("relogin".into(), Value::from(false));
        caps.insert("end_session".into(), Value::from(true));
        view.insert("caps".into(), Value::Object(caps));
        let mut prefs = Map::new();
        prefs.insert(
            "theme".into(),
            settings
                .get("theme")
                .cloned()
                .unwrap_or_else(|| Value::from("midnight")),
        );
        prefs.insert(
            "language".into(),
            settings
                .get("language")
                .cloned()
                .unwrap_or_else(|| Value::from("en")),
        );
        prefs.insert(
            "animations".into(),
            settings
                .get("animations")
                .cloned()
                .unwrap_or(Value::from(true)),
        );
        view.insert("prefs".into(), Value::Object(prefs));
        Value::Object(view)
    }

    // -- actions -------------------------------------------------------

    /// `None` means the action does not exist (the server answers 404).
    pub fn action(self: &Arc<Self>, action: &str, payload: &Map<String, Value>) -> Option<Value> {
        match action {
            "add" => Some(self.add(payload)),
            "remove" => Some(self.remove(payload)),
            "check" => Some(self.check(payload)),
            "check_all" => Some(self.check_all()),
            "refresh_sessions" => Some(self.refresh_sessions()),
            "end_session" => Some(self.end_session(payload)),
            "set_pref" => Some(self.set_pref(payload)),
            "set_prefs" => Some(self.set_prefs(payload)),
            "relogin_expired" => Some(failure(
                "Re-login is not built into the Rust core yet; the Python build still has it.",
            )),
            "launch" => Some(self.launch(payload)),
            _ => None,
        }
    }

    fn add(&self, payload: &Map<String, Value>) -> Value {
        let label: String = payload
            .get("label")
            .and_then(Value::as_str)
            .unwrap_or("")
            .trim()
            .chars()
            .take(80)
            .collect();
        let raw = payload.get("cookie").and_then(Value::as_str).unwrap_or("");
        let cookie = match normalize_cookie(raw) {
            Ok(cookie) => cookie,
            Err(error) => return failure(error),
        };
        let verify = payload
            .get("verify")
            .and_then(Value::as_bool)
            .unwrap_or(true);
        let mut identity = None;
        if verify {
            let validation = {
                let _guard = self.network_lock.lock().unwrap();
                self.api.validate(&cookie)
            };
            match validation.status {
                Status::Valid => {
                    if let Some(user_id) = validation.user_id {
                        identity = Some((
                            user_id,
                            validation.username.clone(),
                            validation.display_name.clone(),
                        ));
                    }
                }
                Status::Expired => {
                    self.log(
                        "warning",
                        "That cookie was rejected by Roblox; saving it unverified.",
                    );
                }
                Status::Unknown => {
                    self.log(
                        "warning",
                        "Roblox did not answer; the cookie is saved unverified.",
                    );
                }
            }
        }
        let protected = match self.store.crypto().protect(&cookie) {
            Ok(value) => value,
            Err(error) => return failure(error.to_string()),
        };
        let account = account::new_account(&label, &protected, identity);
        let name = account::display_name(&account);
        let id = account::text(&account, "id");

        let snapshot = {
            let mut inner = self.inner.lock().unwrap();
            inner.accounts.push(account);
            inner.accounts.clone()
        };
        let problem = self.save_accounts(&snapshot);
        if !problem.is_empty() {
            // An account that only lives in memory would vanish on restart, so
            // refuse the add instead of showing it as saved.
            let mut inner = self.inner.lock().unwrap();
            inner.accounts.retain(|candidate| account::text(candidate, "id") != id);
            return failure(problem);
        }
        self.log("success", &format!("Added {name}"));
        ok_with(vec![("id", Value::from(id))])
    }

    fn remove(&self, payload: &Map<String, Value>) -> Value {
        let id = payload.get("id").and_then(Value::as_str).unwrap_or("");
        let (previous, next, name) = {
            let mut inner = self.inner.lock().unwrap();
            let index = match Self::index_of(&inner.accounts, id) {
                Some(index) => index,
                None => return failure("That account is gone."),
            };
            let previous = inner.accounts.clone();
            let name = account::display_name(&inner.accounts[index]);
            inner.accounts.remove(index);
            inner.busy.remove(id);
            (previous, inner.accounts.clone(), name)
        };
        let problem = self.save_accounts(&next);
        if !problem.is_empty() {
            self.inner.lock().unwrap().accounts = previous;
            return failure(problem);
        }
        self.log("warning", &format!("Removed {name}"));
        ok_with(vec![("message", Value::from(format!("Removed {name}")))])
    }

    fn check(self: &Arc<Self>, payload: &Map<String, Value>) -> Value {
        let id = payload
            .get("id")
            .and_then(Value::as_str)
            .unwrap_or("")
            .to_string();
        let cookie = {
            let inner = self.inner.lock().unwrap();
            let index = match Self::index_of(&inner.accounts, &id) {
                Some(index) => index,
                None => return failure("That account is gone."),
            };
            if inner.busy.contains_key(&id) {
                return ok_with(vec![("queued", Value::from(false))]);
            }
            match self.cookie_of(&inner.accounts[index]) {
                Ok(cookie) => cookie,
                Err(error) => return failure(error),
            }
        };
        let fingerprint = self.cached_fingerprint(true);
        self.inner
            .lock()
            .unwrap()
            .busy
            .insert(id.clone(), "checking".to_string());
        let app = Arc::clone(self);
        thread::spawn(move || {
            let validation = {
                let _guard = app.network_lock.lock().unwrap();
                app.api.validate(&cookie)
            };
            app.apply_result(&id, validation, &fingerprint);
        });
        ok_with(vec![("queued", Value::from(true))])
    }

    fn check_all(self: &Arc<Self>) -> Value {
        let (work, problems) = {
            let mut inner = self.inner.lock().unwrap();
            if inner.checking {
                return ok_with(vec![("queued", Value::from(false))]);
            }
            let mut work: Vec<(String, String)> = Vec::new();
            let mut problems: Vec<String> = Vec::new();
            for account in inner.accounts.iter() {
                let id = account::text(account, "id");
                if inner.busy.contains_key(&id) {
                    continue;
                }
                match self.cookie_of(account) {
                    Ok(cookie) => work.push((id, cookie)),
                    Err(error) => {
                        problems.push(format!("{}: {error}", account::display_name(account)));
                    }
                }
            }
            for (id, _cookie) in work.iter() {
                inner.busy.insert(id.clone(), "checking".to_string());
            }
            inner.checking = !work.is_empty();
            (work, problems)
        };
        for problem in problems {
            self.log("error", &problem);
        }
        if work.is_empty() {
            return ok_with(vec![
                ("queued", Value::from(false)),
                ("message", Value::from("No account available to check.")),
            ]);
        }
        let count = work.len() as u64;
        let fingerprint = self.cached_fingerprint(true);
        let app = Arc::clone(self);
        thread::spawn(move || {
            for (id, cookie) in work {
                let validation = {
                    let _guard = app.network_lock.lock().unwrap();
                    app.api.validate(&cookie)
                };
                app.apply_result(&id, validation, &fingerprint);
            }
            app.inner.lock().unwrap().checking = false;
        });
        ok_with(vec![
            ("queued", Value::from(true)),
            ("count", Value::from(count)),
        ])
    }

    fn apply_result(&self, id: &str, validation: Validation, fingerprint: &str) {
        let (message, level) = {
            let mut inner = self.inner.lock().unwrap();
            inner.busy.remove(id);
            let index = match Self::index_of(&inner.accounts, id) {
                Some(index) => index,
                None => return,
            };
            let name = account::display_name(&inner.accounts[index]);
            let stamp = now_iso();
            match validation.status {
                Status::Valid => {
                    let account = &mut inner.accounts[index];
                    account.insert("status".into(), Value::from("valid"));
                    account.insert("last_check".into(), Value::from(stamp.clone()));
                    if let Some(user_id) = validation.user_id {
                        account.insert("user_id".into(), Value::from(user_id));
                    }
                    if !validation.username.is_empty() {
                        account.insert("username".into(), Value::from(validation.username.clone()));
                    }
                    if !validation.display_name.is_empty() {
                        account.insert(
                            "display_name".into(),
                            Value::from(validation.display_name.clone()),
                        );
                    }
                    account.insert("last_valid_at".into(), Value::from(stamp));
                    account.insert("last_error".into(), Value::from(""));
                    if !fingerprint.is_empty() {
                        account.insert("valid_network".into(), Value::from(fingerprint.to_string()));
                    }
                    (format!("{name}: valid"), "success")
                }
                Status::Expired => {
                    let account = &mut inner.accounts[index];
                    account.insert("status".into(), Value::from("expired"));
                    account.insert("last_check".into(), Value::from(stamp));
                    account.insert("last_error".into(), Value::from(validation.error.clone()));
                    (
                        format!(
                            "{name}: expired — Roblox rejected this cookie. Sign in again in the \
                             window that has Web login."
                        ),
                        "error",
                    )
                }
                Status::Unknown => {
                    let account = &mut inner.accounts[index];
                    account.insert("status".into(), Value::from("unknown"));
                    account.insert("last_check".into(), Value::from(stamp));
                    let detail = if validation.error.is_empty() {
                        "no authoritative answer".to_string()
                    } else {
                        validation.error.clone()
                    };
                    (format!("{name}: inconclusive ({detail})"), "warning")
                }
            }
        };
        self.log(level, &message);
        let snapshot = self.accounts_snapshot();
        let _ = self.save_accounts(&snapshot);
    }

    fn refresh_sessions(&self) -> Value {
        let processes = match self.sessions.list() {
            Ok(processes) => processes,
            Err(error) => return failure(error),
        };
        let rows = {
            let inner = self.inner.lock().unwrap();
            processes
                .into_iter()
                .map(|process| {
                    let matched = inner.accounts.iter().find(|account| {
                        account.get("last_pid").and_then(Value::as_i64).unwrap_or(0) as u32
                            == process.pid
                    });
                    SessionRow {
                        pid: process.pid,
                        image: process.image,
                        memory_kb: process.memory_kb,
                        uptime: process.uptime,
                        account_id: matched.map(|item| account::text(item, "id")).unwrap_or_default(),
                        account_label: matched.map(account::display_name).unwrap_or_default(),
                    }
                })
                .collect::<Vec<_>>()
        };
        let count = rows.len() as u64;
        self.inner.lock().unwrap().sessions = rows;
        ok_with(vec![("count", Value::from(count))])
    }

    fn end_session(&self, payload: &Map<String, Value>) -> Value {
        // The page sends a number; a person typing a PID into a call or an older
        // client sends a string. Both are a PID, anything else is not.
        let pid = match pid_from(payload.get("pid")) {
            Some(pid) => pid,
            None => return failure("That PID is not a number."),
        };
        let matched = {
            let inner = self.inner.lock().unwrap();
            match inner.sessions.iter().find(|row| row.pid == pid) {
                Some(row) => row.account_id.clone(),
                None => return failure("That client is no longer running."),
            }
        };
        match self.sessions.end(pid) {
            Ok(message) => {
                let snapshot = {
                    let mut inner = self.inner.lock().unwrap();
                    inner.sessions.retain(|row| row.pid != pid);
                    if !matched.is_empty() {
                        if let Some(index) = Self::index_of(&inner.accounts, &matched) {
                            inner.accounts[index].insert("last_pid".into(), Value::from(0));
                        }
                    }
                    inner.accounts.clone()
                };
                let _ = self.save_accounts(&snapshot);
                self.log("warning", &format!("Ended pid {pid}"));
                ok_with(vec![("message", Value::from(message))])
            }
            Err(error) => {
                self.log("error", &format!("Could not end pid {pid}: {error}"));
                failure(error)
            }
        }
    }

    fn set_pref(&self, payload: &Map<String, Value>) -> Value {
        let key = payload.get("key").and_then(Value::as_str).unwrap_or("");
        if !["theme", "language", "animations"].contains(&key) {
            return failure("Unknown preference.");
        }
        let value = payload.get("value").cloned().unwrap_or(Value::Null);
        let normalised = match key {
            "animations" => Value::from(value.as_bool().unwrap_or(true)),
            _ => Value::from(
                value
                    .as_str()
                    .unwrap_or("")
                    .chars()
                    .take(40)
                    .collect::<String>(),
            ),
        };
        let (previous, settings) = {
            let mut inner = self.inner.lock().unwrap();
            let previous = inner.settings.get(key).cloned();
            inner.settings.insert(key.to_string(), normalised);
            (previous, inner.settings.clone())
        };
        let problem = self.save_settings(&settings);
        if !problem.is_empty() {
            let mut inner = self.inner.lock().unwrap();
            match previous {
                Some(value) => {
                    inner.settings.insert(key.to_string(), value);
                }
                None => {
                    inner.settings.remove(key);
                }
            }
            return failure(problem);
        }
        ok()
    }

    fn launch_settings(&self) -> LaunchSettings {
        let inner = self.inner.lock().unwrap();
        let text = |key: &str, fallback: &str| {
            inner
                .settings
                .get(key)
                .and_then(Value::as_str)
                .unwrap_or(fallback)
                .to_string()
        };
        let flag = |key: &str| {
            inner
                .settings
                .get(key)
                .and_then(Value::as_bool)
                .unwrap_or(true)
        };
        LaunchSettings {
            mode: text("launch_mode", "auto"),
            custom_exe: text("roblox_exe", ""),
            multi_instance: flag("multi_instance"),
            apply_773_fix: flag("apply_773_fix"),
        }
    }

    fn launch(self: &Arc<Self>, payload: &Map<String, Value>) -> Value {
        let launcher = match &self.launcher {
            Some(launcher) => Arc::clone(launcher),
            None => {
                return failure(
                    "Launching is not built into this Rust core build; use the Python build.",
                )
            }
        };
        let id = payload
            .get("id")
            .and_then(Value::as_str)
            .unwrap_or("")
            .to_string();
        let place = payload.get("place").and_then(Value::as_str).unwrap_or("");
        let job = payload.get("job").and_then(Value::as_str).unwrap_or("");
        let data = payload.get("data").and_then(Value::as_str).unwrap_or("");

        let (cookie, tracker, network_changed) = {
            let inner = self.inner.lock().unwrap();
            let index = match Self::index_of(&inner.accounts, &id) {
                Some(index) => index,
                None => return failure("That account is gone."),
            };
            if inner.busy.contains_key(&id) {
                return ok_with(vec![("queued", Value::from(false))]);
            }
            let account = &inner.accounts[index];
            let cookie = match self.cookie_of(account) {
                Ok(cookie) => cookie,
                Err(error) => return failure(error),
            };
            let tracker = account::text(account, "browser_tracker_id");
            let fingerprint = self.cached_fingerprint(true);
            let changed = network_changed_since_valid(account, &fingerprint);
            (cookie, tracker, changed)
        };
        if network_changed {
            return failure(
                "The network changed since this session was verified. Roblox can end the session \
                 when it is used from a new address — sign in again on the network you will keep \
                 using, then launch.",
            );
        }
        let target = match Target::new(place, job, data, &tracker) {
            Ok(target) => target,
            Err(error) => return failure(error),
        };
        let settings = self.launch_settings();
        let other_clients = self.inner.lock().unwrap().sessions.len();
        for note in launcher.preflight(&settings, other_clients) {
            self.log("warning", &note);
        }
        self.inner
            .lock()
            .unwrap()
            .busy
            .insert(id.clone(), "launching".to_string());
        let app = Arc::clone(self);
        thread::spawn(move || {
            let result = launcher.launch(&cookie, &target, &settings);
            app.apply_launch_result(&id, result, &cookie);
        });
        ok_with(vec![("queued", Value::from(true))])
    }

    fn apply_launch_result(
        &self,
        id: &str,
        result: Result<LaunchOutcome, String>,
        cookie: &str,
    ) {
        let name = {
            let mut inner = self.inner.lock().unwrap();
            inner.busy.remove(id);
            match Self::index_of(&inner.accounts, id) {
                Some(index) => account::display_name(&inner.accounts[index]),
                None => return,
            }
        };
        match result {
            Ok(outcome) => {
                let snapshot = {
                    let mut inner = self.inner.lock().unwrap();
                    if let Some(index) = Self::index_of(&inner.accounts, id) {
                        inner.accounts[index]
                            .insert("last_launch".into(), Value::from(now_iso()));
                        inner.accounts[index]
                            .insert("last_pid".into(), Value::from(outcome.pid));
                    }
                    inner.accounts.clone()
                };
                let _ = self.save_accounts(&snapshot);
                let pid = if outcome.pid == 0 {
                    "a new process".to_string()
                } else {
                    format!("pid {}", outcome.pid)
                };
                self.log(
                    "success",
                    &format!("{name}: launched via {} ({pid})", outcome.method),
                );
            }
            Err(message) => {
                // A rejected ticket is a hint, not proof: ask the identity
                // endpoint before touching the stored status.
                let validation = {
                    let _guard = self.network_lock.lock().unwrap();
                    self.api.validate(cookie)
                };
                let snapshot = {
                    let mut inner = self.inner.lock().unwrap();
                    if let Some(index) = Self::index_of(&inner.accounts, id) {
                        let account = &mut inner.accounts[index];
                        account.insert("last_error".into(), Value::from(message.clone()));
                        account.insert("last_check".into(), Value::from(now_iso()));
                        match validation.status {
                            Status::Expired => {
                                account.insert("status".into(), Value::from("expired"));
                            }
                            Status::Valid => {
                                account.insert("status".into(), Value::from("valid"));
                                account.insert("last_valid_at".into(), Value::from(now_iso()));
                            }
                            Status::Unknown => {
                                // Leave the previous status alone: an unclear
                                // answer must not flip a working account.
                            }
                        }
                    }
                    inner.accounts.clone()
                };
                let _ = self.save_accounts(&snapshot);
                self.log("error", &format!("{name}: launch failed — {message}"));
            }
        }
    }

    fn set_prefs(&self, payload: &Map<String, Value>) -> Value {
        for key in ["theme", "language", "animations"] {
            if let Some(value) = payload.get(key) {
                let mut single = Map::new();
                single.insert("key".into(), Value::from(key));
                single.insert("value".into(), value.clone());
                let result = self.set_pref(&single);
                if result.get("ok").and_then(Value::as_bool) != Some(true) {
                    return result;
                }
            }
        }
        ok_with(vec![("message", Value::from("Settings saved"))])
    }
}

fn pid_from(value: Option<&Value>) -> Option<u32> {
    let number = match value? {
        Value::Number(number) => number.as_u64()?,
        Value::String(text) => text.trim().parse::<u64>().ok()?,
        _ => return None,
    };
    if number == 0 || number > u32::MAX as u64 {
        return None;
    }
    Some(number as u32)
}

pub fn network_changed_since_valid(account: &Map<String, Value>, fingerprint: &str) -> bool {
    if fingerprint.is_empty() {
        return false;
    }
    let stored = account::text(account, "valid_network");
    !stored.is_empty() && stored != fingerprint
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::sessions::RobloxProcess;
    use crate::store::Store;
    use crate::testing::{scratch_dir, FakeApi, FakeExe, FakeSessions, FakeStarter, FakeTickets};

    fn app_with(api: FakeApi) -> Arc<App> {
        let store = Store::new(scratch_dir("app"), Box::new(crate::testing::dev_crypto()));
        App::new(
            store,
            Arc::new(api),
            Arc::new(FakeSessions::default()),
            None,
        )
    }

    fn app_with_launcher(
        api: FakeApi,
        tickets: Arc<FakeTickets>,
        starter: Arc<FakeStarter>,
    ) -> Arc<App> {
        let store = Store::new(scratch_dir("launch"), Box::new(crate::testing::dev_crypto()));
        let launcher = Arc::new(Launcher::new(tickets, starter, Arc::new(FakeExe)));
        App::new(
            store,
            Arc::new(api),
            Arc::new(FakeSessions::default()),
            Some(launcher),
        )
    }

    fn app_with_launcher_exe(
        api: FakeApi,
        tickets: Arc<FakeTickets>,
        starter: Arc<FakeStarter>,
        exe: Arc<dyn crate::launch::ExeFinder>,
    ) -> Arc<App> {
        let store = Store::new(scratch_dir("launch"), Box::new(crate::testing::dev_crypto()));
        let launcher = Arc::new(Launcher::new(tickets, starter, exe));
        App::new(
            store,
            Arc::new(api),
            Arc::new(FakeSessions::default()),
            Some(launcher),
        )
    }

    fn log_contains(app: &Arc<App>, needle: &str) -> bool {
        app.state()["log"]
            .as_array()
            .map(|entries| {
                entries
                    .iter()
                    .any(|entry| entry["text"].as_str().unwrap_or("").contains(needle))
            })
            .unwrap_or(false)
    }

    fn launch_payload(id: &str, place: &str) -> Map<String, Value> {
        let mut map = Map::new();
        map.insert("id".into(), Value::from(id));
        map.insert("place".into(), Value::from(place));
        map
    }

    #[test]
    fn state_never_contains_a_cookie() {
        let app = app_with(FakeApi::valid());
        let result = app
            .action(
                "add",
                &payload(&[("label", "Main"), ("cookie", "SECRET-COOKIE"), ("verify", "false")]),
            )
            .unwrap();
        assert_eq!(result["ok"], true, "{result}");
        let json = serde_json::to_string(&app.state()).unwrap();
        assert!(!json.contains("SECRET-COOKIE"), "{json}");
        assert!(!json.contains("cookie_enc"), "{json}");
    }

    #[test]
    fn an_empty_cookie_is_refused() {
        let app = app_with(FakeApi::valid());
        let result = app
            .action("add", &payload(&[("label", "x"), ("cookie", "   ")]))
            .unwrap();
        assert_eq!(result["ok"], false);
        assert!(app.state()["accounts"].as_array().unwrap().is_empty());
    }

    #[test]
    fn unknown_actions_are_refused() {
        let app = app_with(FakeApi::valid());
        assert!(app.action("os.exit", &Map::new()).is_none());
        assert!(app.action("launch", &Map::new()).is_some());
    }

    #[test]
    fn check_marks_the_account_valid() {
        let app = app_with(FakeApi::valid());
        let id = add_account(&app);
        app.action("check", &payload(&[("id", id.as_str())])).unwrap();
        wait_for(|| app.state()["accounts"][0]["status"] == "valid");
        assert_eq!(app.state()["accounts"][0]["username"], "tester");
    }

    #[test]
    fn check_marks_a_rejected_cookie_expired() {
        let app = app_with(FakeApi::expired());
        let id = add_account(&app);
        app.action("check", &payload(&[("id", id.as_str())])).unwrap();
        wait_for(|| app.state()["accounts"][0]["status"] == "expired");
    }

    #[test]
    fn a_network_error_stays_unknown() {
        let app = app_with(FakeApi::offline());
        let id = add_account(&app);
        app.action("check", &payload(&[("id", id.as_str())])).unwrap();
        wait_for(|| app.state()["accounts"][0]["status"] == "unknown");
    }

    #[test]
    fn removing_an_account_forgets_it() {
        let app = app_with(FakeApi::valid());
        let id = add_account(&app);
        let result = app.action("remove", &payload(&[("id", id.as_str())])).unwrap();
        assert_eq!(result["ok"], true);
        assert!(app.state()["accounts"].as_array().unwrap().is_empty());
        let again = app.action("remove", &payload(&[("id", id.as_str())])).unwrap();
        assert_eq!(again["ok"], false);
    }

    #[test]
    fn sessions_match_through_the_last_pid() {
        let store = Store::new(scratch_dir("sessions"), Box::new(crate::testing::dev_crypto()));
        let sessions = FakeSessions::with(vec![RobloxProcess {
            pid: 4242,
            image: "RobloxPlayerBeta.exe".into(),
            memory_kb: 2048,
            uptime: String::new(),
        }]);
        let app = App::new(store, Arc::new(FakeApi::valid()), Arc::new(sessions), None);
        add_account(&app);
        app.inner
            .lock()
            .unwrap()
            .accounts[0]
            .insert("last_pid".into(), Value::from(4242));
        app.action("refresh_sessions", &Map::new()).unwrap();
        let state = app.state();
        let rows = state["sessions"].as_array().unwrap();
        assert_eq!(rows.len(), 1);
        assert_eq!(rows[0]["pid"], 4242);
        assert_eq!(rows[0]["account_label"], "Main");
        let result = app
            .action("end_session", &payload(&[("pid", "4242")]))
            .unwrap();
        assert_eq!(result["ok"], true, "{result}");
        assert!(app.state()["sessions"].as_array().unwrap().is_empty());
    }

    #[test]
    fn ending_an_unknown_pid_is_refused() {
        let app = app_with(FakeApi::valid());
        let result = app
            .action("end_session", &payload(&[("pid", "999")]))
            .unwrap();
        assert_eq!(result["ok"], false);
    }

    #[test]
    fn a_pid_is_read_from_a_number_or_a_string_but_never_guessed() {
        assert_eq!(pid_from(Some(&Value::from(4242))), Some(4242));
        assert_eq!(pid_from(Some(&Value::from("4242"))), Some(4242));
        assert_eq!(pid_from(Some(&Value::from(" 4242 "))), Some(4242));
        assert_eq!(pid_from(Some(&Value::from(0))), None);
        assert_eq!(pid_from(Some(&Value::from(-1))), None);
        assert_eq!(pid_from(Some(&Value::from("kill"))), None);
        assert_eq!(pid_from(Some(&Value::from(4_294_967_296u64))), None);
        assert_eq!(pid_from(None), None);
    }

    #[test]
    fn prefs_are_validated_and_saved() {
        let app = app_with(FakeApi::valid());
        let result = app
            .action("set_pref", &payload(&[("key", "theme"), ("value", "forest")]))
            .unwrap();
        assert_eq!(result["ok"], true);
        assert_eq!(app.state()["prefs"]["theme"], "forest");
        let bad = app
            .action("set_pref", &payload(&[("key", "not_a_setting"), ("value", "x")]))
            .unwrap();
        assert_eq!(bad["ok"], false);
    }

    #[test]
    fn features_that_are_not_ported_say_so() {
        let app = app_with(FakeApi::valid());
        let relogin = app.action("relogin_expired", &Map::new()).unwrap();
        assert_eq!(relogin["ok"], false);
        assert!(relogin["error"].as_str().unwrap().contains("not built"));
        // A build without a launcher says that too, instead of pretending.
        let launch = app.action("launch", &launch_payload("x", "12345")).unwrap();
        assert_eq!(launch["ok"], false);
        assert!(launch["error"].as_str().unwrap().contains("not built"));
        assert_eq!(app.state()["caps"]["launch"], false);
    }

    #[test]
    fn a_launcher_is_advertised_and_starts_the_client_directly() {
        let starter = Arc::new(FakeStarter::default());
        let app = app_with_launcher(FakeApi::valid(), FakeTickets::ok("ticket-1"), Arc::clone(&starter));
        assert_eq!(app.state()["caps"]["launch"], true);
        let id = add_account(&app);
        let result = app.action("launch", &launch_payload(&id, "https://www.roblox.com/games/920587237/Adopt-Me")).unwrap();
        assert_eq!(result["ok"], true, "{result}");
        wait_for(|| log_contains(&app, "launched via direct"));
        // Direct is the default: a protocol handler that points at the old
        // bootstrapper would close the other clients.
        let args = starter.direct_args.lock().unwrap().clone();
        assert_eq!(args.len(), 1, "the client is started directly");
        assert_eq!(&args[0][..3], &["--app".to_string(), "-t".to_string(), "ticket-1".to_string()]);
        assert!(args[0][4].starts_with("https://www.roblox.com/Game/PlaceLauncher.ashx?"));
        assert!(args[0][4].contains("placeId=920587237"));
        assert!(starter.protocol_urls.lock().unwrap().is_empty());
        assert_eq!(app.state()["accounts"][0]["last_pid"], 4321);
        assert!(app.state()["log"].as_array().unwrap().iter().any(|entry| {
            entry["text"].as_str().unwrap_or("").contains("launched via direct")
        }));
    }

    #[test]
    fn the_protocol_is_used_when_it_is_asked_for() {
        let starter = Arc::new(FakeStarter::default());
        let app = app_with_launcher(FakeApi::valid(), FakeTickets::ok("ticket-1"), Arc::clone(&starter));
        app.inner
            .lock()
            .unwrap()
            .settings
            .insert("launch_mode".into(), Value::from("protocol"));
        let id = add_account(&app);
        app.action("launch", &launch_payload(&id, "920587237")).unwrap();
        wait_for(|| log_contains(&app, "launched via protocol"));
        let urls = starter.protocol_urls.lock().unwrap().clone();
        assert_eq!(urls.len(), 1);
        assert!(urls[0].starts_with("roblox-player:1+launchmode:play+gameinfo:ticket-1"));
        // The join URL is escaped as one `placelauncherurl:` value.
        assert!(urls[0].contains("placelauncherurl:https%3A%2F%2Fwww.roblox.com"));
        assert!(urls[0].contains("placeId%3D920587237"));
        assert_eq!(app.state()["accounts"][0]["last_pid"], 0, "a shell launch has no pid");
        assert!(starter.direct_args.lock().unwrap().is_empty());
        assert!(app.state()["log"].as_array().unwrap().iter().any(|entry| {
            entry["text"].as_str().unwrap_or("").contains("launched via protocol")
        }));
    }

    #[test]
    fn auto_still_launches_through_the_protocol_when_no_client_is_installed() {
        // `auto` prefers direct, but a missing executable is not fatal there: the
        // shell can still open the link.
        let starter = Arc::new(FakeStarter::default());
        let app = app_with_launcher_exe(
            FakeApi::valid(),
            FakeTickets::ok("ticket-1"),
            Arc::clone(&starter),
            Arc::new(crate::testing::MissingExe),
        );
        let id = add_account(&app);
        app.action("launch", &launch_payload(&id, "12345")).unwrap();
        wait_for(|| starter.protocol_urls.lock().unwrap().len() == 1);
        assert!(starter.protocol_urls.lock().unwrap()[0].contains("placeId%3D12345"));
        assert!(starter.direct_args.lock().unwrap().is_empty());
        let state = app.state();
        assert_eq!(state["accounts"][0]["last_launch"].as_str().unwrap_or("").is_empty(), false);
    }

    #[test]
    fn a_rejected_ticket_is_confirmed_before_it_expires_an_account() {
        // The identity endpoint still says the cookie is good, so a 401 from the
        // ticket endpoint must not log the account out.
        let app = app_with_launcher(
            FakeApi::valid(),
            FakeTickets::rejected(),
            Arc::new(FakeStarter::default()),
        );
        let id = add_account(&app);
        app.action("launch", &launch_payload(&id, "12345")).unwrap();
        wait_for(|| {
            app.state()["log"]
                .as_array()
                .map(|entries| {
                    entries
                        .iter()
                        .any(|entry| entry["text"].as_str().unwrap_or("").contains("launch failed"))
                })
                .unwrap_or(false)
        });
        let state = app.state();
        assert_eq!(state["accounts"][0]["status"], "valid");
        // `last_error` is stored but not published to the page, so it is read here.
        let stored = app.inner.lock().unwrap().accounts[0]
            .get("last_error")
            .and_then(|value| value.as_str())
            .unwrap_or("")
            .to_string();
        assert!(stored.contains("401"), "{stored}");
    }

    #[test]
    fn a_dead_cookie_is_marked_expired_when_the_identity_endpoint_agrees() {
        let app = app_with_launcher(
            FakeApi::expired(),
            FakeTickets::rejected(),
            Arc::new(FakeStarter::default()),
        );
        let id = add_account(&app);
        app.action("launch", &launch_payload(&id, "12345")).unwrap();
        wait_for(|| app.state()["accounts"][0]["status"] == "expired");
    }

    #[test]
    fn a_protocol_failure_falls_back_to_the_executable() {
        let starter = Arc::new(FakeStarter::failing_protocol());
        let app = app_with_launcher(FakeApi::valid(), FakeTickets::ok("ticket-2"), Arc::clone(&starter));
        let id = add_account(&app);
        app.action("launch", &launch_payload(&id, "12345")).unwrap();
        wait_for(|| app.state()["accounts"][0]["last_pid"] == 4321);
        let args = starter.direct_args.lock().unwrap().clone();
        assert_eq!(args.len(), 1);
        assert_eq!(args[0][0], "--app");
        assert!(args[0].contains(&"ticket-2".to_string()));
    }

    #[test]
    fn launching_without_a_place_is_refused() {
        let app = app_with_launcher(
            FakeApi::valid(),
            FakeTickets::ok("t"),
            Arc::new(FakeStarter::default()),
        );
        let id = add_account(&app);
        for place in ["", "   ", "https://evil.example/games/1"] {
            let result = app.action("launch", &launch_payload(&id, place)).unwrap();
            assert_eq!(result["ok"], false, "place {place:?} should be refused");
        }
    }

    // -- helpers -------------------------------------------------------

    fn payload(pairs: &[(&str, &str)]) -> Map<String, Value> {
        let mut map = Map::new();
        for (key, value) in pairs {
            map.insert(key.to_string(), Value::from(*value));
        }
        map
    }

    fn add_account(app: &Arc<App>) -> String {
        let result = app
            .action(
                "add",
                &payload(&[("label", "Main"), ("cookie", "test-cookie"), ("verify", "false")]),
            )
            .unwrap();
        assert_eq!(result["ok"], true, "{result}");
        result["id"].as_str().unwrap().to_string()
    }

    fn wait_for(condition: impl Fn() -> bool) {
        let deadline = Instant::now() + Duration::from_secs(5);
        while Instant::now() < deadline {
            if condition() {
                return;
            }
            thread::sleep(Duration::from_millis(10));
        }
        panic!("condition never became true");
    }
}
