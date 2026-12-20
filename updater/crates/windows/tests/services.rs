//! The engine on a real Windows: services, accounts, rights, an update, a repair and the
//! uninstallation. It writes to `Program Files` and creates services, so it runs only on the
//! throwaway machines of CI, when `MESHLOOM_CI_SERVICES` is set.
//!
//! The version it installs is a fake: the real programs of this crate, the Python of the
//! machine, and a small server instead of Meshloom.
#![cfg(windows)]

use std::fs::{self, File};
use std::io::{self, Write};
use std::path::{Path, PathBuf};
use std::process::Command;
use std::time::{Duration, Instant};

use meshloom_update_core::store::{Phase, State, Status};
use meshloom_update_core::{Kind, Version};
use meshloom_windows::engine::{Engine, Machine};
use meshloom_windows::files::check_list;
use meshloom_windows::layout::{
    APP_SERVICE, BETA_SERVICE, CHECK_SERVICE, Layout, SETTLE_SERVICE, STABLE_SERVICE, Settings,
    UPDATE_SERVICE,
};
use meshloom_windows::setup::install::{Progress, Setup};
use meshloom_windows::setup::text::Step;
use meshloom_windows::sys::machine::WindowsMachine;
use meshloom_windows::sys::scm::Service;
use meshloom_windows::sys::{layout, security, start_menu_shortcut};
use zip::write::SimpleFileOptions;
use zip::{CompressionMethod, ZipWriter};

const PORT: u16 = 18_080;

/// Answers as Meshloom does to a stranger, and says what it was given.
const SERVER: &str = r#"
import http.server, json, os, pathlib, sys

data = pathlib.Path(os.environ["MESHCORE_DATABASE_PATH"]).parent
names = ["MESHLOOM_INSTALL_KIND", "MESHLOOM_UPDATE_STATUS_PATH"]
(data / "seen.json").write_text(json.dumps({name: os.environ.get(name) for name in names}))


class Health(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b'{"ok":true}')


port = int(sys.argv[sys.argv.index("--port") + 1])
http.server.ThreadingHTTPServer(("0.0.0.0", port), Health).serve_forever()
"#;

/// What to spoil in a version.
#[derive(Clone, Copy, PartialEq)]
enum Spoil {
    Nothing,
    /// `python.exe` is not a program.
    Python,
    /// Python says that Windows refused a module.
    Module,
    /// The service host is not a program.
    Host,
}

fn python_home() -> PathBuf {
    let out = Command::new("python")
        .args(["-c", "import sys; print(sys.base_prefix)"])
        .output()
        .expect("CI has a Python");
    String::from_utf8(out.stdout).unwrap().trim().into()
}

struct Maker {
    zip: ZipWriter<File>,
}

impl Maker {
    fn add(&mut self, name: &str, mut from: impl io::Read) {
        let options = SimpleFileOptions::default().compression_method(CompressionMethod::Stored);
        self.zip.start_file(name, options).unwrap();
        io::copy(&mut from, &mut self.zip).unwrap();
    }

    fn text(&mut self, name: &str, text: &str) {
        self.add(name, text.as_bytes());
    }

    fn tree(&mut self, from: &Path, name: &str) {
        for entry in fs::read_dir(from).unwrap().map(Result::unwrap) {
            let file = entry.file_name().into_string().unwrap();
            let path = entry.path();
            if ["site-packages", "test", "__pycache__", "idlelib"].contains(&file.as_str()) {
                continue;
            }
            if path.is_dir() {
                self.tree(&path, &format!("{name}/{file}"));
            } else {
                self.add(&format!("{name}/{file}"), File::open(path).unwrap());
            }
        }
    }
}

