//! The platform-neutral half of the Meshloom updater: see `docs/dev/windows.md` and the
//! README of this workspace.

#[cfg(feature = "download")]
pub mod archive;
pub mod channel;
pub mod error;
#[cfg(feature = "download")]
pub mod fetch;
#[cfg(feature = "download")]
pub mod openpgp;
pub mod run;
#[cfg(feature = "download")]
pub mod sources;
pub mod store;
#[doc(hidden)]
pub mod testing;
#[cfg(feature = "download")]
pub mod trust;
pub mod version;

pub use channel::{Channel, Unsupported};
pub use error::{Context, Error, Kind, Result};
pub use version::Version;
