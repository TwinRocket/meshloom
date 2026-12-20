//! Which version a channel offers, and the hash of its files. Everything returned here
//! comes from text signed with the release key, except the *name* of the latest release:
//! a false one only leads to a file that does not verify, or to a version that is not
//! higher than the installed one.
//!
//! - Stable: the tag in the `releases/latest` redirect.
//! - Beta: the higher of that tag and the version in the signed apt `testing` suite.
//! - Files: `SHA256SUMS` of the tag. Asset names carry their version, so a signed line
//!   cannot be replayed for another one.

use std::collections::HashMap;

use sha2::{Digest, Sha256};

use crate::channel::Channel;
use crate::error::{Error, Result};
use crate::fetch::Fetcher;
use crate::openpgp::Keyring;
use crate::version::Version;

const MAX_SUMS: u64 = 64 * 1024;
const MAX_SIGNATURE: u64 = 16 * 1024;
const MAX_INRELEASE: u64 = 1024 * 1024;
const MAX_PACKAGES: u64 = 4 * 1024 * 1024;
/// Stands for every platform: candidates are published for all of them at once.
const PACKAGES: &str = "main/binary-amd64/Packages";

pub struct Sources<'a> {
    pub fetcher: &'a Fetcher,
    pub keyring: &'a Keyring,
    pub now: u64,
}

impl Sources<'_> {
    /// The version `channel` offers. Beta needs both answers: without one, "the higher of
    /// the two" is not known.
    pub fn offered(&self, channel: Channel) -> Result<Version> {
        let stable = self.latest_release()?;
        match channel {
            Channel::Stable => Ok(stable),
            Channel::Beta => Ok(stable.max(self.latest_candidate()?)),
        }
    }

    fn latest_release(&self) -> Result<Version> {
        let repo = &self.fetcher.origins().repo;
        let location = self
            .fetcher
            .redirect_of(&format!("{repo}/releases/latest"))?;
        location
            .strip_prefix(&format!("{repo}/releases/tag/"))
            .and_then(|tag| tag.parse::<Version>().ok())
            .filter(Version::is_final)
            .ok_or_else(|| Error::network("could not tell the latest release"))
    }

    fn latest_candidate(&self) -> Result<Version> {
        let suite = format!("{}/apt/dists/testing", self.fetcher.origins().packages);
        let get = |name: &str, max| self.fetcher.small(&format!("{suite}/{name}"), max);
        let signed = get("InRelease", MAX_INRELEASE)?;
        let packages = get(PACKAGES, MAX_PACKAGES)?;
        let release = self
            .keyring
            .verify_cleartext(&signed, self.now)
            .map_err(|r| Error::signature(format!("beta channel: {r}")))?;
        candidate_version(&release, &packages)
    }

    /// The signed file list of `version`. It comes online some minutes after the release,
    /// once the rest has been published: until then, `Kind::Unavailable`.
    pub fn sums(&self, version: &Version) -> Result<Sums> {
        let text = self
            .fetcher
            .small(&self.asset_url(version, "SHA256SUMS"), MAX_SUMS)?;
        let signature = self
            .fetcher
            .small(&self.asset_url(version, "SHA256SUMS.asc"), MAX_SIGNATURE)?;
        Sums::verify(&text, &signature, self.keyring, self.now)
    }

    pub fn asset_url(&self, version: &Version, name: &str) -> String {
        let repo = &self.fetcher.origins().repo;
        format!("{repo}/releases/download/{version}/{name}")
    }
}

/// The version in `Packages`, once its hash matches the verified `Release` text.
fn candidate_version(release: &str, packages: &[u8]) -> Result<Version> {
    let refuse = |why: &str| Error::signature(format!("beta channel: {why}"));
    let suites: Vec<_> = release
        .lines()
        .filter_map(|l| l.strip_prefix("Suite:"))
        .collect();
    if suites != [" testing"] {
        return Err(refuse("not the testing suite"));
    }
    let mut section = "";
    let mut hashes = Vec::new();
    for line in release.lines() {
        if !line.starts_with(' ') {
            section = line;
        } else if section == "SHA256:" {
            let fields: Vec<_> = line.split_whitespace().collect();
            if let [hash, _size, PACKAGES] = fields[..] {
                hashes.push(hash);
            }
        }
    }
    if hashes != [hex(&Sha256::digest(packages))] {
        return Err(refuse("the package list does not match its signed hash"));
    }
    let text = std::str::from_utf8(packages).map_err(|_| refuse("unreadable package list"))?;
    let mut ours = false;
    let mut versions = Vec::new();
    for line in text.lines() {
        if let Some(name) = line.strip_prefix("Package:") {
            ours = name.trim() == "meshloom";
        } else if let Some(version) = line.strip_prefix("Version:")
            && ours
        {
            versions.push(version.trim());
        }
    }
    match versions[..] {
        [one] => Version::from_debian(one),
        _ => Err(refuse("expected exactly one meshloom package")),
    }
}

