//! `meshloom-service.exe`: runs the server of the current version as a Windows service.
//!
//! It holds no privilege: the service manager starts it as `NT SERVICE\Meshloom`. Every
//! process it starts is in one job, which ends with it, so nothing survives a stop or a
//! crash. It leaves restarting to the service manager.
//!
//! `meshloom-service.exe check` is the other mode, for a version that nobody uses yet
//! (`check.rs`).

use std::io::{BufRead, BufReader, Read};
use std::os::windows::process::CommandExt;
use std::path::Path;
use std::process::{Child, Command, Stdio};
use std::ptr::null;
use std::sync::{Arc, Mutex, PoisonError};
use std::thread;
use std::time::{Duration, Instant};

use meshloom_update_core::{Context, Error, Result};
use windows_sys::Win32::Foundation::HANDLE;
use windows_sys::Win32::System::Console::{
    AllocConsole, CTRL_BREAK_EVENT, GenerateConsoleCtrlEvent,
};
use windows_sys::Win32::System::JobObjects::{
    AssignProcessToJobObject, CreateJobObjectW, JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE,
    JOBOBJECT_EXTENDED_LIMIT_INFORMATION, JobObjectExtendedLimitInformation,
    SetInformationJobObject,
};
use windows_sys::Win32::System::Power::{
    ES_CONTINUOUS, ES_SYSTEM_REQUIRED, GetSystemPowerStatus, SYSTEM_POWER_STATUS,
    SetThreadExecutionState,
};
use windows_sys::Win32::System::Threading::{CREATE_NEW_PROCESS_GROUP, GetCurrentProcess};

use super::service::{self, Running};
use super::{check, last_error, layout, scm};
use crate::layout::{Layout, SETTLE_SERVICE, Settings};
use crate::logfile::{LogFile, timestamp};

/// The server closes its radio link and its database well within this.
const GRACE: Duration = Duration::from_secs(30);
const LOG_SIZE: u64 = 5 * 1024 * 1024;
const LOG_FILES: u32 = 4;
/// One line of the server, at most.
const MAX_LINE: u64 = 64 * 1024;

type Log = Arc<Mutex<LogFile>>;

fn note(log: &Log, text: &str) {
    let line = format!("{} [service] {text}", timestamp());
    log.lock()
        .unwrap_or_else(PoisonError::into_inner)
        .line(line.as_bytes());
}

/// Entry point of the program.
pub fn main(args: &[String]) -> Result<()> {
    if args == [check::ARGUMENT] {
        return service::run(true, try_this_version);
    }
    service::run(true, |running| {
        let layout = layout().map_err(|_| 1_u32)?;
        let log = Arc::new(Mutex::new(LogFile::new(
            layout.logs().join("meshloom.log"),
            LOG_SIZE,
            LOG_FILES,
        )));
        serve(running, &layout, &log).map_err(|e| {
            note(&log, &e.message);
            1
        })
    })
}

/// The version to try is the one this program came with.
fn try_this_version(running: &Running) -> std::result::Result<(), u32> {
    let failure = check::Finding::Crash.number();
    hold_children().map_err(|_| failure)?;
    let me = std::env::current_exe().map_err(|_| failure)?;
    let dir = me.ancestors().nth(2).ok_or(failure)?.to_owned();
    let python = thread::spawn(move || check::python(&dir));
    while !python.is_finished() {
        if running.must_stop_within(Duration::from_millis(100)) {
            // Python goes with this process: they share a job.
            return Err(check::Finding::Slow.number());
        }
    }
    let found = python.join().map_err(|_| failure)?;
    found.map_err(check::Finding::number)
}

fn serve(running: &Running, layout: &Layout, log: &Log) -> Result<()> {
    hold_children()?;
    // Ctrl+Break is how a console program is asked to end, and it needs a console. Nobody
    // sees this one: services have no desktop.
    // SAFETY: no argument; a failure means there is one already.
    unsafe { AllocConsole() };
    let settings = layout.settings()?;
    let mut command = server_command(layout, &settings)?;
    command
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .creation_flags(CREATE_NEW_PROCESS_GROUP);
    note(
        log,
        &format!(
            "starting {}",
            layout
                .current()?
                .map_or_else(String::new, |v| v.to_string())
        ),
    );
    let mut child = command.spawn().context("could not start Python")?;
    let readers = [
        child.stdout.take().map(|out| copy_lines(out, log)),
        child.stderr.take().map(|out| copy_lines(out, log)),
    ];
    // A run of the updater that was cut could not say how it ended. The service started here
    // does nothing while an update is really running.
    if layout.store().unfinished().is_some()
        && let Err(e) = scm::start_only(SETTLE_SERVICE)
    {
        note(log, &e.message);
    }
    let result = watch(running, &mut child, settings.keep_awake, log);
    for reader in readers.into_iter().flatten() {
        // A process of its own could keep the pipe open: the job ends it with this one.
        let start = Instant::now();
        while !reader.is_finished() && start.elapsed() < Duration::from_secs(2) {
            thread::sleep(Duration::from_millis(20));
        }
    }
    result
}

