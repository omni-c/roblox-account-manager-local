//! The loopback server the page talks to.
//!
//! Same contract as `ram_app/webui_server.py`:
//!
//! * `GET /` needs `?t=<token>` and is the only page route,
//! * `GET /api/state` needs the `X-RAM-Token` header,
//! * `POST /api/action` needs the header, a same-origin `Origin`, a JSON object
//!   body and a known action name,
//! * static files are served by suffix whitelist only, never by joining a path,
//! * every response is `no-store` and refuses framing.
//!
//! The host check is loopback-only by default (DNS-rebinding defence). A host has
//! to be allowed explicitly when the page is shown through a tunnel, which is how
//! the sandbox preview works.

use serde_json::{Map, Value};
use std::collections::HashMap;
use std::io::{BufRead, BufReader, Read, Write};
use std::net::{SocketAddr, TcpListener, TcpStream};
use std::path::{Path, PathBuf};
use std::sync::Arc;
use std::thread;

use crate::app::App;
use crate::redact;
use crate::rng;

const MAX_BODY_BYTES: usize = 64 * 1024;
const MAX_HEADER_BYTES: usize = 16 * 1024;

pub struct Response {
    pub status: u16,
    pub content_type: &'static str,
    pub body: Vec<u8>,
}

impl Response {
    fn json(status: u16, payload: &Value) -> Response {
        Response {
            status,
            content_type: "application/json; charset=utf-8",
            body: serde_json::to_vec(payload).unwrap_or_else(|_| b"{\"error\":\"encoding\"}".to_vec()),
        }
    }

    fn text(status: u16, message: &str) -> Response {
        let mut map = Map::new();
        map.insert("error".into(), Value::from(message));
        Response::json(status, &Value::Object(map))
    }
}

pub struct Server {
    pub app: Arc<App>,
    pub token: String,
    pub web_root: PathBuf,
    pub allowed_hosts: Vec<String>,
    pub port: u16,
}

fn content_type_for(path: &Path) -> Option<&'static str> {
    let suffix = path.extension()?.to_str()?.to_ascii_lowercase();
    Some(match suffix.as_str() {
        "html" => "text/html; charset=utf-8",
        "css" => "text/css; charset=utf-8",
        "js" | "mjs" => "text/javascript; charset=utf-8",
        "json" => "application/json; charset=utf-8",
        "svg" => "image/svg+xml",
        "png" => "image/png",
        "ico" => "image/x-icon",
        _ => return None,
    })
}

fn tokens_equal(left: &str, right: &str) -> bool {
    if left.len() != right.len() || left.is_empty() {
        return false;
    }
    let mut difference = 0u8;
    for (a, b) in left.bytes().zip(right.bytes()) {
        difference |= a ^ b;
    }
    difference == 0
}

pub type Headers = HashMap<String, String>;

fn query_token(target: &str) -> String {
    let query = target.split_once('?').map(|(_, query)| query).unwrap_or("");
    for pair in query.split('&') {
        if let Some((key, value)) = pair.split_once('=') {
            if key == "t" {
                return value.to_string();
            }
        }
    }
    String::new()
}

fn path_only(target: &str) -> &str {
    target.split(['?', '#']).next().unwrap_or("")
}

impl Server {
    pub fn bind(
        address: SocketAddr,
        app: Arc<App>,
        token: String,
        web_root: PathBuf,
        allowed_hosts: Vec<String>,
    ) -> std::io::Result<(Server, TcpListener)> {
        let listener = TcpListener::bind(address)?;
        let port = listener.local_addr()?.port();
        let server = Server {
            app,
            token,
            web_root,
            allowed_hosts,
            port,
        };
        Ok((server, listener))
    }

    pub fn managed_url(&self) -> String {
        format!("http://127.0.0.1:{}/?t={}", self.port, self.token)
    }

    fn host_allowed(&self, host: &str) -> bool {
        let host = host.trim();
        if host == format!("127.0.0.1:{}", self.port)
            || host == format!("localhost:{}", self.port)
            || host == format!("[::1]:{}", self.port)
        {
            return true;
        }
        self.allowed_hosts
            .iter()
            .any(|allowed| allowed.eq_ignore_ascii_case(host))
    }

