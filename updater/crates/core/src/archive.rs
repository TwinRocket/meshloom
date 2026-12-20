//! Unpacks a release zip into a new directory.
//!
//! The zip has already been verified, so this guards against a packaging mistake more than
//! against an attacker, with the same strictness: plain relative names that mean one thing
//! on Windows, no link, no name twice, bounded count and size.

use std::collections::HashSet;
use std::fs::{self, File, OpenOptions};
use std::io::{self, Read, Seek};
use std::path::Path;

use zip::ZipArchive;

use crate::error::{Context, Error, Kind, Result};

#[derive(Debug, Clone, Copy)]
pub struct Limits {
    pub entries: usize,
    pub bytes: u64,
}

impl Default for Limits {
    fn default() -> Self {
        Self {
            entries: 60_000,
            bytes: 2 * 1024 * 1024 * 1024,
        }
    }
}

pub struct Archive<R> {
    zip: ZipArchive<R>,
    bytes: u64,
}

fn refuse(what: impl std::fmt::Display) -> Error {
    Error::other(format!("unusable archive: {what}"))
}

impl<R: Read + Seek> Archive<R> {
    /// Reads the index and checks all of it, before anything is written.
    pub fn open(file: R, limits: Limits) -> Result<Self> {
        let mut zip = ZipArchive::new(file).map_err(refuse)?;
        if zip.is_empty() || zip.len() > limits.entries {
            return Err(refuse("unexpected number of files"));
        }
        let mut bytes = 0_u64;
        let mut seen = HashSet::new();
        for i in 0..zip.len() {
            let entry = zip.by_index_raw(i).map_err(refuse)?;
            let name = entry.name().map_err(refuse)?;
            let plain = name.strip_suffix('/').unwrap_or(&name);
            if !is_plain_path(plain) {
                return Err(refuse(format!("bad name {name:?}")));
            }
            if entry.is_symlink() || entry.encrypted() {
                return Err(refuse(format!("{name:?} is not a plain file")));
            }
            // Windows does not tell `A` from `a`.
            if !seen.insert(plain.to_lowercase()) {
                return Err(refuse(format!("{name:?} is there twice")));
            }
            bytes = bytes
                .checked_add(entry.size())
                .filter(|total| *total <= limits.bytes)
                .ok_or_else(|| refuse("too large"))?;
        }
        Ok(Self { zip, bytes })
    }

    /// Bytes once unpacked.
    pub fn unpacked_size(&self) -> u64 {
        self.bytes
    }

    /// Unpacks into `target`, an existing empty directory. Files get the rights the
    /// directory hands down. `on_progress` gets the bytes written so far.
    pub fn unpack(mut self, target: &Path, on_progress: &mut dyn FnMut(u64)) -> Result<()> {
        let mut done = 0;
        for i in 0..self.zip.len() {
            let mut entry = self.zip.by_index(i).map_err(refuse)?;
            let name = entry.name().map_err(refuse)?.into_owned();
            let mut path = target.to_path_buf();
            path.extend(name.split('/').filter(|part| !part.is_empty()));
            let write = || format!("could not write {}", path.display());
            if entry.is_dir() {
                fs::create_dir_all(&path).context(write())?;
                continue;
            }
            if let Some(parent) = path.parent() {
                fs::create_dir_all(parent).context(write())?;
            }
            let mut file: File = OpenOptions::new()
                .write(true)
                .create_new(true)
                .open(&path)
                .context(write())?;
            let size = entry.size();
            // One byte more than announced shows an index that lies.
            let copied = io::copy(&mut (&mut entry).take(size + 1), &mut file).context(write())?;
            if copied != size {
                return Err(refuse(format!("{name:?} has another size than announced")));
            }
            done += copied;
            on_progress(done);
        }
        Ok(())
    }
}

/// `a/b.c`: relative, no `..`, and every part a name Windows takes literally.
fn is_plain_path(name: &str) -> bool {
    !name.is_empty() && name.len() <= 400 && name.split('/').all(is_plain_name)
}

fn is_plain_name(part: &str) -> bool {
    let odd = |c: char| c.is_control() || "\\:*?\"<>|".contains(c);
    if part.is_empty() || part.contains(odd) || part.ends_with(['.', ' ']) || part.starts_with(' ')
    {
        return false;
    }
    let stem = part.split('.').next().unwrap_or(part).trim_end();
    let stem = stem.to_ascii_uppercase();
    let device = matches!(
        stem.as_str(),
        "CON" | "PRN" | "AUX" | "NUL" | "CONIN$" | "CONOUT$"
    ) || (stem.chars().count() == 4
        && (stem.starts_with("COM") || stem.starts_with("LPT"))
        && stem.ends_with(|c: char| c.is_ascii_digit() || "\u{b9}\u{b2}\u{b3}".contains(c)));
    !device
}

