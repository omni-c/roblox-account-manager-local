//! The files must stay interchangeable with the Python build.
//!
//! `accounts_python.json` is not hand-written: it is the output of
//! `ram_app.core.normalize_account` from the Python build, so if the Python side
//! grows a field the fixture goes stale in a way this test can see.

use ram_core::account;
use ram_core::store::Store;
use ram_core::testing::{dev_crypto, scratch_dir};
use serde_json::{Map, Value};

const FIXTURE: &str = include_str!("fixtures/accounts_python.json");

fn fixture_accounts() -> Vec<Value> {
    serde_json::from_str::<Value>(FIXTURE)
        .expect("fixture is valid JSON")
        .as_array()
        .expect("fixture is a list")
        .clone()
}

fn write_fixture(dir: &std::path::Path) -> std::path::PathBuf {
    let path = dir.join("accounts.json");
    std::fs::write(&path, FIXTURE).expect("write fixture");
    path
}

#[test]
fn a_file_written_by_the_python_build_loads_unchanged() {
    let dir = scratch_dir("compat-load");
    write_fixture(&dir);
    let mut store = Store::new(dir.clone(), Box::new(dev_crypto()));
    let accounts = store.load_accounts().expect("load");
    assert_eq!(accounts.len(), 2);
    assert_eq!(account::text(&accounts[0], "id"), "0123456789abcdef");
    assert_eq!(account::text(&accounts[0], "label"), "Main");
    assert_eq!(account::text(&accounts[0], "status"), "valid");
    assert_eq!(account::display_name(&accounts[0]), "Main");
    // The alias wins over the label, exactly like the Python helper.
    assert_eq!(account::display_name(&accounts[1]), "Alt");
    assert_eq!(account::text(&accounts[1], "status"), "expired");
    // The DPAPI envelope is copied, never decrypted, on a plain load/save.
    assert!(account::text(&accounts[0], "cookie_enc").starts_with("dpapi:"));
}

#[test]
fn every_field_the_python_build_writes_survives_a_rust_save() {
    let dir = scratch_dir("compat-save");
    write_fixture(&dir);
    let mut store = Store::new(dir.clone(), Box::new(dev_crypto()));
    let mut accounts = store.load_accounts().expect("load");
    // A field from a newer build must not be dropped by this one.
    accounts[0].insert("future_field".into(), Value::from("kept"));
    store.save_accounts(&accounts).expect("save");

    let mut reopened = Store::new(dir.clone(), Box::new(dev_crypto()));
    let again = reopened.load_accounts().expect("reload");
    let expected = fixture_accounts();
    let first_expected = expected[0].as_object().unwrap();
    for key in first_expected.keys() {
        assert!(
            again[0].contains_key(key),
            "{key} was dropped by the Rust save"
        );
        assert_eq!(
            again[0].get(key).unwrap(),
            first_expected.get(key).unwrap(),
            "{key} changed value"
        );
    }
    assert_eq!(again[0].get("future_field").unwrap(), "kept");
}

#[test]
fn a_record_made_here_has_the_same_keys_as_one_made_by_python() {
    let made = account::new_account("Main", "dpapi:AQAA", Some((5, "tester".into(), "Tester".into())));
    let expected = fixture_accounts();
    let python_keys: Vec<&String> = expected[0].as_object().unwrap().keys().collect();
    for key in python_keys {
        assert!(made.contains_key(key), "new_account is missing {key}");
    }
    assert_eq!(account::text(&made, "status"), "valid");
    assert_eq!(account::text(&made, "username"), "tester");
    assert_eq!(account::text(&made, "display_name"), "Tester");
}

#[test]
fn settings_written_by_python_keep_their_unknown_keys() {
    let dir = scratch_dir("compat-settings");
    let mut written = Map::new();
    written.insert("theme".into(), Value::from("forest"));
    written.insert("font_family".into(), Value::from("Segoe UI"));
    written.insert("accent_color".into(), Value::from("#7c5cff"));
    let store = Store::new(dir.clone(), Box::new(dev_crypto()));
    store.save_settings(&written).expect("save settings");
    // Reload through a fresh handle, the way a restart would.
    let reopened = Store::new(dir.clone(), Box::new(dev_crypto()));
    let loaded = reopened.load_settings();
    assert_eq!(loaded.get("theme").unwrap(), "forest");
    assert_eq!(loaded.get("accent_color").unwrap(), "#7c5cff");
    // A default for a key the file did not have is filled in, not invented away.
    assert_eq!(loaded.get("auto_refresh").unwrap(), "ask");
}

#[test]
fn a_file_that_is_not_a_list_is_refused_rather_than_overwritten() {
    let dir = scratch_dir("compat-corrupt");
    std::fs::write(dir.join("accounts.json"), "{\"accounts\": []}").unwrap();
    let mut store = Store::new(dir.clone(), Box::new(dev_crypto()));
    assert!(store.load_accounts().is_err());
    assert!(store.read_only);
    assert!(store.save_accounts(&[]).is_err());
    // The original bytes are still there.
    let text = std::fs::read_to_string(dir.join("accounts.json")).unwrap();
    assert!(text.contains("accounts"));
}
