//! One error type: a sentence for `status.json` and the logs, and a kind for the code
//! that reacts to it (the installer translates the kind).

use std::fmt;

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Kind {
    /// The download failed, or the server answered something else than expected.
    Network,
    /// The signature, or the hash it covers, does not match.
    Signature,
    /// Not enough free disk space.
    Space,
    /// The signed source offers nothing above the installed version.
    NotNewer,
    /// Another update or channel switch holds the lock.
    Busy,
    Other,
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
        self.map_err(|e| {
            let kind = if e.kind() == std::io::ErrorKind::StorageFull {
                Kind::Space
            } else {
                Kind::Other
            };
            Error::new(kind, format!("{what}: {e}"))
        })
    }
}