fn watch(running: &Running, child: &mut Child, keep_awake: bool, log: &Log) -> Result<()> {
    let mut awake = false;
    let mut turns = 0_u32;
    loop {
        if running.must_stop_within(Duration::from_secs(1)) {
            note(log, "stopping");
            if !stop(child, GRACE, || running.still_stopping())? {
                note(log, "ended by force: it did not stop in time");
            }
            return Ok(());
        }
        if let Some(status) = child.try_wait().context("could not watch the server")? {
            return Err(Error::other(format!(
                "the server ended by itself ({status})"
            )));
        }
        if keep_awake && turns.is_multiple_of(30) {
            let plugged_in = is_plugged_in();
            if plugged_in != awake {
                awake = plugged_in;
                stay_awake(awake);
            }
        }
        turns = turns.wrapping_add(1);
    }
}

/// The command that starts the server of the current version.
fn server_command(layout: &Layout, settings: &Settings) -> Result<Command> {
    let version = layout
        .current()?
        .ok_or_else(|| Error::other("no installed version; run the installer again"))?;
    let mut command = python_command(&layout.version(&version));
    command
        .args(["-m", "uvicorn", "app.main:app", "--host", "0.0.0.0"])
        .args(["--port", &settings.port.to_string(), "--no-proxy-headers"])
        // MQTT needs a selector event loop.
        .args(["--loop", "asyncio:SelectorEventLoop"])
        .env("MESHLOOM_INSTALL_KIND", "windows")
        .env("MESHCORE_DATABASE_PATH", layout.data().join("meshcore.db"))
        .env(
            "MESHLOOM_UPDATE_STATUS_PATH",
            layout.update().join("status.json"),
        );
    Ok(command)
}

/// The Python of the version in `dir`, in that folder, with nothing of another Python.
pub fn python_command(dir: &Path) -> Command {
    let mut command = Command::new(dir.join("python").join("python.exe"));
    command.current_dir(dir);
    // Variables of another Python on this computer must not reach this one.
    for (name, _) in std::env::vars_os() {
        if name
            .to_string_lossy()
            .to_ascii_uppercase()
            .starts_with("PYTHON")
        {
            command.env_remove(name);
        }
    }
    command
        .env("PYTHONUTF8", "1")
        .env("PYTHONUNBUFFERED", "1")
        .env("PYTHONNOUSERSITE", "1")
        // The program folder is read-only.
        .env("PYTHONDONTWRITEBYTECODE", "1");
    command
}

/// Copies what the server writes to the log, one line at a time.
fn copy_lines(from: impl Read + Send + 'static, log: &Log) -> thread::JoinHandle<()> {
    let log = Arc::clone(log);
    thread::spawn(move || {
        let mut from = BufReader::new(from);
        let mut line = Vec::new();
        loop {
            line.clear();
            match (&mut from).take(MAX_LINE).read_until(b'\n', &mut line) {
                Ok(0) | Err(_) => return,
                Ok(_) => {
                    let text = line.trim_ascii_end();
                    if !text.is_empty() {
                        log.lock()
                            .unwrap_or_else(PoisonError::into_inner)
                            .line(text);
                    }
                }
            }
        }
    })
}

/// Asks `child` to end, then ends it after `grace`. True when it ended by itself.
fn stop(child: &mut Child, grace: Duration, mut sign_of_life: impl FnMut()) -> Result<bool> {
    // SAFETY: the child leads its own process group, so the signal reaches nothing else.
    unsafe { GenerateConsoleCtrlEvent(CTRL_BREAK_EVENT, child.id()) };
    let start = Instant::now();
    while start.elapsed() < grace {
        for _ in 0..10 {
            if child
                .try_wait()
                .context("could not watch the server")?
                .is_some()
            {
                return Ok(true);
            }
            thread::sleep(Duration::from_millis(100));
        }
        sign_of_life();
    }
    child.kill().context("could not end the server")?;
    child.wait().context("could not end the server")?;
    Ok(false)
}

/// Puts this process in a job that ends with it: its children, born in the same job, go
/// with it whatever happens.
fn hold_children() -> Result<()> {
    let mut limits = JOBOBJECT_EXTENDED_LIMIT_INFORMATION::default();
    limits.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE;
    // The handle is left open on purpose: it closes when this process ends, and that is
    // what ends the others.
    // SAFETY: no name, default rights.
    let job: HANDLE = unsafe { CreateJobObjectW(null(), null()) };
    // SAFETY: a live handle and the structure that goes with the class, with its length.
    let done = !job.is_null()
        && unsafe {
            SetInformationJobObject(
                job,
                JobObjectExtendedLimitInformation,
                (&raw const limits).cast(),
                size_of_val(&limits) as u32,
            ) != 0
                && AssignProcessToJobObject(job, GetCurrentProcess()) != 0
        };
    if done {
        Ok(())
    } else {
        Err(last_error("could not create the job of the service"))
    }
}

