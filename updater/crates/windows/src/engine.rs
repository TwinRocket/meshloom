//! Puts a version in place and switches to it. The installer and the updater share this.
//!
//! The order is what makes a power cut harmless (`docs/dev/windows.md` has the table):
//!
//! 1. unpack into `versions\.new-X`, check it, flush the disk, rename it to `versions\X`:
//!    a folder with a version's name is always whole;
//! 2. stop Meshloom, replace `current` in one step, point the Meshloom service at the new
//!    host program, start, wait for an answer from the new version;
//! 3. only then point the updater services and the uninstaller at the new programs, and
//!    delete older versions, never one a service still points at.
//!
//! The updater is thus always a version that is known to have worked, even after an update
//! that failed. There is no rollback. A first installation has no such version to protect:
//! its uninstaller is listed before anything starts, so that it can be removed if it fails.
//!
//! [`Machine`] is the part that talks to Windows. The tests replace it and cut the power at
//! every step.

use std::fs::{self, File};
use std::io::{self, ErrorKind, Write};
use std::path::{Path, PathBuf};
use std::time::{Duration, Instant};

use meshloom_update_core::archive::{Archive, Limits, check_space};
use meshloom_update_core::fetch::Fetcher;
use meshloom_update_core::run::{Backend, Progress, unix_now};
use meshloom_update_core::sources::Sources;
use meshloom_update_core::trust::release_keyring;
use meshloom_update_core::{Channel, Context, Error, Result, Version};

use crate::layout::{Layout, asset_name, check_version_dir};

pub const MAX_ZIP: u64 = 500 * 1024 * 1024;
/// Free space to leave for the database and the system.
const MARGIN: u64 = 200 * 1024 * 1024;
const DOWNLOAD_LIMIT: Duration = Duration::from_secs(45 * 60);
/// A large database can take minutes to migrate at the first start of a version.
const START_LIMIT: Duration = Duration::from_secs(10 * 60);
/// An antivirus can hold the files it has just seen for some seconds.
const BUSY_TRIES: u32 = 30;
/// A version that stops this many times while it starts will not start.
const MAX_STOPS: u32 = 3;

pub trait Machine {
    /// Creates a folder only administrators can write to.
    fn create_protected_dir(&self, path: &Path) -> Result<()>;
    fn free_space(&self, path: &Path) -> Result<u64>;
    /// Returns once everything written to the disk of `path` is on it.
    fn flush(&self, path: &Path) -> Result<()>;

    /// Returns once the Meshloom service is stopped, or when there is none.
    fn stop_app(&self) -> Result<()>;
    fn start_app(&self) -> Result<()>;
    fn app_is_stopped(&self) -> bool;
    /// `version` answers on `port`.
    fn app_answers(&self, port: u16, version: &Version) -> bool;

    /// Creates or updates the Meshloom service, to run the host program of `version`.
    fn point_app(&self, version: &Version) -> Result<()>;
    /// The same for the updater services, the uninstaller and the shortcut.
    fn point_tools(&self, version: &Version) -> Result<()>;
    /// Puts Meshloom, with its uninstaller, in the list of installed programs.
    fn point_uninstaller(&self, version: &Version) -> Result<()>;
    /// Programs the services run, and this one.
    fn programs_in_use(&self) -> Result<Vec<PathBuf>>;

    fn pause(&self, time: Duration);
    fn now(&self) -> Instant;
}

pub struct Engine<'a> {
    pub layout: &'a Layout,
    pub machine: &'a dyn Machine,
    pub log: &'a dyn Fn(&str),
}

