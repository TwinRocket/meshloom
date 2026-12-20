//! A log file that cannot fill the disk: `name.log`, then `name.1.log` and so on.

use std::fs::{self, File, OpenOptions};
use std::io::{self, Write};
use std::path::{Path, PathBuf};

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

/// `2026-12-20 04:05:06Z`, for the programs that log their own lines.
pub fn timestamp(unix: u64) -> String {
    let (days, seconds) = (unix / 86_400, unix % 86_400);
    // Days to a date, by H. Hinnant's `civil_from_days`, for dates after 1970.
    let z = days + 719_468;
    let era = z / 146_097;
    let day_of_era = z % 146_097;
    let year_of_era =
        (day_of_era - day_of_era / 1_460 + day_of_era / 36_524 - day_of_era / 146_096) / 365;
    let day_of_year = day_of_era - (365 * year_of_era + year_of_era / 4 - year_of_era / 100);
    let shifted = (5 * day_of_year + 2) / 153;
    let day = day_of_year - (153 * shifted + 2) / 5 + 1;
    let month = if shifted < 10 {
        shifted + 3
    } else {
        shifted - 9
    };
    let year = year_of_era + era * 400 + u64::from(month <= 2);
    format!(
        "{year:04}-{month:02}-{day:02} {:02}:{:02}:{:02}Z",
        seconds / 3600,
        seconds / 60 % 60,
        seconds % 60
    )
}

/// A log shared by the threads of one program, each line dated.
pub struct Journal(std::sync::Mutex<LogFile>);

impl Journal {
    pub fn new(path: &Path) -> Self {
        Self(std::sync::Mutex::new(LogFile::new(path, 1024 * 1024, 2)))
    }

    pub fn line(&self, text: &str) {
        let stamp = timestamp(meshloom_update_core::run::unix_now());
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

    #[test]
    fn dates_are_right() {
        assert_eq!(timestamp(0), "1970-01-01 00:00:00Z");
        assert_eq!(timestamp(951_782_400), "2000-02-29 00:00:00Z");
        assert_eq!(timestamp(1_797_724_800 + 3_661), "2026-12-20 01:01:01Z");
        assert_eq!(timestamp(1_830_297_599), "2027-12-31 23:59:59Z");
    }
}