fn make_zip(to: &Path, version: &str, spoil: Spoil) {
    let mut maker = Maker {
        zip: ZipWriter::new(File::create(to).unwrap()),
    };
    let home = python_home();
    for entry in fs::read_dir(&home).unwrap().map(Result::unwrap) {
        let name = entry.file_name().into_string().unwrap();
        if name == "python.exe" && spoil == Spoil::Python {
            maker.text("python/python.exe", "not a program");
        } else if name == "python.exe" || name.ends_with(".dll") {
            let file = File::open(entry.path()).unwrap();
            maker.add(&format!("python/{name}"), file);
        }
    }
    maker.tree(&home.join("DLLs"), "python/DLLs");
    maker.tree(&home.join("Lib"), "python/Lib");
    // Stand-ins for the dependencies that `check.py` asks for.
    let script = include_str!("../src/check.py");
    let modules = script.split_once("MODULES = (").unwrap().1;
    let modules = modules.split_once(')').unwrap().0;
    let standard = [
        "ssl", "csv", "sqlite3", "ctypes", "asyncio", "lzma", "zoneinfo",
    ];
    let mut made = Vec::new();
    for module in modules.split('"').skip(1).step_by(2) {
        if standard.contains(&module) {
            continue;
        }
        let mut path = "python/Lib/site-packages".to_owned();
        for part in module.split('.') {
            path = format!("{path}/{part}");
            if !made.contains(&path) {
                let refused = module == "pydantic_core" && spoil == Spoil::Module;
                let text = if refused {
                    "raise ImportError('DLL load failed with error code 4551 while importing x')"
                } else {
                    ""
                };
                maker.text(&format!("{path}/__init__.py"), text);
                made.push(path.clone());
            }
        }
    }
    maker.text("python/Lib/site-packages/uvicorn/__main__.py", SERVER);
    for (name, path) in [
        (
            "meshloom-service.exe",
            env!("CARGO_BIN_EXE_meshloom-service"),
        ),
        (
            "meshloom-updater.exe",
            env!("CARGO_BIN_EXE_meshloom-updater"),
        ),
        ("Meshloom-Setup.exe", env!("CARGO_BIN_EXE_Meshloom-Setup")),
    ] {
        if name == "meshloom-service.exe" && spoil == Spoil::Host {
            maker.text("bin/meshloom-service.exe", "not a program");
        } else {
            maker.add(&format!("bin/{name}"), File::open(path).unwrap());
        }
    }
    maker.text("build_info.json", &format!("{{\"version\":\"{version}\"}}"));
    for name in [
        "app/main.py",
        "frontend/dist/index.html",
        "keys/meshloom-archive-keyring.gpg",
    ] {
        maker.text(name, version);
    }
    maker.zip.finish().unwrap().flush().unwrap();
}

struct Bench {
    layout: Layout,
}

impl Bench {
    fn engine<T>(&self, act: impl FnOnce(&Engine, &WindowsMachine) -> T) -> T {
        let machine = WindowsMachine {
            layout: &self.layout,
        };
        let engine = Engine {
            layout: &self.layout,
            machine: &machine,
            log: &|line| println!("{line}"),
        };
        act(&engine, &machine)
    }

    /// As the installer and the updater do, without the signature.
    fn update(&self, version: &str, spoil: Spoil) -> meshloom_update_core::Result<()> {
        println!("── {version}");
        let target: Version = version.parse().unwrap();
        let previous = self.layout.current().unwrap();
        self.engine(|engine, _| {
            engine.clean_leftovers()?;
            let zip = self.layout.work().join("x.zip");
            make_zip(&zip, version, spoil);
            engine.unpack(&zip, &target, &mut |_| {})?;
            engine.switch(&target)?;
            engine.finish(&target, previous.as_ref())
        })
    }

    fn versions(&self) -> Vec<String> {
        let mut names: Vec<_> = fs::read_dir(self.layout.versions())
            .unwrap()
            .map(|entry| entry.unwrap().file_name().into_string().unwrap())
            .collect();
        names.sort();
        names
    }

    fn status(&self) -> serde_json::Value {
        serde_json::from_slice(&fs::read(self.layout.update().join("status.json")).unwrap())
            .unwrap()
    }

    /// Leaves the status of an update from `old` that a power cut ended, then starts
    /// Meshloom as Windows does, and waits for the truth.
    fn settle(&self, old: &str, phase: Phase) -> serde_json::Value {
        let old: Version = old.parse().unwrap();
        let cut = Status::new(State::Applying, phase, 1, 2, Some(&old));
        self.layout.store().write_status(&cut).unwrap();
        self.engine(|_, machine| machine.start_app()).unwrap();
        let start = Instant::now();
        while self.status()["state"] == "applying" {
            assert!(
                start.elapsed() < Duration::from_secs(90),
                "{}",
                self.status()
            );
            std::thread::sleep(Duration::from_millis(500));
        }
        self.status()
    }
}

struct Silent;

impl Progress for Silent {
    fn step(&self, _: Step) {}
    fn percent(&self, _: u8) {}
}

/// Two installers on a computer without Meshloom, through the real entry point. The zip has
/// no signed list beside it, so the installation always fails.
fn first_installations(bench: &Bench, settings: &Settings) {
    let layout = &bench.layout;
    let setup = Setup {
        layout: layout.clone(),
    };
    let zip = std::env::temp_dir().join("meshloom-1.0.0-windows-x64.zip");
    fs::write(&zip, "x").unwrap();
    let install = || setup.install(Some(&zip), *settings, &Silent).unwrap_err();

    // Somebody else is installing: nothing of theirs is touched.
    let theirs = layout.work().join("theirs.zip");
    fs::write(&theirs, "half").unwrap();
    let held = layout.store().lock(Duration::ZERO).unwrap();
    assert_eq!(install().kind, Kind::Busy);
    assert!(theirs.is_file());
    drop(held);

    // Alone, a first installation that fails leaves no program folder.
    let error = install();
    assert_ne!(error.kind, Kind::Busy, "{error}");
    assert!(!layout.program.exists(), "{error}");
    assert!(setup.log().is_file());
    fs::remove_file(zip).unwrap();
    bench.engine(|_, machine| machine.ensure_dirs()).unwrap();
}

