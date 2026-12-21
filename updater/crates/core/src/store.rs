//! The updater's own files.
//!
//! Two directories, both written by the privileged side only:
//! - the *status* directory, which the app reads: `status.json` (the format of
//!   `app/services/update_apply.py`) and `channel.json`;
//! - the *state* directory, which nobody else opens: the lock, the cooldown stamp and
//!   the chosen channel. A file the app could open is a file it could keep locked.
//!
//! The Linux packages have one directory for both: there, the lock's own mode keeps the app
//! out, and the package source is the chosen channel.
//!
//! Every file is replaced in one step, so a reader (or a power cut) sees the old content
//! or the new one, never a half.

use std::fs::{self, File, OpenOptions, TryLockError};
use std::io::{self, Read, Write};
use std::path::{Path, PathBuf};
use std::time::{Duration, Instant};

use serde::Serialize;
use serde_json::Value;

use crate::channel::{Channel, Unsupported};
use crate::error::{Context, Error, Kind, Result};
use crate::version::Version;

pub const COOLDOWN_SECONDS: u64 = 120;
const LAST_START: &str = "last-start";
/// `update_apply.py` cuts `error` there.
const MAX_ERROR_CHARS: usize = 500;

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
#[serde(rename_all = "lowercase")]
pub enum State {
    Applying,
    Succeeded,
    Failed,
    /// A request refused by the cooldown: the previous outcome still stands.
    Cooldown,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
#[serde(rename_all = "lowercase")]
pub enum Phase {
    Preparing,
    Downloading,
    Installing,
    Restarting,
    Done,
}

impl Phase {
    fn parse(text: &str) -> Option<Self> {
        Some(match text {
            "preparing" => Self::Preparing,
            "downloading" => Self::Downloading,
            "installing" => Self::Installing,
            "restarting" => Self::Restarting,
            _ => return None,
        })
    }
}

/// `status.json`. `version` is the installed version, not the target.
#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
pub struct Status {
    pub schema: u8,
    pub state: State,
    pub phase: Phase,
    pub percent: Option<u8>,
    pub error: Option<String>,
    /// Why it failed, in a word the app can translate. Absent when there is none.
    #[serde(skip_serializing_if = "Option::is_none")]
    pub code: Option<&'static str>,
    pub started_at: u64,
    pub updated_at: u64,
    pub version: Option<String>,
}

/// An update that `status.json` still calls running.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Unfinished {
    pub phase: Phase,
    pub started_at: u64,
    /// The version that was installed when it started.
    pub version: Option<Version>,
}

/// `channel.json`, the format of the Compose and package helpers.
#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
pub struct ChannelReport {
    pub schema: u8,
    pub channel: Option<Channel>,
    pub supported: bool,
    pub reason: Option<Unsupported>,
    pub error: Option<String>,
    pub updated_at: u64,
}

/// Held until dropped; the system also releases it when the process ends.
#[derive(Debug)]
pub struct Lock {
    #[cfg_attr(not(unix), expect(dead_code, reason = "held, not read"))]
    file: File,
}

/// For a backend whose children must keep the lock if it is killed while they work.
#[cfg(unix)]
impl std::os::fd::AsFd for Lock {
    fn as_fd(&self) -> std::os::fd::BorrowedFd<'_> {
        self.file.as_fd()
    }
}

#[derive(Debug, Clone)]
pub struct Store {
    status_dir: PathBuf,
    state_dir: PathBuf,
}

impl Store {
    /// The caller has created both directories with the rights they need.
    pub fn new(status_dir: impl Into<PathBuf>, state_dir: impl Into<PathBuf>) -> Self {
        Self {
            status_dir: status_dir.into(),
            state_dir: state_dir.into(),
        }
    }

    /// One update or channel switch at a time. Tries for `wait`, then gives up as `Busy`.
    pub fn lock(&self, wait: Duration) -> Result<Lock> {
        let path = self.state_dir.join("lock");
        let mut options = OpenOptions::new();
        options.create(true).truncate(false).write(true);
        #[cfg(unix)]
        std::os::unix::fs::OpenOptionsExt::mode(&mut options, 0o600);
        let file = options.open(&path).context("could not open the lock")?;
        let start = Instant::now();
        loop {
            match file.try_lock() {
                Ok(()) => return Ok(Lock { file }),
                Err(TryLockError::WouldBlock) if start.elapsed() < wait => {
                    std::thread::sleep(Duration::from_millis(100));
                }
                Err(TryLockError::WouldBlock) => {
                    return Err(Error::new(
                        Kind::Busy,
                        "an update is running; try again when it is done",
                    ));
                }
                Err(TryLockError::Error(e)) => return Err(e).context("could not take the lock"),
            }
        }
    }

