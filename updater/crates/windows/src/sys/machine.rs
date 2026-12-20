//! The real computer behind [`Machine`].

use std::fs;
use std::path::{Path, PathBuf, absolute};
use std::ptr::{null, null_mut};
use std::time::{Duration, Instant};

use meshloom_update_core::{Context, Error, Result, Version};
use windows_sys::Win32::Foundation::{CloseHandle, GENERIC_WRITE, INVALID_HANDLE_VALUE};
use windows_sys::Win32::Storage::FileSystem::{
    CreateFileW, FILE_SHARE_READ, FILE_SHARE_WRITE, FlushFileBuffers, GetDiskFreeSpaceExW,
    OPEN_EXISTING,
};

use super::scm::{Definition, Service};
use super::security::{self, Existing};
use super::{check, command_line, last_error, net, registry, start_menu_shortcut, wide};
use crate::engine::Machine;
use crate::health;
use crate::layout::{
    APP_SERVICE, BETA_SERVICE, Layout, SETTLE_SERVICE, STABLE_SERVICE, UPDATE_SERVICE,
};

const STOP_LIMIT: Duration = Duration::from_secs(90);

/// The services that run `meshloom-updater.exe`, with the one thing each does. The word is
/// in the service's own command line, which the app cannot change.
pub const UPDATER_SERVICES: [(&str, &str, &str); 4] = [
    (
        UPDATE_SERVICE,
        "update",
        "Installs the latest signed version of Meshloom, when Meshloom asks for it.",
    ),
    (
        STABLE_SERVICE,
        "channel-stable",
        "Makes Meshloom follow final releases. Installs nothing.",
    ),
    (
        BETA_SERVICE,
        "channel-beta",
        "Makes Meshloom follow beta versions too. Installs nothing.",
    ),
    (
        SETTLE_SERVICE,
        "settle",
        "Says how an update ended when the computer was turned off during it.",
    ),
];

pub struct WindowsMachine<'a> {
    pub layout: &'a Layout,
}

impl WindowsMachine<'_> {
    /// The folders that do not depend on a version. The service's own identity depends on
    /// its name only, so they can exist before it.
    pub fn ensure_dirs(&self) -> Result<()> {
        let service = security::service_sid(APP_SERVICE)?;
        let layout = self.layout;
        let private = security::PRIVATE;
        security::ensure_dir(&layout.program, security::PROGRAM, Existing::Protect)?;
        security::ensure_dir(&layout.versions(), security::PROGRAM, Existing::Keep)?;
        security::ensure_dir(&layout.state(), private, Existing::Protect)?;
        security::ensure_dir(&layout.work(), private, Existing::Protect)?;
        let shared = security::shared(&service);
        security::ensure_dir(&layout.shared, &shared, Existing::Protect)?;
        let readable = security::readable(&service);
        security::ensure_dir(&layout.update(), &readable, Existing::Protect)?;
        let writable = security::writable(&service);
        security::ensure_dir(&layout.data(), &writable, Existing::Keep)?;
        security::ensure_dir(&layout.logs(), &writable, Existing::Keep)
    }

    /// The server that listens on `port` was started by the Meshloom service.
    pub fn app_listens(&self, port: u16) -> bool {
        let host = self.app().and_then(|service| service.process());
        matches!(host, Ok(Some(host))
            if net::listeners(port).into_iter().any(|p| net::parent(p) == Some(host)))
    }

    fn app(&self) -> Result<Service> {
        Service::open(APP_SERVICE)?
            .ok_or_else(|| Error::other("the Meshloom service is missing; run the installer again"))
    }
}

