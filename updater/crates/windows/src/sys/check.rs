//! Does a version run on this computer? Asked before it replaces the one that does.
//!
//! Windows can refuse a program that nobody signed: Smart App Control, a policy, the
//! antivirus. It says so only when the program starts, or when Python loads a compiled
//! module. So each program of the new version is run once, in a mode that touches nothing:
//!
//! - `meshloom-updater.exe check`, by the program that asks, which is also an updater or an
//!   installer;
//! - `meshloom-service.exe check`, by the service manager, as the `MeshloomCheck` service.
//!   It runs `check.py` with the Python of its own version and the environment of the server.
//!   Its account, `LocalService`, has no more rights than the one of Meshloom.
//!
//! A service can only answer with a number. Nothing else it says is read: [`Finding`].

use std::io::Read;
use std::path::Path;
use std::process::{Command, Stdio};
use std::thread;
use std::time::{Duration, Instant};

use meshloom_update_core::error::{REFUSALS, is_refusal};
use meshloom_update_core::{Context, Error, Kind, Result};
use windows_sys::Win32::Foundation::RtlNtStatusToDosError;

use super::command_line;
use super::host::python_command;
use super::scm::{Definition, Service};
use crate::layout::CHECK_SERVICE;

/// The argument of the two programs, the same in every version: an updater runs the programs
/// of versions that did not exist when it was built.
pub const ARGUMENT: &str = "check";
const SCRIPT: &str = include_str!("../check.py");
/// `check.py` adds the position of the module that failed.
const FIRST_MODULE: i32 = 100;

/// An antivirus reads every new program before its first start, which can be slow.
const PROGRAM_LIMIT: Duration = Duration::from_secs(60);
const PYTHON_LIMIT: Duration = Duration::from_secs(180);
/// More than the above: the service ends by itself.
const SERVICE_LIMIT: Duration = Duration::from_secs(210);

/// Runs the programs of the version in `dir`.
pub fn try_out(dir: &Path) -> Result<()> {
    let program = |name: &str| dir.join("bin").join(name);
    let mut updater = Command::new(program("meshloom-updater.exe"));
    updater.arg(ARGUMENT);
    let (code, _) = run_within(&mut updater, PROGRAM_LIMIT)
        .map_err(|e| does_not_start("its updater does not start", e))?;
    if code != Some(0) {
        let refused = code.and_then(refusal_at_start).is_some();
        let kind = if refused {
            Kind::Blocked
        } else {
            Kind::DoesNotStart
        };
        return Err(Error::new(
            kind,
            format!("its updater does not work ({code:x?})"),
        ));
    }
    let service = Service::ensure(&Definition {
        name: CHECK_SERVICE,
        title: "Meshloom: check",
        description: "Tries a new version of Meshloom before it replaces the current one.",
        command: &command_line(&program("meshloom-service.exe"), &[ARGUMENT]),
        account: Some(r"NT AUTHORITY\LocalService"),
        starts_with_windows: false,
    })?;
    service.confine()?;
    service.stop(PROGRAM_LIMIT)?;
    let answer = service
        .start()
        .and_then(|()| service.result(SERVICE_LIMIT))
        .map_err(|e| {
            let _ = service.stop(PROGRAM_LIMIT);
            does_not_start("its service does not start", e)
        })?;
    match answer {
        0 => Ok(()),
        number => Err(Finding::from_number(number).into()),
    }
}

fn does_not_start(what: &str, error: Error) -> Error {
    let kind = match error.kind {
        Kind::Other => Kind::DoesNotStart,
        known => known,
    };
    Error::new(kind, format!("{what}: {error}"))
}

/// What `meshloom-service.exe check` found, in one number.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Finding {
    /// Python did not start, with the Windows error when there is one.
    NoPython(u16),
    /// It did not end in time.
    Slow,
    /// A module of `check.py` is not usable, with the Windows error when it is a refusal.
    Module(u8, u16),
    /// It ended in an unexpected way.
    Crash,
}

impl Finding {
    pub fn number(self) -> u32 {
        let (what, module, code) = match self {
            Self::NoPython(code) => (1, 0, code),
            Self::Slow => (2, 0, 0),
            Self::Module(module, code) => (3, module, code),
            Self::Crash => (4, 0, 0),
        };
        u32::from_be_bytes([what, module, 0, 0]) | u32::from(code)
    }

    fn from_number(number: u32) -> Self {
        let [what, module, high, low] = number.to_be_bytes();
        let code = u16::from_be_bytes([high, low]);
        match what {
            1 => Self::NoPython(code),
            2 => Self::Slow,
            3 => Self::Module(module, code),
            _ => Self::Crash,
        }
    }
}