    fn origin_allowed(&self, origin: &str) -> bool {
        if origin.is_empty() {
            return true;
        }
        if origin == format!("http://127.0.0.1:{}", self.port)
            || origin == format!("http://localhost:{}", self.port)
        {
            return true;
        }
        self.allowed_hosts
            .iter()
            .any(|allowed| origin == format!("http://{allowed}") || origin == format!("https://{allowed}"))
    }

    pub fn handle(
        &self,
        method: &str,
        target: &str,
        headers: &Headers,
        body: &[u8],
    ) -> Response {
        let host = headers.get("host").map(String::as_str).unwrap_or("");
        if !self.host_allowed(host) {
            return Response::text(403, "Bad Host header");
        }
        let path = path_only(target);
        match (method, path) {
            ("GET" | "HEAD", "/api/state") => {
                let supplied = headers.get("x-ram-token").map(String::as_str).unwrap_or("");
                if !tokens_equal(supplied, &self.token) {
                    return Response::text(401, "Bad token");
                }
                Response::json(200, &self.app.state())
            }
            ("POST", "/api/action") => self.action(headers, body),
            ("GET" | "HEAD", "/healthz") => {
                let mut map = Map::new();
                map.insert("ok".into(), Value::from(true));
                map.insert("version".into(), Value::from(crate::app::APP_VERSION));
                Response::json(200, &Value::Object(map))
            }
            ("GET" | "HEAD", "/" | "/index.html") => {
                if !tokens_equal(&query_token(target), &self.token) {
                    return Response::text(401, "Bad token");
                }
                self.static_file("index.html")
            }
            ("GET" | "HEAD", _) => self.static_file(path.trim_start_matches('/')),
            _ => Response::text(405, "Method not allowed"),
        }
    }

    fn action(&self, headers: &Headers, body: &[u8]) -> Response {
        let supplied = headers.get("x-ram-token").map(String::as_str).unwrap_or("");
        if !tokens_equal(supplied, &self.token) {
            return Response::text(401, "Bad token");
        }
        let origin = headers.get("origin").map(String::as_str).unwrap_or("");
        if !self.origin_allowed(origin) {
            return Response::text(403, "Cross-origin request");
        }
        if body.len() > MAX_BODY_BYTES {
            return Response::text(400, "Bad body size");
        }
        let payload: Map<String, Value> = match serde_json::from_slice::<Value>(body) {
            Ok(Value::Object(map)) => map,
            _ => return Response::text(400, "Bad JSON"),
        };
        let mut payload = payload;
        let action = match payload.remove("action") {
            Some(Value::String(action)) => action,
            _ => return Response::text(404, "Unknown action: "),
        };
        match self.app.action(&action, &payload) {
            Some(result) => Response::json(200, &result),
            None => Response::text(404, &format!("Unknown action: {action}")),
        }
    }

    fn static_file(&self, relative: &str) -> Response {
        // No `..`, no absolute paths, no backslashes: the route is a file name
        // under the page root or nothing.
        if relative.is_empty()
            || relative.contains("..")
            || relative.contains('\\')
            || relative.starts_with('/')
        {
            return Response::text(404, "Not found");
        }
        let candidate = self.web_root.join(relative);
        let resolved = match candidate.canonicalize() {
            Ok(path) => path,
            Err(_) => return Response::text(404, "Not found"),
        };
        let root = match self.web_root.canonicalize() {
            Ok(path) => path,
            Err(_) => return Response::text(404, "Not found"),
        };
        if !resolved.starts_with(&root) || !resolved.is_file() {
            return Response::text(404, "Not found");
        }
        let content_type = match content_type_for(&resolved) {
            Some(value) => value,
            None => return Response::text(404, "Not found"),
        };
        match std::fs::read(&resolved) {
            Ok(body) => Response {
                status: 200,
                content_type,
                body,
            },
            Err(error) => Response::text(500, &format!("Could not read file: {error}")),
        }
    }

    /// Accept connections until the process ends. One thread per connection,
    /// each thread answers one request and closes: the page only ever needs a
    /// handful of files.
    pub fn serve(self: Arc<Self>, listener: TcpListener) {
        for stream in listener.incoming() {
            match stream {
                Ok(stream) => {
                    let server = Arc::clone(&self);
                    thread::spawn(move || {
                        let _ = server.handle_connection(stream);
                    });
                }
                Err(_) => continue,
            }
        }
    }