impl Machine for WindowsMachine<'_> {
    fn create_protected_dir(&self, path: &Path) -> Result<()> {
        security::create_dir(path, security::PROGRAM)
    }

    fn free_space(&self, path: &Path) -> Result<u64> {
        let mut free = 0;
        // SAFETY: a string with its final zero and a place for the result.
        let done = unsafe {
            GetDiskFreeSpaceExW(wide(path).as_ptr(), &raw mut free, null_mut(), null_mut())
        };
        if done == 0 {
            return Err(last_error("could not read the free disk space"));
        }
        Ok(free)
    }

    /// The whole volume at once: one call instead of one for each of the thousands of
    /// files of a version.
    fn flush(&self, path: &Path) -> Result<()> {
        let path = absolute(path).context(path.display())?;
        let drive = path
            .to_str()
            .and_then(|p| p.get(..2))
            .filter(|drive| drive.ends_with(':'))
            .ok_or_else(|| Error::other(format!("{} is not on a drive", path.display())))?;
        // SAFETY: a string with its final zero; the handle is closed before leaving.
        let done = unsafe {
            let volume = CreateFileW(
                wide(format!(r"\\.\{drive}")).as_ptr(),
                GENERIC_WRITE,
                FILE_SHARE_READ | FILE_SHARE_WRITE,
                null(),
                OPEN_EXISTING,
                0,
                null_mut(),
            );
            if volume == INVALID_HANDLE_VALUE {
                return Err(last_error("could not open the disk"));
            }
            let done = FlushFileBuffers(volume);
            CloseHandle(volume);
            done
        };
        if done == 0 {
            return Err(last_error("could not write everything to the disk"));
        }
        Ok(())
    }

    fn try_out(&self, dir: &Path) -> Result<()> {
        check::try_out(dir)
    }

    fn stop_app(&self) -> Result<()> {
        match Service::open(APP_SERVICE)? {
            Some(service) => service.stop(STOP_LIMIT),
            None => Ok(()),
        }
    }

    /// Stops it first: after a crash the service manager may have started it again in the
    /// meantime, with the version that was current then.
    fn start_app(&self) -> Result<()> {
        let service = self.app()?;
        service.stop(STOP_LIMIT)?;
        service.start()
    }

    fn app_is_stopped(&self) -> bool {
        self.app()
            .and_then(|service| service.is_stopped())
            .unwrap_or(true)
    }

    /// The process behind the port must come from the Meshloom service, which was started
    /// after the switch and so runs `version`. An anonymous caller is told the version only
    /// before the first account exists, and another program could answer there.
    /// Nothing is asked while only other programs listen.
    fn app_answers(&self, port: u16, version: &Version) -> bool {
        self.app_listens(port)
            && health::ask(port).is_some_and(|health| {
                health
                    .version
                    .is_none_or(|told| told == version.to_string())
            })
    }

    fn point_app(&self, version: &Version) -> Result<()> {
        let program = self.layout.exe(version, "meshloom-service.exe");
        let service = Service::ensure(&Definition {
            name: APP_SERVICE,
            title: "Meshloom",
            description: "Runs Meshloom, the web interface of your MeshCore radio.",
            command: &command_line(&program, &[]),
            account: Some(&format!(r"NT SERVICE\{APP_SERVICE}")),
            starts_with_windows: true,
        })?;
        service.confine()?;
        service.allow_time_at_shutdown(Duration::from_secs(45))?;
        service.restart_on_failure()
    }

    fn point_tools(&self, version: &Version) -> Result<()> {
        let program = self.layout.exe(version, "meshloom-updater.exe");
        let rights = security::startable(&security::service_sid(APP_SERVICE)?);
        for (name, mode, description) in UPDATER_SERVICES {
            Service::ensure(&Definition {
                name,
                title: &format!("Meshloom: {mode}"),
                description,
                command: &command_line(&program, &["service", mode]),
                account: None,
                starts_with_windows: false,
            })?
            .set_rights(&rights)?;
        }
        self.point_uninstaller(version)?;
        let shortcut = format!(
            "[InternetShortcut]\r\nURL={}\r\nIconFile={}\r\nIconIndex=0\r\n",
            address(self.layout.settings()?.port),
            registry::icon(self.layout, version).display()
        );
        fs::write(start_menu_shortcut()?, shortcut).context("could not write the shortcut")
    }

    fn point_uninstaller(&self, version: &Version) -> Result<()> {
        registry::register(self.layout, version)
    }

    fn programs_in_use(&self) -> Result<Vec<PathBuf>> {
        let mut programs = vec![std::env::current_exe().context("could not find this program")?];
        let updaters = UPDATER_SERVICES.map(|(name, ..)| name);
        for name in [APP_SERVICE].into_iter().chain(updaters) {
            if let Some(service) = Service::open(name)? {
                programs.extend(service.program()?);
            }
        }
        Ok(programs)
    }

    fn pause(&self, time: Duration) {
        std::thread::sleep(time);
    }

    fn now(&self) -> Instant {
        Instant::now()
    }
}

/// Where the interface is, from this computer.
pub fn address(port: u16) -> String {
    format!("http://localhost:{port}")
}

/// Windows does not tell `A` from `a`.
pub fn is_under(path: &Path, folder: &Path) -> bool {
    let lower = |p: &Path| PathBuf::from(p.to_string_lossy().to_lowercase());
    lower(path).starts_with(lower(folder))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn folders_are_compared_as_windows_does() {
        let folder = Path::new(r"C:\Program Files\Meshloom\versions\5.2.0");
        let program = r"c:\program files\meshloom\versions\5.2.0\python\python.exe";
        assert!(is_under(Path::new(program), folder));
        let other = r"C:\Program Files\Meshloom\versions\5.2.0-rc.1\python\python.exe";
        assert!(!is_under(Path::new(other), folder));
    }

    #[test]
    fn reads_the_free_space() {
        let layout = super::super::layout().unwrap();
        let machine = WindowsMachine { layout: &layout };
        assert!(machine.free_space(&std::env::temp_dir()).unwrap() > 0);
    }
}