impl Engine<'_> {
    /// Removes what a run cut short left behind.
    pub fn clean_leftovers(&self) -> Result<()> {
        let work = self.layout.work();
        for entry in fs::read_dir(&work).context("could not read the work folder")? {
            self.remove(&entry.context("could not read the work folder")?.path())?;
        }
        for (name, path) in self.version_dirs()? {
            if name.starts_with(".new-") {
                self.remove(&path)?;
            }
        }
        Ok(())
    }

    /// A file in the work folder, which only administrators can write to: what was checked
    /// there stays what it was.
    pub fn work_file(&self, name: &str) -> Result<(PathBuf, File)> {
        let path = self.layout.work().join(name);
        let file =
            File::create_new(&path).context(format_args!("could not create {}", path.display()))?;
        Ok((path, file))
    }

    pub fn check_space(&self, needed: u64) -> Result<()> {
        let free = self.machine.free_space(&self.layout.program)?;
        check_space(free, needed + MARGIN)
    }

    /// Unpacks a verified zip as `versions\<version>`.
    pub fn unpack(&self, zip: &Path, version: &Version, progress: Progress) -> Result<()> {
        let file = File::open(zip).context("could not open the download")?;
        let archive = Archive::open(file, Limits::default())?;
        let total = archive.unpacked_size();
        self.check_space(total)?;

        let target = self.layout.version(version);
        if self.layout.current()? == Some(*version) {
            return Err(Error::other(format!("{version} is already in place")));
        }
        // Left by a run cut short before the switch: never started.
        self.remove(&target)?;
        let fresh = self.layout.versions().join(format!(".new-{version}"));
        self.remove(&fresh)?;
        self.machine.create_protected_dir(&fresh)?;
        archive.unpack(&fresh, &mut |done| progress(percent(done, total)))?;
        check_version_dir(&fresh, version)?;
        self.machine.flush(&fresh)?;
        self.patiently(|| fs::rename(&fresh, &target))
            .context(format_args!("could not create {}", target.display()))?;
        self.machine.flush(&target)?;
        self.remove(zip)
    }

    /// Runs `version` instead of the current one, and returns once it answers.
    pub fn switch(&self, version: &Version) -> Result<()> {
        check_version_dir(&self.layout.version(version), version)?;
        let port = self.layout.settings()?.port;
        if self.layout.current()?.is_none() {
            self.machine.point_uninstaller(version)?;
        }
        let stopped = self
            .machine
            .stop_app()
            .and_then(|()| self.layout.set_current(version));
        if let Err(error) = stopped {
            // Nothing has changed: the current version goes on.
            if let Err(e) = self.machine.start_app() {
                (self.log)(&format!("could not start Meshloom again: {e}"));
            }
            return Err(error);
        }
        if let Err(e) = self.machine.flush(&self.layout.program) {
            (self.log)(&e.message);
        }
        // Started even when the service could not be changed: the old host runs the new
        // version too, and Meshloom must not stay stopped.
        let pointed = self.machine.point_app(version);
        let started = self.machine.start_app();
        pointed.and(started)?;
        self.wait_for(version, port)
    }

    fn wait_for(&self, version: &Version, port: u16) -> Result<()> {
        // By the clock: asking takes time too, and the program that answers is not trusted.
        let start = self.machine.now();
        let mut stops = 0;
        let mut was_stopped = false;
        while self.machine.now().duration_since(start) < START_LIMIT {
            if self.machine.app_answers(port, version) {
                return Ok(());
            }
            let stopped = self.machine.app_is_stopped();
            if stopped && !was_stopped {
                stops += 1;
                if stops >= MAX_STOPS {
                    return Err(Error::other(format!(
                        "Meshloom {version} stops as soon as it starts; see {}",
                        self.layout.logs().display()
                    )));
                }
            }
            was_stopped = stopped;
            self.machine.pause(Duration::from_secs(1));
        }
        Err(Error::other(format!(
            "Meshloom {version} does not answer on port {port}; see {}",
            self.layout.logs().display()
        )))
    }

    /// After `version` has answered: everything else follows it, and old versions go,
    /// except `previous`.
    pub fn finish(&self, version: &Version, previous: Option<&Version>) -> Result<()> {
        self.machine.point_tools(version)?;
        let in_use = self.machine.programs_in_use()?;
        let keep = [Some(version), previous].map(|v| v.map(ToString::to_string));
        for (name, path) in self.version_dirs()? {
            let is_version = name.parse::<Version>().is_ok();
            if is_version
                && !keep.contains(&Some(name))
                && !in_use.iter().any(|program| program.starts_with(&path))
                && let Err(e) = self.remove(&path)
            {
                // The update is done; the next one tries again.
                (self.log)(&e.message);
            }
        }
        Ok(())
    }

    /// Removes a file or a folder; links are removed, not followed.
    fn remove(&self, path: &Path) -> Result<()> {
        self.patiently(|| {
            let gone = match fs::symlink_metadata(path) {
                Ok(meta) if meta.is_dir() => fs::remove_dir_all(path),
                Ok(_) => fs::remove_file(path),
                Err(e) => Err(e),
            };
            match gone {
                Err(e) if e.kind() == ErrorKind::NotFound => Ok(()),
                other => other,
            }
        })
        .context(format_args!("could not remove {}", path.display()))
    }

    /// Tries again while another program holds the files.
    fn patiently(&self, act: impl Fn() -> io::Result<()>) -> io::Result<()> {
        let mut tries = 1;
        loop {
            match act() {
                Err(_) if tries < BUSY_TRIES => {
                    tries += 1;
                    self.machine.pause(Duration::from_secs(1));
                }
                other => return other,
            }
        }
    }

    fn version_dirs(&self) -> Result<Vec<(String, PathBuf)>> {
        let what = "could not read the versions folder";
        fs::read_dir(self.layout.versions())
            .context(what)?
            .map(|entry| {
                let entry = entry.context(what)?;
                Ok((
                    entry.file_name().to_string_lossy().into_owned(),
                    entry.path(),
                ))
            })
            .collect()
    }
}

