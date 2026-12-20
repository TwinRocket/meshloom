//! What both commands need of the machine: its files, its programs, the lock, the signals.

use std::env;
use std::fmt::Display;
use std::io::Write;
use std::os::fd::{AsFd, AsRawFd};
use std::os::unix::fs::{MetadataExt, PermissionsExt};
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::sync::atomic::{AtomicI32, Ordering};
use std::time::{Duration, Instant};

use meshloom_update_core::Kind;
use meshloom_update_core::store::{Lock, Store};

/// Written by root, read by the app: `status.json`, `channel.json`, the stamps, the lock.
const STATE_DIR: &str = "/var/lib/meshloom-update";
const DEFAULT_PATH: &str = "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin";

/// Why a command stops before its end.
#[derive(Debug, PartialEq, Eq)]
pub enum Stop {
    /// With a sentence for the app.
    Refused(String),
    /// With this exit code: a signal, or a step that should not fail. The journal says why.
    Exit(i32),
}

pub fn refuse<T>(sentence: &str) -> Result<T, Stop> {
    Err(Stop::Refused(sentence.to_owned()))
}

/// Writes a line to stderr, if there is one: a closed stderr must not stop an update.
pub fn say(line: &str) {
    let _ = writeln!(std::io::stderr(), "{line}");
}

pub struct Host {
    command: &'static str,
    /// A fake tree, for the tests.
    root: Option<PathBuf>,
}

impl Host {
    /// The tests run this unprivileged against a fake tree. The override is ignored unless
    /// `MESHLOOM_HELPER_TESTING` is `1`. No shipped unit passes it: the units of the updater
    /// load no `EnvironmentFile=`, and `meshloom.service`, which does, goes through `env -i`.
    pub fn new(command: &'static str) -> Result<Self, Stop> {
        let mut host = Self {
            command,
            root: None,
        };
        if env::var_os("MESHLOOM_HELPER_TESTING").is_some_and(|v| v == "1") {
            host.root = env::var_os("MESHLOOM_HELPER_ROOT")
                .filter(|root| !root.is_empty())
                .map(PathBuf::from);
            if host.root.is_none() {
                host.log("MESHLOOM_HELPER_ROOT is required in testing mode");
                return Err(Stop::Exit(2));
            }
        }
        Ok(host)
    }

    pub fn log(&self, message: &str) {
        say(&format!("meshloom {}: {message}", self.command));
    }

    pub fn path(&self, absolute: &str) -> PathBuf {
        match &self.root {
            Some(root) => root.join(absolute.trim_start_matches('/')),
            None => absolute.into(),
        }
    }

    pub fn require_root(&self) -> Result<(), Stop> {
        // SAFETY: no argument, cannot fail.
        if self.root.is_none() && unsafe { libc::geteuid() } != 0 {
            self.log("must run as root");
            return Err(Stop::Exit(1));
        }
        // SAFETY: no pointer, cannot fail.
        unsafe { libc::umask(0o022) };
        Ok(())
    }

    /// The directory of the status files, never through a link and never somebody else's.
    pub fn store(&self) -> Result<(PathBuf, Store), Stop> {
        let dir = self.path(STATE_DIR);
        let name = dir.display();
        if dir.is_symlink() {
            return Err(self.broken(&format_args!("refusing symlinked directory {name}")));
        }
        let ready = std::fs::create_dir_all(&dir)
            .and_then(|()| std::fs::set_permissions(&dir, PermissionsExt::from_mode(0o755)))
            .and_then(|()| std::fs::metadata(&dir))
            .map_err(|e| self.broken(&format_args!("{name}: {e}")))?;
        if self.root.is_none() && ready.uid() != 0 {
            return Err(self.broken(&format_args!("{name} is not owned by root")));
        }
        Ok((dir.clone(), Store::new(&dir, &dir)))
    }

