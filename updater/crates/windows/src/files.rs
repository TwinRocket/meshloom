//! The list of the files of a version, written when it is unpacked. The installer reads it
//! to know whether an installed version is whole: an antivirus, a full disk or a user can
//! have removed or damaged any file.

use std::fs::{self, File};
use std::io::{self, Read};
use std::path::Path;

use meshloom_update_core::store::write_atomic;
use meshloom_update_core::{Context, Error, Result};
use sha2::{Digest, Sha256};

/// At the top of the folder of a version, in the format of `sha256sum`.
const LIST: &str = "files.sha256";
const MAX_LIST: u64 = 32 * 1024 * 1024;

/// Lists every file of `dir`, which has just been unpacked.
pub fn write_list(dir: &Path) -> Result<()> {
    let mut lines = Vec::new();
    walk(dir, "", &mut lines).context("could not list the files of the new version")?;
    lines.sort();
    write_atomic(&dir.join(LIST), lines.concat().as_bytes())
}

fn walk(dir: &Path, prefix: &str, lines: &mut Vec<String>) -> io::Result<()> {
    for entry in fs::read_dir(dir)? {
        let entry = entry?;
        let name = format!("{prefix}{}", entry.file_name().to_string_lossy());
        if entry.file_type()?.is_dir() {
            walk(&entry.path(), &format!("{name}/"), lines)?;
        } else if name != LIST {
            lines.push(format!("{}  {name}\n", hash(&entry.path())?));
        }
    }
    Ok(())
}

/// Every file of the list is there, as it was unpacked. Files that are not in it are
/// ignored.
pub fn check_list(dir: &Path) -> Result<()> {
    let mut list = String::new();
    File::open(dir.join(LIST))
        .and_then(|file| file.take(MAX_LIST).read_to_string(&mut list))
        .context("could not read the list of its files")?;
    for line in list.lines() {
        let (expected, name) = line
            .split_once("  ")
            .ok_or_else(|| Error::other("the list of its files is damaged"))?;
        match hash(&dir.join(name)) {
            Ok(found) if found == expected => {}
            Ok(_) => return Err(Error::other(format!("{name} is damaged"))),
            Err(e) => return Err(e).context(format_args!("could not read {name}")),
        }
    }
    Ok(())
}

fn hash(path: &Path) -> io::Result<String> {
    let mut hasher = Sha256::new();
    let mut file = File::open(path)?;
    let mut buffer = vec![0; 64 * 1024];
    loop {
        match file.read(&mut buffer) {
            Ok(0) => return Ok(format!("{:x}", hasher.finalize())),
            Ok(n) => hasher.update(&buffer[..n]),
            Err(e) if e.kind() == io::ErrorKind::Interrupted => {}
            Err(e) => return Err(e),
        }
    }
}

#[cfg(test)]
mod tests {
    use meshloom_update_core::testing::TempDir;

    use super::*;

    #[test]
    fn a_missing_or_changed_file_is_found() {
        let dir = TempDir::new();
        let dir = dir.path();
        fs::create_dir_all(dir.join("a/b")).unwrap();
        fs::write(dir.join("a/b/one.py"), "1").unwrap();
        fs::write(dir.join("two"), "").unwrap();
        assert!(check_list(dir).is_err(), "no list yet");
        write_list(dir).unwrap();
        check_list(dir).unwrap();
        // Not in the list: nobody's business.
        fs::write(dir.join("three"), "3").unwrap();
        check_list(dir).unwrap();

        fs::write(dir.join("two"), "2").unwrap();
        assert_eq!(check_list(dir).unwrap_err().message, "two is damaged");
        fs::write(dir.join("two"), "").unwrap();
        fs::remove_file(dir.join("a/b/one.py")).unwrap();
        let error = check_list(dir).unwrap_err();
        assert!(error.message.contains("could not read a/b/one.py"));
    }
}
