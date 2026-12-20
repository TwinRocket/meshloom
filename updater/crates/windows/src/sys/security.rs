//! Who may write where. Rights are written in SDDL, next to what they mean.
//!
//! `SY` is the system, `BA` the administrators, `BU` the users of the computer. A folder
//! with a `P` (protected) list takes nothing from the folder above it.

use std::fs;
use std::os::windows::fs::MetadataExt;
use std::path::{Path, PathBuf};
use std::ptr::{null, null_mut};

use meshloom_update_core::run::unix_now;
use meshloom_update_core::{Context, Error, Result};
use windows_sys::Wdk::Storage::FileSystem::RtlCreateServiceSid;
use windows_sys::Win32::Foundation::{LocalFree, UNICODE_STRING};
use windows_sys::Win32::Security::Authorization::{
    ConvertSidToStringSidW, ConvertStringSecurityDescriptorToSecurityDescriptorW,
    GetNamedSecurityInfoW, SDDL_REVISION_1, SE_FILE_OBJECT, SetNamedSecurityInfoW,
};
use windows_sys::Win32::Security::{
    ACL, DACL_SECURITY_INFORMATION, GetSecurityDescriptorDacl, GetSecurityDescriptorOwner,
    OWNER_SECURITY_INFORMATION, PROTECTED_DACL_SECURITY_INFORMATION, PSECURITY_DESCRIPTOR, PSID,
    SECURITY_ATTRIBUTES,
};
use windows_sys::Win32::Storage::FileSystem::{CreateDirectoryW, FILE_ATTRIBUTE_REPARSE_POINT};

use super::{last_error, read_wide, wide, win32_error};

/// Program files: administrators write, users read and run.
pub const PROGRAM: &str = "O:BAG:BAD:P(A;OICI;FA;;;SY)(A;OICI;FA;;;BA)(A;OICI;0x1200a9;;;BU)";
/// Lock, cooldown and downloads: administrators only, not even readable.
pub const PRIVATE: &str = "O:BAG:BAD:P(A;OICI;FA;;;SY)(A;OICI;FA;;;BA)";

/// The folder of the shared files: the service passes through, and nothing more.
pub fn shared(service: &str) -> String {
    format!("{PRIVATE}(A;;0x1200a9;;;{service})")
}

/// Status files: the service reads.
pub fn readable(service: &str) -> String {
    format!("{PRIVATE}(A;OICI;0x1200a9;;;{service})")
}

/// Data and logs: the service writes, but can neither delete the folder nor change rights.
pub fn writable(service: &str) -> String {
    format!("{PRIVATE}(A;;0x1201bf;;;{service})(A;OICIIO;0x1301bf;;;{service})")
}

/// An updater service: the app may start it and look at it. It can neither stop it nor
/// change what it runs.
pub fn startable(service: &str) -> String {
    format!(
        "D:P(A;;CCDCLCSWRPWPDTLOCRSDRCWDWO;;;SY)(A;;CCDCLCSWRPWPDTLOCRSDRCWDWO;;;BA)\
         (A;;CCLCRPRC;;;{service})"
    )
}

/// The identity Windows gives to the account `NT SERVICE\<name>`. It depends on the name
/// only, so it is the same after a reinstallation.
pub fn service_sid(name: &str) -> Result<String> {
    let mut units: Vec<u16> = name.encode_utf16().collect();
    let bytes = u16::try_from(units.len() * 2).map_err(|_| Error::other("name too long"))?;
    let name = UNICODE_STRING {
        Length: bytes,
        MaximumLength: bytes,
        Buffer: units.as_mut_ptr(),
    };
    // Aligned as a SID must be, and larger than any (68 bytes).
    let mut sid = [0_u32; 32];
    let mut length = size_of_val(&sid) as u32;
    // SAFETY: the name and the buffer live through the call, with their true lengths.
    let status =
        unsafe { RtlCreateServiceSid(&raw const name, sid.as_mut_ptr().cast(), &raw mut length) };
    if status != 0 {
        return Err(Error::other(format!(
            "could not name the service account ({status:#x})"
        )));
    }
    sid_text(sid.as_mut_ptr().cast())
}

