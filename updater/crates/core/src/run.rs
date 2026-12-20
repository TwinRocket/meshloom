//! One update, or one channel switch, whatever the platform.
//!
//! A platform is a [`Backend`]: it knows how to ask its signed source for a version, fetch
//! it, put it in place and start it. What must be the same everywhere is here: the lock,
//! the cooldown, the refusal of anything not higher than the installed version, and what
//! the app reads in `status.json` and `channel.json`.
//!
//! There is no rollback. A step that fails says so and leaves the host as it is.

use std::panic::{AssertUnwindSafe, catch_unwind};
use std::time::{Duration, SystemTime, UNIX_EPOCH};

use crate::channel::{Channel, Unsupported};
use crate::error::{Error, Kind, Result};
use crate::store::{ChannelReport, Phase, State, Status, Store};
use crate::version::Version;

/// Percent of the current phase, for the app's progress bar.
pub type Progress<'a> = &'a mut dyn FnMut(u8);

/// What a platform does. The steps run in this order, each at most once.
///
/// - Windows: `fetch` downloads, `install` unpacks beside the running version, `restart`
///   switches versions and waits for the new one to answer.
/// - Packages (later): `offered` refreshes the package lists and reads the candidate, `fetch`
///   and `install` are the package manager's download and upgrade.
/// - Compose (later): `fetch` pulls the image pinned by its signed digest, `install`
///   writes the pin, `restart` recreates the container.
pub trait Backend {
    /// The version in place, `None` when there is none.
    fn installed(&self) -> Result<Option<Version>>;

    /// Why this host has no channel to choose, if so.
    fn unsupported(&self) -> Option<Unsupported> {
        None
    }

    /// The version the signed source offers on `channel`.
    fn offered(&mut self, channel: Channel) -> Result<Version>;

    /// Gets `target` and checks it. The running version is not touched.
    fn fetch(&mut self, target: &Version, progress: Progress) -> Result<()>;

    fn install(&mut self, target: &Version, progress: Progress) -> Result<()>;

    /// Returns once `target` runs and answers.
    fn restart(&mut self, target: &Version) -> Result<()>;

    /// The end of a `restart` cut half-way: `target` took the place of `previous` and has
    /// been started by the system. Returns once it answers.
    fn confirm(&mut self, target: &Version, previous: Option<&Version>) -> Result<()>;

    /// After a success. Its failure is logged, never reported as a failed update.
    fn finish(&mut self, target: &Version) -> Result<()>;
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum Outcome {
    Succeeded(Version),
    Failed(Error),
    /// Refused: the last update started less than two minutes ago.
    Cooldown,
    /// Another run holds the lock and owns `status.json`.
    Busy,
}

/// What a run needs besides the platform.
pub struct Env<'a> {
    pub store: &'a Store,
    pub now: &'a dyn Fn() -> u64,
    pub log: &'a dyn Fn(&str),
}

/// Seconds since 1970, by this computer's clock.
pub fn unix_now() -> u64 {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map_or(0, |d| d.as_secs())
}

/// Updates to what the recorded channel offers.
pub fn run_update(env: &Env, backend: &mut dyn Backend) -> Outcome {
    let _lock = match env.store.lock(Duration::from_secs(5)) {
        Ok(lock) => lock,
        Err(e) => {
            (env.log)(&format!("not started: {e}"));
            return if e.kind == Kind::Busy {
                Outcome::Busy
            } else {
                Outcome::Failed(e)
            };
        }
    };
    let started = (env.now)();
    let mut run = Run {
        env,
        started,
        installed: None,
        phase: Phase::Preparing,
    };
    let outcome = if let Some(left) = env.store.cooldown(started) {
        run.installed = backend.installed().ok().flatten();
        let status = run
            .status(State::Cooldown)
            .error(&format!("update requested too soon; try again in {left} s"));
        run.publish(&status);
        Outcome::Cooldown
    } else {
        // A bug must not leave "applying" behind: the app would wait twenty minutes.
        let result = catch_unwind(AssertUnwindSafe(|| run.update(backend)))
            .unwrap_or_else(|_| Err(Error::other("the updater stopped on an internal error")));
        match result {
            Ok(version) => {
                run.installed = Some(version);
                run.phase = Phase::Done;
                run.publish(&run.status(State::Succeeded).percent(100));
                (env.log)(&format!("updated to {version}"));
                Outcome::Succeeded(version)
            }
            Err(error) => {
                run.installed = backend.installed().ok().flatten();
                run.publish(&run.status(State::Failed).failure(&error));
                (env.log)(&format!("failed: {error}"));
                Outcome::Failed(error)
            }
        }
    };
    publish_channel(env, backend, None, started);
    outcome
}