    /// The lock both commands share, so that the source never changes under a running
    /// update. `None` when something else still holds it after `seconds`.
    ///
    /// The programs started afterwards inherit it: killed in the middle, this process leaves
    /// apt or dnf at work, and nothing else may start until they are done.
    pub fn lock(&self, store: &Store, seconds: u64) -> Result<Option<Lock>, Stop> {
        let shorter = || env::var("MESHLOOM_HELPER_LOCK_SECONDS").ok()?.parse().ok();
        let seconds = match &self.root {
            Some(_) => shorter().unwrap_or(seconds),
            None => seconds,
        };
        let start = Instant::now();
        loop {
            match store.lock(Duration::ZERO) {
                Ok(lock) => {
                    self.inherit(&lock)?;
                    return Ok(Some(lock));
                }
                Err(e) if e.kind != Kind::Busy => return Err(self.broken(&e)),
                Err(_) if start.elapsed() >= Duration::from_secs(seconds) => return Ok(None),
                Err(_) => std::thread::sleep(Duration::from_millis(100)),
            }
            self.interrupted()?;
        }
    }

    /// Lets the programs started from now on keep this file open.
    pub fn inherit(&self, file: &impl AsFd) -> Result<(), Stop> {
        // SAFETY: the descriptor is open for as long as `file` is borrowed.
        let done = unsafe { libc::fcntl(file.as_fd().as_raw_fd(), libc::F_SETFD, 0) };
        if done == -1 {
            return Err(self.broken(&std::io::Error::last_os_error()));
        }
        Ok(())
    }

    /// A step that should not fail did.
    pub fn broken(&self, why: &dyn Display) -> Stop {
        self.log(&why.to_string());
        Stop::Exit(1)
    }

    /// Whether this program is installed.
    pub fn has(&self, program: &str) -> bool {
        let path = env::var_os("PATH").unwrap_or_else(|| DEFAULT_PATH.into());
        env::split_paths(&path).any(|dir| {
            std::fs::metadata(dir.join(program))
                .is_ok_and(|about| about.is_file() && about.mode() & 0o111 != 0)
        })
    }

    /// Runs a program to its end. False when it failed or could not start.
    pub fn run(&self, command: &mut Command) -> Result<bool, Stop> {
        let done = command.status();
        self.interrupted()?;
        Ok(match done {
            Ok(status) => status.success(),
            Err(e) => {
                let name = command.get_program().display();
                self.log(&format!("{name}: {e}"));
                false
            }
        })
    }

    /// Same, for a question whose answer is the exit status.
    pub fn ask(&self, program: &str, args: &[&str]) -> Result<bool, Stop> {
        let mut command = Command::new(program);
        command.args(args);
        self.run(command.stdout(Stdio::null()).stderr(Stdio::null()))
    }

    /// What a program prints, whatever its exit status. Empty when it could not start.
    pub fn read(&self, command: &mut Command) -> Result<String, Stop> {
        let output = command.stderr(Stdio::null()).output();
        self.interrupted()?;
        Ok(output.map_or_else(
            |_| String::new(),
            |output| String::from_utf8_lossy(&output.stdout).into_owned(),
        ))
    }

    /// Stops the command when a signal came. Asked after each program it runs, like a shell:
    /// the program is never left behind, and the app is told.
    pub fn interrupted(&self) -> Result<(), Stop> {
        match SIGNAL.swap(0, Ordering::Relaxed) {
            0 => Ok(()),
            signal => {
                self.log(&format!("stopped by signal {signal}"));
                Err(Stop::Exit(128 + signal))
            }
        }
    }
}

/// The last signal that asked this process to end, until it is dealt with.
static SIGNAL: AtomicI32 = AtomicI32::new(0);

/// From now on, SIGINT and SIGTERM only stop the command where it can say so.
pub fn catch_signals() {
    extern "C" fn note(signal: libc::c_int) {
        SIGNAL.store(signal, Ordering::Relaxed);
    }
    for signal in [libc::SIGINT, libc::SIGTERM] {
        // SAFETY: the handler only stores an integer, which is safe at any time.
        unsafe { libc::signal(signal, note as *const () as libc::sighandler_t) };
    }
}

/// The files of `dir` that end with `suffix`, in the order of their names. No such
/// directory is no such file; hidden ones do not count, for apt and dnf either.
pub fn files_in(dir: &Path, suffix: &str) -> Vec<PathBuf> {
    let mut files: Vec<_> = std::fs::read_dir(dir)
        .into_iter()
        .flatten()
        .flatten()
        .filter(|entry| {
            let name = entry.file_name();
            let name = name.as_encoded_bytes();
            name.ends_with(suffix.as_bytes()) && !name.starts_with(b".")
        })
        .map(|entry| entry.path())
        .filter(|path| path.is_file())
        .collect();
    files.sort();
    files
}