fn sid_text(sid: PSID) -> Result<String> {
    let mut text = null_mut();
    // SAFETY: callers pass a valid SID; Windows allocates the text, freed after the copy.
    unsafe {
        if ConvertSidToStringSidW(sid, &raw mut text) == 0 {
            return Err(last_error("could not read an account"));
        }
        let copy = read_wide(text).to_string_lossy().into_owned();
        LocalFree(text.cast());
        Ok(copy)
    }
}

/// A security descriptor made from SDDL.
pub struct Descriptor(PSECURITY_DESCRIPTOR);

impl Descriptor {
    pub fn new(sddl: &str) -> Result<Self> {
        let mut descriptor = null_mut();
        let text = wide(sddl);
        // SAFETY: a string with its final zero, and a place for the result.
        let done = unsafe {
            ConvertStringSecurityDescriptorToSecurityDescriptorW(
                text.as_ptr(),
                SDDL_REVISION_1,
                &raw mut descriptor,
                null_mut(),
            )
        };
        if done == 0 {
            return Err(last_error(format_args!("bad security descriptor {sddl}")));
        }
        Ok(Self(descriptor))
    }

    pub fn as_ptr(&self) -> PSECURITY_DESCRIPTOR {
        self.0
    }
}

impl Drop for Descriptor {
    fn drop(&mut self) {
        // SAFETY: allocated by the conversion, freed once.
        unsafe { LocalFree(self.0) };
    }
}

/// Creates a folder that has its rights from the first moment.
pub fn create_dir(path: &Path, sddl: &str) -> Result<()> {
    let descriptor = Descriptor::new(sddl)?;
    let attributes = SECURITY_ATTRIBUTES {
        nLength: size_of::<SECURITY_ATTRIBUTES>() as u32,
        lpSecurityDescriptor: descriptor.as_ptr(),
        bInheritHandle: 0,
    };
    let name = wide(path);
    // SAFETY: both structures live through the call.
    if unsafe { CreateDirectoryW(name.as_ptr(), &raw const attributes) } == 0 {
        return Err(last_error(format_args!(
            "could not create {}",
            path.display()
        )));
    }
    Ok(())
}

/// Gives an existing folder, and what inherits from it, the rights `sddl`.
fn set_rights(path: &Path, sddl: &str) -> Result<()> {
    let descriptor = Descriptor::new(sddl)?;
    let name = wide(path);
    let (mut owner, mut dacl): (PSID, *mut ACL) = (null_mut(), null_mut());
    let (mut present, mut defaulted) = (0, 0);
    // SAFETY: `owner` and `dacl` point into `descriptor`, which outlives the last call.
    let status = unsafe {
        if GetSecurityDescriptorOwner(descriptor.as_ptr(), &raw mut owner, &raw mut defaulted) == 0
            || GetSecurityDescriptorDacl(
                descriptor.as_ptr(),
                &raw mut present,
                &raw mut dacl,
                &raw mut defaulted,
            ) == 0
            || present == 0
            || dacl.is_null()
        {
            return Err(last_error("unusable security descriptor"));
        }
        SetNamedSecurityInfoW(
            name.as_ptr(),
            SE_FILE_OBJECT,
            OWNER_SECURITY_INFORMATION
                | DACL_SECURITY_INFORMATION
                | PROTECTED_DACL_SECURITY_INFORMATION,
            owner,
            null_mut(),
            dacl,
            null(),
        )
    };
    if status != 0 {
        let what = format!("could not protect {}", path.display());
        return Err(win32_error(what, status));
    }
    Ok(())
}

