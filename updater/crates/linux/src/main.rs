//! The root side of the `.deb` and `.rpm` packages, one program under two names:
//!
//! - `apply-update` upgrades the `meshloom` package, and only it, with apt or dnf;
//! - `set-channel stable|beta|--publish` chooses the suite of its package source.
//!
//! The app only *triggers* a systemd unit by touching an empty file. Nothing here reads,
//! deletes or chowns anything the app can write, and what is installed is whatever the
//! signed repository offers. `docs/dev/linux-packages.md` describes the whole.

#[cfg(unix)]
mod channel;
#[cfg(unix)]
mod host;
#[cfg(unix)]
mod source;
#[cfg(unix)]
mod update;

#[cfg(unix)]
fn main() {
    use std::ffi::{OsStr, OsString};
    use std::path::PathBuf;

    let mut args = std::env::args_os();
    let called = PathBuf::from(args.next().unwrap_or_default());
    let args: Vec<OsString> = args.collect();
    let code = match called.file_name().and_then(OsStr::to_str) {
        Some("apply-update") => update::main(&args),
        Some("set-channel") => channel::main(&args),
        _ => {
            host::say("Run this program as apply-update or set-channel.");
            2
        }
    };
    std::process::exit(code);
}

#[cfg(not(unix))]
fn main() {
    eprintln!("This program runs on Linux only.");
    std::process::exit(1);
}
