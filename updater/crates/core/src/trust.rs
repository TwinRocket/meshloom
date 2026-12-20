//! What this build trusts: the release key of `pkg/keys` and the project's own hosts.

use crate::error::Result;
use crate::openpgp::Keyring;

#[cfg(not(feature = "test-build"))]
mod built_in {
    pub const FINGERPRINT: &str = include_str!("../../../../pkg/keys/FINGERPRINT");
    pub const KEYRING: &[u8] = include_bytes!("../../../../pkg/keys/meshloom-archive-keyring.gpg");
    pub const ORIGIN: Option<&str> = None;
}

#[cfg(feature = "test-build")]
mod built_in {
    pub const FINGERPRINT: &str = env!("MESHLOOM_TEST_FINGERPRINT");
    pub const KEYRING: &[u8] = include_bytes!(env!("MESHLOOM_TEST_KEYRING"));
    pub const ORIGIN: Option<&str> = option_env!("MESHLOOM_TEST_ORIGIN");
}

/// Shown by the binaries: a test build trusts a throwaway key and must never be shipped.
pub const IS_TEST_BUILD: bool = cfg!(feature = "test-build");

/// The keyring built into this binary, merged with `shipped`: the one that came with the
/// installed version, which may be newer than this binary. In both, only the certificate
/// of the pinned primary key counts.
pub fn release_keyring(shipped: Option<&[u8]>, now: u64) -> Result<Keyring> {
    let mut files = vec![built_in::KEYRING];
    files.extend(shipped);
    Keyring::load(built_in::FINGERPRINT.trim(), &files, now)
}

/// The two addresses everything is read from, without a final slash.
#[derive(Debug, Clone)]
pub struct Origins {
    /// The repository on GitHub.
    pub repo: String,
    /// The signed package repository, on the project's Pages host.
    pub packages: String,
}

impl Origins {
    pub fn release() -> Self {
        match built_in::ORIGIN {
            Some(origin) => Self {
                repo: format!("{origin}/repo"),
                packages: format!("{origin}/pages"),
            },
            None => Self {
                repo: "https://github.com/TwinRocket/meshloom".into(),
                packages: "https://twinrocket.github.io/meshloom".into(),
            },
        }
    }
}

#[cfg(all(test, not(feature = "test-build")))]
mod tests {
    use super::*;
    use crate::openpgp::Refusal;

    /// Files of release 5.1.0, as GitHub and the package repository serve them.
    const SUMS: &[u8] = include_bytes!("../tests/data/SHA256SUMS");
    const SUMS_ASC: &[u8] = include_bytes!("../tests/data/SHA256SUMS.asc");
    const INRELEASE: &[u8] = include_bytes!("../tests/data/InRelease");
    /// 2026-12-20, then 2028-10-10: the signing subkey expires on 2028-10-09.
    const NOW: u64 = 1_797_724_800;
    const LATER: u64 = 1_854_748_800;

    #[test]
    fn the_embedded_key_accepts_a_real_release() {
        let keyring = release_keyring(None, NOW).unwrap();
        assert_eq!(keyring.verify_detached(SUMS, SUMS_ASC, NOW), Ok(()));
        let text = keyring.verify_cleartext(INRELEASE, NOW).unwrap();
        assert!(text.contains("\nSuite: testing\n"));
        assert!(!text.contains("PGP"));
    }

    #[test]
    fn the_embedded_key_refuses_a_changed_release_and_an_expired_subkey() {
        let keyring = release_keyring(Some(built_in::KEYRING), NOW).unwrap();
        let mut changed = SUMS.to_vec();
        changed[0] ^= 1;
        let check = |data: &[u8], now| keyring.verify_detached(data, SUMS_ASC, now);
        assert_eq!(check(&changed, NOW), Err(Refusal::Bad));
        assert_eq!(check(SUMS, LATER), Err(Refusal::KeyExpired));
        assert_eq!(check(SUMS, NOW - 30 * 86_400), Err(Refusal::FromTheFuture));
    }

    #[test]
    fn a_broken_shipped_keyring_is_an_error_not_a_bypass() {
        assert!(release_keyring(Some(b"garbage"), NOW).is_err());
    }
}