/// Refuses early when the disk cannot hold `needed` bytes.
pub fn check_space(free: u64, needed: u64) -> Result<()> {
    if free >= needed {
        return Ok(());
    }
    let mb = |bytes: u64| bytes.div_ceil(1024 * 1024);
    Err(Error::new(
        Kind::Space,
        format!(
            "not enough free disk space: {} MB needed, {} MB free",
            mb(needed),
            mb(free)
        ),
    ))
}

#[cfg(test)]
mod tests {
    use std::io::{Cursor, Write};

    use zip::ZipWriter;
    use zip::write::SimpleFileOptions;

    use super::*;
    use crate::testing::TempDir;

    fn zip_of(files: &[(&str, &[u8])]) -> Cursor<Vec<u8>> {
        let mut zip = ZipWriter::new(Cursor::new(Vec::new()));
        for (name, body) in files {
            zip.start_file(*name, SimpleFileOptions::default()).unwrap();
            zip.write_all(body).unwrap();
        }
        zip.finish().unwrap()
    }

    fn open(files: &[(&str, &[u8])], limits: Limits) -> Result<Archive<Cursor<Vec<u8>>>> {
        Archive::open(zip_of(files), limits)
    }

    #[test]
    fn unpacks_files_and_folders() {
        let dir = TempDir::new();
        let files: &[(&str, &[u8])] = &[("app/main.py", b"x"), ("python/python.exe", b"yz")];
        let archive = open(files, Limits::default()).unwrap();
        assert_eq!(archive.unpacked_size(), 3);
        let mut seen = 0;
        archive.unpack(dir.path(), &mut |n| seen = n).unwrap();
        assert_eq!(seen, 3);
        assert_eq!(
            fs::read(dir.path().join("python").join("python.exe")).unwrap(),
            b"yz"
        );
    }

    #[test]
    fn refuses_names_that_leave_the_folder_or_mean_something_else() {
        for bad in [
            "../evil",
            "a/../../evil",
            "/etc/passwd",
            "a//b",
            "./a",
            "C:/evil",
            "C:evil",
            "a\\..\\evil",
            "\\\\host\\share",
            "file.txt:stream",
            "a/NUL",
            "aux.txt",
            "com1.log",
            "LPT9",
            "name.",
            "name ",
            "na\u{0}me",
            "what?",
        ] {
            assert!(!is_plain_path(bad), "{bad:?}");
            assert!(open(&[(bad, b"x")], Limits::default()).is_err(), "{bad:?}");
        }
        for good in ["a", "a/b.c", ".venv/x", "command.py", "com10", "é/è.txt"] {
            assert!(is_plain_path(good), "{good:?}");
        }
    }

    #[test]
    fn refuses_twins_links_and_excess() {
        assert!(open(&[("a/B", b"1"), ("A/b", b"2")], Limits::default()).is_err());
        let few = Limits {
            entries: 1,
            bytes: 10,
        };
        assert!(open(&[("a", b"1"), ("b", b"2")], few).is_err());
        assert!(open(&[("a", &[0; 11])], few).is_err());
        assert!(open(&[], few).is_err());
        let mut zip = ZipWriter::new(Cursor::new(Vec::new()));
        zip.add_symlink("link", "/etc", SimpleFileOptions::default())
            .unwrap();
        assert!(Archive::open(zip.finish().unwrap(), Limits::default()).is_err());
    }

    #[test]
    fn refuses_a_damaged_file() {
        let mut bytes = zip_of(&[("a", &[7; 5000])]).into_inner();
        // Inside the compressed data of the only entry.
        bytes[35] ^= 0xff;
        let dir = TempDir::new();
        let opened = Archive::open(Cursor::new(bytes), Limits::default());
        assert!(
            opened
                .and_then(|a| a.unpack(dir.path(), &mut |_| {}))
                .is_err()
        );
    }

    #[test]
    fn says_how_much_space_is_missing() {
        assert!(check_space(10, 10).is_ok());
        let error = check_space(1024 * 1024, 3 * 1024 * 1024).unwrap_err();
        assert_eq!(error.kind, Kind::Space);
        assert!(error.message.contains("3 MB needed, 1 MB free"));
    }
}
