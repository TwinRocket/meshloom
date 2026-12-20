//! What the installer does to Windows. It runs as an administrator (its manifest asks).

use std::fs::{self, File};
use std::io::{self, Read, Write};
use std::path::Path;
use std::time::Duration;

use meshloom_update_core::fetch::Fetcher;
use meshloom_update_core::run::{Env, check_higher, publish_channel, unix_now};
use meshloom_update_core::sources::Sums;
use meshloom_update_core::store::{Lock, Phase, State, Status};
use meshloom_update_core::trust::{Origins, release_keyring};
use meshloom_update_core::{Context, Error, Result, Version};
use sha2::{Digest, Sha256};
use windows_sys::Wdk::System::SystemServices::RtlGetVersion;
use windows_sys::Win32::Storage::FileSystem::{MOVEFILE_DELAY_UNTIL_REBOOT, MoveFileExW};
use windows_sys::Win32::System::SystemInformation::{
    GetNativeSystemInfo, OSVERSIONINFOW, PROCESSOR_ARCHITECTURE_AMD64, SYSTEM_INFO,
};

use super::args::Options;
use super::text::Step;
use crate::engine::{Engine, MAX_ZIP, WindowsBackend, download, offered};
use crate::layout::{
    APP_SERVICE, BETA_SERVICE, DEFAULT_PORT, Layout, STABLE_SERVICE, Settings, UPDATE_SERVICE,
    asset_version,
};
use crate::logfile::Journal;
use crate::sys::machine::{WindowsMachine, is_under};
use crate::sys::scm::Service;
use crate::sys::{layout, net, registry, run_system_tool, start_menu_shortcut, system_dir, wide};

/// Windows 10 22H2.
const OLDEST_BUILD: u32 = 19_045;
const FIREWALL_RULE: &str = "name=Meshloom";

/// Where the installer tells how far it is.
pub trait Progress {
    fn step(&self, step: Step);
    fn percent(&self, percent: u8);
}

/// This installer, on this computer.
pub struct Setup {
    pub layout: Layout,
}

impl Setup {
    pub fn new() -> Result<Self> {
        check_windows()?;
        // Started from "Apps & features", it would otherwise hold its own folder open.
        std::env::set_current_dir(system_dir()?).context("could not change folder")?;
        Ok(Self { layout: layout()? })
    }

    pub fn settings(&self) -> Settings {
        self.layout.settings().unwrap_or_default()
    }

    /// The port to use, and a free one to offer instead when another program has it.
    pub fn port(&self, options: &Options) -> (u16, Option<u16>) {
        let wanted = options.port.unwrap_or_else(|| self.settings().port);
        let machine = WindowsMachine {
            layout: &self.layout,
        };
        if machine.app_listens(wanted) || net::is_free(wanted) {
            (wanted, None)
        } else {
            (wanted, net::next_free(wanted.max(DEFAULT_PORT - 1)))
        }
    }

    /// Installs or updates, and returns once Meshloom answers.
    pub fn install(
        &self,
        zip: Option<&Path>,
        settings: Settings,
        progress: &dyn Progress,
    ) -> Result<Version> {
        let layout = &self.layout;
        let machine = WindowsMachine { layout };
        machine.ensure_dirs()?;
        let journal = Journal::new(&layout.update().join("install.log"));
        let log = |line: &str| journal.line(line);
        let engine = Engine {
            layout,
            machine: &machine,
            log: &log,
        };
        let result = self.install_with(&engine, zip, settings, progress);
        match &result {
            Ok(version) => log(&format!("installed {version} on port {}", settings.port)),
            Err(error) => log(&format!("failed: {error}")),
        }
        result
    }

