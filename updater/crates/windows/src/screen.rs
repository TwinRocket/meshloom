//! "Still turn the screen off after 10 minutes", the installer option that goes with keeping
//! the computer awake.
//!
//! Keeping awake changes no setting: the host asks Windows not to sleep while the computer is
//! plugged in, and the request ends with it (`sys/host.rs`). The screen needs a setting: the
//! display timeout on mains power of the active power plan. The installer lowers it to 10
//! minutes when it is longer or "never", once, and writes down what it found. It puts that
//! back when the option is unticked or Meshloom is uninstalled, unless the user has changed
//! it since. On battery nothing changes: Windows' own settings apply.
//!
//! The note is in `state\`, which only administrators write. Once it is there, the option is
//! not applied again: a user who later chooses another timeout in Windows keeps it, through
//! repairs and updates.

use std::fs;
use std::io::{ErrorKind, Read};
use std::path::Path;

use meshloom_update_core::store::write_atomic;
use meshloom_update_core::{Context, Error, Result};
use serde::{Deserialize, Serialize};

/// The longest the screen stays on, in seconds.
pub const SCREEN_OFF: u32 = 10 * 60;

/// The power plans of the computer.
pub trait Plan {
    /// The active plan.
    fn active(&self) -> Result<u128>;
    /// The display timeout of `plan` on mains power, in seconds; 0 is "never".
    fn display_timeout(&self, plan: u128) -> Result<u32>;
    /// Sets it, at once when `plan` is the active one.
    fn set_display_timeout(&self, plan: u128, seconds: u32) -> Result<()>;
}

/// What the installer found and changed.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
pub struct Change {
    /// The plan, as 32 hexadecimal digits.
    #[serde(with = "hex")]
    pub plan: u128,
    /// Its display timeout before, in seconds.
    pub before: u32,
}

/// The note: `changed` is empty when the timeout was already short enough.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
struct Note {
    changed: Option<Change>,
}

/// Applies the choice of the installer. `wanted` is "keep awake" and "screen off" together.
/// Returns what it did, for the log.
pub fn apply(note: &Path, wanted: bool, plan: &dyn Plan) -> Result<String> {
    match (wanted, read(note)?) {
        (true, Some(_)) => Ok("the screen setting was applied before; left as it is".into()),
        (false, None) => Ok("the screen setting is left to Windows".into()),
        (true, None) => {
            let active = plan.active()?;
            let before = plan.display_timeout(active)?;
            if before != 0 && before <= SCREEN_OFF {
                write(note, &Note { changed: None })?;
                return Ok(format!("the screen already turns off after {before} s"));
            }
            let change = Change {
                plan: active,
                before,
            };
            // The note first: after a power cut in between, putting back finds the timeout
            // unchanged and leaves it.
            write(
                note,
                &Note {
                    changed: Some(change),
                },
            )?;
            plan.set_display_timeout(active, SCREEN_OFF)?;
            Ok(format!(
                "the screen turns off after {SCREEN_OFF} s on mains power, instead of {before} s"
            ))
        }
        (false, Some(Note { changed })) => {
            let done = match changed {
                None => Ok("nothing to put back".to_owned()),
                Some(change) => put_back(change, plan),
            };
            // Even after a failure: a plan the user has deleted would fail at every run.
            remove(note)?;
            done
        }
    }
}

/// Puts back what the installer changed, unless the user has changed it since.
fn put_back(change: Change, plan: &dyn Plan) -> Result<String> {
    let now = plan.display_timeout(change.plan)?;
    if now != SCREEN_OFF {
        return Ok(format!(
            "the screen timeout is now {now} s: the user's, left"
        ));
    }
    plan.set_display_timeout(change.plan, change.before)?;
    Ok(format!("the screen timeout is back to {} s", change.before))
}

fn read(note: &Path) -> Result<Option<Note>> {
    let mut text = String::new();
    match fs::File::open(note).and_then(|file| file.take(4096).read_to_string(&mut text)) {
        Ok(_) => serde_json::from_str(&text)
            .map(Some)
            .map_err(|e| Error::other(format!("could not read {}: {e}", note.display()))),
        Err(e) if e.kind() == ErrorKind::NotFound => Ok(None),
        Err(e) => Err(e).context(format_args!("could not read {}", note.display())),
    }
}

fn write(note: &Path, content: &Note) -> Result<()> {
    let text =
        serde_json::to_vec(content).map_err(|e| Error::other(format!("could not encode: {e}")))?;
    write_atomic(note, &text)
}

fn remove(note: &Path) -> Result<()> {
    match fs::remove_file(note) {
        Err(e) if e.kind() != ErrorKind::NotFound => {
            Err(e).context(format_args!("could not remove {}", note.display()))
        }
        _ => Ok(()),
    }
}

mod hex {
    use serde::{Deserialize, Deserializer, Serializer, de::Error};

