//! The installer: its options and its words. What it does to Windows is in `install` and
//! `window`.

pub mod args;
pub mod text;

#[cfg(windows)]
pub mod install;
#[cfg(windows)]
pub mod window;
