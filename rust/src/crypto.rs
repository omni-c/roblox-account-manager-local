//! Cookie protection.
//!
//! Format compatibility with the Python build is the whole point: a cookie is
//! stored as `dpapi:` + base64(DPAPI blob), so `accounts.json` written by either
//! build can be read by the other (same Windows user, same machine, as DPAPI
//! requires).
//!
//! On Windows this fails closed: if DPAPI refuses, the cookie is not written at
//! all rather than being stored readable. A plaintext fallback exists only for
//! development builds that opt in explicitly and never runs on Windows.

use crate::b64;

#[derive(Debug)]
pub struct SecurityError(pub String);

impl std::fmt::Display for SecurityError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.write_str(&self.0)
    }
}

impl std::error::Error for SecurityError {}

pub trait Crypto: Send + Sync {
    fn protect(&self, plaintext: &str) -> Result<String, SecurityError>;
    fn unprotect(&self, stored: &str) -> Result<String, SecurityError>;
    /// DPAPI blobs cannot be read on another machine or user account.
    fn name(&self) -> &'static str;
}

/// `dpapi:` + base64 blob, exactly like `SimpleCrypto.encrypt`.
pub struct DpapiCrypto;

impl DpapiCrypto {
    pub fn available() -> bool {
        #[cfg(windows)]
        {
            // A zero-length round trip is the cheapest real check: it calls DPAPI
            // once, so a broken provider is reported at startup and not on the
            // first account the user adds.
            dpapi::protect(b"probe").and_then(|blob| dpapi::unprotect(&blob)).is_ok()
        }
        #[cfg(not(windows))]
        {
            false
        }
    }
}

impl Crypto for DpapiCrypto {
    fn protect(&self, plaintext: &str) -> Result<String, SecurityError> {
        if plaintext.is_empty() {
            return Ok(String::new());
        }
        #[cfg(windows)]
        {
            let blob = dpapi::protect(plaintext.as_bytes())?;
            Ok(format!("dpapi:{}", b64::encode(&blob)))
        }
        #[cfg(not(windows))]
        {
            let _ = plaintext;
            Err(SecurityError(
                "DPAPI is Windows-only; this build cannot protect a cookie.".into(),
            ))
        }
    }

    fn unprotect(&self, stored: &str) -> Result<String, SecurityError> {
        if stored.is_empty() {
            return Ok(String::new());
        }
        if !stored.starts_with("dpapi:") {
            return Err(SecurityError(
                "That cookie is not DPAPI-protected; open it with the build that wrote it.".into(),
            ));
        }
        #[cfg(windows)]
        {
            let blob = b64::decode(&stored[6..])
                .map_err(|error| SecurityError(format!("Invalid DPAPI data: {error}")))?;
            let plain = dpapi::unprotect(&blob)?;
            String::from_utf8(plain)
                .map_err(|_| SecurityError("The decrypted cookie is not valid UTF-8.".into()))
        }
        #[cfg(not(windows))]
        {
            Err(SecurityError(
                "A DPAPI cookie can only be opened on the Windows account that wrote it.".into(),
            ))
        }
    }

    fn name(&self) -> &'static str {
        "dpapi"
    }
}

/// Development and test storage: base64 with the same `dev-only:` prefix the
/// Python build uses when it is told to allow insecure storage.
///
/// This type never protects anything, so `default_crypto` refuses to choose it on
/// Windows. It exists for tests and for a non-Windows build, where DPAPI does not
/// exist at all.
pub struct DevCrypto;

impl Crypto for DevCrypto {
    fn protect(&self, plaintext: &str) -> Result<String, SecurityError> {
        if plaintext.is_empty() {
            return Ok(String::new());
        }
        Ok(format!("dev-only:{}", b64::encode(plaintext.as_bytes())))
    }

    fn unprotect(&self, stored: &str) -> Result<String, SecurityError> {
        if stored.is_empty() {
            return Ok(String::new());
        }
        let body = stored
            .strip_prefix("dev-only:")
            .ok_or_else(|| SecurityError("Not a development cookie.".into()))?;
        let bytes = b64::decode(body).map_err(|error| SecurityError(error.to_string()))?;
        String::from_utf8(bytes).map_err(|_| SecurityError("Not valid UTF-8.".into()))
    }

    fn name(&self) -> &'static str {
        "dev"
    }
}

/// Pick the storage backend. On Windows this is always DPAPI, with or without
/// `allow_insecure_dev`: a readable cookie must never be written to a Windows
/// profile by mistake. Elsewhere, DPAPI does not exist, so the insecure backend is
/// available only when it is asked for explicitly.
pub fn default_crypto(allow_insecure_dev: bool) -> Box<dyn Crypto> {
    if DpapiCrypto::available() {
        return Box::new(DpapiCrypto);
    }
    if allow_insecure_dev && !cfg!(windows) {
        return Box::new(DevCrypto);
    }
    // Still returns a crypto object: every write will fail with a readable
    // message instead of the app silently storing a plain cookie.
    Box::new(DpapiCrypto)
}

#[cfg(windows)]
mod dpapi {
    use super::SecurityError;
    use std::ffi::c_void;

    #[repr(C)]
    struct DataBlob {
        cb_data: u32,
        pb_data: *mut u8,
    }