fn is_plugged_in() -> bool {
    let mut status = SYSTEM_POWER_STATUS::default();
    // SAFETY: a place for the result.
    unsafe { GetSystemPowerStatus(&raw mut status) != 0 && status.ACLineStatus == 1 }
}

/// The screen may still turn off. The request ends with this thread at the latest.
fn stay_awake(on: bool) {
    let state = if on {
        ES_CONTINUOUS | ES_SYSTEM_REQUIRED
    } else {
        ES_CONTINUOUS
    };
    // SAFETY: flags only.
    unsafe { SetThreadExecutionState(state) };
}

#[cfg(test)]
mod tests {
    use std::sync::atomic::{AtomicBool, Ordering};

    use meshloom_update_core::testing::TempDir;
    use windows_sys::Win32::System::Console::SetConsoleCtrlHandler;

    use super::*;

    static ASKED: AtomicBool = AtomicBool::new(false);

    unsafe extern "system" fn on_break(_: u32) -> i32 {
        ASKED.store(true, Ordering::SeqCst);
        1
    }

    /// Not a test: the child process of the next one, started with `MESHLOOM_TEST_CHILD`.
    #[test]
    fn child_process() {
        let Ok(mode) = std::env::var("MESHLOOM_TEST_CHILD") else {
            return;
        };
        // SAFETY: the handler has the expected signature.
        unsafe { SetConsoleCtrlHandler(Some(on_break), 1) };
        println!("ready");
        let start = Instant::now();
        while start.elapsed() < Duration::from_secs(60) {
            if ASKED.load(Ordering::SeqCst) && mode == "polite" {
                std::process::exit(0);
            }
            thread::sleep(Duration::from_millis(10));
        }
    }

    fn start_child(mode: &str) -> Child {
        // SAFETY: no argument; fails when there is a console already, which is as good.
        unsafe { AllocConsole() };
        let mut child = Command::new(std::env::current_exe().unwrap())
            .args(["--exact", "sys::host::tests::child_process", "--nocapture"])
            .env("MESHLOOM_TEST_CHILD", mode)
            .stdout(Stdio::piped())
            .creation_flags(CREATE_NEW_PROCESS_GROUP)
            .spawn()
            .unwrap();
        let out = BufReader::new(child.stdout.take().unwrap());
        assert!(out.lines().any(|l| l.unwrap().contains("ready")));
        child
    }

    #[test]
    fn a_child_that_listens_ends_by_itself() {
        let mut child = start_child("polite");
        assert!(stop(&mut child, Duration::from_secs(20), || {}).unwrap());
        assert!(child.wait().unwrap().success());
    }

    #[test]
    fn a_child_that_does_not_listen_is_ended() {
        let mut child = start_child("deaf");
        let mut signs = 0;
        assert!(!stop(&mut child, Duration::from_secs(2), || signs += 1).unwrap());
        assert!(signs >= 1);
        assert!(!child.wait().unwrap().success());
    }

    #[test]
    fn the_server_command_is_the_documented_one() {
        let dir = TempDir::new();
        let layout = crate::layout::tests::layout(&dir);
        let settings = Settings {
            port: 8001,
            keep_awake: false,
            screen_off: false,
        };
        assert!(server_command(&layout, &settings).is_err());
        layout.set_current(&"5.2.0".parse().unwrap()).unwrap();
        let command = server_command(&layout, &settings).unwrap();
        let args: Vec<_> = command.get_args().map(|a| a.to_str().unwrap()).collect();
        assert_eq!(
            args.join(" "),
            "-m uvicorn app.main:app --host 0.0.0.0 --port 8001 --no-proxy-headers \
             --loop asyncio:SelectorEventLoop"
        );
        let folder = layout.program.join("versions").join("5.2.0");
        assert_eq!(command.get_current_dir(), Some(folder.as_path()));
        let env = |name: &str| {
            command
                .get_envs()
                .find(|(k, _)| *k == name)
                .and_then(|(_, v)| v.map(|v| v.to_str().unwrap().to_owned()))
        };
        assert_eq!(env("PYTHONUTF8").as_deref(), Some("1"));
        assert_eq!(env("MESHLOOM_INSTALL_KIND").as_deref(), Some("windows"));
        assert!(
            env("MESHCORE_DATABASE_PATH")
                .unwrap()
                .ends_with("data\\meshcore.db")
        );
    }
}
