"""The Rust updater (`updater/`) and what surrounds it: CI, the signing key, pinned versions."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tomllib
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[1]
UPDATER = ROOT / "updater"
WORKFLOWS = sorted((ROOT / ".github" / "workflows").glob("*.yml"))
RUST_TOOL = re.compile(r"\b(cargo|rustup|rustc)\b|rust-cache|rust-toolchain|build_windows_zip")


def _jobs(path: Path) -> dict[str, dict[str, Any]]:
    return yaml.safe_load(path.read_text(encoding="utf-8"))["jobs"]


def test_no_job_with_the_signing_key_runs_cargo() -> None:
    """Building runs third-party code (build scripts, macros)."""
    signing = 0
    for path in WORKFLOWS:
        for name, job in _jobs(path).items():
            text = json.dumps(job)
            if "release-signing" not in text and "import-signing-key" not in text:
                continue
            signing += 1
            assert not RUST_TOOL.search(text), f"{path.name}: {name}"
    assert signing >= 4


def test_no_workflow_makes_a_test_build() -> None:
    """A test build trusts a throwaway key."""
    for path in [*WORKFLOWS, *(ROOT / ".github" / "actions").rglob("*.yml")]:
        text = path.read_text(encoding="utf-8")
        for word in (r"\btest-build", "MESHLOOM_TEST_", "-TestKeyring", "--all-features"):
            assert not re.search(word, text), f"{path.name}: {word}"


def test_the_quality_gate_waits_for_the_updater() -> None:
    jobs = _jobs(ROOT / ".github" / "workflows" / "all-quality.yml")
    assert {"updater", "updater-dependencies"} <= set(jobs["all-quality"]["needs"])
    assert jobs["updater"]["strategy"]["matrix"]["os"] == ["ubuntu-latest", "windows-latest"]
    assert jobs["updater"]["permissions"] == {"contents": "read"}


def test_an_advisory_blocks_a_change_but_not_a_release_tag() -> None:
    """publish.sh pushes the version on main before the tag: a tag must not fail for good on
    an advisory published since main passed."""
    jobs = _jobs(ROOT / ".github" / "workflows" / "all-quality.yml")
    (step,) = [s for s in jobs["updater-dependencies"]["steps"] if "cargo-deny" in s["uses"]]
    assert step["with"]["command-arguments"] == (
        "${{ startsWith(github.ref, 'refs/tags/') && 'bans licenses sources' || '' }}"
    )


def test_the_toolchain_is_one_exact_version() -> None:
    toolchain = tomllib.loads((UPDATER / "rust-toolchain.toml").read_text(encoding="utf-8"))
    channel = toolchain["toolchain"]["channel"]
    assert re.fullmatch(r"1\.\d+\.\d+", channel)
    workspace = tomllib.loads((UPDATER / "Cargo.toml").read_text(encoding="utf-8"))
    assert channel.startswith(workspace["workspace"]["package"]["rust-version"] + ".")
    assert (UPDATER / "Cargo.lock").is_file()


def test_windows_ships_the_python_of_the_linux_packages() -> None:
    linux = (ROOT / "scripts" / "build" / "build_nfpm_packages.sh").read_text(encoding="utf-8")
    windows = (ROOT / "scripts" / "build" / "build_windows_zip.ps1").read_text(encoding="utf-8")
    for linux_name, windows_name in (("PYVER", "PyVersion"), ("PYDATE", "PyDate")):
        pinned = re.search(rf"MESHLOOM_STANDALONE_{linux_name}:-([\d.]+)\}}", linux)
        assert pinned
        assert f"${windows_name} = '{pinned[1]}'" in windows


def test_the_build_script_and_the_programs_agree() -> None:
    script = (ROOT / "scripts" / "build" / "build_windows_zip.ps1").read_text(encoding="utf-8")
    windows = UPDATER / "crates" / "windows" / "src"
    engine = (windows / "engine.rs").read_text(encoding="utf-8")
    assert "pub const MAX_ZIP: u64 = 500 * 1024 * 1024;" in engine
    assert "$MaxZip = 500MB" in script
    # How the installer of a candidate knows that it is one.
    install = (windows / "setup" / "install.rs").read_text(encoding="utf-8")
    assert 'option_env!("MESHLOOM_RELEASE_VERSION")' in install
    assert "MESHLOOM_RELEASE_VERSION = $Version" in script
    layout = (windows / "layout.rs").read_text(encoding="utf-8")
    assert "meshloom-{version}-windows-x64.zip" in layout
    assert '"meshloom-$Version-windows-x64.zip"' in script


# What the system has loaded, not only what Python calls modules: `Crypto` opens its files
# itself, and a wheel can bring a library of its own.
_LISTING = """
import json, os, sys

