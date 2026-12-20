//! `set-channel`: chooses which suite of the signed repository this machine follows.
//!
//! ```text
//! set-channel stable|beta   rewrites the suite of the official package source
//! set-channel --publish     changes nothing, only writes channel.json
//! ```
//!
//! It installs nothing: `apply-update` does, separately. From beta to stable nothing is
//! downgraded, the machine keeps its version until stable has a higher one.
//!
//! There is a systemd unit for each channel, with the channel in its `ExecStart=`: the unit
//! that fires is the whole request. An operator forbids a channel by masking its units.
//!
//! The package source is the only truth. `channel.json` reports it:
//!
//! ```text
//! {"schema":1,"channel":"stable"|"beta"|null,"supported":true|false,
//!  "reason":null|"armhf"|"custom_source"|"unsigned_source"|"no_source",
//!  "error":null|"why the last request changed nothing","updated_at":<unix time>}
//! ```
//!
//! The app translates the sentences given to `refuse`
//! (`frontend/src/utils/channelRefusal.ts`): a new one goes there too.

use std::ffi::OsString;
use std::panic::{AssertUnwindSafe, catch_unwind};
use std::path::PathBuf;
use std::process::Command;

use meshloom_update_core::run::unix_now;
use meshloom_update_core::store::{ChannelReport, Store, write_atomic};
use meshloom_update_core::{Channel, Unsupported};
use serde_json::Value;

use crate::host::{Host, Stop, catch_signals, refuse, say};
use crate::source::{self, Manager};

const COOLDOWN_SECONDS: u64 = 10;
const STAMP: &str = "last-channel-change";
/// How long `--publish` keeps an error: the restart that ends an update must not hide that a
/// request was refused because of that update.
const ERROR_KEPT_SECONDS: u64 = 600;
const COULD_NOT_CHANGE: &str = "the channel could not be changed";

pub fn main(args: &[OsString]) -> i32 {
    let request = match args {
        [one] if one == "--publish" => None,
        [one] => match one.to_str().map(str::parse::<Channel>) {
            Some(Ok(channel)) => Some(channel),
            _ => return usage(),
        },
        _ => return usage(),
    };
    match run(request) {
        Ok(()) => 0,
        Err(Stop::Refused(_)) => 1,
        Err(Stop::Exit(code)) => code,
    }
}

fn usage() -> i32 {
    say("Usage: set-channel stable|beta|--publish");
    2
}

fn run(request: Option<Channel>) -> Result<(), Stop> {
    let host = Host::new("set-channel")?;
    host.require_root()?;
    let (dir, store) = host.store()?;
    let mut machine = Machine {
        host: &host,
        store: &store,
        report: dir.join("channel.json"),
        manager: Manager::of(&host),
        channel: None,
        reason: None,
    };
    let Some(channel) = request else {
        return machine.publish(Machine::recent_error);
    };
    catch_signals();
    let end = catch_unwind(AssertUnwindSafe(|| machine.switch(channel)));
    let stop = match end {
        Ok(Ok(())) => return Ok(()),
        Ok(Err(stop)) => stop,
        Err(_) => Stop::Exit(1),
    };
    if let Stop::Refused(why) = &stop {
        host.log(&format!("refused: {why}"));
        machine.write(Some((why.clone(), unix_now())))?;
    } else {
        machine.publish(|_| Some((COULD_NOT_CHANGE.to_owned(), unix_now())))?;
    }
    Err(stop)
}

struct Machine<'a> {
    host: &'a Host,
    store: &'a Store,
    report: PathBuf,
    manager: Option<Manager>,
    /// `None` when unknown.
    channel: Option<Channel>,
    /// `None` when a choice is possible.
    reason: Option<Unsupported>,
}

