//! The HTTP contract, over a real socket, using the headline page files.
//!
//! These tests speak the wire protocol by hand rather than through a client, so
//! what is checked is exactly what a browser would send.

use std::io::{Read, Write};
use std::net::{SocketAddr, TcpStream};
use std::path::PathBuf;
use std::sync::Arc;
use std::thread;
use std::time::Duration;

use ram_core::app::App;
use ram_core::server::Server;
use ram_core::store::Store;
use ram_core::testing::{dev_crypto, scratch_dir, FakeApi, FakeSessions};

const TOKEN: &str = "test-token-0123456789";

struct Harness {
    address: SocketAddr,
    app: Arc<App>,
    web_root: PathBuf,
    _server: Arc<Server>,
}

fn page_root() -> PathBuf {
    PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../ram_app/webui")
}

impl Harness {
    fn start() -> Harness {
        let app = App::new(
            Store::new(scratch_dir("bridge"), Box::new(dev_crypto())),
            Arc::new(FakeApi::valid()),
            Arc::new(FakeSessions::default()),
            None,
        );
        let web_root = page_root();
        let (server, listener) = Server::bind(
            "127.0.0.1:0".parse().unwrap(),
            Arc::clone(&app),
            TOKEN.to_string(),
            web_root.clone(),
            Vec::new(),
        )
        .expect("bind");
        let address = listener.local_addr().unwrap();
        let server = Arc::new(server);
        let serving = Arc::clone(&server);
        thread::spawn(move || serving.serve(listener));
        // Give the accept loop a moment on a cold CI box.
        thread::sleep(Duration::from_millis(50));
        Harness {
            address,
            app,
            web_root,
            _server: server,
        }
    }

    fn send(&self, raw: &[u8]) -> Reply {
        let mut stream = TcpStream::connect(self.address).expect("connect");
        stream.set_read_timeout(Some(Duration::from_secs(10))).unwrap();
        stream.write_all(raw).expect("write");
        stream.flush().unwrap();
        // Half-close, so the server never waits for a body the client promised
        // and did not send.
        let _ = stream.shutdown(std::net::Shutdown::Write);
        let mut buffer = Vec::new();
        let _ = stream.read_to_end(&mut buffer);
        Reply::parse(&buffer)
    }

    fn get(&self, target: &str, token: Option<&str>) -> Reply {
        let mut request = format!(
            "GET {target} HTTP/1.1\r\nHost: {}\r\nConnection: close\r\n",
            self.address
        );
        if let Some(token) = token {
            request.push_str(&format!("X-RAM-Token: {token}\r\n"));
        }
        request.push_str("\r\n");
        self.send(request.as_bytes())
    }

    fn post(&self, body: &str, token: &str) -> Reply {
        let request = format!(
            "POST /api/action HTTP/1.1\r\nHost: {}\r\nX-RAM-Token: {token}\r\n\
             Origin: http://{}\r\nContent-Type: application/json\r\n\
             Content-Length: {}\r\nConnection: close\r\n\r\n{body}",
            self.address,
            self.address,
            body.len()
        );
        self.send(request.as_bytes())
    }
}

struct Reply {
    status: u16,
    headers: Vec<(String, String)>,
    body: Vec<u8>,
}

impl Reply {
    fn parse(raw: &[u8]) -> Reply {
        let split = raw
            .windows(4)
            .position(|window| window == b"\r\n\r\n")
            .unwrap_or(raw.len());
        let head = String::from_utf8_lossy(&raw[..split]).to_string();
        let body = raw.get(split + 4..).unwrap_or(&[]).to_vec();
        let mut lines = head.lines();
        let status = lines
            .next()
            .and_then(|line| line.split_whitespace().nth(1))
            .and_then(|code| code.parse().ok())
            .unwrap_or(0);
        let headers = lines
            .filter_map(|line| line.split_once(':'))
            .map(|(key, value)| (key.trim().to_ascii_lowercase(), value.trim().to_string()))
            .collect();
        Reply {
            status,
            headers,
            body,
        }
    }