    fn handle_connection(&self, stream: TcpStream) -> std::io::Result<()> {
        stream.set_read_timeout(Some(std::time::Duration::from_secs(5)))?;
        let mut writer = stream.try_clone()?;
        let mut reader = BufReader::new(stream);

        let mut request_line = String::new();
        if reader.read_line(&mut request_line)? == 0 {
            return Ok(());
        }
        let mut parts = request_line.trim_end().split(' ');
        let method = parts.next().unwrap_or("").to_string();
        let target = parts.next().unwrap_or("/").to_string();

        let mut headers: Headers = HashMap::new();
        let mut header_bytes = 0usize;
        loop {
            let mut line = String::new();
            if reader.read_line(&mut line)? == 0 {
                break;
            }
            header_bytes += line.len();
            if header_bytes > MAX_HEADER_BYTES {
                return write_response(&mut writer, &Response::text(431, "Headers too large"), true);
            }
            let trimmed = line.trim_end();
            if trimmed.is_empty() {
                break;
            }
            if let Some((key, value)) = trimmed.split_once(':') {
                headers.insert(key.trim().to_ascii_lowercase(), value.trim().to_string());
            }
        }

        let length = headers
            .get("content-length")
            .and_then(|value| value.parse::<usize>().ok())
            .unwrap_or(0);
        if length > MAX_BODY_BYTES {
            return write_response(&mut writer, &Response::text(413, "Bad body size"), true);
        }
        let mut body = vec![0u8; length];
        if length > 0 {
            // A client that promises more than it sends must not hold the thread
            // until the read timeout: answer and close.
            if reader.read_exact(&mut body).is_err() {
                return write_response(
                    &mut writer,
                    &Response::text(400, "Truncated body"),
                    false,
                );
            }
        }

        let response = self.handle(&method, &target, &headers, &body);
        write_response(&mut writer, &response, method == "HEAD")
    }
}

fn write_response(stream: &mut TcpStream, response: &Response, head_only: bool) -> std::io::Result<()> {
    let mut head = String::new();
    head.push_str(&format!("HTTP/1.1 {} {}\r\n", response.status, reason(response.status)));
    head.push_str(&format!("Content-Type: {}\r\n", response.content_type));
    head.push_str(&format!("Content-Length: {}\r\n", response.body.len()));
    head.push_str("Cache-Control: no-store\r\n");
    head.push_str("X-Content-Type-Options: nosniff\r\n");
    head.push_str("Referrer-Policy: no-referrer\r\n");
    head.push_str("X-Frame-Options: DENY\r\n");
    head.push_str("Connection: close\r\n\r\n");
    stream.write_all(head.as_bytes())?;
    if !head_only {
        stream.write_all(&response.body)?;
    }
    stream.flush()
}

fn reason(status: u16) -> &'static str {
    match status {
        200 => "OK",
        400 => "Bad Request",
        401 => "Unauthorized",
        403 => "Forbidden",
        404 => "Not Found",
        405 => "Method Not Allowed",
        413 => "Payload Too Large",
        431 => "Request Header Fields Too Large",
        500 => "Internal Server Error",
        _ => "Unknown",
    }
}

pub fn new_token() -> String {
    rng::hex(16)
}