/// Says how an update ended when the run itself could not: a power cut, most of the time.
/// Does nothing while an update runs, or when the last one has said how it ended.
pub fn settle(env: &Env, backend: &mut dyn Backend) {
    let Ok(_lock) = env.store.lock(Duration::ZERO) else {
        return;
    };
    let Some(cut) = env.store.unfinished() else {
        return;
    };
    let installed = backend.installed().ok().flatten();
    let mut run = Run {
        env,
        started: cut.started_at,
        installed,
        phase: cut.phase,
    };
    let result = match installed {
        // Cut after the switch: the new version is there and only its answer is missing.
        Some(version) if cut.version.is_some_and(|old| old != version) => {
            (env.log)(&format!("the update to {version} was cut; checking it"));
            run.enter(Phase::Restarting);
            backend
                .confirm(&version, cut.version.as_ref())
                .map(|()| version)
        }
        _ => Err(Error::other(
            "the update was interrupted before it changed anything",
        )),
    };
    match result {
        Ok(version) => {
            if let Err(e) = backend.finish(&version) {
                (env.log)(&format!("after the update: {e}"));
            }
            run.phase = Phase::Done;
            run.publish(&run.status(State::Succeeded).percent(100));
            (env.log)(&format!("updated to {version}"));
        }
        Err(error) => {
            run.publish(&run.status(State::Failed).failure(&error));
            (env.log)(&format!("failed: {error}"));
        }
    }
}

/// Records which channel this host follows. Installs nothing.
pub fn run_channel(env: &Env, backend: &dyn Backend, channel: Channel) -> Result<()> {
    let started = (env.now)();
    let switch = || {
        let _lock = env.store.lock(Duration::from_secs(10))?;
        if backend.unsupported().is_some() {
            return Err(Error::other("this installation has no channel to choose"));
        }
        env.store.set_channel(channel)
    };
    let result = switch();
    let error = result.as_ref().err().map(|e| e.message.clone());
    match &error {
        None => (env.log)(&format!("following the {channel} channel")),
        Some(e) => (env.log)(&format!("channel not changed: {e}")),
    }
    publish_channel(env, backend, error, started);
    result
}

/// Writes `channel.json`. With no `error` of its own, it keeps the one of a switch refused
/// since `started`, so that the end of an update does not hide that refusal.
pub fn publish_channel(env: &Env, backend: &dyn Backend, error: Option<String>, started: u64) {
    let reason = backend.unsupported();
    let now = (env.now)();
    let (error, updated_at) = match error {
        Some(error) => (Some(crate::store::one_line(&error)), now),
        None => match env.store.channel_error_since(started) {
            Some((error, at)) => (Some(error), at),
            None => (None, now),
        },
    };
    let report = ChannelReport {
        schema: 1,
        channel: reason.is_none().then(|| env.store.channel()),
        supported: reason.is_none(),
        reason,
        error,
        updated_at,
    };
    if let Err(e) = env.store.write_channel(&report) {
        (env.log)(&e.message);
    }
}

struct Run<'a> {
    env: &'a Env<'a>,
    started: u64,
    installed: Option<Version>,
    phase: Phase,
}