/// `SHA256SUMS`, verified.
#[derive(Debug)]
pub struct Sums(HashMap<String, [u8; 32]>);

impl Sums {
    pub fn verify(text: &[u8], signature: &[u8], keyring: &Keyring, now: u64) -> Result<Self> {
        keyring
            .verify_detached(text, signature, now)
            .map_err(|r| Error::signature(format!("SHA256SUMS: {r}")))?;
        let text = std::str::from_utf8(text)
            .map_err(|_| Error::signature("SHA256SUMS is not a text file"))?;
        Self::parse(text)
    }

    /// `sha256sum` lines, all of them well formed and each name once.
    fn parse(text: &str) -> Result<Self> {
        let mut sums = HashMap::new();
        for line in text.lines() {
            let refuse = || Error::signature(format!("SHA256SUMS: unexpected line {line:?}"));
            let (hash, name) = line.split_once(' ').ok_or_else(refuse)?;
            let name = name.strip_prefix([' ', '*']).ok_or_else(refuse)?;
            let hash = unhex(hash).ok_or_else(refuse)?;
            if name.is_empty() || sums.insert(name.to_owned(), hash).is_some() {
                return Err(refuse());
            }
        }
        Ok(Self(sums))
    }

    pub fn hash_of(&self, name: &str) -> Result<[u8; 32]> {
        self.0
            .get(name)
            .copied()
            .ok_or_else(|| Error::signature(format!("the signed file list has no {name}")))
    }
}

pub fn hex(bytes: &[u8]) -> String {
    bytes.iter().map(|b| format!("{b:02x}")).collect()
}

fn unhex(text: &str) -> Option<[u8; 32]> {
    let plain = text.len() == 64 && text.bytes().all(|b| matches!(b, b'0'..=b'9' | b'a'..=b'f'));
    if !plain {
        return None;
    }
    let mut out = [0; 32];
    for (i, byte) in out.iter_mut().enumerate() {
        *byte = u8::from_str_radix(&text[2 * i..2 * i + 2], 16).ok()?;
    }
    Some(out)
}

#[cfg(all(test, not(feature = "test-build")))]
mod tests {
    use super::*;
    use crate::error::Kind;
    use crate::fetch::tests::{FakeWeb, Page};
    use crate::trust::release_keyring;

    const SUMS: &[u8] = include_bytes!("../tests/data/SHA256SUMS");
    const SUMS_ASC: &[u8] = include_bytes!("../tests/data/SHA256SUMS.asc");
    const INRELEASE: &[u8] = include_bytes!("../tests/data/InRelease");
    const PACKAGES_FILE: &[u8] = include_bytes!("../tests/data/Packages");
    const NOW: u64 = 1_797_724_800;
    const REPO: &str = "https://github.com/TwinRocket/meshloom";
    const SUITE: &str = "https://twinrocket.github.io/meshloom/apt/dists/testing";

    fn put(web: &FakeWeb, url: &str, body: &[u8]) {
        web.put(url, Page::Body(body.to_vec()));
    }

    fn put_sums(web: &FakeWeb, tag: &str) {
        let files = format!("{REPO}/releases/download/{tag}");
        put(web, &format!("{files}/SHA256SUMS"), SUMS);
        put(web, &format!("{files}/SHA256SUMS.asc"), SUMS_ASC);
    }

    /// The web as it was on the day of release 5.1.0.
    fn web() -> FakeWeb {
        let web = FakeWeb::default();
        web.put(
            &format!("{REPO}/releases/latest"),
            Page::Redirect(format!("{REPO}/releases/tag/5.1.0")),
        );
        put_sums(&web, "5.1.0");
        put(&web, &format!("{SUITE}/InRelease"), INRELEASE);
        put(&web, &format!("{SUITE}/{PACKAGES}"), PACKAGES_FILE);
        web
    }

    fn with<T>(web: &FakeWeb, run: impl FnOnce(&Sources) -> T) -> T {
        run(&Sources {
            fetcher: &web.fetcher(),
            keyring: &release_keyring(None, NOW).unwrap(),
            now: NOW,
        })
    }

