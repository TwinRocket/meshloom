//! `meshloom-updater.exe`: one update, or one channel switch, then it ends.
//!
//! It runs as the system. The app may start it and nothing else, so it takes nothing from
//! the app: what to do is in the command line of the service, which only administrators can
//! change; arguments given when the service is started are ignored (`service.rs`); the
//! version comes from the signed source.
//!
//! `meshloom-updater.exe check` does nothing: an older updater runs it to know whether
//! Windows accepts this program (`check.rs`).

use std::sync::OnceLock;

use meshloom_update_core::fetch::Fetcher;
use meshloom_update_core::run::{Env, Outcome, run_channel, run_update, settle, unix_now};
use meshloom_update_core::trust::{IS_TEST_BUILD, Origins};
use meshloom_update_core::{Channel, Error, Result};

use super::machine::WindowsMachine;
use super::{check, layout, service};
use crate::engine::{Engine, WindowsBackend};
use crate::logfile::Journal;

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
enum Mode {
    Update,
    Channel(Channel),
    Settle,
}

static MODE: OnceLock<Mode> = OnceLock::new();

fn parse(args: &[String]) -> Result<Mode> {
    let args: Vec<_> = args.iter().map(String::as_str).collect();
    match args[..] {
        ["service", "update"] => Ok(Mode::Update),
        ["service", "channel-stable"] => Ok(Mode::Channel(Channel::Stable)),
        ["service", "channel-beta"] => Ok(Mode::Channel(Channel::Beta)),
        ["service", "settle"] => Ok(Mode::Settle),
        _ => Err(Error::other(
            "this program is started by Meshloom's own services",
        )),
    }
}

/// Entry point of the program. `args` is its command line, without the program.
pub fn main(args: &[String]) -> Result<()> {
    if args == [check::ARGUMENT] {
        return Ok(());
    }
    let mode = parse(args)?;
    MODE.get_or_init(|| mode);
    // It cannot be stopped half-way; a shutdown may still cut it (`engine.rs`).
    service::run(false, |_| {
        MODE.get()
            .ok_or(1)
            .and_then(|mode| work(*mode).map_err(|_| 1))
    })
}

fn work(mode: Mode) -> Result<()> {
    let layout = layout()?;
    let journal = Journal::new(&layout.update().join("updater.log"));
    let log = |line: &str| journal.line(line);
    if IS_TEST_BUILD {
        log("TEST BUILD: trusts a throwaway key");
    }
    let store = layout.store();
    let env = Env {
        store: &store,
        now: &unix_now,
        log: &log,
    };
    let machine = WindowsMachine { layout: &layout };
    let engine = Engine {
        layout: &layout,
        machine: &machine,
        log: &log,
    };
    let fetcher = Fetcher::new(Origins::release());
    let mut backend = WindowsBackend::new(engine, &fetcher);
    match mode {
        // The outcome is in `status.json`. For the service manager, a refusal is no crash.
        Mode::Update => match run_update(&env, &mut backend) {
            Outcome::Failed(error) => Err(error),
            _ => Ok(()),
        },
        Mode::Channel(channel) => run_channel(&env, &backend, channel),
        Mode::Settle => {
            settle(&env, &mut backend);
            Ok(())
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn does_only_what_a_service_definition_says() {
        let parse = |line: &str| {
            let args: Vec<_> = line.split_whitespace().map(str::to_owned).collect();
            super::parse(&args)
        };
        for (_, mode, _) in super::super::machine::UPDATER_SERVICES {
            assert!(parse(&format!("service {mode}")).is_ok());
        }
        assert_eq!(parse("service update").unwrap(), Mode::Update);
        for line in ["", "update", "service", "service update 9.9.9", "service x"] {
            assert!(parse(line).is_err(), "{line:?}");
        }
    }
}