fn process() -> Option<u32> {
    Service::open(APP_SERVICE)
        .unwrap()
        .unwrap()
        .process()
        .unwrap()
}

fn print_logs(layout: &Layout) {
    for folder in [layout.logs(), layout.update()] {
        for entry in fs::read_dir(folder).into_iter().flatten().flatten() {
            println!("── {}", entry.path().display());
            println!("{}", fs::read_to_string(entry.path()).unwrap_or_default());
        }
    }
}

/// On a failure, what the service said.
struct Logs(Layout);

impl Drop for Logs {
    fn drop(&mut self) {
        if std::thread::panicking() {
            print_logs(&self.0);
        }
    }
}

#[test]
fn a_whole_life_on_this_computer() {
    if std::env::var_os("MESHLOOM_CI_SERVICES").is_none() {
        println!("skipped: it would install services");
        return;
    }
    let layout = layout().unwrap();
    assert!(
        !layout.program.exists() && !layout.shared.exists(),
        "this computer has a Meshloom"
    );
    let _logs = Logs(layout.clone());
    let bench = Bench { layout };
    let layout = &bench.layout;

    // Somebody was there first.
    fs::create_dir(&layout.shared).unwrap();
    let mine = Command::new("icacls")
        .arg(&layout.shared)
        .args(["/setowner", &std::env::var("USERNAME").unwrap()])
        .status()
        .unwrap();
    assert!(mine.success());
    bench
        .engine(|_, machine| machine.ensure_dirs())
        .expect("the folders");
    assert_eq!(security::set_aside(&layout.shared).len(), 1);
    let settings = Settings {
        port: PORT,
        keep_awake: false,
        screen_off: false,
    };
    first_installations(&bench, &settings);
    layout.set_settings(&settings).unwrap();

    // A first installation that Windows refuses.
    let error = bench.update("1.0.0", Spoil::Module).unwrap_err();
    assert_eq!(error.kind, Kind::Blocked, "{error}");
    assert!(bench.versions().is_empty());
    assert!(Service::open(APP_SERVICE).unwrap().is_none());

    bench.update("1.0.0", Spoil::Nothing).unwrap();
    let seen = fs::read_to_string(layout.data().join("seen.json")).unwrap();
    assert!(
        seen.contains("\"MESHLOOM_INSTALL_KIND\": \"windows\""),
        "{seen}"
    );

    // Versions that do not work: the running one does not notice.
    let running = process();
    assert!(running.is_some());
    for (spoil, kind) in [
        (Spoil::Host, Kind::FailedTrial),
        (Spoil::Python, Kind::FailedTrial),
        (Spoil::Module, Kind::Blocked),
    ] {
        let error = bench.update("1.1.0", spoil).unwrap_err();
        assert_eq!(error.kind, kind, "{error}");
        assert_eq!(bench.versions(), ["1.0.0"]);
        assert_eq!(process(), running);
    }

    bench.update("1.1.0", Spoil::Nothing).unwrap();
    assert_eq!(bench.versions(), ["1.0.0", "1.1.0"]);

    // The same version over a damaged one, while it runs.
    let version: Version = "1.1.0".parse().unwrap();
    let folder = layout.version(&version);
    fs::remove_file(folder.join("app").join("main.py")).unwrap();
    check_list(&folder).unwrap_err();
    bench.update("1.1.0", Spoil::Nothing).unwrap();
    check_list(&folder).unwrap();

    // Power cuts, before and after the switch.
    let status = bench.settle("1.1.0", Phase::Downloading);
    assert_eq!(status["state"], "failed", "{status}");
    let status = bench.settle("1.0.0", Phase::Restarting);
    assert_eq!(status["state"], "succeeded", "{status}");
    assert_eq!(status["version"], "1.1.0");

    // And nothing is left, but the profile that Windows keeps for the account.
    let setup = Setup {
        layout: layout.clone(),
    };
    assert_eq!(setup.uninstall(true).unwrap(), Vec::<PathBuf>::new());
    for name in [
        APP_SERVICE,
        UPDATE_SERVICE,
        STABLE_SERVICE,
        BETA_SERVICE,
        SETTLE_SERVICE,
        CHECK_SERVICE,
    ] {
        assert!(Service::open(name).unwrap().is_none(), "{name}");
    }
    assert!(!layout.program.exists() && !layout.shared.exists());
    assert!(security::set_aside(&layout.shared).is_empty());
    assert!(!start_menu_shortcut().unwrap().exists());
}
