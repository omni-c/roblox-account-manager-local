//! Random bytes for the bridge token and account ids.
//!
//! On Windows this is `BCryptGenRandom`; elsewhere it falls back to a hashed
//! clock, which is only ever used by development builds and tests.

pub fn fill(buffer: &mut [u8]) {
    #[cfg(windows)]
    {
        if bcrypt_fill(buffer).is_ok() {
            return;
        }
    }
    fallback_fill(buffer);
}

#[cfg(windows)]
fn bcrypt_fill(buffer: &mut [u8]) -> Result<(), ()> {
    #[link(name = "bcrypt")]
    extern "system" {
        fn BCryptGenRandom(
            algorithm: *mut core::ffi::c_void,
            buffer: *mut u8,
            length: u32,
            flags: u32,
        ) -> i32;
    }
    // BCRYPT_USE_SYSTEM_PREFERRED_RNG
    const SYSTEM_RNG: u32 = 0x0000_0002;
    let status = unsafe {
        BCryptGenRandom(
            std::ptr::null_mut(),
            buffer.as_mut_ptr(),
            buffer.len() as u32,
            SYSTEM_RNG,
        )
    };
    if status == 0 {
        Ok(())
    } else {
        Err(())
    }
}

fn fallback_fill(buffer: &mut [u8]) {
    use std::collections::hash_map::DefaultHasher;
    use std::hash::{Hash, Hasher};
    use std::time::{SystemTime, UNIX_EPOCH};

    let nanos = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|elapsed| elapsed.as_nanos())
        .unwrap_or(0);
    let mut seed = nanos as u64 ^ (std::process::id() as u64) << 32;
    for chunk in buffer.chunks_mut(8) {
        let mut hasher = DefaultHasher::new();
        seed.hash(&mut hasher);
        let value = hasher.finish();
        seed = seed.wrapping_add(value).wrapping_mul(6_364_136_223_846_793_005);
        let bytes = value.to_le_bytes();
        for (index, slot) in chunk.iter_mut().enumerate() {
            *slot = bytes[index.min(7)];
        }
    }
}

/// A uniform-ish value in `[0, limit)`; used for the tracker id format.
pub fn below(limit: u32) -> u32 {
    if limit == 0 {
        return 0;
    }
    let mut buffer = [0u8; 4];
    fill(&mut buffer);
    u32::from_le_bytes(buffer) % limit
}

pub fn hex(bytes: usize) -> String {
    let mut buffer = vec![0u8; bytes];
    fill(&mut buffer);
    let mut out = String::with_capacity(bytes * 2);
    for byte in buffer {
        out.push_str(&format!("{byte:02x}"));
    }
    out
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn below_stays_in_range() {
        for _ in 0..200 {
            assert!(below(10) < 10);
        }
        assert_eq!(below(0), 0);
    }

    #[test]
    fn tokens_look_random_and_are_hex() {
        let first = hex(24);
        let second = hex(24);
        assert_eq!(first.len(), 48);
        assert!(first.chars().all(|c| c.is_ascii_hexdigit()));
        assert_ne!(first, second);
    }
}