    #[link(name = "crypt32")]
    extern "system" {
        fn CryptProtectData(
            data_in: *const DataBlob,
            description: *const u16,
            entropy: *const DataBlob,
            reserved: *mut c_void,
            prompt: *mut c_void,
            flags: u32,
            data_out: *mut DataBlob,
        ) -> i32;
        fn CryptUnprotectData(
            data_in: *const DataBlob,
            description: *mut *mut u16,
            entropy: *const DataBlob,
            reserved: *mut c_void,
            prompt: *mut c_void,
            flags: u32,
            data_out: *mut DataBlob,
        ) -> i32;
    }

    #[link(name = "kernel32")]
    extern "system" {
        fn LocalFree(memory: *mut c_void) -> *mut c_void;
    }

    fn blob(data: &[u8]) -> DataBlob {
        DataBlob {
            cb_data: data.len() as u32,
            // DPAPI only reads during the call; the pointer is valid for that long.
            pb_data: data.as_ptr() as *mut u8,
        }
    }

    // CRYPTPROTECT_UI_FORBIDDEN: never show a prompt, never fall back.
    const UI_FORBIDDEN: u32 = 0x1;

    fn last_error() -> u32 {
        std::io::Error::last_os_error().raw_os_error().unwrap_or(0) as u32
    }

    pub fn protect(data: &[u8]) -> Result<Vec<u8>, SecurityError> {
        let mut output = DataBlob {
            cb_data: 0,
            pb_data: std::ptr::null_mut(),
        };
        let ok = unsafe {
            CryptProtectData(
                &blob(data),
                std::ptr::null(),
                std::ptr::null(),
                std::ptr::null_mut(),
                std::ptr::null_mut(),
                UI_FORBIDDEN,
                &mut output,
            )
        };
        if ok == 0 {
            return Err(SecurityError(format!(
                "CryptProtectData failed (Windows error {}).",
                last_error()
            )));
        }
        if output.pb_data.is_null() || output.cb_data == 0 {
            return Ok(Vec::new());
        }
        let bytes = unsafe { std::slice::from_raw_parts(output.pb_data, output.cb_data as usize) };
        let copy = bytes.to_vec();
        unsafe {
            LocalFree(output.pb_data as *mut c_void);
        }
        Ok(copy)
    }

    pub fn unprotect(data: &[u8]) -> Result<Vec<u8>, SecurityError> {
        let mut output = DataBlob {
            cb_data: 0,
            pb_data: std::ptr::null_mut(),
        };
        let ok = unsafe {
            CryptUnprotectData(
                &blob(data),
                std::ptr::null_mut(),
                std::ptr::null(),
                std::ptr::null_mut(),
                std::ptr::null_mut(),
                UI_FORBIDDEN,
                &mut output,
            )
        };
        if ok == 0 {
            return Err(SecurityError(format!(
                "CryptUnprotectData failed (Windows error {}). The file may belong to another \
                 user or machine; sign in to the Roblox account again.",
                last_error()
            )));
        }
        if output.pb_data.is_null() || output.cb_data == 0 {
            return Ok(Vec::new());
        }
        let bytes = unsafe { std::slice::from_raw_parts(output.pb_data, output.cb_data as usize) };
        let copy = bytes.to_vec();
        unsafe {
            LocalFree(output.pb_data as *mut c_void);
        }
        Ok(copy)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    /// The envelope shape is what these tests are about, so they do not depend on
    /// a machine-level DPAPI provider. The DPAPI round trip has its own test.
    fn crypto_for_tests() -> Box<dyn Crypto> {
        Box::new(DevCrypto)
    }

    #[test]
    fn a_cookie_survives_a_round_trip() {
        let crypto = crypto_for_tests();
        let stored = crypto
            .protect("_|WARNING:-DO-NOT-SHARE-THIS.--test-cookie")
            .expect("protect");
        assert!(
            stored.starts_with("dpapi:") || stored.starts_with("dev-only:"),
            "unexpected envelope: {}",
            &stored[..stored.len().min(12)]
        );
        assert_ne!(stored, "_|WARNING:-DO-NOT-SHARE-THIS.--test-cookie");
        assert_eq!(
            crypto.unprotect(&stored).expect("unprotect"),
            "_|WARNING:-DO-NOT-SHARE-THIS.--test-cookie"
        );
    }

    #[test]
    fn an_empty_cookie_stays_empty() {
        let crypto = crypto_for_tests();
        assert_eq!(crypto.protect("").unwrap(), "");
        assert_eq!(crypto.unprotect("").unwrap(), "");
    }

    #[test]
    fn a_plaintext_cookie_is_refused_not_used() {
        let crypto = crypto_for_tests();
        assert!(crypto.unprotect("_|WARNING: plain text on disk").is_err());
    }

    #[cfg(windows)]
    #[test]
    fn dpapi_is_available_on_windows() {
        assert!(DpapiCrypto::available(), "DPAPI should work for a normal user");
        let stored = DpapiCrypto.protect("x").unwrap();
        assert!(stored.starts_with("dpapi:"));
        assert_eq!(DpapiCrypto.unprotect(&stored).unwrap(), "x");
    }

    #[cfg(windows)]
    #[test]
    fn a_windows_build_never_picks_the_readable_backend() {
        for allow in [false, true] {
            let crypto = default_crypto(allow);
            assert_eq!(
                crypto.name(),
                "dpapi",
                "a Windows build must protect cookies even when allow_insecure_dev is {allow}"
            );
        }
    }

    #[cfg(not(windows))]
    #[test]
    fn a_development_build_can_opt_into_the_readable_backend() {
        assert_eq!(default_crypto(true).name(), "dev");
        assert_eq!(default_crypto(false).name(), "dpapi");
    }
}