    fn install_with(
        &self,
        engine: &Engine,
        zip: Option<&Path>,
        settings: Settings,
        progress: &dyn Progress,
    ) -> Result<Version> {
        let layout = &self.layout;
        let store = layout.store();
        let _lock: Lock = store.lock(Duration::from_secs(5))?;
        let fetcher = Fetcher::new(Origins::release());
        let current = layout.current()?;

        progress.step(Step::Searching);
        let version = match zip {
            Some(zip) => asset_version(&zip.file_name().unwrap_or_default().to_string_lossy())?,
            None => offered(layout, &fetcher, store.channel())?,
        };
        let there = current.map_or_else(|| "no version".to_owned(), |v| v.to_string());
        (engine.log)(&format!("installing {version}; {there} was there"));
        // The same version again only repairs the services and changes the settings.
        if current != Some(version) {
            if let Some(current) = &current {
                check_higher(current, &version)?;
            }
            progress.step(Step::Downloading);
            let mut percent = |percent| progress.percent(percent);
            let zip = match zip {
                Some(zip) => {
                    engine.clean_leftovers()?;
                    copy_checked(engine, zip)?
                }
                None => download(engine, &fetcher, &version, &mut percent)?,
            };
            progress.step(Step::Unpacking);
            engine.unpack(&zip, &version, &mut percent)?;
        }
        progress.step(Step::Starting);
        layout.set_settings(&settings)?;
        // Without the Windows firewall service there is no rule to add, and none is needed.
        if let Err(error) = open_firewall(settings.port) {
            (engine.log)(&format!("no firewall rule: {error}"));
        }
        engine.switch(&version)?;
        engine.finish(&version, current.as_ref())?;
        // The result of an earlier update that failed no longer stands.
        let started = unix_now();
        let status = Status::new(
            State::Succeeded,
            Phase::Done,
            started,
            started,
            Some(&version),
        );
        store.write_status(&status.percent(100))?;
        let log = engine.log;
        let env = Env {
            store: &store,
            now: &unix_now,
            log,
        };
        let backend = WindowsBackend::new(
            Engine {
                layout,
                machine: engine.machine,
                log,
            },
            &fetcher,
        );
        publish_channel(&env, &backend, None, started);
        Ok(version)
    }

    /// Removes everything but the data, and the data too when asked.
    pub fn uninstall(&self, delete_data: bool) -> Result<()> {
        let layout = &self.layout;
        // Nothing to lock when the folder is already gone.
        let lock = if layout.state().is_dir() {
            Some(layout.store().lock(Duration::from_secs(5))?)
        } else {
            None
        };
        for name in [UPDATE_SERVICE, STABLE_SERVICE, BETA_SERVICE, APP_SERVICE] {
            if let Some(service) = Service::open(name)? {
                service.delete()?;
            }
        }
        close_firewall();
        remove_if_there(&start_menu_shortcut()?, |path| fs::remove_file(path))?;
        drop(lock);
        self.step_aside()?;
        for folder in [&layout.program, &layout.update(), &layout.logs()] {
            remove_tree(folder)?;
        }
        if delete_data {
            remove_tree(&layout.data())?;
            remove_tree(&layout.shared)?;
        }
        registry::unregister()
    }

    /// A program cannot delete itself, but Windows lets it move: out of the folder to
    /// delete, beside it, until the next start of the computer.
    fn step_aside(&self) -> Result<()> {
        let me = std::env::current_exe().context("could not find this program")?;
        if !is_under(&me, &self.layout.program) {
            return Ok(());
        }
        let name = format!("Meshloom-uninstall-{}.tmp", unix_now());
        let aside = self.layout.program.with_file_name(name);
        fs::rename(&me, &aside).context("could not move the uninstaller aside")?;
        // SAFETY: a string with its final zero. A failure leaves one small file behind.
        unsafe {
            MoveFileExW(
                wide(&aside).as_ptr(),
                std::ptr::null(),
                MOVEFILE_DELAY_UNTIL_REBOOT,
            )
        };
        Ok(())
    }
}

fn check_windows() -> Result<()> {
    let mut version = OSVERSIONINFOW {
        dwOSVersionInfoSize: size_of::<OSVERSIONINFOW>() as u32,
        ..Default::default()
    };
    let mut system = SYSTEM_INFO::default();
    // SAFETY: places for the results, the first with its size.
    let architecture = unsafe {
        RtlGetVersion(&raw mut version);
        GetNativeSystemInfo(&raw mut system);
        system.Anonymous.Anonymous.wProcessorArchitecture
    };
    if version.dwBuildNumber < OLDEST_BUILD || architecture != PROCESSOR_ARCHITECTURE_AMD64 {
        return Err(Error::other(
            "Meshloom needs 64-bit (x64) Windows 10 22H2 or Windows 11",
        ));
    }
    Ok(())
}

