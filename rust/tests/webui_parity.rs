//! The Rust core must serve the real page, not a copy of it.
//!
//! These checks are deliberately about the files in `ram_app/webui`: if the page
//! starts loading a new script, or the client starts calling a new endpoint, this
//! test fails before a release does.

use std::collections::HashMap;
use std::path::PathBuf;
use std::sync::Arc;

use ram_core::app::App;
use ram_core::server::{Headers, Server};
use ram_core::store::Store;
use ram_core::testing::{dev_crypto, scratch_dir, FakeApi, FakeSessions};

fn page_root() -> PathBuf {
    PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../ram_app/webui")
}

fn server() -> Arc<Server> {
    let app = App::new(
        Store::new(scratch_dir("parity"), Box::new(dev_crypto())),
        Arc::new(FakeApi::valid()),
        Arc::new(FakeSessions::default()),
        None,
    );
    let (server, _listener) = Server::bind(
        "127.0.0.1:0".parse().unwrap(),
        app,
        "parity-token".into(),
        page_root(),
        Vec::new(),
    )
    .expect("bind");
    Arc::new(server)
}

/// Every `src="..."` / `href="..."` in the page, in order, skipping absolute URLs.
fn referenced_files(html: &str) -> Vec<String> {
    let mut found = Vec::new();
    for attribute in ["src=\"", "href=\""] {
        let mut rest = html;
        while let Some(index) = rest.find(attribute) {
            rest = &rest[index + attribute.len()..];
            let end = match rest.find('"') {
                Some(end) => end,
                None => break,
            };
            let value = &rest[..end];
            if !value.contains("://") && !value.starts_with('#') && !value.starts_with("data:") {
                found.push(value.trim_start_matches("./").to_string());
            }
        }
    }
    found
}

#[test]
fn every_file_the_page_asks_for_is_served() {
    let root = page_root();
    let html = std::fs::read_to_string(root.join("index.html")).expect("index.html");
    let files = referenced_files(&html);
    assert!(
        files.iter().any(|file| file.ends_with("js/main.js")),
        "the page should load its ES module entry point: {files:?}"
    );
    let server = server();
    let headers: Headers = [("host".to_string(), format!("127.0.0.1:{}", server.port))]
        .into_iter()
        .collect();
    for file in files {
        assert!(
            root.join(&file).is_file(),
            "index.html points at {file}, which is not in the page folder"
        );
        let response = server.handle("GET", &format!("/{file}"), &headers, b"");
        assert_eq!(response.status, 200, "{file} was not served");
        assert!(!response.body.is_empty(), "{file} was served empty");
    }
}

#[test]
fn the_client_and_the_server_agree_on_the_endpoints() {
    let root = page_root();
    let api = std::fs::read_to_string(root.join("js/api.js")).expect("api.js");
    for needed in ["api/state", "api/action", "X-RAM-Token"] {
        assert!(
            api.contains(needed),
            "js/api.js no longer mentions {needed}; the Rust bridge expects it"
        );
    }
    let server = server();
    let host = format!("127.0.0.1:{}", server.port);
    let mut headers: Headers = HashMap::new();
    headers.insert("host".into(), host);
    headers.insert("x-ram-token".into(), "parity-token".into());
    assert_eq!(server.handle("GET", "/api/state", &headers, b"").status, 200);
    let body = br#"{"action":"refresh_sessions"}"#;
    let mut post_headers = headers.clone();
    post_headers.insert("origin".into(), format!("http://127.0.0.1:{}", server.port));
    assert_eq!(
        server.handle("POST", "/api/action", &post_headers, body).status,
        200
    );
}

#[test]
fn the_page_still_declares_its_viewport_and_a_module_entry_point() {
    let html = std::fs::read_to_string(page_root().join("index.html")).expect("index.html");
    assert!(
        html.contains("name=\"viewport\""),
        "the page must stay responsive"
    );
    assert!(
        html.contains("type=\"module\""),
        "the page must keep its ES module entry point"
    );
    // No inline handler attributes: the CSP-free design still keeps JS in files.
    assert!(!html.contains("onclick="), "inline handlers came back");
}

#[test]
fn the_state_keys_match_what_the_client_reads() {
    // The client reads these names out of the snapshot; renaming one here without
    // renaming it there is a silent break, so both sides are pinned.
    let root = page_root();
    let scripts: Vec<PathBuf> = ["state.js", "ui.js", "main.js"]
        .iter()
        .map(|name| root.join("js").join(name))
        .collect();
    let mut client = String::new();
    for script in scripts {
        client.push_str(&std::fs::read_to_string(script).expect("client script"));
    }
    let state = server().app.state();
    for key in ["accounts", "sessions", "log", "busy", "prefs", "net"] {
        assert!(state.get(key).is_some(), "server has no {key}");
        assert!(client.contains(key), "the client never reads {key}");
    }
}
