//! Where everything is, and the two small files the installer and the updater write there.
//!
//! ```text
//! Program Files\Meshloom\            administrators write, everyone reads
//!   current                          the version that runs, one line
//!   settings.json                    port, keep awake, screen off
//!   versions\5.2.0\                  one folder per version, never changed once named
//!   versions\.new-5.3.0\             being unpacked, then tried
//!   versions\.old-5.2.0\             a damaged version that has just been replaced
//!   state\                           administrators only: lock, cooldown, channel, screen
//!   work\                            administrators only: downloads
//! ProgramData\Meshloom\
//!   data\                            the service writes: database, secrets.key
//!   logs\                            the service writes
//!   update\                          the service only reads: status.json, channel.json
//! ```
//!
//! Nothing the service can write is ever read by the privileged side.

use std::fs;
use std::io::Read;
use std::path::{Path, PathBuf};

use meshloom_update_core::store::{Store, write_atomic};
use meshloom_update_core::{Context, Error, Result, Version};
use serde::{Deserialize, Serialize};

pub const APP_SERVICE: &str = "Meshloom";
pub const UPDATE_SERVICE: &str = "MeshloomUpdate";
pub const STABLE_SERVICE: &str = "MeshloomChannelStable";
pub const BETA_SERVICE: &str = "MeshloomChannelBeta";
/// Says how an update ended when a power cut kept it from saying so itself.
pub const SETTLE_SERVICE: &str = "MeshloomSettle";
/// Tries a version before it replaces the current one.
pub const CHECK_SERVICE: &str = "MeshloomCheck";
pub const DEFAULT_PORT: u16 = 8000;

/// What a version folder must hold to be started.
const REQUIRED: [&str; 8] = [
    "app/main.py",
    "bin/Meshloom-Setup.exe",
    "bin/meshloom-service.exe",
    "bin/meshloom-updater.exe",
    "build_info.json",
    "frontend/dist/index.html",
    "keys/meshloom-archive-keyring.gpg",
    "python/python.exe",
];

#[derive(Debug, Clone)]
pub struct Layout {
    /// `Program Files\Meshloom`
    pub program: PathBuf,
    /// `ProgramData\Meshloom`
    pub shared: PathBuf,
}

/// Chosen in the installer. The defaults are those of a first installation; a later run
/// starts from what was chosen.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(default)]
pub struct Settings {
    pub port: u16,
    /// Keep the computer awake while it is plugged in (`sys/host.rs`).
    pub keep_awake: bool,
    /// With `keep_awake`, still turn the screen off after 10 minutes (`screen.rs`). Only the
    /// installer reads it.
    pub screen_off: bool,
}

impl Default for Settings {
    fn default() -> Self {
        Self {
            port: DEFAULT_PORT,
            keep_awake: true,
            screen_off: true,
        }
    }
}

impl Layout {
    pub fn versions(&self) -> PathBuf {
        self.program.join("versions")
    }

    pub fn version(&self, version: &Version) -> PathBuf {
        self.versions().join(version.to_string())
    }

    pub fn exe(&self, version: &Version, name: &str) -> PathBuf {
        self.version(version).join("bin").join(name)
    }

    pub fn state(&self) -> PathBuf {
        self.program.join("state")
    }

    pub fn work(&self) -> PathBuf {
        self.program.join("work")
    }

    pub fn data(&self) -> PathBuf {
        self.shared.join("data")
    }

    pub fn logs(&self) -> PathBuf {
        self.shared.join("logs")
    }

    pub fn update(&self) -> PathBuf {
        self.shared.join("update")
    }

    /// What the installer changed in the power plan (`screen.rs`).
    pub fn screen_note(&self) -> PathBuf {
        self.state().join("screen.json")
    }

    pub fn store(&self) -> Store {
        Store::new(self.update(), self.state())
    }

    /// The version `current` names, `None` before the first installation.
    pub fn current(&self) -> Result<Option<Version>> {
        let path = self.program.join("current");
        match read_small(&path) {
            Ok(text) => text.trim_end().parse().map(Some),
            Err(e) if e.kind() == std::io::ErrorKind::NotFound => Ok(None),
            Err(e) => Err(e).context(format_args!("could not read {}", path.display())),
        }
    }

    /// The switch from one version to the next: one file replaced in one step.
    pub fn set_current(&self, version: &Version) -> Result<()> {
        write_atomic(
            &self.program.join("current"),
            format!("{version}\n").as_bytes(),
        )
    }

    /// Defaults for a missing file. A damaged one is an error: the port would change.
    pub fn settings(&self) -> Result<Settings> {
        let path = self.program.join("settings.json");
        match read_small(&path) {
            Ok(text) => serde_json::from_str(&text)
                .map_err(|e| Error::other(format!("could not read {}: {e}", path.display()))),
            Err(e) if e.kind() == std::io::ErrorKind::NotFound => Ok(Settings::default()),
            Err(e) => Err(e).context(format_args!("could not read {}", path.display())),
        }
    }

    pub fn set_settings(&self, settings: &Settings) -> Result<()> {
        let mut text = serde_json::to_vec(settings)
            .map_err(|e| Error::other(format!("could not encode: {e}")))?;
        text.push(b'\n');
        write_atomic(&self.program.join("settings.json"), &text)
    }

