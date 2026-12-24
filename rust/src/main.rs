//! Command line entry point for the Rust core.
//!
//! It starts the same page the Python build serves, on the loopback interface,
//! guarded by a one-run token. It is not a separate UI: `ram_app/webui` is the
//! single source of truth for the interface.

use std::net::SocketAddr;
use std::path::PathBuf;
use std::process::ExitCode;
use std::sync::Arc;

use ram_core::app::{App, APP_VERSION};
use ram_core::crypto::{default_crypto, DpapiCrypto};
use ram_core::launch::{HttpTickets, Launcher, WindowsExeFinder, WindowsStarter};
use ram_core::roblox::HttpApi;
use ram_core::server::{new_token, Server};
use ram_core::sessions::WindowsSessions;
use ram_core::store::{default_data_dir, Store};

const USAGE: &str = "\
ram-core — Rust core for Roblox Account Manager

USAGE:
    ram-core [OPTIONS]

OPTIONS:
    --data-dir <PATH>     Where accounts.json and settings.json live
                          (default: %LOCALAPPDATA%\\RobloxAccountManager)
    --web-root <PATH>     Folder holding index.html, css/, js/
    --port <PORT>         Loopback port (default: 0, an ephemeral one)
    --token <TOKEN>       Bridge token (default: random per run)
    --allow-host <HOST>   Also accept this Host header (repeatable; only for a
                          deliberate tunnel, never for a normal run)
    --dev-insecure        Allow non-DPAPI cookie storage. Ignored on Windows.
    --open                Open the page in the default browser
    --info                Print the resolved paths and exit
    -h, --help            Print this help
";

struct Options {
    data_dir: PathBuf,
    web_root: Option<PathBuf>,
    port: u16,
    token: Option<String>,
    allowed_hosts: Vec<String>,
    dev_insecure: bool,
    open: bool,
    info: bool,
}

fn parse_args(arguments: Vec<String>) -> Result<Options, String> {
    let mut options = Options {
        data_dir: default_data_dir(),
        web_root: None,
        port: 0,
        token: None,
        allowed_hosts: Vec::new(),
        dev_insecure: false,
        open: false,
        info: false,
    };
    let mut index = 0;
    while index < arguments.len() {
        let argument = arguments[index].clone();
        match argument.as_str() {
            "--data-dir" | "--web-root" | "--port" | "--token" | "--allow-host" => {
                let value = arguments
                    .get(index + 1)
                    .cloned()
                    .ok_or_else(|| format!("{argument} needs a value"))?;
                index += 1;
                match argument.as_str() {
                    "--data-dir" => options.data_dir = PathBuf::from(value),
                    "--web-root" => options.web_root = Some(PathBuf::from(value)),
                    "--port" => {
                        options.port = value
                            .parse()
                            .map_err(|_| "--port needs a number".to_string())?;
                    }
                    "--token" => options.token = Some(value),
                    _ => options.allowed_hosts.push(value),
                }
            }
            "--dev-insecure" => options.dev_insecure = true,
            "--open" => options.open = true,
            "--info" => options.info = true,
            "-h" | "--help" => {
                print!("{USAGE}");
                std::process::exit(0);
            }
            other => return Err(format!("unknown option: {other}")),
        }
        index += 1;
    }
    if let Ok(extra) = std::env::var("RAM_ALLOWED_HOSTS") {
        for host in extra.split(',') {
            let host = host.trim();
            if !host.is_empty() {
                options.allowed_hosts.push(host.to_string());
            }
        }
    }
    Ok(options)
}