pub fn percent(done: u64, total: u64) -> u8 {
    (done.min(total) * 100)
        .checked_div(total)
        .map_or(0, |p| u8::try_from(p).unwrap_or(100))
}

/// The update service's platform.
pub struct WindowsBackend<'a> {
    engine: Engine<'a>,
    fetcher: &'a Fetcher,
    previous: Option<Version>,
    zip: PathBuf,
}

impl<'a> WindowsBackend<'a> {
    pub fn new(engine: Engine<'a>, fetcher: &'a Fetcher) -> Self {
        Self {
            engine,
            fetcher,
            previous: None,
            zip: PathBuf::new(),
        }
    }
}

impl Backend for WindowsBackend<'_> {
    fn installed(&self) -> Result<Option<Version>> {
        self.engine.layout.current()
    }

    fn offered(&mut self, channel: Channel) -> Result<Version> {
        offered(self.engine.layout, self.fetcher, channel)
    }

    fn fetch(&mut self, target: &Version, progress: Progress) -> Result<()> {
        self.previous = self.engine.layout.current()?;
        self.zip = download(&self.engine, self.fetcher, target, progress)?;
        Ok(())
    }

    fn install(&mut self, target: &Version, progress: Progress) -> Result<()> {
        self.engine.unpack(&self.zip, target, progress)
    }

    fn restart(&mut self, target: &Version) -> Result<()> {
        self.engine.switch(target)
    }

    fn finish(&mut self, target: &Version) -> Result<()> {
        self.engine.finish(target, self.previous.as_ref())
    }
}

/// What `channel` offers, checked with the release key this host knows.
pub fn offered(layout: &Layout, fetcher: &Fetcher, channel: Channel) -> Result<Version> {
    let now = unix_now();
    let keyring = release_keyring(layout.shipped_keyring().as_deref(), now)?;
    Sources {
        fetcher,
        keyring: &keyring,
        now,
    }
    .offered(channel)
}

/// Downloads the zip of `version` into the work folder and checks it.
pub fn download(
    engine: &Engine,
    fetcher: &Fetcher,
    version: &Version,
    progress: Progress,
) -> Result<PathBuf> {
    engine.clean_leftovers()?;
    // The size is not known yet; unpacking checks again with the real one.
    engine.check_space(MAX_ZIP)?;
    let now = unix_now();
    let keyring = release_keyring(engine.layout.shipped_keyring().as_deref(), now)?;
    let sources = Sources {
        fetcher,
        keyring: &keyring,
        now,
    };
    let name = asset_name(version);
    let expected = sources.sums(version)?.hash_of(&name)?;
    let (path, mut file) = engine.work_file(&name)?;
    let url = sources.asset_url(version, &name);
    let hash = fetcher.copy(
        &url,
        MAX_ZIP,
        DOWNLOAD_LIMIT,
        &mut file,
        &mut |done, total| progress(total.map_or(0, |total| percent(done, total))),
    )?;
    file.flush().context("could not write the download")?;
    if hash != expected {
        return Err(Error::signature(format!(
            "{name} does not match the signed file list"
        )));
    }
    Ok(path)
}

#[cfg(test)]
mod tests {
    use std::cell::{Cell, RefCell};

    use meshloom_update_core::testing::TempDir;
    use zip::ZipWriter;
    use zip::write::SimpleFileOptions;

    use super::*;
    use crate::layout::tests::{layout, version_files};