/// Copies a zip given by hand into the work folder, checking the copy against the signed
/// `SHA256SUMS` beside the original. The original may be where any program can change it;
/// the copy is not.
fn copy_checked(engine: &Engine, zip: &Path) -> Result<std::path::PathBuf> {
    let name = zip
        .file_name()
        .and_then(|name| name.to_str())
        .ok_or_else(|| Error::other("not a file name"))?;
    let beside = |name: &str| -> Result<Vec<u8>> {
        let path = zip.with_file_name(name);
        let mut bytes = Vec::new();
        File::open(&path)
            .and_then(|file| file.take(64 * 1024).read_to_end(&mut bytes))
            .context(format_args!("could not read {}", path.display()))?;
        Ok(bytes)
    };
    let now = unix_now();
    let keyring = release_keyring(engine.layout.shipped_keyring().as_deref(), now)?;
    let sums = Sums::verify(
        &beside("SHA256SUMS")?,
        &beside("SHA256SUMS.asc")?,
        &keyring,
        now,
    )?;
    let expected = sums.hash_of(name)?;
    let source = File::open(zip).context(format_args!("could not read {}", zip.display()))?;
    let size = source.metadata().context("could not read the zip")?.len();
    if size > MAX_ZIP {
        return Err(Error::other(format!("{name} is larger than expected")));
    }
    engine.check_space(size)?;
    let (path, file) = engine.work_file(name)?;
    let mut copy = Hashing {
        file,
        hasher: Sha256::new(),
    };
    io::copy(&mut source.take(MAX_ZIP), &mut copy).context("could not copy the zip")?;
    if <[u8; 32]>::from(copy.hasher.finalize()) != expected {
        return Err(Error::signature(format!(
            "{name} does not match the signed file list"
        )));
    }
    Ok(path)
}

struct Hashing {
    file: File,
    hasher: Sha256,
}

impl Write for Hashing {
    fn write(&mut self, bytes: &[u8]) -> io::Result<usize> {
        let written = self.file.write(bytes)?;
        self.hasher.update(&bytes[..written]);
        Ok(written)
    }

    fn flush(&mut self) -> io::Result<()> {
        self.file.flush()
    }
}

/// Lets the devices of a private network reach the interface. Public networks stay closed.
fn open_firewall(port: u16) -> Result<()> {
    close_firewall();
    run_system_tool(
        "netsh.exe",
        &[
            "advfirewall",
            "firewall",
            "add",
            "rule",
            FIREWALL_RULE,
            "dir=in",
            "action=allow",
            "protocol=TCP",
            &format!("localport={port}"),
            "profile=private",
        ],
    )
}

/// Fails when there is no such rule, which is what is wanted.
fn close_firewall() {
    let _ = run_system_tool(
        "netsh.exe",
        &["advfirewall", "firewall", "delete", "rule", FIREWALL_RULE],
    );
}

fn remove_if_there(path: &Path, remove: impl Fn(&Path) -> io::Result<()>) -> Result<()> {
    match remove(path) {
        Err(e) if e.kind() != io::ErrorKind::NotFound => {
            Err(e).context(format_args!("could not remove {}", path.display()))
        }
        _ => Ok(()),
    }
}

/// Links inside are removed, not followed. A service that has just ended can hold its files
/// for a moment.
fn remove_tree(path: &Path) -> Result<()> {
    for _ in 0..20 {
        if remove_if_there(path, |path| fs::remove_dir_all(path)).is_ok() {
            return Ok(());
        }
        std::thread::sleep(Duration::from_millis(500));
    }
    remove_if_there(path, |path| fs::remove_dir_all(path))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn this_windows_is_recent_enough_to_build_meshloom() {
        // True on every supported machine; build servers are recent x64 ones.
        check_windows().unwrap();
    }
}