impl Machine<'_> {
    fn switch(&mut self, request: Channel) -> Result<(), Stop> {
        let Some(_lock) = self.host.lock(self.store, 10)? else {
            self.inspect()?;
            return refuse("an update is running; try again when it is finished");
        };
        self.inspect()?;
        match (self.reason, request) {
            // A machine that got to the beta some other way can still leave it.
            (None, _) | (Some(Unsupported::Armhf), Channel::Stable) => {}
            (Some(Unsupported::Armhf), Channel::Beta) => {
                return refuse("the beta channel has no package for this architecture");
            }
            (Some(Unsupported::CustomSource), _) => {
                return refuse("the Meshloom package source was not written by the installer");
            }
            (Some(Unsupported::UnsignedSource), _) => {
                return refuse("the Meshloom package source is not signature-checked");
            }
            (Some(Unsupported::NoSource), _) => {
                return refuse("no Meshloom package source on this machine");
            }
        }
        if let (Some(manager), Some(from)) = (self.manager, self.channel)
            && from != request
        {
            let now = unix_now();
            if let Some(left) = self.store.seconds_left(STAMP, COOLDOWN_SECONDS, now) {
                return refuse(&format!(
                    "the channel was changed too recently; try again in {left} s"
                ));
            }
            self.store
                .stamp(STAMP, now)
                .map_err(|e| self.host.broken(&e))?;
            self.rewrite(manager, from, request)?;
            self.host.log(&format!("now following {request}"));
        }
        self.publish(|_| None)
    }

    fn rewrite(&self, manager: Manager, from: Channel, to: Channel) -> Result<(), Stop> {
        let source = manager.source(self.host);
        let text = std::fs::read(&source).map_err(|e| self.host.broken(&e))?;
        let Some(moved) = manager.moved(&text, from, to) else {
            return Err(self
                .host
                .broken(&"the rewritten source is not the expected one"));
        };
        write_atomic(&source, &moved).map_err(|e| self.host.broken(&e))
    }

    /// Reads the source again.
    fn inspect(&mut self) -> Result<(), Stop> {
        self.channel = None;
        self.reason = None;
        let problems = source::problems(self.host, self.manager)
            .unwrap_or_else(|e| vec![format!("the source check failed: {e}")]);
        if !problems.is_empty() {
            self.host.log(&problems.join("\n"));
            self.reason = Some(if source::is_missing(&problems) {
                Unsupported::NoSource
            } else {
                Unsupported::UnsignedSource
            });
            return Ok(());
        }
        if let Some(manager) = self.manager {
            self.channel = manager
                .channel(self.host)
                .map_err(|e| self.host.broken(&e))?;
        }
        if self.channel.is_none() {
            self.reason = Some(Unsupported::CustomSource);
        } else if self.manager == Some(Manager::Apt) {
            // A release candidate has no armhf package: the testing suite loses that
            // architecture while one is open (docs/dev/releasing.md).
            let mut dpkg = Command::new("dpkg");
            let architecture = self.host.read(dpkg.arg("--print-architecture"))?;
            if architecture.trim_end() == "armhf" {
                self.reason = Some(Unsupported::Armhf);
            }
        }
        Ok(())
    }

    /// The package's postinstall publishes while `apply-update` holds the lock, so publishing
    /// never takes it. Reading the source again after writing is enough: a switch that lands
    /// in between is either seen here or publishes after us.
    fn publish(&mut self, error: impl Fn(&Self) -> Option<(String, u64)>) -> Result<(), Stop> {
        loop {
            self.inspect()?;
            self.write(error(self))?;
            let published = self.channel;
            self.inspect()?;
            if self.channel == published {
                return Ok(());
            }
        }
    }

    /// `error`: why a request changed nothing, and when.
    fn write(&self, error: Option<(String, u64)>) -> Result<(), Stop> {
        let (error, updated_at) = error.map_or_else(|| (None, unix_now()), |(e, at)| (Some(e), at));
        self.store
            .write_channel(&ChannelReport {
                schema: 1,
                channel: self.channel,
                supported: self.reason.is_none(),
                reason: self.reason,
                error,
                updated_at,
            })
            .map_err(|e| self.host.broken(&e))
    }

    /// The error of the last report, when it is recent and the channel is still the same.
    /// Only root writes that file.
    fn recent_error(&self) -> Option<(String, u64)> {
        let text = std::fs::read(&self.report).ok()?;
        let last: Value = serde_json::from_slice(&text).ok()?;
        let error = last["error"].as_str()?.to_owned();
        let at = last["updated_at"].as_u64()?;
        let recent = unix_now()
            .checked_sub(at)
            .is_some_and(|age| age < ERROR_KEPT_SECONDS);
        let same = last["channel"].as_str() == self.channel.map(Channel::as_str);
        (recent && same).then_some((error, at))
    }
}