    /// Seconds left before another update may start. A stamp from the future (the clock
    /// was set back) does not count.
    pub fn cooldown(&self, now: u64) -> Option<u64> {
        self.seconds_left(LAST_START, COOLDOWN_SECONDS, now)
    }

    pub fn stamp_start(&self, now: u64) -> Result<()> {
        self.stamp(LAST_START, now)
    }

    /// Same as `cooldown`, for another stamp and another wait.
    pub fn seconds_left(&self, stamp: &str, wait: u64, now: u64) -> Option<u64> {
        let last: u64 = read_small(&self.state_dir.join(stamp))?
            .trim()
            .parse()
            .ok()?;
        let age = now.checked_sub(last)?;
        (age < wait).then(|| wait - age)
    }

    pub fn stamp(&self, stamp: &str, now: u64) -> Result<()> {
        write_atomic(&self.state_dir.join(stamp), format!("{now}\n").as_bytes())
    }

    /// The recorded channel; stable until one is chosen.
    pub fn channel(&self) -> Channel {
        self.chosen_channel().unwrap_or(Channel::Stable)
    }

    /// The recorded channel, if any.
    pub fn chosen_channel(&self) -> Option<Channel> {
        read_small(&self.state_dir.join("channel")).and_then(|text| text.trim().parse().ok())
    }

    pub fn set_channel(&self, channel: Channel) -> Result<()> {
        write_atomic(
            &self.state_dir.join("channel"),
            format!("{channel}\n").as_bytes(),
        )
    }

    pub fn write_status(&self, status: &Status) -> Result<()> {
        write_json(&self.status_dir.join("status.json"), status)
    }

    /// The update that `status.json` says is running. It is true only while something holds
    /// the lock; otherwise that run was cut, by a power cut for example.
    ///
    /// Only the privileged side writes this file, so it may read it too.
    pub fn unfinished(&self) -> Option<Unfinished> {
        let text = read_small(&self.status_dir.join("status.json"))?;
        let status: Value = serde_json::from_str(&text).ok()?;
        if status["state"] != "applying" {
            return None;
        }
        Some(Unfinished {
            phase: Phase::parse(status["phase"].as_str()?)?,
            started_at: status["started_at"].as_u64()?,
            version: status["version"].as_str().and_then(|v| v.parse().ok()),
        })
    }

    pub fn write_channel(&self, report: &ChannelReport) -> Result<()> {
        write_json(&self.status_dir.join("channel.json"), report)
    }

    /// The error of a channel switch refused since `since` (an update held the lock): the
    /// report written when that update ends keeps it.
    pub fn channel_error_since(&self, since: u64) -> Option<(String, u64)> {
        let text = read_small(&self.status_dir.join("channel.json"))?;
        let report: Value = serde_json::from_str(&text).ok()?;
        let at = report.get("updated_at")?.as_u64()?;
        let error = report.get("error")?.as_str()?.to_owned();
        (at >= since).then_some((error, at))
    }
}

impl Status {
    pub fn new(
        state: State,
        phase: Phase,
        started_at: u64,
        now: u64,
        version: Option<&Version>,
    ) -> Self {
        Self {
            schema: 1,
            state,
            phase,
            percent: None,
            error: None,
            code: None,
            started_at,
            updated_at: now,
            version: version.map(ToString::to_string),
        }
    }

    pub fn percent(mut self, percent: u8) -> Self {
        self.percent = Some(percent.min(100));
        self
    }

    pub fn error(mut self, message: &str) -> Self {
        self.error = Some(one_line(message));
        self
    }

    pub fn failure(self, error: &Error) -> Self {
        Self {
            code: error.kind.code(),
            ..self.error(&error.message)
        }
    }
}

/// A message fit for the app: one line, bounded.
pub fn one_line(message: &str) -> String {
    message
        .chars()
        .map(|c| if c.is_control() { ' ' } else { c })
        .take(MAX_ERROR_CHARS)
        .collect()
}

fn read_small(path: &Path) -> Option<String> {
    let mut text = String::new();
    File::open(path)
        .ok()?
        .take(64 * 1024)
        .read_to_string(&mut text)
        .ok()?;
    Some(text)
}