impl Run<'_> {
    fn update(&mut self, backend: &mut dyn Backend) -> Result<Version> {
        self.env.store.stamp_start(self.started)?;
        let installed = backend
            .installed()?
            .ok_or_else(|| Error::other("no installed version; run the installer again"))?;
        self.installed = Some(installed);
        self.enter(Phase::Preparing);
        let channel = self.env.store.channel();
        let target = backend.offered(channel)?;
        (self.env.log)(&format!(
            "installed {installed}, the {channel} channel offers {target}"
        ));
        check_higher(&installed, &target)?;
        self.enter(Phase::Downloading);
        backend.fetch(&target, &mut self.reporter())?;
        self.enter(Phase::Installing);
        backend.install(&target, &mut self.reporter())?;
        self.enter(Phase::Restarting);
        backend.restart(&target)?;
        if let Err(e) = backend.finish(&target) {
            (self.env.log)(&format!("after the update: {e}"));
        }
        Ok(target)
    }

    fn enter(&mut self, phase: Phase) {
        self.phase = phase;
        self.publish(&self.status(State::Applying));
    }

    /// Publishes a percentage when it changes.
    fn reporter(&self) -> impl FnMut(u8) {
        let mut last = None;
        move |percent| {
            if last != Some(percent) {
                last = Some(percent);
                self.publish(&self.status(State::Applying).percent(percent));
            }
        }
    }

    fn status(&self, state: State) -> Status {
        let now = (self.env.now)();
        Status::new(
            state,
            self.phase,
            self.started,
            now,
            self.installed.as_ref(),
        )
    }

    /// A status that cannot be written must not stop an update.
    fn publish(&self, status: &Status) {
        if let Err(e) = self.env.store.write_status(status) {
            (self.env.log)(&e.message);
        }
    }
}

/// Never a downgrade, never the same version again.
pub fn check_higher(installed: &Version, target: &Version) -> Result<()> {
    if target > installed {
        Ok(())
    } else {
        Err(Error::new(
            Kind::NotNewer,
            format!(
                "no newer Meshloom than the installed {installed} (the source offers {target})"
            ),
        ))
    }
}

#[cfg(test)]
mod tests {
    use std::cell::{Cell, RefCell};

    use serde_json::Value;

    use super::*;
    use crate::testing::TempDir;

    /// Records the steps, and fails or panics at the one named.
    struct Fake {
        installed: &'static str,
        offered: &'static str,
        stop_at: &'static str,
        panic: bool,
        steps: Vec<&'static str>,
    }

    impl Fake {
        fn new(installed: &'static str, offered: &'static str) -> Self {
            Self {
                installed,
                offered,
                stop_at: "",
                panic: false,
                steps: Vec::new(),
            }
        }

        fn step(&mut self, name: &'static str) -> Result<()> {
            self.steps.push(name);
            if self.stop_at != name {
                return Ok(());
            }
            assert!(!self.panic, "bug");
            Err(Error::other(format!("{name} broke")))
        }
    }

    impl Backend for Fake {
        fn installed(&self) -> Result<Option<Version>> {
            self.installed.parse().map(Some)
        }
        fn offered(&mut self, _: Channel) -> Result<Version> {
            self.step("offered")?;
            self.offered.parse()
        }
        fn fetch(&mut self, _: &Version, progress: Progress) -> Result<()> {
            progress(50);
            self.step("fetch")
        }
        fn install(&mut self, _: &Version, _: Progress) -> Result<()> {
            self.step("install")
        }
        fn restart(&mut self, _: &Version) -> Result<()> {
            self.step("restart")
        }
        fn confirm(&mut self, target: &Version, previous: Option<&Version>) -> Result<()> {
            assert_eq!(target.to_string(), self.installed);
            assert_eq!(previous, Some(&"5.1.0".parse().unwrap()));
            self.step("confirm")
        }
        fn finish(&mut self, _: &Version) -> Result<()> {
            self.step("finish")
        }
    }