    /// A computer in memory. It loses power (every call fails) after `calls_left` calls.
    struct Fake {
        layout: Layout,
        calls_left: Cell<usize>,
        calls: RefCell<Vec<String>>,
        running: Cell<Option<Version>>,
        app_points_at: Cell<Option<Version>>,
        tools_point_at: Cell<Option<Version>>,
        listed: Cell<Option<Version>>,
        now: Cell<Instant>,
        /// How long the server keeps the one who asks.
        slowness: Duration,
        /// This version stops as soon as it starts.
        broken: Option<Version>,
        /// Meshloom cannot be stopped.
        stuck: bool,
        /// Its service cannot be changed.
        frozen: bool,
    }

    impl Fake {
        fn new(layout: &Layout) -> Self {
            Self {
                layout: layout.clone(),
                calls_left: Cell::new(usize::MAX),
                calls: RefCell::default(),
                running: Cell::new(None),
                app_points_at: Cell::new(None),
                tools_point_at: Cell::new(None),
                listed: Cell::new(None),
                now: Cell::new(Instant::now()),
                slowness: Duration::ZERO,
                broken: None,
                stuck: false,
                frozen: false,
            }
        }

        fn call(&self, name: &str) -> Result<()> {
            let left = self.calls_left.get();
            if left == 0 {
                return Err(Error::other("power cut"));
            }
            self.calls_left.set(left - 1);
            self.calls.borrow_mut().push(name.to_owned());
            Ok(())
        }
    }

    impl Machine for Fake {
        fn create_protected_dir(&self, path: &Path) -> Result<()> {
            self.call("create")?;
            fs::create_dir(path).context("create")
        }
        fn free_space(&self, _: &Path) -> Result<u64> {
            Ok(u64::MAX)
        }
        fn flush(&self, _: &Path) -> Result<()> {
            self.call("flush")
        }
        fn stop_app(&self) -> Result<()> {
            self.call("stop")?;
            if self.stuck {
                return Err(Error::other("stuck"));
            }
            self.running.set(None);
            Ok(())
        }
        fn start_app(&self) -> Result<()> {
            self.call("start")?;
            self.running.set(self.layout.current()?);
            Ok(())
        }
        fn app_is_stopped(&self) -> bool {
            // The service manager starts it again in between.
            self.broken.is_some()
                && self.broken == self.running.get()
                && self.calls.borrow().len().is_multiple_of(2)
        }
        fn app_answers(&self, _: u16, version: &Version) -> bool {
            self.now.set(self.now.get() + self.slowness);
            self.running.get() == Some(*version) && self.broken != Some(*version)
        }
        fn point_app(&self, version: &Version) -> Result<()> {
            self.call("point app")?;
            if self.frozen {
                return Err(Error::other("frozen"));
            }
            self.app_points_at.set(Some(*version));
            Ok(())
        }
        fn point_tools(&self, version: &Version) -> Result<()> {
            self.call("point tools")?;
            self.tools_point_at.set(Some(*version));
            self.listed.set(Some(*version));
            Ok(())
        }
        fn point_uninstaller(&self, version: &Version) -> Result<()> {
            self.call("list")?;
            self.listed.set(Some(*version));
            Ok(())
        }
        fn programs_in_use(&self) -> Result<Vec<PathBuf>> {
            let exe = |v: Cell<Option<Version>>| {
                v.get().map(|v| self.layout.exe(&v, "meshloom-updater.exe"))
            };
            Ok([self.app_points_at.clone(), self.tools_point_at.clone()]
                .into_iter()
                .filter_map(exe)
                .collect())
        }
        fn pause(&self, time: Duration) {
            self.now.set(self.now.get() + time);
            self.calls.borrow_mut().push("pause".into());
        }
        fn now(&self) -> Instant {
            self.now.get()
        }
    }

    fn v(text: &str) -> Version {
        text.parse().unwrap()
    }

    fn make_zip(path: &Path, version: &str) {
        let mut zip = ZipWriter::new(File::create(path).unwrap());
        for (name, body) in version_files(version) {
            zip.start_file(name, SimpleFileOptions::default()).unwrap();
            zip.write_all(body.as_bytes()).unwrap();
        }
        zip.finish().unwrap();
    }

    /// The whole update, as the updater runs it.
    fn update(machine: &Fake, to: &str) -> Result<()> {
        let layout = &machine.layout;
        let engine = Engine {
            layout,
            machine,
            log: &|_| {},
        };
        let previous = layout.current()?;
        engine.clean_leftovers()?;
        let zip = layout.work().join("x.zip");
        make_zip(&zip, to);
        engine.unpack(&zip, &v(to), &mut |_| {})?;
        engine.switch(&v(to))?;
        engine.finish(&v(to), previous.as_ref())
    }