impl From<Finding> for Error {
    fn from(finding: Finding) -> Self {
        let (what, code) = match finding {
            Finding::NoPython(code) => ("its Python does not start".to_owned(), code),
            Finding::Slow => ("its Python does not answer".to_owned(), 0),
            Finding::Module(module, code) => {
                let what = format!("its Python cannot load module {module} of check.py");
                (what, code)
            }
            Finding::Crash => ("its Python stops on an error".to_owned(), 0),
        };
        let kind = if is_refusal(code.into()) {
            Kind::Blocked
        } else {
            Kind::DoesNotStart
        };
        match code {
            0 => Self::new(kind, what),
            code => {
                let why = std::io::Error::from_raw_os_error(code.into());
                Self::new(kind, format!("{what}: {why}"))
            }
        }
    }
}

/// Loads everything the server needs with the Python of the version in `dir`.
pub fn python(dir: &Path) -> std::result::Result<(), Finding> {
    let mut command = python_command(dir);
    command.args(["-c", SCRIPT]);
    let mut child = match command.start() {
        Ok(child) => child,
        Err(e) => {
            let code = e.raw_os_error().and_then(|code| u16::try_from(code).ok());
            return Err(Finding::NoPython(code.unwrap_or(0)));
        }
    };
    match child.finish(PYTHON_LIMIT) {
        Ok((Some(0), _)) => Ok(()),
        Ok((Some(code), said)) => Err(finding(code, &said)),
        _ => Err(Finding::Slow),
    }
}

/// What the end of Python means, when it is not a success.
fn finding(code: i32, said: &str) -> Finding {
    if let Some(refusal) = refusal_at_start(code) {
        return Finding::NoPython(refusal);
    }
    match code
        .checked_sub(FIRST_MODULE)
        .and_then(|position| u8::try_from(position).ok())
    {
        Some(module) => Finding::Module(module, refusal_in(said)),
        None => Finding::Crash,
    }
}

/// The refusal behind the exit code of a program that Windows let start, when it then refused
/// one of its DLLs. `python.exe` is nothing without `python313.dll`, and Smart App Control
/// judges each file: the program ends before its first line, with an `NTSTATUS`.
fn refusal_at_start(code: i32) -> Option<u16> {
    // An `NTSTATUS` that is an error is negative.
    if code >= 0 {
        return None;
    }
    // SAFETY: takes a number, returns a number.
    let error = unsafe { RtlNtStatusToDosError(code) };
    let error = i32::try_from(error).ok().filter(|e| is_refusal(*e))?;
    u16::try_from(error).ok()
}

/// The refusal of Windows in what Python says. An `ImportError` has no error number, only
/// the sentence of Windows, in the language of Windows: the same one this process gets. The
/// `cffi` package, which loads the files of `Crypto`, gives the number in hexadecimal.
fn refusal_in(said: &str) -> u16 {
    REFUSALS
        .into_iter()
        .find(|code| {
            let sentence = std::io::Error::from_raw_os_error(*code).to_string();
            let sentence = sentence.split(" (os error").next().unwrap_or_default();
            let sentence = sentence.trim_end_matches(['.', ' ', '\r', '\n']);
            (!sentence.is_empty() && said.contains(sentence))
                || said.contains(&format!("error code {code} "))
                || said
                    .split(&format!("error {code:#x}"))
                    .skip(1)
                    .any(|rest| !rest.starts_with(|c: char| c.is_ascii_hexdigit()))
        })
        .and_then(|code| u16::try_from(code).ok())
        .unwrap_or(0)
}

/// Runs a program without a window. Returns its exit code and the start of what it wrote to
/// its standard error. It is ended after `limit`, which is an error.
fn run_within(command: &mut Command, limit: Duration) -> Result<(Option<i32>, String)> {
    command.start().context("could not run it")?.finish(limit)
}

trait Start {
    fn start(&mut self) -> std::io::Result<Started>;
}

impl Start for Command {
    fn start(&mut self) -> std::io::Result<Started> {
        use std::os::windows::process::CommandExt;
        use windows_sys::Win32::System::Threading::CREATE_NO_WINDOW;
        self.stdin(Stdio::null())
            .stdout(Stdio::null())
            .stderr(Stdio::piped())
            .creation_flags(CREATE_NO_WINDOW)
            .spawn()
            .map(Started)
    }
}

struct Started(std::process::Child);