fn write_json(path: &Path, value: &impl Serialize) -> Result<()> {
    let mut text =
        serde_json::to_vec(value).map_err(|e| Error::other(format!("could not encode: {e}")))?;
    text.push(b'\n');
    write_atomic(path, &text)
}

/// Replaces `path` in one step: a new file beside it, flushed, then renamed over it.
pub fn write_atomic(path: &Path, content: &[u8]) -> Result<()> {
    let name = path
        .file_name()
        .and_then(|n| n.to_str())
        .ok_or_else(|| Error::other(format!("not a file path: {}", path.display())))?;
    let tmp = path.with_file_name(temporary(name));
    let done = (|| {
        // Only a run killed half-way leaves one; the directory is the updater's own.
        match fs::remove_file(&tmp) {
            Err(e) if e.kind() != io::ErrorKind::NotFound => return Err(e),
            _ => {}
        }
        let mut file = OpenOptions::new().write(true).create_new(true).open(&tmp)?;
        #[cfg(unix)]
        {
            use std::os::unix::fs::PermissionsExt;
            file.set_permissions(fs::Permissions::from_mode(0o644))?;
        }
        file.write_all(content)?;
        file.sync_all()?;
        drop(file);
        replace(&tmp, path)?;
        #[cfg(unix)]
        if let Some(dir) = path.parent() {
            File::open(dir)?.sync_all()?;
        }
        Ok(())
    })();
    if done.is_err() {
        let _ = fs::remove_file(&tmp);
    }
    done.context(format_args!("could not write {}", path.display()))
}

/// On Linux two processes may write the same file at once: `channel.json` is published
/// without the lock.
fn temporary(name: &str) -> String {
    if cfg!(unix) {
        format!(".{name}.{}.new", std::process::id())
    } else {
        format!(".{name}.new")
    }
}

