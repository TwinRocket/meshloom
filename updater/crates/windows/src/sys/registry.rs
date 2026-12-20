//! The entry in "Apps & features".

use std::ffi::c_void;
use std::path::PathBuf;
use std::ptr::{null, null_mut};

use meshloom_update_core::{Result, Version};
use windows_sys::Win32::Foundation::{ERROR_FILE_NOT_FOUND, ERROR_SUCCESS};
use windows_sys::Win32::System::Registry::{
    HKEY, HKEY_LOCAL_MACHINE, KEY_SET_VALUE, KEY_WOW64_64KEY, REG_DWORD, REG_OPTION_NON_VOLATILE,
    REG_SZ, REG_VALUE_TYPE, RegCloseKey, RegCreateKeyExW, RegDeleteTreeW, RegSetValueExW,
};

use super::{command_line, wide, win32_error};
use crate::layout::Layout;

const ENTRY: &str = r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\Meshloom";

struct Key(HKEY);

impl Drop for Key {
    fn drop(&mut self) {
        // SAFETY: opened below, closed once.
        unsafe { RegCloseKey(self.0) };
    }
}

impl Key {
    fn set(
        &self,
        name: &str,
        kind: REG_VALUE_TYPE,
        data: *const c_void,
        bytes: usize,
    ) -> Result<()> {
        // SAFETY: the callers below give `bytes` readable bytes at `data`.
        let status = unsafe {
            RegSetValueExW(
                self.0,
                wide(name).as_ptr(),
                0,
                kind,
                data.cast(),
                bytes as u32,
            )
        };
        if status == ERROR_SUCCESS {
            Ok(())
        } else {
            Err(win32_error("could not write to the registry", status))
        }
    }

    fn text(&self, name: &str, value: &str) -> Result<()> {
        let value = wide(value);
        self.set(name, REG_SZ, value.as_ptr().cast(), value.len() * 2)
    }

    fn number(&self, name: &str, value: u32) -> Result<()> {
        self.set(name, REG_DWORD, (&raw const value).cast(), 4)
    }
}

/// Lists `version`, with the uninstaller that came with it.
pub fn register(layout: &Layout, version: &Version) -> Result<()> {
    let mut key = null_mut();
    // SAFETY: a string with its final zero and a place for the result.
    let status = unsafe {
        RegCreateKeyExW(
            HKEY_LOCAL_MACHINE,
            wide(ENTRY).as_ptr(),
            0,
            null(),
            REG_OPTION_NON_VOLATILE,
            KEY_SET_VALUE | KEY_WOW64_64KEY,
            null(),
            &raw mut key,
            null_mut(),
        )
    };
    if status != ERROR_SUCCESS {
        return Err(win32_error("could not write to the registry", status));
    }
    let key = Key(key);
    let setup = layout.exe(version, "Meshloom-Setup.exe");
    let icon = icon(layout, version).display().to_string();
    key.text("DisplayName", "Meshloom")?;
    key.text("DisplayVersion", &version.to_string())?;
    key.text("Publisher", "TwinRocket")?;
    key.text("URLInfoAbout", "https://meshloom.app")?;
    key.text("DisplayIcon", &icon)?;
    key.text("InstallLocation", &layout.program.display().to_string())?;
    key.text("UninstallString", &command_line(&setup, &["--uninstall"]))?;
    let quiet = command_line(&setup, &["--uninstall", "--silent"]);
    key.text("QuietUninstallString", &quiet)?;
    key.number("NoModify", 1)?;
    key.number("NoRepair", 1)
}

/// The programs hold the icon of Meshloom (`build.rs`).
pub fn icon(layout: &Layout, version: &Version) -> PathBuf {
    layout.exe(version, "meshloom-service.exe")
}

pub fn unregister() -> Result<()> {
    // SAFETY: a string with its final zero, under a key that always exists.
    let status = unsafe { RegDeleteTreeW(HKEY_LOCAL_MACHINE, wide(ENTRY).as_ptr()) };
    if status == ERROR_SUCCESS || status == ERROR_FILE_NOT_FOUND {
        Ok(())
    } else {
        Err(win32_error("could not clean the registry", status))
    }
}