    fn folders(layout: &Layout) -> Vec<String> {
        let mut names: Vec<_> = fs::read_dir(layout.versions())
            .unwrap()
            .map(|e| e.unwrap().file_name().into_string().unwrap())
            .collect();
        names.sort();
        names
    }

    #[test]
    fn keeps_the_previous_version_until_the_next_success() {
        let dir = TempDir::new();
        let fake = Fake::new(&layout(&dir));
        update(&fake, "5.1.0").unwrap();
        assert_eq!(folders(&fake.layout), ["5.1.0"]);
        update(&fake, "5.2.0").unwrap();
        assert_eq!(folders(&fake.layout), ["5.1.0", "5.2.0"]);
        update(&fake, "5.3.0").unwrap();
        assert_eq!(folders(&fake.layout), ["5.2.0", "5.3.0"]);
        assert_eq!(fake.tools_point_at.get(), Some(v("5.3.0")));
        assert_eq!(fake.running.get(), Some(v("5.3.0")));
    }

    #[test]
    fn the_tools_move_last_and_only_after_an_answer() {
        let dir = TempDir::new();
        let fake = Fake::new(&layout(&dir));
        update(&fake, "5.1.0").unwrap();
        assert_eq!(
            *fake.calls.borrow(),
            [
                "create",
                "flush",
                "flush",
                "list",
                "stop",
                "flush",
                "point app",
                "start",
                "point tools"
            ]
        );
    }

    #[test]
    fn a_version_that_does_not_start_leaves_the_old_updater_able_to_fix_it() {
        let dir = TempDir::new();
        let mut fake = Fake::new(&layout(&dir));
        update(&fake, "5.1.0").unwrap();
        fake.broken = Some(v("5.2.0"));
        let error = update(&fake, "5.2.0").unwrap_err();
        assert!(error.message.contains("stops as soon as it starts"));
        // No rollback, and the 5.1.0 updater is still there.
        assert_eq!(fake.layout.current().unwrap(), Some(v("5.2.0")));
        assert_eq!(fake.tools_point_at.get(), Some(v("5.1.0")));
        assert_eq!(folders(&fake.layout), ["5.1.0", "5.2.0"]);
        update(&fake, "5.2.1").unwrap();
        assert_eq!(folders(&fake.layout), ["5.2.0", "5.2.1"]);
    }

    #[test]
    fn a_first_installation_that_does_not_start_can_be_removed() {
        let dir = TempDir::new();
        let mut fake = Fake::new(&layout(&dir));
        fake.broken = Some(v("5.1.0"));
        assert!(update(&fake, "5.1.0").is_err());
        assert_eq!(fake.listed.get(), Some(v("5.1.0")));
        // Later, the uninstaller that worked stays until the new version has answered.
        fake.broken = Some(v("5.1.1"));
        assert!(update(&fake, "5.1.1").is_err());
        assert_eq!(fake.listed.get(), Some(v("5.1.0")));
        update(&fake, "5.2.0").unwrap();
        assert_eq!(fake.listed.get(), Some(v("5.2.0")));
    }

    #[test]
    fn a_first_installation_cut_at_any_step_can_be_removed() {
        for cut in 0.. {
            let dir = TempDir::new();
            let fake = Fake::new(&layout(&dir));
            fake.calls_left.set(cut);
            let done = update(&fake, "5.1.0").is_ok();
            let installed = fake.layout.current().unwrap().or(fake.app_points_at.get());
            assert!(
                installed.is_none() || fake.listed.get().is_some(),
                "cut {cut}"
            );
            if done {
                return;
            }
        }
    }

    #[test]
    fn a_server_that_answers_slowly_does_not_make_the_wait_longer() {
        let dir = TempDir::new();
        let mut fake = Fake::new(&layout(&dir));
        fake.slowness = Duration::from_secs(5);
        let engine = Engine {
            layout: &fake.layout,
            machine: &fake,
            log: &|_| {},
        };
        let start = fake.now();
        engine.wait_for(&v("5.1.0"), 8000).unwrap_err();
        assert!(fake.now() - start < START_LIMIT + Duration::from_secs(10));
    }