/// Windows refuses to replace a file while a reader has it open (Python's `open` does not
/// share deletion), so a refusal there is retried for a short while.
fn replace(from: &Path, to: &Path) -> io::Result<()> {
    let mut left = if cfg!(windows) { 40 } else { 0 };
    loop {
        match fs::rename(from, to) {
            Err(e) if e.kind() == io::ErrorKind::PermissionDenied && left > 0 => left -= 1,
            // ERROR_SHARING_VIOLATION
            Err(e) if cfg!(windows) && e.raw_os_error() == Some(32) && left > 0 => left -= 1,
            other => return other,
        }
        std::thread::sleep(Duration::from_millis(50));
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::testing::TempDir;

    fn store(dir: &TempDir) -> Store {
        Store::new(dir.path(), dir.path())
    }

    #[test]
    fn status_has_the_keys_and_types_the_app_reads() {
        let dir = TempDir::new();
        let version: Version = "5.1.0".parse().unwrap();
        let status = Status::new(State::Applying, Phase::Downloading, 10, 12, Some(&version));
        store(&dir).write_status(&status.percent(42)).unwrap();
        assert_eq!(
            fs::read_to_string(dir.path().join("status.json")).unwrap(),
            "{\"schema\":1,\"state\":\"applying\",\"phase\":\"downloading\",\"percent\":42,\
             \"error\":null,\"started_at\":10,\"updated_at\":12,\"version\":\"5.1.0\"}\n"
        );
    }

    #[test]
    fn a_failure_the_app_can_translate_has_a_code() {
        let dir = TempDir::new();
        let store = store(&dir);
        let status = |error: &Error| {
            let status = Status::new(State::Failed, Phase::Installing, 10, 12, None);
            store.write_status(&status.failure(error)).unwrap();
            let text = fs::read(dir.path().join("status.json")).unwrap();
            serde_json::from_slice::<Value>(&text).unwrap()
        };
        for (kind, code) in [
            (Kind::Network, "network"),
            (Kind::Signature, "signature"),
            (Kind::Space, "disk_full"),
            (Kind::Blocked, "blocked_by_windows"),
            (Kind::FailedTrial, "new_version_does_not_start"),
            (Kind::DoesNotStart, "new_version_does_not_start"),
        ] {
            let status = status(&Error::new(kind, "why"));
            assert_eq!(status["code"], code);
            assert_eq!(status["error"], "why");
        }
        assert_eq!(status(&Error::other("why")).get("code"), None);
    }

    #[test]
    fn finds_an_update_that_never_ended() {
        let dir = TempDir::new();
        let store = store(&dir);
        assert_eq!(store.unfinished(), None);
        let version: Version = "5.1.0".parse().unwrap();
        let status = |state| Status::new(state, Phase::Installing, 10, 12, Some(&version));
        store.write_status(&status(State::Applying)).unwrap();
        let expected = Unfinished {
            phase: Phase::Installing,
            started_at: 10,
            version: Some(version),
        };
        assert_eq!(store.unfinished(), Some(expected));
        for state in [State::Succeeded, State::Failed, State::Cooldown] {
            store.write_status(&status(state)).unwrap();
            assert_eq!(store.unfinished(), None);
        }
        fs::write(dir.path().join("status.json"), "{\"state\":\"applying\"}").unwrap();
        assert_eq!(store.unfinished(), None);
    }

    #[test]
    fn channel_report_matches_the_shell_helpers() {
        let dir = TempDir::new();
        let mut report = ChannelReport {
            schema: 1,
            channel: Some(Channel::Beta),
            supported: true,
            reason: None,
            error: None,
            updated_at: 7,
        };
        store(&dir).write_channel(&report).unwrap();
        let read = || fs::read_to_string(dir.path().join("channel.json")).unwrap();
        assert_eq!(
            read(),
            "{\"schema\":1,\"channel\":\"beta\",\"supported\":true,\"reason\":null,\
             \"error\":null,\"updated_at\":7}\n"
        );
        assert_eq!(store(&dir).channel_error_since(0), None);
        report.channel = None;
        report.supported = false;
        report.reason = Some(Unsupported::UnsignedSource);
        report.error = Some("no".into());
        store(&dir).write_channel(&report).unwrap();
        assert!(read().contains("\"channel\":null,\"supported\":false"));
        assert!(read().contains("\"reason\":\"unsigned_source\""));
        assert_eq!(
            store(&dir).channel_error_since(7),
            Some(("no".to_owned(), 7))
        );
        assert_eq!(store(&dir).channel_error_since(8), None);
    }

    #[test]
    fn errors_are_one_bounded_line() {
        let long = format!("a\nb\u{1b}[0m{}", "é".repeat(600));
        let line = one_line(&long);
        assert_eq!(line.chars().count(), 500);
        assert!(line.starts_with("a b [0m"));
    }

    #[test]
    fn cooldown_counts_down_and_ignores_a_stamp_from_the_future() {
        let dir = TempDir::new();
        let store = store(&dir);
        assert_eq!(store.cooldown(1000), None);
        store.stamp_start(1000).unwrap();
        assert_eq!(store.cooldown(1000), Some(120));
        assert_eq!(store.cooldown(1119), Some(1));
        assert_eq!(store.cooldown(1120), None);
        assert_eq!(store.cooldown(999), None);
        fs::write(dir.path().join("last-start"), "garbage").unwrap();
        assert_eq!(store.cooldown(1000), None);
    }

    #[test]
    fn the_channel_is_stable_until_one_is_recorded() {
        let dir = TempDir::new();
        let store = store(&dir);
        assert_eq!(store.channel(), Channel::Stable);
        assert_eq!(store.chosen_channel(), None);
        store.set_channel(Channel::Beta).unwrap();
        assert_eq!(store.channel(), Channel::Beta);
        assert_eq!(store.chosen_channel(), Some(Channel::Beta));
        fs::write(dir.path().join("channel"), "nightly").unwrap();
        assert_eq!(store.channel(), Channel::Stable);
    }

    #[test]
    fn one_holder_at_a_time() {
        let dir = TempDir::new();
        let store = store(&dir);
        let held = store.lock(Duration::ZERO).unwrap();
        let refused = store.lock(Duration::from_millis(150)).unwrap_err();
        assert_eq!(refused.kind, Kind::Busy);
        drop(held);
        store.lock(Duration::ZERO).unwrap();
        #[cfg(unix)]
        {
            use std::os::unix::fs::PermissionsExt;
            let lock = fs::metadata(dir.path().join("lock")).unwrap();
            assert_eq!(lock.permissions().mode() & 0o777, 0o600);
        }
    }

    #[test]
    fn a_write_replaces_the_file_and_leaves_nothing_beside_it() {
        let dir = TempDir::new();
        let path = dir.path().join("status.json");
        let left = dir.path().join(temporary("status.json"));
        fs::write(left, "left by a killed run").unwrap();
        write_atomic(&path, b"one").unwrap();
        write_atomic(&path, b"two").unwrap();
        assert_eq!(fs::read(&path).unwrap(), b"two");
        assert_eq!(fs::read_dir(dir.path()).unwrap().count(), 1);
    }
}