impl Started {
    fn finish(&mut self, limit: Duration) -> Result<(Option<i32>, String)> {
        // Read while it runs: a full pipe would hold it.
        let errors = self.0.stderr.take().map(|mut from| {
            thread::spawn(move || {
                let mut said = Vec::new();
                let _ = (&mut from).take(64 * 1024).read_to_end(&mut said);
                let _ = std::io::copy(&mut from, &mut std::io::sink());
                String::from_utf8_lossy(&said).into_owned()
            })
        });
        let start = Instant::now();
        loop {
            if let Some(status) = self.0.try_wait().context("could not watch it")? {
                let said = errors.and_then(|errors| errors.join().ok());
                return Ok((status.code(), said.unwrap_or_default()));
            }
            if start.elapsed() > limit {
                let _ = self.0.kill();
                let _ = self.0.wait();
                return Err(Error::other("it does not end"));
            }
            thread::sleep(Duration::from_millis(50));
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn cmd() -> Command {
        Command::new(super::super::system_dir().unwrap().join("cmd.exe"))
    }

    #[test]
    fn a_finding_survives_its_trip_through_the_service_manager() {
        for finding in [
            Finding::NoPython(4551),
            Finding::NoPython(0),
            Finding::Slow,
            Finding::Module(0, 0),
            Finding::Module(24, 4551),
            Finding::Crash,
        ] {
            assert_ne!(finding.number(), 0);
            assert_eq!(Finding::from_number(finding.number()), finding);
        }
        assert_eq!(Error::from(Finding::NoPython(4551)).kind, Kind::Blocked);
        assert_eq!(Error::from(Finding::Module(3, 4551)).kind, Kind::Blocked);
        assert_eq!(Error::from(Finding::Module(3, 0)).kind, Kind::DoesNotStart);
        assert_eq!(Error::from(Finding::NoPython(2)).kind, Kind::DoesNotStart);
    }

    #[test]
    fn a_refusal_is_recognised_in_the_words_of_python() {
        // `dynload_win.c`: the sentence of Windows without its final stop, or the number.
        let sentence = std::io::Error::from_raw_os_error(4551).to_string();
        let sentence = sentence.split(" (os error").next().unwrap();
        let sentence = sentence.trim_end_matches(['.', ' ', '\r', '\n']);
        let said = format!("ssl: DLL load failed while importing _ssl: {sentence}");
        assert_eq!(refusal_in(&said), 4551);
        let said = "ssl: DLL load failed with error code 4551 while importing _ssl";
        assert_eq!(refusal_in(said), 4551);
        // `cffi`, through `load_pycryptodome_raw_lib`.
        let said = "Crypto.Cipher.AES: Cannot load native module 'Crypto.Cipher._raw_ecb': \
                    Not found '_raw_ecb.cp313-win_amd64.pyd', Cannot load '_raw_ecb.pyd': \
                    cannot load library 'C:\\x\\_raw_ecb.pyd': error 0x11c7";
        assert_eq!(refusal_in(said), 4551);
        assert_eq!(refusal_in("cannot load library 'x': error 0x11c70"), 0);
        assert_eq!(refusal_in("cannot load library 'x': error 0xc1"), 0);
        assert_eq!(refusal_in("ssl: No module named 'ssl'"), 0);
        assert_eq!(refusal_in(""), 0);
    }

    #[test]
    fn a_refused_dll_is_told_from_a_crash() {
        let status = |code: u32| code.cast_signed();
        for (code, refusal) in [
            (0xC0E9_0002, 4551), // STATUS_SYSTEM_INTEGRITY_POLICY_VIOLATION
            (0xC000_0906, 225),  // STATUS_VIRUS_INFECTED
            (0xC000_0361, 1260), // STATUS_ACCESS_DISABLED_BY_POLICY_DEFAULT
            (0xC000_0428, 577),  // STATUS_INVALID_IMAGE_HASH
        ] {
            let found = finding(status(code), "");
            assert_eq!(found, Finding::NoPython(refusal), "{code:#x}");
            assert_eq!(Error::from(found).kind, Kind::Blocked);
        }
        for code in [
            0xC000_0005, // an access violation
            0xC000_0135, // STATUS_DLL_NOT_FOUND
            0x8000_0000,
        ] {
            assert_eq!(finding(status(code), ""), Finding::Crash, "{code:#x}");
        }
        assert_eq!(finding(1, ""), Finding::Crash);
        assert_eq!(finding(103, ""), Finding::Module(3, 0));

        // The whole way, from the end of a real process.
        let mut refused = cmd();
        refused.args(["/d", "/c", "exit", &status(0xC0E9_0002).to_string()]);
        let (code, said) = run_within(&mut refused, PROGRAM_LIMIT).unwrap();
        assert_eq!(finding(code.unwrap(), &said), Finding::NoPython(4551));
    }

    #[test]
    fn a_program_has_a_limited_time() {
        let (code, said) = run_within(
            cmd().args(["/d", "/c", "echo oops 1>&2 & exit 7"]),
            PROGRAM_LIMIT,
        )
        .unwrap();
        assert_eq!(code, Some(7));
        assert!(said.contains("oops"));
        let start = Instant::now();
        let mut forever = Command::new(super::super::system_dir().unwrap().join("ping.exe"));
        forever.args(["-n", "60", "127.0.0.1"]);
        assert!(run_within(&mut forever, Duration::from_millis(300)).is_err());
        assert!(start.elapsed() < Duration::from_secs(20));
    }

    #[test]
    fn a_missing_python_is_found() {
        let dir = meshloom_update_core::testing::TempDir::new();
        assert!(matches!(python(dir.path()), Err(Finding::NoPython(_))));
    }
}