    #[test]
    fn finds_the_real_release_on_both_channels() {
        let version: Version = "5.1.0".parse().unwrap();
        with(&web(), |s| {
            assert_eq!(s.offered(Channel::Stable).unwrap(), version);
            assert_eq!(s.offered(Channel::Beta).unwrap(), version);
            let sums = s.sums(&version).unwrap();
            assert_eq!(
                hex(&sums.hash_of("install.sh").unwrap()),
                "28cc563bf7754e4fca5d4eb3b085fb1946b8f67f616b148f5511b676c76518ed"
            );
            assert!(sums.hash_of("meshloom-5.1.0-windows-x64.zip").is_err());
        });
    }

    #[test]
    fn a_release_without_its_signed_list_yet_is_not_available() {
        with(&web(), |s| {
            let error = s.sums(&"5.2.0".parse().unwrap()).unwrap_err();
            assert_eq!(error.kind, Kind::Unavailable);
        });
    }

    #[test]
    fn a_signed_list_of_another_version_names_no_usable_file() {
        let web = web();
        put_sums(&web, "5.2.0");
        with(&web, |s| {
            let sums = s.sums(&"5.2.0".parse().unwrap()).unwrap();
            assert!(sums.hash_of("meshloom_5.2.0-1_amd64.deb").is_err());
        });
    }

    #[test]
    fn refuses_an_odd_latest_redirect() {
        for tag in [
            format!("{REPO}/releases/tag/5.2.0-rc.1"),
            format!("{REPO}/releases/tag/v5.2.0"),
            format!("{REPO}/releases/tag/5.2.0/x"),
            format!("{REPO}/releases"),
            "https://evil.example/releases/tag/9.0.0".to_owned(),
        ] {
            let web = web();
            web.put(
                &format!("{REPO}/releases/latest"),
                Page::Redirect(tag.clone()),
            );
            with(&web, |s| {
                assert!(s.offered(Channel::Stable).is_err(), "{tag}")
            });
        }
    }

    #[test]
    fn beta_needs_both_answers_and_the_signed_hash() {
        let web = web();
        let other = b"Package: meshloom\nVersion: 9.0.0-1\n";
        put(&web, &format!("{SUITE}/{PACKAGES}"), other);
        with(&web, |s| {
            assert!(s.offered(Channel::Beta).is_err());
            assert!(s.offered(Channel::Stable).is_ok());
        });
        put(&web, &format!("{SUITE}/{PACKAGES}"), PACKAGES_FILE);
        with(&web, |s| assert!(s.offered(Channel::Beta).is_ok()));
        let changed = String::from_utf8(INRELEASE.to_vec())
            .unwrap()
            .replace("Label: Meshloom", "Label: Other");
        put(&web, &format!("{SUITE}/InRelease"), changed.as_bytes());
        with(&web, |s| assert!(s.offered(Channel::Beta).is_err()));
    }

    #[test]
    fn reads_the_candidate_of_the_signed_package_list() {
        let read = |packages: &str, suite: &str| {
            let hash = hex(&Sha256::digest(packages.as_bytes()));
            let release = format!(
                "Suite: {suite}\nMD5Sum:\n 00 1 {PACKAGES}\nSHA256:\n {hash} 1 {PACKAGES}\n"
            );
            candidate_version(&release, packages.as_bytes())
        };
        let one = "Package: other\nVersion: 1.0-1\n\nPackage: meshloom\nVersion: 5.2.0~rc.2-1\n";
        assert_eq!(read(one, "testing").unwrap(), "5.2.0-rc.2".parse().unwrap());
        assert!(read(one, "stable").is_err());
        assert!(read(&format!("{one}\n{one}"), "testing").is_err());
        assert!(read("Package: other\nVersion: 1.0.0-1\n", "testing").is_err());
    }

    #[test]
    fn the_file_list_is_strict() {
        let h = "a".repeat(64);
        assert!(Sums::parse(&format!("{h}  a\n{h} *b\n")).is_ok());
        for bad in [
            format!("{h}  a\n{h}  a\n"),
            format!("{h} a\n"),
            format!("{h}  \n"),
            format!("{}  a\n", "A".repeat(64)),
            format!("{}  a\n", "a".repeat(63)),
            format!("{h}  a\n\n"),
        ] {
            assert!(Sums::parse(&bad).is_err(), "{bad:?}");
        }
    }
}
