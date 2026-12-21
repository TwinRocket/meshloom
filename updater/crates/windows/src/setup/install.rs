//! What the installer does to Windows. It runs as an administrator (its manifest asks).

use std::fs::{self, File};
use std::io::{self, Read, Write};
use std::path::{Path, PathBuf};
use std::thread;
use std::time::{Duration, Instant};

use meshloom_update_core::fetch::Fetcher;
use meshloom_update_core::run::{Env, check_higher, publish_channel, unix_now};
use meshloom_update_core::sources::Sums;
use meshloom_update_core::store::{Lock, Phase, State, Status};
use meshloom_update_core::trust::{Origins, release_keyring};
use meshloom_update_core::{Channel, Context, Error, Kind, Result, Version};
use sha2::{Digest, Sha256};
use windows_sys::Wdk::System::SystemServices::RtlGetVersion;
use windows_sys::Win32::Storage::FileSystem::{MOVEFILE_DELAY_UNTIL_REBOOT, MoveFileExW};
use windows_sys::Win32::System::SystemInformation::{
    GetNativeSystemInfo, OSVERSIONINFOW, PROCESSOR_ARCHITECTURE_AMD64, SYSTEM_INFO,
};

use super::args::Options;
use super::text::Step;
use crate::engine::{Engine, MAX_ZIP, WindowsBackend, download, offered};
use crate::files;
use crate::layout::{APP_SERVICE, CHECK_SERVICE, DEFAULT_PORT, Layout, Settings, asset_version};
use crate::logfile::Journal;
use crate::screen;
use crate::sys::machine::{UPDATER_SERVICES, WindowsMachine, is_under};
use crate::sys::power::PowerPlans;
use crate::sys::scm::Service;
use crate::sys::{
    layout, net, registry, run_system_tool, security, start_menu_shortcut, system_dir, wide,
};

/// Windows 10 22H2.
const OLDEST_BUILD: u32 = 19_045;