    fn json(&self) -> serde_json::Value {
        serde_json::from_slice(&self.body)
            .unwrap_or_else(|error| panic!("body is not JSON ({error}): {:?}", String::from_utf8_lossy(&self.body)))
    }

    fn header(&self, name: &str) -> Option<&str> {
        self.headers
            .iter()
            .find(|(key, _)| key == name)
            .map(|(_, value)| value.as_str())
    }
}

#[test]
fn the_page_is_only_served_with_its_token() {
    let harness = Harness::start();
    assert_eq!(harness.get("/", None).status, 401);
    let page = harness.get(&format!("/?t={TOKEN}"), None);
    assert_eq!(page.status, 200);
    assert_eq!(page.header("content-type"), Some("text/html; charset=utf-8"));
    assert!(page.header("content-security-policy").is_none());
    assert_eq!(page.header("x-frame-options"), Some("DENY"));
    assert_eq!(page.header("cache-control"), Some("no-store"));
    let expected = std::fs::read(harness.web_root.join("index.html")).unwrap();
    assert_eq!(page.body, expected, "the served page is the file on disk");
}

#[test]
fn state_needs_the_header_and_carries_everything_the_page_reads() {
    let harness = Harness::start();
    assert_eq!(harness.get("/api/state", None).status, 401);
    assert_eq!(harness.get("/api/state", Some("wrong")).status, 401);
    let reply = harness.get("/api/state", Some(TOKEN));
    assert_eq!(reply.status, 200);
    let state = reply.json();
    for key in [
        "version",
        "net",
        "network_changed",
        "accounts",
        "sessions",
        "log",
        "busy",
        "prefs",
    ] {
        assert!(state.get(key).is_some(), "state is missing {key}");
    }
    for key in ["version", "net", "network_changed", "accounts", "sessions", "log", "busy", "prefs", "caps"]
    {
        assert!(state.get(key).is_some(), "state is missing {key}");
    }
    // Honest advertisement: the page must not offer launch or re-login here.
    assert_eq!(state["caps"]["launch"], false);
    assert_eq!(state["caps"]["relogin"], false);
    assert!(state["accounts"].is_array());
    assert!(state["prefs"]["theme"].is_string());
    assert!(state["busy"]["check"].is_boolean());
}

#[test]
fn adding_an_account_through_the_api_never_echoes_the_cookie() {
    let harness = Harness::start();
    let cookie = "_|WARNING:-DO-NOT-SHARE-THIS.--integration-secret";
    let body = serde_json::json!({
        "action": "add",
        "label": "Main",
        "cookie": cookie,
        "verify": false,
    })
    .to_string();
    let reply = harness.post(&body, TOKEN);
    assert_eq!(reply.status, 200);
    let result = reply.json();
    assert_eq!(result["ok"], true, "{result}");
    assert!(result["id"].is_string());

    let state = harness.get("/api/state", Some(TOKEN)).json();
    let accounts = state["accounts"].as_array().unwrap();
    assert_eq!(accounts.len(), 1);
    assert_eq!(accounts[0]["label"], "Main");
    assert!(!state.to_string().contains("integration-secret"));

    let id = result["id"].as_str().unwrap().to_string();
    let remove = serde_json::json!({"action": "remove", "id": id}).to_string();
    assert_eq!(harness.post(&remove, TOKEN).json()["ok"], true);
    assert!(harness.get("/api/state", Some(TOKEN)).json()["accounts"]
        .as_array()
        .unwrap()
        .is_empty());
}