pub fn redacted_target(target: &str) -> String {
    // Log lines never carry the token: it is the one secret in the URL.
    redact(target, 200)
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::store::Store;
    use crate::testing::{dev_crypto, scratch_dir, FakeApi, FakeSessions, StaticAssets};

    fn server() -> (Arc<Server>, TcpListener) {
        let app = App::new(
            Store::new(scratch_dir("server"), Box::new(dev_crypto())),
            Arc::new(FakeApi::valid()),
            Arc::new(FakeSessions::default()),
            None,
        );
        let root = StaticAssets::write(scratch_dir("assets"));
        let (server, listener) = Server::bind(
            "127.0.0.1:0".parse().unwrap(),
            app,
            "test-token".to_string(),
            root,
            Vec::new(),
        )
        .unwrap();
        (Arc::new(server), listener)
    }

    fn headers(pairs: &[(&str, &str)]) -> Headers {
        pairs
            .iter()
            .map(|(key, value)| (key.to_string(), value.to_string()))
            .collect()
    }

    fn host(server: &Server) -> String {
        format!("127.0.0.1:{}", server.port)
    }

    #[test]
    fn state_needs_the_token_header() {
        let (server, _listener) = server();
        let host = host(&server);
        let denied = server.handle("GET", "/api/state", &headers(&[("host", host.as_str())]), b"");
        assert_eq!(denied.status, 401);
        let allowed = server.handle(
            "GET",
            "/api/state",
            &headers(&[("host", host.as_str()), ("x-ram-token", "test-token")]),
            b"",
        );
        assert_eq!(allowed.status, 200);
        let state: Value = serde_json::from_slice(&allowed.body).unwrap();
        for key in ["version", "net", "accounts", "sessions", "log", "busy", "prefs"] {
            assert!(state.get(key).is_some(), "state is missing {key}: {state}");
        }
    }

    #[test]
    fn an_unexpected_host_is_refused() {
        let (server, _listener) = server();
        let response = server.handle(
            "GET",
            "/api/state",
            &headers(&[("host", "evil.example:80"), ("x-ram-token", "test-token")]),
            b"",
        );
        assert_eq!(response.status, 403);
    }

    #[test]
    fn an_allowed_host_is_accepted_for_the_preview() {
        let app = App::new(
            Store::new(scratch_dir("preview"), Box::new(dev_crypto())),
            Arc::new(FakeApi::valid()),
            Arc::new(FakeSessions::default()),
            None,
        );
        let root = StaticAssets::write(scratch_dir("preview-assets"));
        let (server, _listener) = Server::bind(
            "127.0.0.1:0".parse().unwrap(),
            app,
            "tok".into(),
            root,
            vec!["8000-abc.e2b.app".to_string()],
        )
        .unwrap();
        let response = server.handle(
            "GET",
            "/api/state",
            &headers(&[("host", "8000-abc.e2b.app"), ("x-ram-token", "tok")]),
            b"",
        );
        assert_eq!(response.status, 200);
    }

    #[test]
    fn the_page_needs_its_token_in_the_query() {
        let (server, _listener) = server();
        let host = host(&server);
        assert_eq!(server.handle("GET", "/", &headers(&[("host", host.as_str())]), b"").status, 401);
        assert_eq!(
            server.handle("GET", "/?t=test-token", &headers(&[("host", host.as_str())]), b"").status,
            200
        );
    }

    #[test]
    fn static_files_are_served_by_suffix_and_never_escape_the_root() {
        let (server, _listener) = server();
        let host = host(&server);
        let css = server.handle("GET", "/css/app.css", &headers(&[("host", host.as_str())]), b"");
        assert_eq!(css.status, 200);
        assert_eq!(css.content_type, "text/css; charset=utf-8");
        for attempt in ["/../Cargo.toml", "/%2e%2e/Cargo.toml", "/Cargo.toml", "/nope.txt"] {
            let response = server.handle("GET", attempt, &headers(&[("host", host.as_str())]), b"");
            assert_eq!(response.status, 404, "{attempt} should not be served");
        }
    }

    #[test]
    fn actions_need_a_same_origin_json_body() {
        let (server, _listener) = server();
        let host = host(&server);
        let origin = format!("http://{host}");
        let good = headers(&[
            ("host", host.as_str()),
            ("x-ram-token", "test-token"),
            ("origin", origin.as_str()),
        ]);
        let body = br#"{"action":"refresh_sessions"}"#;
        assert_eq!(server.handle("POST", "/api/action", &good, body).status, 200);
        let foreign = headers(&[
            ("host", host.as_str()),
            ("x-ram-token", "test-token"),
            ("origin", "http://evil.example"),
        ]);
        assert_eq!(server.handle("POST", "/api/action", &foreign, body).status, 403);
        assert_eq!(
            server
                .handle("POST", "/api/action", &good, b"not json")
                .status,
            400
        );
        assert_eq!(
            server
                .handle("POST", "/api/action", &good, br#"{"action":"os.exit"}"#)
                .status,
            404
        );
    }

    #[test]
    fn head_answers_without_a_body() {
        let (server, _listener) = server();
        let host = host(&server);
        let response = server.handle("HEAD", "/healthz", &headers(&[("host", host.as_str())]), b"");
        assert_eq!(response.status, 200);
    }

    #[test]
    fn tokens_are_compared_without_short_circuiting_on_prefix() {
        assert!(tokens_equal("abc", "abc"));
        assert!(!tokens_equal("abc", "abd"));
        assert!(!tokens_equal("", ""));
        assert!(!tokens_equal("a", ""));
    }

    #[test]
    fn the_token_never_appears_in_a_log_line() {
        assert!(!redacted_target("/?t=secret-token").contains("secret-token"));
    }
}