    pub fn serialize<S: Serializer>(value: &u128, to: S) -> Result<S::Ok, S::Error> {
        to.serialize_str(&format!("{value:032x}"))
    }

    pub fn deserialize<'de, D: Deserializer<'de>>(from: D) -> Result<u128, D::Error> {
        let text = String::deserialize(from)?;
        u128::from_str_radix(&text, 16).map_err(D::Error::custom)
    }
}

#[cfg(test)]
mod tests {
    use std::cell::RefCell;
    use std::collections::HashMap;

    use meshloom_update_core::testing::TempDir;

    use super::*;

    const BALANCED: u128 = 0x381b_4222_f694_41f0_9685_ff5b_b260_df2e;
    const OTHER: u128 = 0x8c5e_7fda_e8bf_4a96_9a85_a6e2_3a8c_635c;

    /// Power plans in memory.
    struct Plans {
        active: RefCell<u128>,
        timeouts: RefCell<HashMap<u128, u32>>,
    }

    impl Plans {
        fn new(timeout: u32) -> Self {
            Self {
                active: RefCell::new(BALANCED),
                timeouts: RefCell::new(HashMap::from([(BALANCED, timeout), (OTHER, 0)])),
            }
        }

        fn timeout(&self, plan: u128) -> u32 {
            self.timeouts.borrow()[&plan]
        }
    }

    impl Plan for Plans {
        fn active(&self) -> Result<u128> {
            Ok(*self.active.borrow())
        }
        fn display_timeout(&self, plan: u128) -> Result<u32> {
            self.timeouts
                .borrow()
                .get(&plan)
                .copied()
                .ok_or_else(|| Error::other("no such plan"))
        }
        fn set_display_timeout(&self, plan: u128, seconds: u32) -> Result<()> {
            self.timeouts.borrow_mut().insert(plan, seconds);
            Ok(())
        }
    }

    fn note(dir: &TempDir) -> std::path::PathBuf {
        dir.path().join("screen.json")
    }

    #[test]
    fn a_screen_that_never_turns_off_does_after_ten_minutes_then_goes_back() {
        for before in [0, 3600] {
            let dir = TempDir::new();
            let plans = Plans::new(before);
            apply(&note(&dir), true, &plans).unwrap();
            assert_eq!(plans.timeout(BALANCED), SCREEN_OFF);
            assert_eq!(plans.timeout(OTHER), 0, "only the active plan");
            // A repair or a second run changes nothing.
            apply(&note(&dir), true, &plans).unwrap();
            assert_eq!(plans.timeout(BALANCED), SCREEN_OFF);
            // Unticked, or uninstalled.
            apply(&note(&dir), false, &plans).unwrap();
            assert_eq!(plans.timeout(BALANCED), before);
            assert!(!note(&dir).exists());
        }
    }

    #[test]
    fn a_shorter_timeout_stays() {
        let dir = TempDir::new();
        let plans = Plans::new(300);
        apply(&note(&dir), true, &plans).unwrap();
        assert_eq!(plans.timeout(BALANCED), 300);
        plans.set_display_timeout(BALANCED, SCREEN_OFF).unwrap();
        apply(&note(&dir), false, &plans).unwrap();
        assert_eq!(plans.timeout(BALANCED), SCREEN_OFF, "nothing was changed");
    }

    #[test]
    fn the_choice_the_user_makes_later_in_windows_wins() {
        let dir = TempDir::new();
        let plans = Plans::new(0);
        apply(&note(&dir), true, &plans).unwrap();
        plans.set_display_timeout(BALANCED, 1800).unwrap();
        apply(&note(&dir), true, &plans).unwrap();
        assert_eq!(plans.timeout(BALANCED), 1800, "not applied again");
        apply(&note(&dir), false, &plans).unwrap();
        assert_eq!(plans.timeout(BALANCED), 1800, "not put back over it");
    }

    #[test]
    fn the_plan_that_was_changed_is_the_one_put_back() {
        let dir = TempDir::new();
        let plans = Plans::new(0);
        apply(&note(&dir), true, &plans).unwrap();
        *plans.active.borrow_mut() = OTHER;
        apply(&note(&dir), false, &plans).unwrap();
        assert_eq!(plans.timeout(BALANCED), 0);
        assert_eq!(plans.timeout(OTHER), 0);
    }

    #[test]
    fn nothing_happens_without_the_option() {
        let dir = TempDir::new();
        let plans = Plans::new(0);
        apply(&note(&dir), false, &plans).unwrap();
        assert_eq!(plans.timeout(BALANCED), 0);
        assert!(!note(&dir).exists());
    }

    #[test]
    fn the_note_is_plain_json() {
        let dir = TempDir::new();
        apply(&note(&dir), true, &Plans::new(0)).unwrap();
        assert_eq!(
            fs::read_to_string(note(&dir)).unwrap(),
            "{\"changed\":{\"plan\":\"381b4222f69441f09685ff5bb260df2e\",\"before\":0}}"
        );
    }
}