/// Find the page folder: an explicit path, the checkout this binary was built
/// from, then a copy next to the executable.
fn resolve_web_root(explicit: Option<PathBuf>) -> Result<PathBuf, String> {
    if let Some(path) = explicit {
        if path.join("index.html").is_file() {
            return Ok(path);
        }
        return Err(format!(
            "{} has no index.html, so it is not the page folder",
            path.display()
        ));
    }
    let mut candidates: Vec<PathBuf> = Vec::new();
    candidates.push(PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../ram_app/webui"));
    if let Ok(executable) = std::env::current_exe() {
        if let Some(folder) = executable.parent() {
            candidates.push(folder.join("webui"));
            candidates.push(folder.join("ram_app").join("webui"));
            candidates.push(folder.join("../ram_app/webui"));
        }
    }
    for candidate in candidates {
        if candidate.join("index.html").is_file() {
            return Ok(candidate);
        }
    }
    Err("could not find the page folder; pass --web-root".to_string())
}

/// How to hand a URL to the desktop, per platform. Kept separate from the spawn
/// so it can be asserted without launching anything.
fn browser_command(url: &str) -> (&'static str, Vec<String>) {
    if cfg!(windows) {
        (
            "cmd",
            vec![
                "/c".to_string(),
                "start".to_string(),
                String::new(), // an empty title, so `start` does not eat the URL
                url.to_string(),
            ],
        )
    } else if cfg!(target_os = "macos") {
        ("open", vec![url.to_string()])
    } else {
        ("xdg-open", vec![url.to_string()])
    }
}

fn open_page(url: &str) -> Result<(), String> {
    let (program, arguments) = browser_command(url);
    std::process::Command::new(program)
        .args(arguments)
        .spawn()
        .map(|_| ())
        .map_err(|error| format!("could not open a browser: {error}"))
}

fn run() -> Result<(), String> {
    let options = parse_args(std::env::args().skip(1).collect())?;
    let web_root = resolve_web_root(options.web_root.clone())?;

    if options.info {
        println!("ram-core {APP_VERSION} (crate {})", env!("CARGO_PKG_VERSION"));
        println!("data dir    {}", options.data_dir.display());
        println!("page folder {}", web_root.display());
        println!(
            "cookie encryption {}",
            if DpapiCrypto::available() {
                "DPAPI"
            } else {
                "unavailable (Windows only)"
            }
        );
        return Ok(());
    }

    let crypto = default_crypto(options.dev_insecure);
    if !DpapiCrypto::available() && !options.dev_insecure {
        eprintln!(
            "warning: DPAPI is not available in this build, so adding an account will fail \
             rather than store a readable cookie. Use --dev-insecure on a non-Windows machine."
        );
    }
    let store = Store::new(options.data_dir.clone(), crypto);
    let launcher = Arc::new(Launcher::new(
        Arc::new(HttpTickets::default()),
        Arc::new(WindowsStarter),
        Arc::new(WindowsExeFinder::default()),
    ));
    let app = App::new(
        store,
        Arc::new(HttpApi::default()),
        Arc::new(WindowsSessions),
        Some(launcher),
    );
    let token = options.token.unwrap_or_else(new_token);
    let address: SocketAddr = format!("127.0.0.1:{}", options.port)
        .parse()
        .map_err(|_| "bad listen address".to_string())?;
    let (server, listener) = Server::bind(
        address,
        Arc::clone(&app),
        token,
        web_root,
        options.allowed_hosts,
    )
    .map_err(|error| format!("could not listen: {error}"))?;
    println!("Roblox Account Manager (Rust core) {APP_VERSION}");
    println!("open: {}", server.managed_url());
    println!("data: {}", options.data_dir.display());
    println!(
        "note: the page is a demo of the core — launch, Web login and re-login are \
         still Python-only"
    );
    if options.open {
        if let Err(error) = open_page(&server.managed_url()) {
            eprintln!("{error}");
        }
    }
    let _ = app.action("refresh_sessions", &serde_json::Map::new());
    let count = app.state()["accounts"]
        .as_array()
        .map(|accounts| accounts.len())
        .unwrap_or(0);
    println!("accounts loaded: {count}");
    println!("press Ctrl+C to stop");
    Arc::new(server).serve(listener);
    Ok(())
}

fn main() -> ExitCode {
    match run() {
        Ok(()) => ExitCode::SUCCESS,
        Err(message) => {
            eprintln!("ram-core: {message}");
            ExitCode::FAILURE
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn args(list: &[&str]) -> Vec<String> {
        list.iter().map(|item| item.to_string()).collect()
    }

    #[test]
    fn defaults_are_a_loopback_server_on_an_ephemeral_port() {
        let options = parse_args(args(&[])).unwrap();
        assert_eq!(options.port, 0);
        assert!(options.token.is_none());
        assert!(options.allowed_hosts.is_empty());
        assert!(!options.dev_insecure);
    }

    #[test]
    fn a_value_without_an_argument_is_refused() {
        assert!(parse_args(args(&["--port"])).is_err());
        assert!(parse_args(args(&["--port", "not-a-number"])).is_err());
        assert!(parse_args(args(&["--nonsense"])).is_err());
    }

    #[test]
    fn open_is_opt_in_and_asks_the_right_program() {
        assert!(!parse_args(args(&[])).unwrap().open);
        assert!(parse_args(args(&["--open"])).unwrap().open);
        let (program, arguments) = browser_command("http://127.0.0.1:1/?t=x");
        if cfg!(windows) {
            assert_eq!(program, "cmd");
            assert_eq!(arguments[0], "/c");
            assert_eq!(arguments[1], "start");
            assert_eq!(arguments[2], "");
            assert_eq!(arguments[3], "http://127.0.0.1:1/?t=x");
        } else {
            assert!(program == "open" || program == "xdg-open");
            assert_eq!(arguments, vec!["http://127.0.0.1:1/?t=x"]);
        }
    }

    #[test]
    fn repeatable_hosts_and_flags_land_where_they_should() {
        let options = parse_args(args(&[
            "--allow-host",
            "one.example",
            "--allow-host",
            "two.example",
            "--dev-insecure",
            "--port",
            "8080",
        ]))
        .unwrap();
        assert_eq!(options.allowed_hosts, vec!["one.example", "two.example"]);
        assert!(options.dev_insecure);
        assert_eq!(options.port, 8080);
    }
}