    /// The release keyring that came with the running version (`trust.rs`).
    pub fn shipped_keyring(&self) -> Option<Vec<u8>> {
        let version = self.current().ok()??;
        let path = self
            .version(&version)
            .join("keys/meshloom-archive-keyring.gpg");
        let mut bytes = Vec::new();
        fs::File::open(path)
            .ok()?
            .take(1024 * 1024)
            .read_to_end(&mut bytes)
            .ok()?;
        Some(bytes)
    }
}

/// The only asset name this engine installs.
pub fn asset_name(version: &Version) -> String {
    format!("meshloom-{version}-windows-x64.zip")
}

/// The version in an asset name, for a zip given by hand.
pub fn asset_version(name: &str) -> Result<Version> {
    name.strip_prefix("meshloom-")
        .and_then(|rest| rest.strip_suffix("-windows-x64.zip"))
        .and_then(|version| version.parse().ok())
        .ok_or_else(|| {
            Error::other(format!(
                "{name:?} is not named meshloom-X.Y.Z-windows-x64.zip"
            ))
        })
}

/// A folder holds `version`, whole enough to start.
pub fn check_version_dir(dir: &Path, version: &Version) -> Result<()> {
    if let Some(missing) = REQUIRED.iter().find(|name| !dir.join(name).is_file()) {
        return Err(Error::other(format!(
            "the {version} package has no {missing}"
        )));
    }
    let info =
        read_small(&dir.join("build_info.json")).context("could not read build_info.json")?;
    let info: serde_json::Value = serde_json::from_str(&info)
        .map_err(|e| Error::other(format!("unreadable build_info.json: {e}")))?;
    if info["version"] != version.to_string() {
        return Err(Error::other(format!(
            "the {version} package says it is {}",
            info["version"]
        )));
    }
    Ok(())
}

fn read_small(path: &Path) -> std::io::Result<String> {
    let mut text = String::new();
    fs::File::open(path)?
        .take(64 * 1024)
        .read_to_string(&mut text)?;
    Ok(text)
}

#[cfg(test)]
pub(crate) mod tests {
    use meshloom_update_core::testing::TempDir;

    use super::*;

    pub fn layout(dir: &TempDir) -> Layout {
        let layout = Layout {
            program: dir.path().join("program"),
            shared: dir.path().join("shared"),
        };
        for path in [
            layout.versions(),
            layout.state(),
            layout.work(),
            layout.update(),
        ] {
            fs::create_dir_all(path).unwrap();
        }
        layout
    }

    /// The files of a version, for tests that build a folder or a zip.
    pub fn version_files(version: &str) -> Vec<(&'static str, String)> {
        REQUIRED
            .iter()
            .map(|name| match *name {
                "build_info.json" => (*name, format!("{{\"version\":\"{version}\"}}")),
                _ => (*name, format!("{name} of {version}")),
            })
            .collect()
    }

    #[test]
    fn current_names_one_version_or_is_an_error() {
        let dir = TempDir::new();
        let layout = layout(&dir);
        assert_eq!(layout.current().unwrap(), None);
        let version = "5.2.0-rc.1".parse().unwrap();
        layout.set_current(&version).unwrap();
        assert_eq!(layout.current().unwrap(), Some(version));
        for bad in ["", "..", "5.2.0\n5.3.0\n", "..\\evil"] {
            fs::write(layout.program.join("current"), bad).unwrap();
            assert!(layout.current().is_err(), "{bad:?}");
        }
    }

    #[test]
    fn settings_have_defaults_and_survive_a_round_trip() {
        let dir = TempDir::new();
        let layout = layout(&dir);
        assert_eq!(layout.settings().unwrap(), Settings::default());
        let chosen = Settings {
            port: 8001,
            keep_awake: false,
            screen_off: false,
        };
        layout.set_settings(&chosen).unwrap();
        assert_eq!(layout.settings().unwrap(), chosen);
        fs::write(layout.program.join("settings.json"), "{\"port\":8002}").unwrap();
        assert_eq!(layout.settings().unwrap().port, 8002);
        // Written by 5.2.0-rc.1: the choice stays, the new option takes its default.
        let old = "{\"port\":8000,\"keep_awake\":false}";
        fs::write(layout.program.join("settings.json"), old).unwrap();
        let read = layout.settings().unwrap();
        assert!(!read.keep_awake && read.screen_off);
        fs::write(layout.program.join("settings.json"), "{\"port\":99999}").unwrap();
        assert!(layout.settings().is_err());
    }

    #[test]
    fn asset_names_go_both_ways() {
        let version = "5.2.0-rc.1".parse().unwrap();
        let name = asset_name(&version);
        assert_eq!(name, "meshloom-5.2.0-rc.1-windows-x64.zip");
        assert_eq!(asset_version(&name).unwrap(), version);
        assert!(asset_version("meshloom-5.2.0 (1)-windows-x64.zip").is_err());
        assert!(asset_version("other.zip").is_err());
    }

    #[test]
    fn a_version_folder_is_checked_whole() {
        let dir = TempDir::new();
        let version = "5.2.0".parse().unwrap();
        for (name, body) in version_files("5.2.0") {
            let path = dir.path().join(name);
            fs::create_dir_all(path.parent().unwrap()).unwrap();
            fs::write(path, body).unwrap();
        }
        check_version_dir(dir.path(), &version).unwrap();
        assert!(check_version_dir(dir.path(), &"5.3.0".parse().unwrap()).is_err());
        fs::remove_file(dir.path().join("python/python.exe")).unwrap();
        assert!(check_version_dir(dir.path(), &version).is_err());
    }
}
