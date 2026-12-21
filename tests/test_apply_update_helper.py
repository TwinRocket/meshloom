"""Safety checks for the units that run the root side of the packages. Reads files only."""

from __future__ import annotations

import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
PKG = REPO / "pkg" / "nfpm"
UPDATER = REPO / "updater" / "crates" / "linux" / "src"
SERVICE = PKG / "meshloom-update.service"
PATH_UNIT = PKG / "meshloom-update.path"
POLKIT = PKG / "meshloom-update.polkit"
NFPM = PKG / "nfpm.yaml.tmpl"


def test_the_updater_never_touches_app_files() -> None:
    """Root reads, deletes and chowns nothing the app can write. What it does with apt, dnf
    and its own files is run for real in test_update_helpers_exec.py."""
    sources = sorted(UPDATER.glob("*.rs"))
    assert len(sources) >= 4
    for source in sources:
        lines = source.read_text(encoding="utf-8").splitlines()
        code = "\n".join(line for line in lines if not line.lstrip().startswith("//"))
        for word in ('"/var/lib/meshloom"', "/var/lib/meshloom/", "request-", "chown"):
            assert word not in code, f"{source.name}: {word}"


def test_update_unit_and_polkit_are_start_only() -> None:
    service = SERVICE.read_text(encoding="utf-8")
    polkit = POLKIT.read_text(encoding="utf-8")
    nfpm = NFPM.read_text(encoding="utf-8")

    assert "ExecStart=/usr/lib/meshloom/apply-update" in service
    assert "After=network-online.target" in service
    assert "User=root" in service
    assert "Type=oneshot" in service
    for line in (
        # No start limit: hitting it would kill the .path unit for good.
        "StartLimitIntervalSec=0",
        "StateDirectory=meshloom-update",
        "StateDirectoryMode=0755",
        "RuntimeDirectory=meshloom-update",
        "UMask=0022",
        "PrivateTmp=yes",
        "ProtectHome=yes",
    ):
        assert line in service

    assert 'subject.user == "meshloom"' in polkit
    assert 'action.lookup("unit") == "meshloom-update.service"' in polkit
    assert 'action.lookup("verb") == "start"' in polkit
    assert "stop" not in polkit
    assert "restart" not in polkit
    assert "manage-unit-files" not in polkit

    assert "dst: /usr/lib/meshloom/apply-update" in nfpm
    assert "mode: 0755" in nfpm
    assert "dst: /usr/lib/systemd/system/meshloom-update.service" in nfpm
    assert "dst: /usr/lib/systemd/system/meshloom-update.path" in nfpm
    assert "dst: /usr/share/polkit-1/rules.d/60-meshloom-update.rules" in nfpm

    path_unit = PATH_UNIT.read_text(encoding="utf-8")
    assert "PathExists" not in path_unit
    assert "PathChanged=/var/lib/meshloom/request-update" in path_unit
    assert "Unit=meshloom-update.service" in path_unit


def test_polkit_allows_exactly_the_three_package_services() -> None:
    polkit = POLKIT.read_text(encoding="utf-8")
    assert re.findall(r'lookup\("unit"\) == "([^"]+)"', polkit) == [
        "meshloom-update.service",
        "meshloom-channel-stable.service",
        "meshloom-channel-beta.service",
    ]
    assert polkit.count("==") == 6


def test_channel_units_carry_the_channel_as_a_literal() -> None:
    nfpm = NFPM.read_text(encoding="utf-8")
    for channel in ("stable", "beta"):
        name = f"meshloom-channel-{channel}"
        service = (PKG / f"{name}.service").read_text(encoding="utf-8")
        path_unit = (PKG / f"{name}.path").read_text(encoding="utf-8")
        assert f"\nExecStart=/usr/lib/meshloom/set-channel {channel}\n" in service
        assert "Environment" not in service
        for line in (
            "User=root",
            "Type=oneshot",
            "StartLimitIntervalSec=0",
            "StateDirectory=meshloom-update",
            "StateDirectoryMode=0755",
        ):
            assert f"\n{line}\n" in service
        assert f"\nPathChanged=/var/lib/meshloom/request-channel-{channel}\n" in path_unit
        assert f"\nUnit={name}.service\n" in path_unit
        assert "PathExists" not in path_unit
        for unit in (f"{name}.service", f"{name}.path"):
            assert f"dst: /usr/lib/systemd/system/{unit}" in nfpm
    assert "dst: /usr/lib/meshloom/set-channel\n    file_info:\n      mode: 0755" in nfpm
