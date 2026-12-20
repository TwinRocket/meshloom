//! A log file that cannot fill the disk: `name.log`, then `name.1.log` and so on.

use std::fs::{self, File, OpenOptions};
use std::io::{self, Write};
use std::path::PathBuf;

pub struct LogFile {
    path: PathBuf,
    file: Option<File>,
    size: u64,
    max: u64,
    keep: u32,
}

impl LogFile {
    /// At most `keep` old files of about `max` bytes beside the current one.
    pub fn new(path: impl Into<PathBuf>, max: u64, keep: u32) -> Self {
        Self {
            path: path.into(),
            file: None,
            size: 0,
            max,
            keep,
        }
    }

    /// Appends a line. Logging must never stop the program: a failure is dropped, and the
    /// next line tries again.
    pub fn line(&mut self, text: &[u8]) {
        if self.write(text).is_err() {
            self.file = None;
        }
    }

    fn write(&mut self, text: &[u8]) -> io::Result<()> {
        if self.size >= self.max {
            self.file = None;
            self.rotate();
        }
        let file = match &mut self.file {
            Some(file) => file,
            None => {
                let file = OpenOptions::new()
                    .create(true)
                    .append(true)
                    .open(&self.path)?;
                self.size = file.metadata()?.len();
                self.file.insert(file)
            }
        };
        file.write_all(&[text, b"\r\n"].concat())?;
        self.size += text.len() as u64 + 2;
        Ok(())
    }

    fn rotate(&mut self) {
        for n in (1..self.keep).rev() {
            let _ = fs::rename(self.old(n), self.old(n + 1));
        }
        if self.keep == 0 || fs::rename(&self.path, self.old(1)).is_err() {
            // Someone reads the file: start it again rather than let it grow.
            let _ = File::create(&self.path);
        }
        self.size = 0;
    }

    fn old(&self, n: u32) -> PathBuf {
        let stem = self.path.file_stem().unwrap_or_default().to_string_lossy();
        self.path.with_file_name(format!("{stem}.{n}.log"))
    }
}

/// `2026-12-20 04:05:06`, by the clock on the wall, as the server dates its own lines.
#[cfg(windows)]
pub fn timestamp() -> String {
    use windows_sys::Win32::System::SystemInformation::GetLocalTime;
    let mut now = windows_sys::Win32::Foundation::SYSTEMTIME::default();
    // SAFETY: a place for the result.
    unsafe { GetLocalTime(&raw mut now) };
    format!(
        "{:04}-{:02}-{:02} {:02}:{:02}:{:02}",
        now.wYear, now.wMonth, now.wDay, now.wHour, now.wMinute, now.wSecond
    )
}

/// A log shared by the threads of one program, each line dated.
#[cfg(windows)]
pub struct Journal(std::sync::Mutex<LogFile>);

#[cfg(windows)]
impl Journal {
    pub fn new(path: &std::path::Path) -> Self {
        Self(std::sync::Mutex::new(LogFile::new(path, 1024 * 1024, 2)))
    }

    pub fn line(&self, text: &str) {
        let stamp = timestamp();
        if let Ok(mut file) = self.0.lock() {
            file.line(format!("{stamp} {text}").as_bytes());
        }
    }
}

#[cfg(test)]
mod tests {
    use meshloom_update_core::testing::TempDir;

    use super::*;

    #[test]
    fn rotates_and_keeps_a_bounded_number_of_files() {
        let dir = TempDir::new();
        let path = dir.path().join("a.log");
        let mut log = LogFile::new(&path, 10, 2);
        for n in 0..9 {
            log.line(format!("line {n}").as_bytes());
        }
        let read = |name: &str| fs::read_to_string(dir.path().join(name)).unwrap();
        assert_eq!(read("a.log"), "line 8\r\n");
        assert_eq!(read("a.1.log"), "line 6\r\nline 7\r\n");
        assert_eq!(read("a.2.log"), "line 4\r\nline 5\r\n");
        assert_eq!(fs::read_dir(dir.path()).unwrap().count(), 3);
        // A new run continues the same file.
        drop(log);
        LogFile::new(&path, 10, 2).line(b"next");
        assert_eq!(read("a.log"), "line 8\r\nnext\r\n");
    }

    #[cfg(windows)]
    #[test]
    fn lines_are_dated_as_the_server_dates_its_own() {
        let stamp = timestamp();
        let shape: String = stamp
            .chars()
            .map(|c| if c.is_ascii_digit() { '0' } else { c })
            .collect();
        assert_eq!(shape, "0000-00-00 00:00:00");
    }
}
