//! `apply-update`: upgrades the `meshloom` package, never the system.
//!
//! The version is whatever the signed source offers, and only if it is higher: apt and dnf
//! see to both. The update is refused when that source is not signature-checked. Progress
//! goes to `status.json`, which the app only reads.
//!
//! `apply-update --check-sources` only prints what is wrong with the source.

use std::ffi::OsString;
use std::io::{BufRead, BufReader, Write};
use std::os::fd::AsRawFd;
use std::panic::{AssertUnwindSafe, catch_unwind};
use std::process::Command;
use std::time::Duration;

use meshloom_update_core::run::unix_now;
use meshloom_update_core::store::{Phase, State, Status, Store};

use crate::host::{Host, Stop, catch_signals, refuse};
use crate::source::{self, Manager};

const APT_SECURE: [&str; 6] = [
    "-o",
    "Acquire::AllowInsecureRepositories=false",
    "-o",
    "Acquire::AllowDowngradeToInsecureRepositories=false",
    "-o",
    "APT::Get::AllowUnauthenticated=false",
];
/// A package that asks about a changed configuration file would wait for ever.
const KEEP_CONFIG: [&str; 4] = [
    "-o",
    "Dpkg::Options::=--force-confdef",
    "-o",
    "Dpkg::Options::=--force-confold",
];

pub fn main(args: &[OsString]) -> i32 {
    let host = match Host::new("apply-update") {
        Ok(host) => host,
        Err(stop) => return code(&stop),
    };
    if args.first().is_some_and(|arg| arg == "--check-sources") {
        return check_sources(&host);
    }
    catch_signals();
    let store = match host.require_root().and_then(|()| host.store()) {
        Ok((_, store)) => store,
        Err(stop) => return code(&stop),
    };
    let started_at = unix_now();
    let mut update = Update {
        host: &host,
        store: &store,
        status: Status {
            schema: 1,
            state: State::Applying,
            phase: Phase::Preparing,
            percent: None,
            error: None,
            code: None,
            started_at,
            updated_at: started_at,
            version: None,
        },
        published: None,
    };
    // A bug must not leave "applying" behind: the app would wait twenty minutes.
    let end = catch_unwind(AssertUnwindSafe(|| update.run())).unwrap_or(Err(Stop::Exit(1)));
    let Err(stop) = end else { return 0 };
    let error = match &stop {
        Stop::Refused(why) => why.clone(),
        Stop::Exit(code) => format!("update failed (exit {code})"),
    };
    host.log(&format!("failed: {error}"));
    update.status.state = State::Failed;
    update.status.error = Some(error);
    update.publish();
    code(&stop)
}

fn code(stop: &Stop) -> i32 {
    match stop {
        Stop::Refused(_) => 1,
        Stop::Exit(code) => *code,
    }
}

/// One problem per line, nothing when the source is safe. Any user may ask.
fn check_sources(host: &Host) -> i32 {
    match source::problems(host, Manager::of(host)) {
        Ok(problems) => {
            for problem in problems {
                let _ = writeln!(std::io::stdout(), "{problem}");
            }
            0
        }
        Err(e) => code(&host.broken(&e)),
    }
}

struct Update<'a> {
    host: &'a Host,
    store: &'a Store,
    status: Status,
    published: Option<Status>,
}

