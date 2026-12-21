//! Meshloom on Windows: the service host, the updater and the installer.
//! `docs/dev/windows.md` describes the whole.

pub mod engine;
pub mod files;
pub mod health;
pub mod layout;
pub mod logfile;
pub mod screen;
pub mod setup;

#[cfg(windows)]
pub mod sys;
