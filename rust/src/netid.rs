//! A short fingerprint of the local network path.
//!
//! The Python build hashes the routing lookup so that switching VPN servers is
//! visible in the UI. This does the same thing without sending a packet: a UDP
//! socket is "connected" (which only fills in a route) and its local address is
//! hashed. No data leaves the machine.

use std::collections::hash_map::DefaultHasher;
use std::hash::{Hash, Hasher};
use std::net::UdpSocket;

pub fn fingerprint() -> String {
    let mut hasher = DefaultHasher::new();
    match UdpSocket::bind("0.0.0.0:0").and_then(|socket| {
        socket.connect("1.1.1.1:80")?;
        socket.local_addr()
    }) {
        Ok(address) => {
            address.ip().to_string().hash(&mut hasher);
        }
        Err(_) => {
            // Offline or no route: an empty fingerprint means "unknown", which the
            // UI shows as `net ?` instead of guessing that the network changed.
            return String::new();
        }
    }
    format!("{:012x}", hasher.finish() & 0xffff_ffff_ffff)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn the_fingerprint_is_short_hex_or_empty() {
        let value = fingerprint();
        assert!(value.is_empty() || value.len() == 12, "{value}");
        assert!(value.chars().all(|c| c.is_ascii_hexdigit()));
    }

    #[test]
    fn it_is_stable_within_a_run() {
        assert_eq!(fingerprint(), fingerprint());
    }
}