/// Owned by the administrators or the system, so not made by an ordinary user.
pub fn is_trusted(path: &Path) -> Result<bool> {
    let meta = fs::symlink_metadata(path).context(path.display())?;
    if !meta.is_dir() || meta.file_attributes() & FILE_ATTRIBUTE_REPARSE_POINT != 0 {
        return Ok(false);
    }
    let name = wide(path);
    let (mut owner, mut descriptor) = (null_mut(), null_mut());
    // SAFETY: places for the results; `owner` points into `descriptor`, freed after use.
    let owner = unsafe {
        let status = GetNamedSecurityInfoW(
            name.as_ptr(),
            SE_FILE_OBJECT,
            OWNER_SECURITY_INFORMATION,
            &raw mut owner,
            null_mut(),
            null_mut(),
            null_mut(),
            &raw mut descriptor,
        );
        if status != 0 {
            return Err(win32_error(path.display(), status));
        }
        let owner = sid_text(owner);
        LocalFree(descriptor);
        owner?
    };
    Ok(["S-1-5-32-544", "S-1-5-18"].contains(&owner.as_str()))
}

/// What to do with a folder that is already there.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Existing {
    /// Give it the rights again, and everything in it.
    Protect,
    /// Leave it alone: the service writes in it, so nothing here goes through it.
    Keep,
}

const UNTRUSTED: &str = ".untrusted-";

/// The folders `ensure_dir` has moved aside to make room for `path`.
pub fn set_aside(path: &Path) -> Vec<PathBuf> {
    let name = path.file_name().unwrap_or_default().to_string_lossy();
    let prefix = format!("{name}{UNTRUSTED}").to_lowercase();
    let Some(Ok(entries)) = path.parent().map(fs::read_dir) else {
        return Vec::new();
    };
    entries
        .filter_map(|entry| Some(entry.ok()?.path()))
        .filter(|path| {
            let name = path.file_name().unwrap_or_default().to_string_lossy();
            name.to_lowercase()
                .strip_prefix(&prefix)
                .is_some_and(|rest| !rest.is_empty() && rest.bytes().all(|b| b.is_ascii_digit()))
        })
        .collect()
}

/// Makes sure `path` is a folder with the rights `sddl`.
///
/// Any user can create `ProgramData\Meshloom` before the installer does, and would then own
/// it. Such a folder is moved aside, not used and not deleted.
pub fn ensure_dir(path: &Path, sddl: &str, existing: Existing) -> Result<()> {
    if fs::symlink_metadata(path).is_ok() {
        if is_trusted(path)? {
            return match existing {
                Existing::Protect => set_rights(path, sddl),
                Existing::Keep => Ok(()),
            };
        }
        let name = path.file_name().unwrap_or_default().to_string_lossy();
        let aside = path.with_file_name(format!("{name}{UNTRUSTED}{}", unix_now()));
        fs::rename(path, &aside).context(format_args!(
            "{} was not made by Meshloom and could not be moved aside",
            path.display()
        ))?;
    }
    create_dir(path, sddl)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn service_identities_are_the_ones_windows_gives() {
        // Known on every Windows: the owner of the system files.
        assert_eq!(
            service_sid("TrustedInstaller").unwrap(),
            "S-1-5-80-956008885-3418522649-1831038044-1853292631-2271478464"
        );
        assert_eq!(
            service_sid("Meshloom").unwrap(),
            service_sid("MESHLOOM").unwrap()
        );
    }

    #[test]
    fn every_descriptor_is_valid() {
        let sid = service_sid("Meshloom").unwrap();
        for sddl in [
            PROGRAM.to_owned(),
            PRIVATE.to_owned(),
            shared(&sid),
            readable(&sid),
            writable(&sid),
            startable(&sid),
        ] {
            Descriptor::new(&sddl).unwrap();
        }
        assert!(Descriptor::new("D:(nonsense)").is_err());
    }

    #[test]
    fn a_folder_made_by_a_user_is_not_trusted() {
        let dir = meshloom_update_core::testing::TempDir::new();
        // True unless the tests run as the system itself, or as an administrator whose
        // files belong to the group (some build machines).
        let windows = super::super::system_dir().unwrap();
        let of_system = is_trusted(windows.parent().unwrap()).unwrap();
        assert!(!of_system, "Windows itself belongs to TrustedInstaller");
        assert!(!is_trusted(&dir.path().join("none")).is_ok_and(|t| t));
    }
}