#[test]
fn bad_actions_and_bad_bodies_are_answered_precisely() {
    let harness = Harness::start();
    let unknown = harness.post(r#"{"action":"os.exit"}"#, TOKEN);
    assert_eq!(unknown.status, 404);
    assert!(unknown.json()["error"].as_str().unwrap().contains("os.exit"));
    assert_eq!(harness.post("not json", TOKEN).status, 400);
    assert_eq!(harness.post(r#"{"action":"refresh_sessions"}"#, "wrong").status, 401);
    // A cross-origin form post is refused even with the right token.
    let body = r#"{"action":"check_all"}"#;
    let hostile = format!(
        "POST /api/action HTTP/1.1\r\nHost: {}\r\nX-RAM-Token: {TOKEN}\r\n\
         Origin: http://evil.example\r\nContent-Length: {}\r\n\r\n{body}",
        harness.address,
        body.len()
    );
    assert_eq!(harness.send(hostile.as_bytes()).status, 403);
    // A body that is shorter than its Content-Length is answered, not waited on.
    let truncated = format!(
        "POST /api/action HTTP/1.1\r\nHost: {}\r\nX-RAM-Token: {TOKEN}\r\n\
         Content-Length: 400\r\n\r\n{{\"action\":",
        harness.address
    );
    assert_eq!(harness.send(truncated.as_bytes()).status, 400);
    // A missing action name is a 404, not a crash.
    assert_eq!(harness.post("{}", TOKEN).status, 404);
}

#[test]
fn the_assets_the_page_needs_are_reachable() {
    let harness = Harness::start();
    for relative in ["css/app.css", "js/main.js", "js/api.js", "js/ui.js", "js/state.js"] {
        let reply = harness.get(&format!("/{relative}"), None);
        assert_eq!(reply.status, 200, "{relative} should be served");
        let expected = std::fs::read(harness.web_root.join(relative)).unwrap();
        assert_eq!(reply.body, expected, "{relative} bytes differ");
        if relative.ends_with(".css") {
            assert_eq!(reply.header("content-type"), Some("text/css; charset=utf-8"));
        } else {
            assert_eq!(
                reply.header("content-type"),
                Some("text/javascript; charset=utf-8")
            );
        }
    }
}

#[test]
fn nothing_outside_the_page_folder_can_be_read() {
    let harness = Harness::start();
    for attempt in [
        "/../Cargo.toml",
        "/..%2fCargo.toml",
        "/%2e%2e/%2e%2e/Cargo.toml",
        "/Cargo.toml",
        "/index.html.bak",
        "/tests/fixtures/accounts_python.json",
    ] {
        let reply = harness.get(attempt, None);
        assert_eq!(reply.status, 404, "{attempt} was served");
    }
}

#[test]
fn a_check_runs_in_the_background_and_shows_up_in_the_state() {
    let harness = Harness::start();
    let body = serde_json::json!({
        "action": "add",
        "label": "Checked",
        "cookie": "test-cookie",
        "verify": false,
    })
    .to_string();
    let id = harness.post(&body, TOKEN).json()["id"]
        .as_str()
        .unwrap()
        .to_string();
    let check = serde_json::json!({"action": "check", "id": id}).to_string();
    assert_eq!(harness.post(&check, TOKEN).json()["ok"], true);

    let deadline = std::time::Instant::now() + Duration::from_secs(5);
    loop {
        let state = harness.get("/api/state", Some(TOKEN)).json();
        if state["accounts"][0]["status"] == "valid" {
            break;
        }
        assert!(std::time::Instant::now() < deadline, "check never finished");
        thread::sleep(Duration::from_millis(20));
    }
    assert!(harness.app.state()["log"].as_array().unwrap().len() >= 1);
}

#[test]
fn a_second_run_on_the_same_profile_sees_the_same_accounts() {
    // Two `App`s over one data folder is what a restart looks like.
    let dir = scratch_dir("restart");
    let web_root = page_root();
    let start = |dir: PathBuf| -> Arc<App> {
        App::new(
            Store::new(dir, Box::new(dev_crypto())),
            Arc::new(FakeApi::valid()),
            Arc::new(FakeSessions::default()),
            None,
        )
    };
    let first = start(dir.clone());
    let mut payload = serde_json::Map::new();
    payload.insert("label".into(), serde_json::json!("Main"));
    payload.insert("cookie".into(), serde_json::json!("cookie-value"));
    payload.insert("verify".into(), serde_json::json!(false));
    assert_eq!(first.action("add", &payload).unwrap()["ok"], true);
    drop(first);

    let second = start(dir);
    let state = second.state();
    let accounts = state["accounts"].as_array().unwrap();
    assert_eq!(accounts.len(), 1);
    assert_eq!(accounts[0]["label"], "Main");
    let _ = web_root;
}