/// The release this installer came with; the build script gives it. It only chooses where to
/// look when the computer follows no channel yet.
const RELEASE: Option<&str> = option_env!("MESHLOOM_RELEASE_VERSION");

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

    /// The choices the window starts from, or that `--silent` installs: those of the command
    /// line, else those of the last run (a repair keeps an option the user unticked), else the
    /// defaults of a first installation.
    pub fn chosen(&self, options: &Options, port: u16) -> Settings {
        chosen(options, port, self.settings())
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

    /// What the installer did, for whoever looks into a problem.
    pub fn log(&self) -> PathBuf {
        self.layout.update().join("install.log")
    }

    /// Installs, updates or repairs, and returns once Meshloom answers.
    pub fn install(
        &self,
        zip: Option<&Path>,
        settings: Settings,
        progress: &dyn Progress,
    ) -> Result<Version> {
        let layout = &self.layout;
        let machine = WindowsMachine { layout };
        machine.ensure_dirs()?;
        let journal = Journal::new(&self.log());
        let log = |line: &str| journal.line(line);
        let engine = Engine {
            layout,
            machine: &machine,
            log: &log,
        };
        let result = self.alone(
            || machine.ensure_dirs(),
            || self.install_with(&engine, zip, settings, progress),
            || self.forget(&log),
        );
        match &result {
            Ok(version) => log(&format!("installed {version} on port {}", settings.port)),
            Err(error) => log(&format!("failed: {error}")),
        }
        if net::on_public_network() {
            log("this network is public: the firewall keeps other devices away");
        }
        result
    }

    /// Runs `install` while no other installer and no updater works. When it fails and there
    /// is still no version, `forget` removes what it left, before another run may start: a
    /// run that did not get the lock removes nothing, the files belong to the one that has it.
    fn alone<T>(
        &self,
        ensure_dirs: impl Fn() -> Result<()>,
        install: impl FnOnce() -> Result<T>,
        forget: impl FnOnce(),
    ) -> Result<T> {
        let lock = loop {
            let lock: Lock = self.layout.store().lock(Duration::from_secs(5))?;
            // The run this one waited for may have removed the folders, the lock included.
            ensure_dirs()?;
            if self.layout.state().join("lock").exists() {
                break lock;
            }
        };
        let result = install();
        if result.is_err() && matches!(self.layout.current(), Ok(None)) {
            forget();
        }
        drop(lock);
        result
    }

    /// A first installation that stopped before anything ran leaves its log and the folders
    /// of `ProgramData`, nothing else.
    fn forget(&self, log: &dyn Fn(&str)) {
        log(&put_screen_back(&self.layout));
        let check = Service::open(CHECK_SERVICE).and_then(|s| s.map_or(Ok(()), Service::delete));
        for done in [check, registry::unregister()] {
            if let Err(e) = done {
                log(&e.message);
            }
        }
        // While `settings.json` still tells the port.
        close_firewall(self.layout.settings().ok().map(|settings| settings.port));
        if !self.remove_program() {
            log("some files could not be removed");
        }
    }

    /// The lock goes last and at once: an installer that waits for it then starts from
    /// nothing, and loses nothing of what it creates.
    fn remove_program(&self) -> bool {
        let program = &self.layout.program;
        let state = self.layout.state();
        let Ok(entries) = fs::read_dir(program) else {
            return false;
        };
        let mut gone = true;
        for path in entries.flatten().map(|entry| entry.path()) {
            if path != state {
                gone &= remove_tree(&path, PATIENCE) == Left::Nothing;
            }
        }
        gone & (remove_tree(&state, Duration::ZERO) == Left::Nothing)
            && fs::remove_dir(program).is_ok()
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
        let fetcher = Fetcher::new(Origins::release());
        let current = layout.current()?;

        progress.step(Step::Searching);
        let version = match zip {
            Some(zip) => asset_version(&zip.file_name().unwrap_or_default().to_string_lossy())?,
            None => {
                let channel = channel_to_search(store.chosen_channel(), RELEASE);
                (engine.log)(&format!("looking on the {channel} channel"));
                let offered = offered(layout, &fetcher, channel)?;
                // A beta stays when the computer follows final releases again.
                current.map_or(offered, |current| current.max(offered))
            }
        };
        let there = current.map_or_else(|| "no version".to_owned(), |v| v.to_string());
        (engine.log)(&format!("installing {version}; {there} was there"));
        // The same version again repairs the services and changes the settings. Its files are
        // unpacked again only when one is missing or damaged.
        let again = current == Some(version);
        let whole = again
            && match files::check_list(&layout.version(&version)) {
                Ok(()) => true,
                Err(error) => {
                    (engine.log)(&format!("repairing {version}: {error}"));
                    false
                }
            };
        if !whole {
            if let Some(current) = &current
                && !again
            {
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
        let old_port = layout.settings().ok().map(|settings| settings.port);
        if let Err(error) = layout.set_settings(&settings) {
            if again {
                engine.start_again();
            }
            return Err(error);
        }
        // The new port too: a rule may be left from an installation that was cut short.
        for port in [old_port, Some(settings.port)] {
            close_firewall(port);
        }
        // Without the Windows firewall service there is no rule to add, and none is needed.
        if let Err(error) = open_firewall(settings.port) {
            (engine.log)(&format!("no firewall rule: {error}"));
        }
        // A setting of comfort: it never stops the installation.
        let screen_off = settings.keep_awake && settings.screen_off;
        (engine.log)(
            &screen::apply(&layout.screen_note(), screen_off, &PowerPlans)
                .unwrap_or_else(|error| format!("screen setting not changed: {error}")),
        );
        // A candidate leads to the next one, then to the final release.
        if store.chosen_channel().is_none() && !version.is_final() {
            store.set_channel(Channel::Beta)?;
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

    /// Whether there is anything to find again after an uninstallation that keeps the data.
    pub fn has_data(&self) -> bool {
        self.layout.data().is_dir()
    }

    /// Removes everything but the data, and the data too when asked. Returns the folders
    /// that still have files in them, held by another program.
    ///
    /// An error leaves the uninstaller in place, to try again. Once it has moved away
    /// nothing stops the rest: it could not be started a second time.
    pub fn uninstall(&self, delete_data: bool) -> Result<Vec<PathBuf>> {
        let layout = &self.layout;
        // Nothing to lock when the folder is already gone.
        let lock = if layout.state().is_dir() {
            Some(layout.store().lock(Duration::from_secs(5))?)
        } else {
            None
        };
        let updaters = UPDATER_SERVICES.map(|(name, ..)| name);
        for name in updaters.into_iter().chain([CHECK_SERVICE, APP_SERVICE]) {
            if let Some(service) = Service::open(name)? {
                service.delete()?;
            }
        }
        close_firewall(layout.settings().ok().map(|settings| settings.port));
        // Nobody reads the log, which goes with the rest.
        put_screen_back(layout);
        drop(lock);
        self.step_aside()?;
        let mut left = self.remove_folders(delete_data, PATIENCE, &remove_at_restart);
        let shortcut = start_menu_shortcut()?;
        if remove_if_there(&shortcut, |path| fs::remove_file(path)).is_err() {
            left.push(shortcut);
        }
        self.remove_set_aside(delete_data);
        registry::unregister()?;
        Ok(left)
    }

    /// The folders that were in the way at an installation (`security::ensure_dir`). Nobody
    /// knows what is in them, so only empty ones go; with the data, also those that belong
    /// to the administrators.
    fn remove_set_aside(&self, delete_data: bool) {
        let layout = &self.layout;
        for folder in [
            &layout.program,
            &layout.shared,
            &layout.update(),
            &layout.data(),
            &layout.logs(),
        ] {
            for aside in security::set_aside(folder) {
                if fs::remove_dir(&aside).is_err()
                    && delete_data
                    && security::is_trusted(&aside).unwrap_or(false)
                {
                    remove_tree(&aside, Duration::ZERO);
                }
            }
        }
    }

    /// `later` gets the folders that are empty but still held open.
    fn remove_folders(
        &self,
        delete_data: bool,
        patience: Duration,
        later: &dyn Fn(&Path),
    ) -> Vec<PathBuf> {
        let layout = &self.layout;
        // First: if files stay behind, the installer must not take them for a version.
        let _ = fs::remove_file(layout.program.join("current"));
        let mut folders = vec![layout.program.clone(), layout.update(), layout.logs()];
        if delete_data {
            folders.extend([layout.data(), layout.shared.clone()]);
        }
        folders.retain(|folder| match remove_tree(folder, patience) {
            Left::Nothing => false,
            Left::EmptyFolders => {
                later(folder);
                false
            }
            Left::Files => true,
        });
        // The shared folder only repeats what is inside.
        if folders.len() > 1 {
            folders.retain(|folder| *folder != layout.shared);
        }
        folders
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
        remove_at_restart(&aside);
        Ok(())
    }
}

fn chosen(options: &Options, port: u16, before: Settings) -> Settings {
    Settings {
        port,
        keep_awake: options.keep_awake.unwrap_or(before.keep_awake),
        screen_off: options.screen_off.unwrap_or(before.screen_off),
    }
}

/// Puts back the display timeout the installer changed, if the user has not changed it since.
fn put_screen_back(layout: &Layout) -> String {
    screen::apply(&layout.screen_note(), false, &PowerPlans)
        .unwrap_or_else(|error| format!("screen setting not put back: {error}"))
}

/// The channel chosen on this computer. Without one, the installer of a candidate looks for
/// candidates too: the latest final release is older than it, and may not exist for Windows.
fn channel_to_search(chosen: Option<Channel>, release: Option<&str>) -> Channel {
    let of_a_candidate = release
        .and_then(|version| version.parse::<Version>().ok())
        .is_some_and(|version| !version.is_final());
    chosen.unwrap_or(if of_a_candidate {
        Channel::Beta
    } else {
        Channel::Stable
    })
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
        return Err(Error::new(
            Kind::Unsupported,
            "Meshloom needs 64-bit (x64) Windows 10 22H2 or Windows 11",
        ));
    }
    Ok(())
}

/// Copies a zip given by hand into the work folder, checking the copy against the signed
/// `SHA256SUMS` beside the original. The original may be where any program can change it;
/// the copy is not.
fn copy_checked(engine: &Engine, zip: &Path) -> Result<PathBuf> {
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
    engine.receive(name, &expected, |file| {
        let mut copy = Hashing {
            file,
            hasher: Sha256::new(),
        };
        io::copy(&mut source.take(MAX_ZIP), &mut copy).context("could not copy the zip")?;
        Ok(copy.hasher.finalize().into())
    })
}

struct Hashing<'a> {
    file: &'a mut File,
    hasher: Sha256,
}

impl Write for Hashing<'_> {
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
    let mut args = vec!["advfirewall", "firewall", "add", "rule"];
    let rule = firewall_rule(Some(port));
    args.extend(rule.iter().map(String::as_str));
    args.push("action=allow");
    run_system_tool("netsh.exe", &args)
}

/// Removes the rule made for `port`; for any port when it is not known. Fails when there is
/// no such rule, which is what is wanted.
fn close_firewall(port: Option<u16>) {
    let mut args = vec!["advfirewall", "firewall", "delete", "rule"];
    let rule = firewall_rule(port);
    args.extend(rule.iter().map(String::as_str));
    let _ = run_system_tool("netsh.exe", &args);
}

/// What tells the rule of the installer. Its name is not enough: people give the same one to
/// rules of their own, for a public network or for the radio proxy.
fn firewall_rule(port: Option<u16>) -> Vec<String> {
    let mut rule = ["name=Meshloom", "dir=in", "profile=private", "protocol=TCP"]
        .map(str::to_owned)
        .to_vec();
    rule.extend(port.map(|port| format!("localport={port}")));
    rule
}

fn remove_if_there(path: &Path, remove: impl Fn(&Path) -> io::Result<()>) -> Result<()> {
    match remove(path) {
        Err(e) if e.kind() != io::ErrorKind::NotFound => {
            Err(e).context(format_args!("could not remove {}", path.display()))
        }
        _ => Ok(()),
    }
}

/// A service that has just ended, or an antivirus, can hold files for a moment.
const PATIENCE: Duration = Duration::from_secs(10);

/// What is left of a folder after trying to remove it.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
enum Left {
    Nothing,
    EmptyFolders,
    Files,
}

fn remove_tree(path: &Path, patience: Duration) -> Left {
    let start = Instant::now();
    while remove_if_there(path, |path| fs::remove_dir_all(path)).is_err() {
        if start.elapsed() >= patience {
            return remove_most(path);
        }
        thread::sleep(Duration::from_millis(500));
    }
    Left::Nothing
}

/// Removes all that can be: `remove_dir_all` stops at the first file it cannot remove. Links
/// are removed, not followed, and the one account that could plant some has no process left.
fn remove_most(folder: &Path) -> Left {
    let Ok(entries) = fs::read_dir(folder) else {
        return Left::Files;
    };
    let mut files = false;
    for entry in entries {
        files |= match entry.and_then(|entry| Ok((entry.file_type()?, entry.path()))) {
            Ok((kind, path)) if kind.is_dir() => remove_most(&path) == Left::Files,
            // A link to a folder is removed as a folder.
            Ok((_, path)) => fs::remove_file(&path)
                .or_else(|_| fs::remove_dir(&path))
                .is_err(),
            Err(_) => true,
        };
    }
    match fs::remove_dir(folder) {
        Ok(()) => Left::Nothing,
        Err(_) if files => Left::Files,
        Err(_) => Left::EmptyFolders,
    }
}

/// Windows removes a folder then only if it is empty: harmless if Meshloom has been
/// installed again meanwhile. A failure leaves one small file or an empty folder behind.
fn remove_at_restart(path: &Path) {
    // SAFETY: a string with its final zero.
    unsafe {
        MoveFileExW(
            wide(path).as_ptr(),
            std::ptr::null(),
            MOVEFILE_DELAY_UNTIL_REBOOT,
        )
    };
}

#[cfg(test)]
mod tests {
    use std::cell::RefCell;
    use std::os::windows::fs::OpenOptionsExt;
    use std::process::{Command, Stdio};

    use meshloom_update_core::testing::TempDir;

    use super::*;
    use crate::layout::tests::layout as test_layout;

    /// An installation in a temporary folder. No service, no registry.
    fn installed(dir: &TempDir) -> Setup {
        let layout = test_layout(dir);
        for folder in [
            layout.program.join(r"versions\5.2.0\bin"),
            layout.update(),
            layout.logs(),
            layout.data(),
        ] {
            fs::create_dir_all(&folder).unwrap();
            fs::write(folder.join("a file"), "x").unwrap();
        }
        fs::write(layout.program.join("current"), "5.2.0\n").unwrap();
        Setup { layout }
    }

    /// What stays, and what is left to the next start of the computer.
    fn remove(setup: &Setup, delete_data: bool) -> (Vec<PathBuf>, Vec<PathBuf>) {
        let later = RefCell::new(Vec::new());
        let left = setup.remove_folders(delete_data, Duration::ZERO, &|path| {
            later.borrow_mut().push(path.to_owned());
        });
        (left, later.into_inner())
    }

    /// Before the first version is in place.
    fn installing(setup: &Setup) {
        let layout = &setup.layout;
        for folder in [layout.versions(), layout.state(), layout.work()] {
            fs::create_dir_all(folder).unwrap();
        }
    }

    #[test]
    fn the_firewall_rule_is_told_by_more_than_its_name() {
        assert_eq!(
            firewall_rule(Some(8001)).join(" "),
            "name=Meshloom dir=in profile=private protocol=TCP localport=8001"
        );
        assert_eq!(
            firewall_rule(None).join(" "),
            "name=Meshloom dir=in profile=private protocol=TCP"
        );
    }

    #[test]
    fn a_second_installer_leaves_the_files_of_the_first() {
        let dir = TempDir::new();
        let setup = Setup {
            layout: test_layout(&dir),
        };
        installing(&setup);
        let download = setup.layout.work().join("x.zip");
        fs::write(&download, "half").unwrap();
        let first = setup.layout.store().lock(Duration::ZERO).unwrap();
        let second = setup.alone(
            || Ok(()),
            || -> Result<()> { panic!("it has no lock") },
            || panic!("the files are not its own"),
        );
        assert_eq!(second.unwrap_err().kind, Kind::Busy);
        assert!(download.is_file());
        drop(first);
    }

    #[test]
    fn a_second_installer_takes_over_after_the_first_has_failed() {
        let dir = TempDir::new();
        let setup = Setup {
            layout: test_layout(&dir),
        };
        installing(&setup);
        let (started, has_started) = std::sync::mpsc::channel();
        let ensure_dirs = || {
            installing(&setup);
            Ok(())
        };
        thread::scope(|scope| {
            scope.spawn(|| {
                let first = setup.alone(
                    ensure_dirs,
                    || -> Result<()> {
                        fs::write(setup.layout.work().join("x.zip"), "half").unwrap();
                        started.send(()).unwrap();
                        // The second one is waiting by then.
                        thread::sleep(Duration::from_millis(500));
                        Err(Error::network("no"))
                    },
                    || {
                        assert!(setup.remove_program());
                        assert!(!setup.layout.program.exists());
                    },
                );
                assert_eq!(first.unwrap_err().kind, Kind::Network);
            });
            has_started.recv().unwrap();
            setup
                .alone(
                    ensure_dirs,
                    || {
                        assert_eq!(fs::read_dir(setup.layout.work()).unwrap().count(), 0);
                        let third = setup.layout.store().lock(Duration::ZERO);
                        assert_eq!(third.unwrap_err().kind, Kind::Busy);
                        Ok(())
                    },
                    || panic!("it worked"),
                )
                .unwrap();
        });
    }

    #[test]
    fn the_data_goes_only_when_asked() {
        let dir = TempDir::new();
        let setup = installed(&dir);
        assert_eq!(remove(&setup, false), (vec![], vec![]));
        assert!(!setup.layout.program.exists());
        assert!(setup.layout.data().join("a file").is_file());
        assert_eq!(remove(&setup, true), (vec![], vec![]));
        assert!(!setup.layout.shared.exists());
    }

    #[test]
    fn a_terminal_open_in_the_folder_does_not_stop_the_rest() {
        let dir = TempDir::new();
        let setup = installed(&dir);
        let layout = &setup.layout;
        let mut terminal = Command::new(system_dir().unwrap().join("cmd.exe"))
            .current_dir(&layout.program)
            .stdin(Stdio::piped())
            .stdout(Stdio::null())
            .spawn()
            .unwrap();
        let result = remove(&setup, true);
        drop(terminal.stdin.take());
        terminal.wait().unwrap();
        assert_eq!(result, (vec![], vec![layout.program.clone()]));
        assert_eq!(fs::read_dir(&layout.program).unwrap().count(), 0);
        assert!(!layout.shared.exists());
    }

    #[test]
    fn a_file_held_open_is_reported_and_the_rest_goes() {
        let dir = TempDir::new();
        let setup = installed(&dir);
        let layout = &setup.layout;
        let held = |path: &Path| {
            File::options()
                .read(true)
                .share_mode(0)
                .open(path.join("a file"))
                .unwrap()
        };
        let program = held(&layout.program.join(r"versions\5.2.0\bin"));
        let data = held(&layout.data());
        let (left, later) = remove(&setup, true);
        assert_eq!(left, [layout.program.clone(), layout.data()]);
        assert!(later.is_empty());
        assert!(!layout.update().exists() && !layout.logs().exists());
        // A new installation starts from nothing.
        assert_eq!(layout.current().unwrap(), None);
        drop((program, data));
        assert_eq!(remove(&setup, true), (vec![], vec![]));
    }

    #[test]
    fn only_empty_folders_set_aside_go_with_the_rest() {
        let dir = TempDir::new();
        let setup = installed(&dir);
        let aside = |name: &str| setup.layout.program.with_file_name(name);
        let empty = aside("program.untrusted-1766000000");
        let full = aside("shared.untrusted-1766000000");
        let others = [
            aside("program.untrusted-"),
            aside("program.untrusted-x"),
            aside("other.untrusted-1"),
        ];
        for folder in others.iter().chain([&empty, &full]) {
            fs::create_dir(folder).unwrap();
        }
        fs::write(full.join("a file"), "x").unwrap();
        setup.remove_set_aside(false);
        assert!(!empty.exists());
        assert!(full.join("a file").is_file());
        assert!(others.iter().all(|folder| folder.is_dir()));
    }

    #[test]
    fn the_installer_of_a_candidate_finds_candidates() {
        use Channel::{Beta, Stable};
        assert_eq!(channel_to_search(None, Some("5.2.0-rc.1")), Beta);
        assert_eq!(channel_to_search(None, Some("5.2.0")), Stable);
        assert_eq!(channel_to_search(None, None), Stable);
        assert_eq!(channel_to_search(Some(Stable), Some("5.2.0-rc.1")), Stable);
        assert_eq!(channel_to_search(Some(Beta), Some("5.2.0")), Beta);
    }

    #[test]
    fn a_later_run_keeps_what_was_chosen() {
        let first = Settings::default();
        assert!(
            first.keep_awake && first.screen_off,
            "ticked at a first installation"
        );
        let none = Options::default();
        let unticked = Settings {
            port: 8001,
            keep_awake: false,
            screen_off: false,
        };
        assert_eq!(chosen(&none, 8001, unticked), unticked);
        let asked = Options {
            keep_awake: Some(true),
            ..Options::default()
        };
        let settings = chosen(&asked, 8002, unticked);
        assert!(settings.keep_awake && !settings.screen_off);
        assert_eq!(settings.port, 8002);
    }

    #[test]
    fn this_windows_is_recent_enough_to_build_meshloom() {
        // True on every supported machine; build servers are recent x64 ones.
        check_windows().unwrap();
    }
}