    struct Bench {
        dir: TempDir,
        store: Store,
        clock: Cell<u64>,
        log: RefCell<Vec<String>>,
    }

    impl Bench {
        fn new() -> Self {
            let dir = TempDir::new();
            Self {
                store: Store::new(dir.path(), dir.path()),
                dir,
                clock: Cell::new(1_000),
                log: RefCell::default(),
            }
        }

        fn with<T>(&self, run: impl FnOnce(&Env) -> T) -> T {
            run(&Env {
                store: &self.store,
                now: &|| self.clock.get(),
                log: &|line| self.log.borrow_mut().push(line.to_owned()),
            })
        }

        fn update(&self, fake: &mut Fake) -> Outcome {
            self.with(|env| run_update(env, fake))
        }

        fn read(&self, name: &str) -> Value {
            let text = std::fs::read(self.dir.path().join(name)).unwrap();
            serde_json::from_slice(&text).unwrap()
        }
    }

    #[test]
    fn a_higher_version_goes_through_every_step() {
        let bench = Bench::new();
        let mut fake = Fake::new("5.1.0", "5.2.0");
        let outcome = bench.update(&mut fake);
        assert_eq!(outcome, Outcome::Succeeded("5.2.0".parse().unwrap()));
        assert_eq!(
            fake.steps,
            ["offered", "fetch", "install", "restart", "finish"]
        );
        let status = bench.read("status.json");
        assert_eq!(status["state"], "succeeded");
        assert_eq!(status["phase"], "done");
        assert_eq!(status["percent"], 100);
        assert_eq!(status["version"], "5.2.0");
        assert_eq!(status["started_at"], 1_000);
        assert_eq!(bench.read("channel.json")["channel"], "stable");
    }

    #[test]
    fn the_same_or_a_lower_version_is_refused_before_anything_is_fetched() {
        for offered in ["5.1.0", "5.1.0-rc.9", "5.0.9", "4.99.0"] {
            let bench = Bench::new();
            let mut fake = Fake::new("5.1.0", offered);
            let Outcome::Failed(error) = bench.update(&mut fake) else {
                panic!("{offered} was accepted");
            };
            assert_eq!(error.kind, Kind::NotNewer);
            assert_eq!(fake.steps, ["offered"]);
            assert_eq!(bench.read("status.json")["version"], "5.1.0");
        }
    }

    #[test]
    fn a_failed_step_ends_the_run_and_says_why() {
        for (stop_at, phase) in [
            ("offered", "preparing"),
            ("fetch", "downloading"),
            ("install", "installing"),
            ("restart", "restarting"),
        ] {
            let bench = Bench::new();
            let mut fake = Fake::new("5.1.0", "5.2.0");
            fake.stop_at = stop_at;
            assert!(matches!(bench.update(&mut fake), Outcome::Failed(_)));
            assert_eq!(fake.steps.last(), Some(&stop_at));
            let status = bench.read("status.json");
            assert_eq!(status["state"], "failed");
            assert_eq!(status["phase"], phase);
            assert_eq!(status["error"], format!("{stop_at} broke"));
        }
    }

    #[test]
    fn a_failed_clean_up_does_not_fail_the_update() {
        let bench = Bench::new();
        let mut fake = Fake::new("5.1.0", "5.2.0");
        fake.stop_at = "finish";
        assert!(matches!(bench.update(&mut fake), Outcome::Succeeded(_)));
        assert!(bench.log.borrow().iter().any(|l| l.contains("finish")));
    }

    #[test]
    fn a_bug_is_reported_as_a_failure() {
        let bench = Bench::new();
        let mut fake = Fake::new("5.1.0", "5.2.0");
        fake.stop_at = "install";
        fake.panic = true;
        assert!(matches!(bench.update(&mut fake), Outcome::Failed(_)));
        assert_eq!(bench.read("status.json")["state"], "failed");
    }

