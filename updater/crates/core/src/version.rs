//! Meshloom versions: `X.Y.Z` and `X.Y.Z-rc.N`, nothing else.
//!
//! Same rule as the shell helpers: at most six digits per number, no leading zero, a
//! candidate sorts below its final release. Anything else is refused rather than guessed.

use std::cmp::Ordering;
use std::fmt;
use std::str::FromStr;

use crate::error::{Error, Result};

#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash)]
pub struct Version {
    major: u32,
    minor: u32,
    patch: u32,
    /// `None` for a final release.
    rc: Option<u32>,
}

impl Version {
    pub const fn is_final(&self) -> bool {
        self.rc.is_none()
    }

    /// Reads the version of the project's Debian package: `X.Y.Z-1`, `X.Y.Z~rc.N-1`.
    pub fn from_debian(text: &str) -> Result<Self> {
        let refuse = || Error::other(format!("not a Meshloom package version: {text:?}"));
        let (upstream, revision) = text.rsplit_once('-').ok_or_else(refuse)?;
        number(revision).ok_or_else(refuse)?;
        if upstream.contains('-') {
            return Err(refuse());
        }
        upstream
            .replacen("~rc.", "-rc.", 1)
            .parse()
            .map_err(|_| refuse())
    }
}

fn number(text: &str) -> Option<u32> {
    let plain = (1..=6).contains(&text.len()) && text.bytes().all(|b| b.is_ascii_digit());
    if !plain || (text.len() > 1 && text.starts_with('0')) {
        return None;
    }
    text.parse().ok()
}

impl FromStr for Version {
    type Err = Error;

    fn from_str(text: &str) -> Result<Self> {
        let refuse = || Error::other(format!("not a Meshloom version: {text:?}"));
        let (base, rc) = match text.split_once("-rc.") {
            Some((base, rc)) => {
                let rc = number(rc).filter(|n| *n > 0).ok_or_else(refuse)?;
                (base, Some(rc))
            }
            None => (text, None),
        };
        let mut parts = base.split('.');
        let mut next = || parts.next().and_then(number).ok_or_else(refuse);
        let (major, minor, patch) = (next()?, next()?, next()?);
        if parts.next().is_some() {
            return Err(refuse());
        }
        Ok(Self {
            major,
            minor,
            patch,
            rc,
        })
    }
}

impl fmt::Display for Version {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        write!(f, "{}.{}.{}", self.major, self.minor, self.patch)?;
        match self.rc {
            Some(rc) => write!(f, "-rc.{rc}"),
            None => Ok(()),
        }
    }
}

impl Ord for Version {
    fn cmp(&self, other: &Self) -> Ordering {
        let key = |v: &Self| (v.major, v.minor, v.patch, v.rc.unwrap_or(u32::MAX));
        key(self).cmp(&key(other))
    }
}

impl PartialOrd for Version {
    fn partial_cmp(&self, other: &Self) -> Option<Ordering> {
        Some(self.cmp(other))
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn v(text: &str) -> Version {
        text.parse().unwrap()
    }

    #[test]
    fn reads_and_writes_the_two_forms() {
        for text in ["0.0.0", "5.1.0", "10.20.300", "5.2.0-rc.1", "5.2.0-rc.12"] {
            assert_eq!(v(text).to_string(), text);
        }
    }

    #[test]
    fn refuses_everything_else() {
        for text in [
            "",
            "5",
            "5.1",
            "5.1.0.0",
            "v5.1.0",
            "5.1.0 ",
            " 5.1.0",
            "5.1.0\n",
            "05.1.0",
            "5.01.0",
            "5.1.-1",
            "5.1.+1",
            "5..0",
            "5.1.0-rc",
            "5.1.0-rc.",
            "5.1.0-rc.0",
            "5.1.0-rc.01",
            "5.1.0-rc.1-rc.2",
            "5.1.0-beta.1",
            "5.1.0-RC.1",
            "5.1.0+build",
            "5.1.0~rc.1",
            "1234567.0.0",
            "5.1.0/../..",
            "5.1.\u{0661}",
        ] {
            assert!(text.parse::<Version>().is_err(), "{text:?}");
        }
    }

    #[test]
    fn orders_candidates_below_their_release() {
        let sorted = [
            "4.18.3",
            "5.0.0-rc.1",
            "5.0.0-rc.2",
            "5.0.0-rc.10",
            "5.0.0",
            "5.0.1-rc.1",
            "5.0.1",
            "5.10.0",
            "10.0.0",
        ];
        for pair in sorted.windows(2) {
            assert!(v(pair[0]) < v(pair[1]), "{pair:?}");
        }
        assert_eq!(v("5.0.0").cmp(&v("5.0.0")), Ordering::Equal);
    }

    #[test]
    fn reads_package_versions() {
        assert_eq!(Version::from_debian("5.1.0-1").unwrap(), v("5.1.0"));
        assert_eq!(
            Version::from_debian("5.2.0~rc.3-1").unwrap(),
            v("5.2.0-rc.3")
        );
        for text in [
            "5.1.0",
            "5.1.0-",
            "5.1.0-x",
            "5.2.0-rc.3-1",
            "1:5.1.0-1",
            "5.1.0~rc.1~rc.2-1",
        ] {
            assert!(Version::from_debian(text).is_err(), "{text:?}");
        }
    }
}
