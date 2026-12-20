//! The platform-neutral half of the Meshloom updater: see `docs/dev/windows.md` and the
//! README of this workspace.

pub mod archive;
pub mod channel;
pub mod error;
pub mod fetch;
pub mod openpgp;
pub mod run;
pub mod sources;
pub mod store;
#[doc(hidden)]
pub mod testing;
pub mod trust;
pub mod version;

pub use channel::{Channel, Unsupported};
pub use error::{Context, Error, Kind, Result};
pub use version::Version;