    #[test]
    fn a_version_that_never_answers_is_a_failure_after_ten_minutes() {
        let dir = TempDir::new();
        let fake = Fake::new(&layout(&dir));
        fs::create_dir_all(fake.layout.version(&v("5.1.0"))).unwrap();
        let engine = Engine {
            layout: &fake.layout,
            machine: &fake,
            log: &|_| {},
        };
        let error = engine.wait_for(&v("5.1.0"), 8000).unwrap_err();
        assert!(error.message.contains("does not answer on port 8000"));
        assert_eq!(fake.calls.borrow().len(), 600);
    }

    #[test]
    fn when_meshloom_cannot_be_stopped_nothing_changes() {
        let dir = TempDir::new();
        let mut fake = Fake::new(&layout(&dir));
        update(&fake, "5.1.0").unwrap();
        fake.stuck = true;
        assert_eq!(update(&fake, "5.2.0").unwrap_err().message, "stuck");
        assert_eq!(fake.layout.current().unwrap(), Some(v("5.1.0")));
        assert_eq!(fake.app_points_at.get(), Some(v("5.1.0")));
        assert_eq!(fake.running.get(), Some(v("5.1.0")));
    }

    #[test]
    fn when_the_service_cannot_be_changed_meshloom_still_runs() {
        let dir = TempDir::new();
        let mut fake = Fake::new(&layout(&dir));
        update(&fake, "5.1.0").unwrap();
        fake.frozen = true;
        assert_eq!(update(&fake, "5.2.0").unwrap_err().message, "frozen");
        assert_eq!(fake.running.get(), Some(v("5.2.0")));
        assert_eq!(fake.app_points_at.get(), Some(v("5.1.0")));
    }

    #[test]
    fn a_power_cut_at_any_step_leaves_a_whole_version_and_a_working_updater() {
        for cut in 0.. {
            let dir = TempDir::new();
            let fake = Fake::new(&layout(&dir));
            update(&fake, "5.1.0").unwrap();
            fake.calls_left.set(cut);
            let done = update(&fake, "5.2.0").is_ok();

            // Power is back: the service manager starts what `current` names.
            fake.calls_left.set(usize::MAX);
            let current = fake.layout.current().unwrap().unwrap();
            check_version_dir(&fake.layout.version(&current), &current).unwrap();
            for pointed in [fake.app_points_at.get(), fake.tools_point_at.get()] {
                let pointed = pointed.unwrap();
                check_version_dir(&fake.layout.version(&pointed), &pointed).unwrap();
            }
            fake.start_app().unwrap();
            assert!(fake.app_answers(8000, &current), "cut {cut}");

            // And the next update goes through, from whichever version is there.
            update(&fake, "5.3.0").unwrap();
            assert_eq!(fake.layout.current().unwrap(), Some(v("5.3.0")));
            assert!(!folders(&fake.layout).iter().any(|n| n.starts_with('.')));
            if done {
                assert!(cut >= 8, "every step was cut");
                return;
            }
        }
    }

    #[test]
    fn a_package_of_another_version_is_refused_before_the_switch() {
        let dir = TempDir::new();
        let fake = Fake::new(&layout(&dir));
        let zip = fake.layout.work().join("x.zip");
        make_zip(&zip, "5.1.0");
        let engine = Engine {
            layout: &fake.layout,
            machine: &fake,
            log: &|_| {},
        };
        assert!(engine.unpack(&zip, &v("5.2.0"), &mut |_| {}).is_err());
        assert_eq!(folders(&fake.layout), [".new-5.2.0"]);
        engine.clean_leftovers().unwrap();
        assert!(folders(&fake.layout).is_empty());
        assert_eq!(fs::read_dir(fake.layout.work()).unwrap().count(), 0);
    }

    #[test]
    fn files_held_by_another_program_are_waited_for() {
        let dir = TempDir::new();
        let fake = Fake::new(&layout(&dir));
        let engine = Engine {
            layout: &fake.layout,
            machine: &fake,
            log: &|_| {},
        };
        let tries = Cell::new(0);
        let held = |free_after: u32| {
            tries.set(0);
            engine.patiently(|| {
                tries.set(tries.get() + 1);
                if tries.get() > free_after {
                    Ok(())
                } else {
                    Err(ErrorKind::PermissionDenied.into())
                }
            })
        };
        held(3).unwrap();
        assert_eq!(tries.get(), 4);
        assert!(held(u32::MAX).is_err());
        assert_eq!(tries.get(), BUSY_TRIES);
    }

    #[test]
    fn percents_are_bounded() {
        assert_eq!(percent(0, 0), 0);
        assert_eq!(percent(1, 3), 33);
        assert_eq!(percent(9, 3), 100);
    }
}
