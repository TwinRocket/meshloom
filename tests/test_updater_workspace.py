"""The Rust updater (`updater/`) and what surrounds it: CI, the signing key, pinned versions."""

from __future__ import annotations

import json
import re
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


def test_the_trusted_key_is_the_committed_one() -> None:
    source = (UPDATER / "crates" / "core" / "src" / "trust.rs").read_text(encoding="utf-8")
    assert 'include_str!("../../../../pkg/keys/FINGERPRINT")' in source
    assert 'include_bytes!("../../../../pkg/keys/meshloom-archive-keyring.gpg")' in source
