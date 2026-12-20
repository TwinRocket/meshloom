//! Everything that calls Windows.

use std::ffi::{OsStr, OsString};
use std::os::windows::ffi::{OsStrExt, OsStringExt};
use std::path::{Path, PathBuf};
use std::process::Command;
use std::ptr::null_mut;

use meshloom_update_core::{Context, Error, Kind, Result};
use windows_sys::Win32::System::Com::CoTaskMemFree;
use windows_sys::Win32::System::SystemInformation::GetSystemDirectoryW;
use windows_sys::Win32::System::Threading::CREATE_NO_WINDOW;
use windows_sys::Win32::UI::Shell::{
    FOLDERID_CommonPrograms, FOLDERID_ProgramData, FOLDERID_ProgramFiles, SHGetKnownFolderPath,
};
use windows_sys::core::{GUID, PWSTR};

use crate::layout::Layout;

pub mod check;
pub mod host;
pub mod machine;
pub mod net;
pub mod power;
pub mod registry;
pub mod scm;
pub mod security;
pub mod service;
pub mod updater;

/// A string as Windows reads it: UTF-16, with a final zero.
pub fn wide(text: impl AsRef<OsStr>) -> Vec<u16> {
    text.as_ref().encode_wide().chain([0]).collect()
}

/// The last Windows error of this thread, after `what`.
pub fn last_error(what: impl std::fmt::Display) -> Error {
    system_error(what, &std::io::Error::last_os_error())
}

pub(crate) fn win32_error(what: impl std::fmt::Display, code: u32) -> Error {
    system_error(what, &std::io::Error::from_raw_os_error(code.cast_signed()))
}

fn system_error(what: impl std::fmt::Display, error: &std::io::Error) -> Error {
    Error::new(Kind::of(error), format!("{what}: {error}"))
}

/// Reads a string that ends with a zero.
///
/// # Safety
/// `text` is null or points at such a string.
pub(crate) unsafe fn read_wide(text: *const u16) -> OsString {
    if text.is_null() {
        return OsString::new();
    }
    let mut length = 0;
    // SAFETY: the caller promises a final zero, so every unit up to it is readable.
    let units = unsafe {
        while *text.add(length) != 0 {
            length += 1;
        }
        std::slice::from_raw_parts(text, length)
    };
    OsString::from_wide(units)
}

/// Asked from Windows, not from the environment, which another program could have set.
fn known_folder(id: &GUID) -> Result<PathBuf> {
    let mut path: PWSTR = null_mut();
    // SAFETY: valid pointers; Windows allocates `path`, freed below in every case.
    let (status, found) = unsafe {
        let status = SHGetKnownFolderPath(id, 0, null_mut(), &raw mut path);
        let found = read_wide(path);
        CoTaskMemFree(path.cast());
        (status, found)
    };
    if status != 0 || found.is_empty() {
        return Err(Error::other("could not find a system folder"));
    }
    Ok(found.into())
}

pub fn layout() -> Result<Layout> {
    Ok(Layout {
        program: known_folder(&FOLDERID_ProgramFiles)?.join("Meshloom"),
        shared: known_folder(&FOLDERID_ProgramData)?.join("Meshloom"),
    })
}

/// The shortcut in the Start menu of every user.
pub fn start_menu_shortcut() -> Result<PathBuf> {
    Ok(known_folder(&FOLDERID_CommonPrograms)?.join("Meshloom.url"))
}

pub fn system_dir() -> Result<PathBuf> {
    let mut buffer = [0_u16; 260];
    // SAFETY: the buffer is as long as said.
    let length = unsafe { GetSystemDirectoryW(buffer.as_mut_ptr(), buffer.len() as u32) };
    match buffer.get(..length as usize) {
        Some(path) if length > 0 => Ok(OsString::from_wide(path).into()),
        _ => Err(last_error("could not find the system folder")),
    }
}

/// Runs a program of the system folder, without a window.
pub fn run_system_tool(name: &str, args: &[&str]) -> Result<()> {
    use std::os::windows::process::CommandExt;
    let status = Command::new(system_dir()?.join(name))
        .args(args)
        .creation_flags(CREATE_NO_WINDOW)
        .stdin(std::process::Stdio::null())
        .stdout(std::process::Stdio::null())
        .stderr(std::process::Stdio::null())
        .status()
        .context(format_args!("could not run {name}"))?;
    if status.success() {
        Ok(())
    } else {
        Err(Error::other(format!("{name} failed ({status})")))
    }
}

/// `"C:\Program Files\x.exe" a b`, as the service manager expects it.
pub fn command_line(program: &Path, args: &[&str]) -> String {
    let mut line = format!("\"{}\"", program.display());
    for arg in args {
        line.push(' ');
        line.push_str(arg);
    }
    line
}

/// The program of such a line.
pub fn program_of(line: &OsStr) -> Option<PathBuf> {
    let line = line.to_str()?;
    let program = match line.strip_prefix('"') {
        Some(rest) => rest.split('"').next()?,
        None => line.split(' ').next()?,
    };
    Some(program.into())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn finds_the_system_folders() {
        let layout = layout().unwrap();
        assert!(layout.program.ends_with("Program Files\\Meshloom"));
        assert!(layout.shared.ends_with("ProgramData\\Meshloom"));
        assert!(system_dir().unwrap().join("netsh.exe").is_file());
    }

    #[test]
    fn command_lines_are_quoted() {
        let program = Path::new("C:\\Program Files\\Meshloom\\a.exe");
        let line = command_line(program, &["service", "update"]);
        assert_eq!(
            line,
            "\"C:\\Program Files\\Meshloom\\a.exe\" service update"
        );
        assert_eq!(program_of(OsStr::new(&line)).unwrap(), program);
        assert_eq!(
            program_of(OsStr::new("C:\\a.exe -k")).unwrap(),
            Path::new("C:\\a.exe")
        );
    }
}