    #[test]
    fn an_update_that_was_cut_is_settled() {
        let cut_at = |bench: &Bench, phase| {
            let old = "5.1.0".parse().unwrap();
            let status = Status::new(State::Applying, phase, 900, 950, Some(&old));
            bench.store.write_status(&status.percent(40)).unwrap();
        };
        let settle = |bench: &Bench, fake: &mut Fake| {
            bench.with(|env| super::settle(env, fake));
            bench.read("status.json")
        };

        // Before the switch: the old version is still there.
        let bench = Bench::new();
        cut_at(&bench, Phase::Downloading);
        let mut fake = Fake::new("5.1.0", "");
        let status = settle(&bench, &mut fake);
        assert!(fake.steps.is_empty());
        assert_eq!(status["state"], "failed");
        assert_eq!(status["phase"], "downloading");
        assert_eq!(
            status["started_at"], 900,
            "the app matches its request on it"
        );
        assert_eq!(status.get("code"), None);

        // After the switch, when the new version answers.
        cut_at(&bench, Phase::Restarting);
        let mut fake = Fake::new("5.2.0", "");
        let status = settle(&bench, &mut fake);
        assert_eq!(fake.steps, ["confirm", "finish"]);
        assert_eq!(status["state"], "succeeded");
        assert_eq!(status["version"], "5.2.0");

        // And when it does not.
        cut_at(&bench, Phase::Restarting);
        fake.stop_at = "confirm";
        assert_eq!(settle(&bench, &mut fake)["state"], "failed");

        // Nothing to settle: a run that ended, and one that still goes on.
        let mut fake = Fake::new("5.1.0", "");
        assert_eq!(settle(&bench, &mut fake)["state"], "failed");
        cut_at(&bench, Phase::Restarting);
        let held = bench.store.lock(Duration::ZERO).unwrap();
        assert_eq!(settle(&bench, &mut fake)["state"], "applying");
        drop(held);
        assert!(fake.steps.is_empty());
    }

    #[test]
    fn a_second_request_within_two_minutes_only_says_so() {
        let bench = Bench::new();
        bench.update(&mut Fake::new("5.1.0", "5.1.0"));
        bench.clock.set(1_030);
        let mut fake = Fake::new("5.1.0", "5.2.0");
        assert_eq!(bench.update(&mut fake), Outcome::Cooldown);
        assert!(fake.steps.is_empty());
        let status = bench.read("status.json");
        assert_eq!(status["state"], "cooldown");
        assert_eq!(status["started_at"], 1_030);
        assert!(status["error"].as_str().unwrap().contains("90 s"));
        bench.clock.set(1_120);
        assert!(matches!(bench.update(&mut fake), Outcome::Succeeded(_)));
    }

    #[test]
    fn a_switch_during_an_update_is_refused_and_the_refusal_outlives_it() {
        let bench = Bench::new();
        let fake = Fake::new("5.1.0", "5.2.0");
        bench
            .with(|env| run_channel(env, &fake, Channel::Beta))
            .unwrap();
        let report = bench.read("channel.json");
        assert_eq!(report["channel"], "beta");
        assert_eq!(report["error"], Value::Null);

        let held = bench.store.lock(Duration::ZERO).unwrap();
        bench.clock.set(1_010);
        let refused = bench.with(|env| run_channel(env, &fake, Channel::Stable));
        assert_eq!(refused.unwrap_err().kind, Kind::Busy);
        drop(held);
        assert_eq!(bench.store.channel(), Channel::Beta);

        bench.clock.set(1_020);
        bench.with(|env| publish_channel(env, &fake, None, 1_005));
        let report = bench.read("channel.json");
        assert!(report["error"].is_string());
        assert_eq!(report["updated_at"], 1_010);
        bench.with(|env| publish_channel(env, &fake, None, 1_020));
        assert_eq!(bench.read("channel.json")["error"], Value::Null);
    }
}