if sys.platform == "win32":
    import ctypes
    from ctypes import wintypes

    kernel = ctypes.WinDLL("kernel32")
    kernel.GetCurrentProcess.restype = wintypes.HANDLE
    kernel.K32EnumProcessModules.argtypes = [
        wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD)
    ]
    kernel.GetModuleFileNameW.argtypes = [wintypes.HMODULE, wintypes.LPWSTR, wintypes.DWORD]
    handles, size = (wintypes.HMODULE * 8192)(), wintypes.DWORD()
    assert kernel.K32EnumProcessModules(
        kernel.GetCurrentProcess(), handles, ctypes.sizeof(handles), ctypes.byref(size)
    )
    files, name = [], ctypes.create_unicode_buffer(32768)
    for handle in handles[: size.value // ctypes.sizeof(wintypes.HMODULE)]:
        kernel.GetModuleFileNameW(handle, name, len(name))
        files.append(name.value)
elif sys.platform == "linux":
    with open("/proc/self/maps") as maps:
        files = [line.split(maxsplit=5)[5].strip() for line in maps if "/" in line]
else:
    files = [getattr(m, "__file__", None) or "" for m in list(sys.modules.values())]
ours = tuple(os.path.normcase(os.path.realpath(p)) for p in (sys.prefix, sys.base_prefix))
files = {os.path.normcase(os.path.realpath(f)) for f in files}
compiled = {f for f in files if f.startswith(ours) and (".so" in f or f.endswith((".pyd", ".dll")))}
print(json.dumps(sorted(compiled)))
"""


def _compiled_files(code: str, tmp_path: Path) -> set[str]:
    """Compiled files of Python and its packages a fresh Python has loaded after ``code``."""
    env = {
        **os.environ,
        "PYTHONPATH": str(ROOT),
        "MESHCORE_DATABASE_PATH": str(tmp_path / "x.db"),
    }
    done = subprocess.run(
        [sys.executable, "-c", f"{code}\n{_LISTING}"],
        cwd=tmp_path,
        env=env,
        check=True,
        capture_output=True,
        text=True,
    )
    return set(json.loads(done.stdout.splitlines()[-1]))


def test_the_windows_check_loads_what_the_app_loads(tmp_path: Path) -> None:
    """Windows can refuse any compiled file. The check that runs before an update is only
    worth something if it meets all those the app loads: when it starts, and on Windows when
    it looks for a Bluetooth radio."""
    script = UPDATER / "crates" / "windows" / "src" / "check.py"
    checked = _compiled_files(
        f"import runpy; runpy.run_path({str(script)!r}, run_name='__main__')", tmp_path
    )
    assert not list(tmp_path.iterdir()), "the check writes nothing"
    app = "import app.main\n"
    if sys.platform == "win32":
        # `bleak` chooses its backend only when it is used.
        app += (
            "from bleak.backends.client import get_platform_client_backend_type\n"
            "from bleak.backends.scanner import get_platform_scanner_backend_type\n"
            "get_platform_client_backend_type()\n"
            "get_platform_scanner_backend_type()\n"
        )
    loaded = _compiled_files(app, tmp_path)
    assert any("_raw_" in file for file in loaded), "the listing sees the files of Crypto"
    if sys.platform == "win32":
        assert any("_winrt_windows_devices_bluetooth" in file for file in loaded)
    missed = loaded - checked
    assert not missed, f"add the packages of these files to MODULES in {script}"


def test_the_trusted_key_is_the_committed_one() -> None:
    source = (UPDATER / "crates" / "core" / "src" / "trust.rs").read_text(encoding="utf-8")
    assert 'include_str!("../../../../pkg/keys/FINGERPRINT")' in source
    assert 'include_bytes!("../../../../pkg/keys/meshloom-archive-keyring.gpg")' in source