impl Update<'_> {
    fn run(&mut self) -> Result<(), Stop> {
        let Some(_lock) = self.host.lock(self.store, 30)? else {
            return refuse("another Meshloom update task is running");
        };
        // The rate limit, as the units have no StartLimit*=: a burst of triggers runs once.
        let now = unix_now();
        if let Some(left) = self.store.cooldown(now) {
            // Its own state: how the previous update ended is not rewritten as a failure.
            let error = format!("update requested too soon; try again in {left} s");
            self.host.log(&error);
            self.status.state = State::Cooldown;
            self.status.error = Some(error);
            self.status.version = self.installed()?;
            self.publish();
            return Ok(());
        }
        self.store
            .stamp_start(now)
            .map_err(|e| self.host.broken(&e))?;
        let before = self.installed()?;
        self.status.version.clone_from(&before);
        self.publish();

        let Some(manager) = Manager::of(self.host) else {
            return refuse("no supported package manager (need apt-get or dnf)");
        };
        self.require_signed_source(manager)?;
        match manager {
            Manager::Apt => self.apt(before.as_deref().unwrap_or_default())?,
            Manager::Dnf => self.dnf()?,
        }

        let after = self.installed()?;
        if before.is_some() && after == before {
            return refuse(&not_newer(after.as_deref().unwrap_or_default()));
        }
        self.enter(Phase::Restarting, Some(90));
        self.start()?;
        self.status.state = State::Succeeded;
        self.status.version = self.installed()?;
        self.enter(Phase::Done, Some(100));
        self.host.log("succeeded");
        Ok(())
    }

    fn require_signed_source(&self, manager: Manager) -> Result<(), Stop> {
        let problems =
            source::problems(self.host, Some(manager)).map_err(|e| self.host.broken(&e))?;
        let Some(first) = problems.first() else {
            return Ok(());
        };
        self.host.log(&format!(
            "unsigned or unsafe Meshloom package source:\n{}",
            problems.join("\n")
        ));
        refuse(&format!(
            "Meshloom package source is not signature-checked; re-run the installer ({first})"
        ))
    }

    fn apt(&mut self, before: &str) -> Result<(), Stop> {
        self.host.log("using apt-get (meshloom package only)");
        if !self.host.run(apt_get().arg("update"))? {
            return refuse("apt-get update failed");
        }
        self.enter(Phase::Downloading, None);
        let mut state = Command::new("dpkg-query");
        let state = self
            .host
            .read(state.args(["-W", "-f=${Status}\n", "meshloom"]))?;
        // --only-upgrade does nothing for a package that is not there.
        if !state.contains("ok installed") {
            return if self.apt_install(&["install", "-y", "meshloom"])? {
                Ok(())
            } else {
                refuse("apt-get install meshloom failed")
            };
        }
        // A host back on stable from a newer release candidate: the pin leaves apt no
        // candidate below the installed version, and apt-get would call that an error.
        let mut policy = Command::new("apt-cache");
        policy.args(["policy", "meshloom"]).env("LC_ALL", "C");
        let policy = self.host.read(&mut policy)?;
        if policy
            .lines()
            .any(|line| line.starts_with("  Candidate: (none)"))
        {
            return refuse(&not_newer(before));
        }
        if self.apt_install(&["install", "-y", "--only-upgrade", "meshloom"])? {
            Ok(())
        } else {
            refuse("apt-get install --only-upgrade meshloom failed")
        }
    }

    /// `apt-get install`, whose progress comes through a pipe of its own.
    fn apt_install(&mut self, install: &[&str]) -> Result<bool, Stop> {
        let (progress, apt_side) = std::io::pipe().map_err(|e| self.host.broken(&e))?;
        self.host.inherit(&apt_side)?;
        let status_fd = format!("APT::Status-Fd={}", apt_side.as_raw_fd());
        let apt = apt_get()
            .args(["-o", &status_fd])
            .args(KEEP_CONFIG)
            .args(install)
            .spawn();
        drop(apt_side);
        let mut apt = apt.map_err(|e| self.host.broken(&e))?;
        // What apt says last is not where a failure is reported from.
        let before = (self.status.phase, self.status.percent);
        // Ends when apt, and all it started, have closed the pipe.
        for line in BufReader::new(progress).split(b'\n') {
            let Ok(line) = line else { break };
            self.progress(&String::from_utf8_lossy(&line));
        }
        (self.status.phase, self.status.percent) = before;
        let done = apt.wait();
        self.host.interrupted()?;
        Ok(done.is_ok_and(|status| status.success()))
    }

    /// `dlstatus:<n>:<percent>:<text>` while it downloads, `pmstatus:<package>:<percent>:<text>`
    /// while it installs.
    fn progress(&mut self, line: &str) {
        let mut fields = line.split(':');
        let phase = match fields.next() {
            Some("dlstatus") => Phase::Downloading,
            Some("pmstatus") => Phase::Installing,
            _ => return,
        };
        let percent = fields.nth(1).and_then(percent).or(self.status.percent);
        self.enter(phase, percent);
    }

    fn dnf(&mut self) -> Result<(), Stop> {
        let host = self.host;
        host.log("using dnf (meshloom package only)");
        self.enter(Phase::Installing, None);
        // The transaction below sees the Meshloom repository only, so it cannot bring a weak
        // dependency, and without bubblewrap the plugins would run without isolation. First,
        // because the package's %post restarts the server, which looks for it once. Best
        // effort, one package, from the system's own signed repositories.
        if !host.ask("rpm", &["-q", "bubblewrap"])? {
            host.log("installing bubblewrap (plugin isolation) from the system repositories");
            let mut dnf = Command::new("dnf");
            dnf.args(["-y", "--setopt=install_weak_deps=False"])
                .args(["install", "bubblewrap"]);
            if !host.run(&mut dnf)? {
                host.log(
                    "could not install bubblewrap: plugins get no OS isolation until it is \
                     installed",
                );
            }
        }
        // dnf5 does nothing when asked to install what is installed. --refresh: a cache two
        // days old would hide the new release.
        let action = if host.ask("rpm", &["-q", "meshloom"])? {
            "upgrade"
        } else {
            "install"
        };
        let mut dnf = Command::new("dnf");
        dnf.args(["-y", "--refresh"])
            .args(["--disablerepo=*", "--enablerepo=meshloom"])
            .args([
                "--setopt=meshloom.gpgcheck=1",
                "--setopt=meshloom.repo_gpgcheck=1",
            ])
            .args([action, "meshloom"]);
        if host.run(&mut dnf)? {
            Ok(())
        } else {
            refuse(&format!("dnf {action} meshloom failed"))
        }
    }

    /// The package restarts the server itself; this is for one that stayed down.
    fn start(&self) -> Result<(), Stop> {
        let host = self.host;
        if !host.path("/run/systemd/system").is_dir() || !host.has("systemctl") {
            return Ok(());
        }
        let systemctl = |args: &[&str]| host.run(Command::new("systemctl").args(args));
        let is_active = || systemctl(&["is-active", "--quiet", "meshloom"]);
        systemctl(&["daemon-reload"])?;
        systemctl(&["enable", "meshloom"])?;
        for _ in 0..15 {
            if is_active()? {
                return Ok(());
            }
            systemctl(&["start", "meshloom"])?;
            std::thread::sleep(Duration::from_secs(1));
        }
        if is_active()? {
            Ok(())
        } else {
            refuse("meshloom.service failed to start")
        }
    }

    /// The version of the installed package, as dpkg or rpm writes it.
    fn installed(&self) -> Result<Option<String>, Stop> {
        let dpkg = ["-W", "-f=${Version}", "meshloom"].as_slice();
        let rpm = ["-q", "--qf", "%{VERSION}-%{RELEASE}", "meshloom"].as_slice();
        for (program, args) in [("dpkg-query", dpkg), ("rpm", rpm)] {
            let version = self.host.read(Command::new(program).args(args))?;
            if !version.is_empty() {
                // "package meshloom is not installed" is not one.
                let allowed = |c: char| c.is_ascii_alphanumeric() || ".+~:-".contains(c);
                return Ok(Some(version).filter(|v| v.chars().all(allowed)));
            }
        }
        Ok(None)
    }

    fn enter(&mut self, phase: Phase, percent: Option<u8>) {
        self.status.phase = phase;
        self.status.percent = percent;
        self.publish();
    }

    /// A status that cannot be written must not stop an update.
    fn publish(&mut self) {
        self.status.updated_at = unix_now();
        if self.published.as_ref() == Some(&self.status) {
            return;
        }
        if let Err(e) = self.store.write_status(&self.status) {
            self.host.log(&e.message);
        }
        self.published = Some(self.status.clone());
    }
}

fn apt_get() -> Command {
    let mut command = Command::new("apt-get");
    command
        .env("DEBIAN_FRONTEND", "noninteractive")
        .args(APT_SECURE);
    command
}

fn not_newer(installed: &str) -> String {
    format!("no newer meshloom in the signed repository (installed {installed})")
}

/// apt writes `12.3456`.
fn percent(text: &str) -> Option<u8> {
    let whole = text.split('.').next().unwrap_or_default();
    let plain = !whole.is_empty() && whole.bytes().all(|b| b.is_ascii_digit());
    plain.then(|| whole.parse().map_or(100, |n: u8| n.min(100)))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn reads_the_percentages_of_apt() {
        for (text, value) in [
            ("0", Some(0)),
            ("12.3456", Some(12)),
            ("100.0000", Some(100)),
            ("250", Some(100)),
            ("99999999999999999999", Some(100)),
            ("", None),
            (".5", None),
            ("-1", None),
            ("x", None),
        ] {
            assert_eq!(percent(text), value, "{text:?}");
        }
    }
}
