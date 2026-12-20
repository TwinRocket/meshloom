//! One error type: a sentence for `status.json` and the logs, and a kind for the code
//! that reacts to it (the installer translates the kind).

use std::fmt;

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Kind {
    /// The download failed, or the server answered something else than expected.
    Network,
    /// The version has no file for this computer, or its files are not all online yet.
    Unavailable,
    /// The signature, or the hash it covers, does not match.
    Signature,
    /// Not enough free disk space.
    Space,
    /// The signed source offers nothing above the installed version.
    NotNewer,
    /// Another update or channel switch holds the lock.
    Busy,
    /// Windows refused to run a program: Smart App Control, a policy, the antivirus.
    Blocked,
    /// The new version failed its trial. The one in place, if any, was not touched.
    FailedTrial,
    /// The version is in place and does not run.
    DoesNotStart,
    /// Another program holds files that must be replaced.
    InUse,
    /// This computer cannot run Meshloom.
    Unsupported,
    Other,
}

impl Kind {
    /// `code` in `status.json`, for the failures the app has its own words for.
    pub fn code(self) -> Option<&'static str> {
        match self {
            Self::Network => Some("network"),
            Self::Unavailable => Some("not_available"),
            Self::Signature => Some("signature"),
            Self::Space => Some("disk_full"),
            Self::Blocked => Some("blocked_by_windows"),
            Self::FailedTrial | Self::DoesNotStart => Some("new_version_does_not_start"),
            Self::NotNewer | Self::Busy | Self::InUse | Self::Unsupported | Self::Other => None,
        }
    }

    /// What an error of the system is about.
    pub fn of(error: &std::io::Error) -> Self {
        if error.kind() == std::io::ErrorKind::StorageFull {
            Self::Space
        } else if error.raw_os_error().is_some_and(is_refusal) {
            Self::Blocked
        } else {
            Self::Other
        }
    }
}

/// Every Windows error (`winerror.h`) that means "this program may not run here". No other
/// system has errors with these numbers.
pub const REFUSALS: [i32; 18] = [
    225,  // ERROR_VIRUS_INFECTED
    226,  // ERROR_VIRUS_DELETED
    577,  // ERROR_INVALID_IMAGE_HASH: only signed programs may run
    786,  // ERROR_ACCESS_DISABLED_NO_SAFER_UI_BY_POLICY
    1260, // ERROR_ACCESS_DISABLED_BY_POLICY
    // ERROR_SYSTEM_INTEGRITY_*: Smart App Control and App Control for Business.
    4550, 4551, 4552, 4553, 4554, 4555, 4556, 4557, 4558, 4559, 4580, 4581, 4582,
];

pub fn is_refusal(code: i32) -> bool {
    REFUSALS.contains(&code)
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Error {
    pub kind: Kind,
    pub message: String,
}

pub type Result<T> = std::result::Result<T, Error>;

impl Error {
    pub fn new(kind: Kind, message: impl Into<String>) -> Self {
        Self {
            kind,
            message: message.into(),
        }
    }

    pub fn other(message: impl Into<String>) -> Self {
        Self::new(Kind::Other, message)
    }

    pub fn network(message: impl Into<String>) -> Self {
        Self::new(Kind::Network, message)
    }

    pub fn signature(message: impl Into<String>) -> Self {
        Self::new(Kind::Signature, message)
    }
}

impl fmt::Display for Error {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str(&self.message)
    }
}

impl std::error::Error for Error {}

/// Says what was being done when an I/O error came.
pub trait Context<T> {
    fn context(self, what: impl fmt::Display) -> Result<T>;
}

impl<T> Context<T> for std::io::Result<T> {
    fn context(self, what: impl fmt::Display) -> Result<T> {
        self.map_err(|e| Error::new(Kind::of(&e), format!("{what}: {e}")))
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_refusal_of_windows_is_told_from_the_rest() {
        let kind = |code| Kind::of(&std::io::Error::from_raw_os_error(code));
        // The one met in practice, with Smart App Control on.
        assert_eq!(kind(4551), Kind::Blocked);
        assert_eq!(kind(1260), Kind::Blocked);
        assert_eq!(kind(5), Kind::Other);
        let full = Err::<(), _>(std::io::Error::from(std::io::ErrorKind::StorageFull));
        assert_eq!(full.context("x").unwrap_err().kind, Kind::Space);
    }
}
