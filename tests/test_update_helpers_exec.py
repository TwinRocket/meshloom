"""Execute the privileged update helpers against hostile inputs.

The helpers (apply-update and set-channel of the packages,
scripts/setup/helpers/compose-update,
docker-entrypoint.sh) run for real, unprivileged, against a fake root in
tmp_path. External commands (apt-get, dnf, docker, curl, systemctl, setpriv…)
are PATH stubs; gpgv is the real one with an ephemeral key. The fake-root
override is only honoured with MESHLOOM_HELPER_TESTING=1.

The two package commands are one compiled program (updater/crates/linux). Its tests run
only when MESHLOOM_LINUX_UPDATER names it: the `updater` job of the CI does that, and so
does scripts/quality/all_quality.sh where cargo is installed. By hand:

    scripts/build/build_linux_updater.sh --output /tmp/updater
    MESHLOOM_LINUX_UPDATER=/tmp/updater PYTHONPATH=. uv run pytest tests/test_update_helpers_exec.py
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import signal
import stat
import subprocess
import textwrap
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

import pytest

from app.plugins.isolation.permissions import HELPER_TRIGGER_FILES

REPO = Path(__file__).resolve().parents[1]
LINUX_UPDATER = os.environ.get("MESHLOOM_LINUX_UPDATER", "")
# Names in a directory of the test, see _commands.
APPLY_UPDATE = "apply-update"
SET_CHANNEL = "set-channel"
COMPOSE_UPDATE = REPO / "scripts" / "setup" / "helpers" / "compose-update"
ENTRYPOINT = REPO / "docker-entrypoint.sh"
PIN = REPO / "pkg" / "nfpm" / "meshloom.pref"
OFFICIAL = "https://twinrocket.github.io/meshloom"
KEYRING = "usr/share/keyrings/meshloom-archive-keyring.gpg"
REPO_URL = "https://github.com/TwinRocket/meshloom"
DIGEST = "sha256:" + "ab" * 32
OLD_DIGEST = "sha256:" + "cd" * 32
STATUS_KEYS = {
    "schema",
    "state",
    "phase",
    "percent",
    "error",
    "started_at",
    "updated_at",
    "version",
}

# Real tools the helpers may call; everything else is a stub or absent.
_HOST_TOOLS = [
    "sh",
    "awk",
    "sed",
    "grep",
    "mktemp",
    "mv",
    "chmod",
    "mkdir",
    "date",
    "stat",
    "id",
    "cat",
    "head",
    "tr",
    "rm",
    "basename",
    "dirname",
    "wc",
    "sleep",
    "mkfifo",
    "env",
    "find",
    "chown",
    "printf",
    "test",
    "cp",
    "tail",
    "sort",
    "gpgv",
    "flock",
    "sha256sum",
]

pytestmark = pytest.mark.skipif(
    os.name == "nt" or shutil.which("gpg") is None or shutil.which("gpgv") is None,
    reason="needs a POSIX shell, gpg and gpgv",
)

if os.name != "nt" and hasattr(os, "geteuid") and os.geteuid() == 0:  # pragma: no cover
    pytestmark = pytest.mark.skip(reason="must run unprivileged")


# ── fixtures ────────────────────────────────────────────────────────────────


@dataclass
class Signer:
    home: Path
    keyring: Path
    fingerprint: str

    def sign(self, path: Path) -> Path:
        out = path.with_name(path.name + ".asc")
        subprocess.run(
            ["gpg", "--batch", "--yes", "--armor", "--detach-sign", "-o", str(out), str(path)],
            env={**os.environ, "GNUPGHOME": str(self.home)},
            check=True,
            capture_output=True,
        )
        return out

    def clearsign(self, path: Path, text: str) -> None:
        subprocess.run(
            ["gpg", "--batch", "--yes", "--clearsign", "-o", str(path)],
            env={**os.environ, "GNUPGHOME": str(self.home)},
            input=text,
            text=True,
            check=True,
            capture_output=True,
        )


def _make_signer(base: Path, name: str) -> Signer:
    home = base / f"gnupg-{name}"
    home.mkdir(mode=0o700)
    env = {**os.environ, "GNUPGHOME": str(home)}
    subprocess.run(
        [
            "gpg",
            "--batch",
            "--passphrase",
            "",
            "--quick-gen-key",
            f"{name} <{name}@test>",
            "ed25519",
            "sign",
            "never",
        ],
        env=env,
        check=True,
        capture_output=True,
    )
    keyring = base / f"{name}.gpg"
    with keyring.open("wb") as handle:
        subprocess.run(["gpg", "--batch", "--export"], env=env, check=True, stdout=handle)
    listing = subprocess.run(
        ["gpg", "--batch", "--with-colons", "--list-keys"],
        env=env,
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    fingerprint = next(ln.split(":")[9] for ln in listing.splitlines() if ln.startswith("fpr:"))
    return Signer(home=home, keyring=keyring, fingerprint=fingerprint)


@pytest.fixture(scope="module")
def signers(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Signer]:
    base = tmp_path_factory.mktemp("keys")
    return {"release": _make_signer(base, "release"), "attacker": _make_signer(base, "attacker")}


def _write_exec(path: Path, body: str) -> None:
    path.write_text("#!/bin/sh\n" + textwrap.dedent(body).lstrip("\n"), encoding="utf-8")
    path.chmod(0o755)


@pytest.fixture
def env_root(tmp_path: Path) -> tuple[Path, Path, dict[str, str]]:
    """(fake root, stub log, env) with PATH = stubs + a curated host-tools dir."""
    root = tmp_path / "root"
    root.mkdir()
    bin_dir = tmp_path / "bin"
    stubs = tmp_path / "stubs"
    bin_dir.mkdir()
    stubs.mkdir()
    for tool in _HOST_TOOLS:
        found = shutil.which(tool)
        if found:
            (bin_dir / tool).symlink_to(found)
    log = tmp_path / "calls.log"
    log.touch()
    # Every stub logs "<name> <args>" and a snapshot of the published status.
    # The installed meshloom version lives in $STUB_PKG (empty = not installed);
    # a successful install/upgrade moves it to $STUB_NEW_VERSION.
    common = """
        echo "$(basename "$0") $*" >>"$STUB_LOG"
        [ -f "$STUB_STATUS" ] && sed 's/^/  status /' "$STUB_STATUS" >>"$STUB_LOG"
        installed=$(cat "$STUB_PKG" 2>/dev/null || true)
        """
    _write_exec(stubs / "systemctl", common + "exit 0\n")
    _write_exec(stubs / "dpkg", common + 'printf "%s\\n" "${STUB_ARCH:-amd64}"\n')
    _write_exec(
        stubs / "dpkg-query",
        common
        + """
        [ -n "$installed" ] || exit 1
        case "$*" in *Status*) echo "install ok installed" ;; *) printf '%s' "$installed" ;; esac
        """,
    )
    _write_exec(
        stubs / "rpm",
        common
        + """
        case "$*" in *bubblewrap*) [ "${STUB_BWRAP:-1}" = 1 ]; exit $? ;; esac
        [ -n "$installed" ] || exit 1
        printf '%s' "$installed"
        """,
    )
    _write_exec(
        stubs / "dnf",
        common
        + """
        [ "${STUB_RC_DNF:-0}" = 0 ] || exit "$STUB_RC_DNF"
        [ -n "${STUB_NEW_VERSION:-}" ] && printf '%s' "$STUB_NEW_VERSION" >"$STUB_PKG"
        exit 0
        """,
    )
    pkg = tmp_path / "installed-version"
    pkg.write_text("4.17.0-1")
    env = {
        "PATH": f"{stubs}:{bin_dir}",
        "MESHLOOM_HELPER_TESTING": "1",
        "MESHLOOM_HELPER_ROOT": str(root),
        "RUNTIME_DIRECTORY": str(root / "run" / "helper"),
        "STUB_LOG": str(log),
        "STUB_PKG": str(pkg),
        "STUB_NEW_VERSION": "4.18.0-1",
        "HOME": str(tmp_path),
        "LC_ALL": "C",
    }
    return root, log, env


def _commands(env: dict[str, str]) -> None:
    """The program of the packages, under the two names it is installed with."""
    if not LINUX_UPDATER:
        pytest.skip("MESHLOOM_LINUX_UPDATER is not set (see the top of this file)")
    for name in (APPLY_UPDATE, SET_CHANNEL):
        (Path(env["HOME"]) / name).symlink_to(Path(LINUX_UPDATER).resolve(strict=True))


def _argv(script: Path | str, env: dict[str, str], *args: str) -> list[str]:
    if isinstance(script, Path):
        return ["sh", str(script), *args]
    return [str(Path(env["HOME"]) / script), *args]


def _run(script: Path | str, env: dict[str, str], *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        _argv(script, env, *args), env=env, capture_output=True, text=True, timeout=60, check=False
    )


@contextmanager
def _held(lock: Path) -> Iterator[None]:
    """Another program has the lock, the way the shell helpers of 5.1 take it."""
    lock.parent.mkdir(parents=True, exist_ok=True)
    with subprocess.Popen(
        ["flock", str(lock), "sh", "-c", "echo held; read _"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    ) as holder:
        assert holder.stdout is not None
        assert holder.stdout.readline() == "held\n"
        yield
        holder.communicate("\n")


def _status(path: Path) -> dict[str, object]:
    data = json.loads(path.read_text(encoding="utf-8"))
    assert set(data) == STATUS_KEYS
    assert stat.S_IMODE(path.stat().st_mode) == 0o644
    return data


def _plant_hostile_app_files(app_dir: Path, outside: Path) -> dict[Path, str]:
    """What a compromised app/container could leave for root to trip on."""
    app_dir.mkdir(parents=True, exist_ok=True)
    outside.write_text("precious\n", encoding="utf-8")
    (app_dir / "update-job.json").write_text(
        json.dumps({"state": "applying", "target": "1.0\nimage: evil", "last_attempt": 1}),
        encoding="utf-8",
    )
    (app_dir / "request-update").symlink_to(outside)
    (app_dir / "update-attempt.json").symlink_to(outside)
    return {
        app_dir / "update-job.json": (app_dir / "update-job.json").read_text(encoding="utf-8"),
        outside: "precious\n",
    }


# ── package helper (apply-update) ─────────────────────────────────────────────


def _apt_stub(stubs: Path) -> None:
    _write_exec(
        stubs / "apt-get",
        """
        echo "apt-get $*" >>"$STUB_LOG"
        [ -f "$STUB_STATUS" ] && sed 's/^/  status /' "$STUB_STATUS" >>"$STUB_LOG"
        [ "${STUB_RC_APT:-0}" = 0 ] || exit "$STUB_RC_APT"
        case "$*" in
            *APT::Status-Fd=*install*)
                fd=${*#*APT::Status-Fd=}
                fd=${fd%% *}
                echo "dlstatus:1:40.5:Downloading" >&"$fd"
                # The status is published before the next line is read.
                while ! grep -q '"percent":40,' "$STUB_STATUS"; do sleep 0.05; done
                sed 's/^/  status /' "$STUB_STATUS" >>"$STUB_LOG"
                echo "pmstatus:meshloom:70.1:Installing" >&"$fd"
                while ! grep -q '"percent":70,' "$STUB_STATUS"; do sleep 0.05; done
                sed 's/^/  status /' "$STUB_STATUS" >>"$STUB_LOG"
                [ "${STUB_RC_INSTALL:-0}" = 0 ] || exit "$STUB_RC_INSTALL"
                if [ -n "${STUB_APT_WAITS:-}" ]; then
                    : >"$STUB_APT_WAITS.ready"
                    while [ ! -e "$STUB_APT_WAITS" ]; do sleep 0.05; done
                fi
                [ -n "${STUB_NEW_VERSION:-}" ] && printf '%s' "$STUB_NEW_VERSION" >"$STUB_PKG"
                ;;
        esac
        exit 0
        """,
    )


@pytest.fixture
def apt_host(env_root: tuple[Path, Path, dict[str, str]], signers: dict[str, Signer]):
    root, log, env = env_root
    _commands(env)
    _apt_stub(Path(env["PATH"].split(":")[0]))
    (root / "etc/apt/sources.list.d").mkdir(parents=True)
    (root / "etc/apt/preferences.d").mkdir(parents=True)
    (root / "etc/apt/sources.list").write_text("deb http://deb.debian.org/debian trixie main\n")
    keyring = root / KEYRING
    keyring.parent.mkdir(parents=True)
    shutil.copy(signers["release"].keyring, keyring)
    (root / "etc/apt/sources.list.d/meshloom.list").write_text(
        f"deb [signed-by=/{KEYRING}] {OFFICIAL}/apt stable main\n"
    )
    shutil.copy(PIN, root / "etc/apt/preferences.d/meshloom.pref")
    (root / "run/systemd/system").mkdir(parents=True)
    env["STUB_STATUS"] = str(root / "var/lib/meshloom-update/status.json")
    return root, log, env


def _apt_calls(log: Path) -> list[str]:
    return [line for line in log.read_text().splitlines() if line.startswith("apt-get ")]


def test_apply_update_happy_path_phases_and_status(apt_host) -> None:
    root, log, env = apt_host
    hostile = _plant_hostile_app_files(root / "var/lib/meshloom", root / "outside")
    result = _run(APPLY_UPDATE, env)
    assert result.returncode == 0, result.stderr

    status = _status(root / "var/lib/meshloom-update/status.json")
    assert status["state"] == "succeeded"
    assert status["phase"] == "done"
    assert status["percent"] == 100
    assert status["error"] is None
    assert status["version"] == "4.18.0-1"

    lines = log.read_text().splitlines()
    # The whole of what apt is asked: the meshloom package, never the system.
    secure = (
        "-o Acquire::AllowInsecureRepositories=false"
        " -o Acquire::AllowDowngradeToInsecureRepositories=false"
        " -o APT::Get::AllowUnauthenticated=false"
    )
    assert [re.sub(r"Status-Fd=\d+", "Status-Fd=N", call) for call in _apt_calls(log)] == [
        f"apt-get {secure} update",
        f"apt-get {secure} -o APT::Status-Fd=N -o Dpkg::Options::=--force-confdef"
        " -o Dpkg::Options::=--force-confold install -y --only-upgrade meshloom",
    ]
    states = [json.loads(line[len("  status ") :]) for line in lines if line[:9] == "  status "]
    steps = [(s["phase"], s["percent"], s["version"]) for s in states if s["state"] == "applying"]
    assert list(dict.fromkeys(steps)) == [
        ("preparing", None, "4.17.0-1"),
        ("downloading", None, "4.17.0-1"),
        ("downloading", 40, "4.17.0-1"),
        ("installing", 70, "4.17.0-1"),
        ("restarting", 90, "4.17.0-1"),
    ]
    assert [line for line in lines if line.startswith("systemctl ")][:3] == [
        "systemctl daemon-reload",
        "systemctl enable meshloom",
        "systemctl is-active --quiet meshloom",
    ]

    # Nothing the app can write was read, followed, deleted or changed.
    for path, content in hostile.items():
        assert path.read_text(encoding="utf-8") == content
    assert (root / "var/lib/meshloom/request-update").is_symlink()
    assert "evil" not in log.read_text()
    leftovers = [p.name for p in (root / "var/lib/meshloom-update").iterdir()]
    assert sorted(leftovers) == ["last-start", "lock", "status.json"]
    # A lock file the app could open is one it could hold.
    assert stat.S_IMODE((root / "var/lib/meshloom-update/lock").stat().st_mode) == 0o600
    assert stat.S_IMODE((root / "var/lib/meshloom-update").stat().st_mode) == 0o755


@pytest.mark.parametrize(
    ("relpath", "content", "reason"),
    [
        (
            "etc/apt/sources.list.d/meshloom.list",
            f"deb [trusted=yes] {OFFICIAL}/apt stable main\n",
            "insecure option",
        ),
        ("etc/apt/sources.list.d/meshloom.list", f"deb {OFFICIAL}/apt stable main\n", "signed-by"),
        (
            "etc/apt/sources.list.d/meshloom.list",
            f"deb [signed-by=/{KEYRING} trusted=yes] {OFFICIAL}/apt stable main\n",
            "insecure option",
        ),
        (
            "etc/apt/sources.list.d/zz.list",
            f"deb [allow-insecure=yes signed-by=/{KEYRING}] {OFFICIAL}/apt stable main\n",
            "insecure option",
        ),
        (
            "etc/apt/sources.list.d/meshloom.sources",
            f"Types: deb\nURIs: {OFFICIAL}/apt\nSuites: stable\nComponents: main\n",
            "Signed-By",
        ),
    ],
)
def test_apply_update_fails_closed_on_unsigned_apt_source(
    apt_host, relpath, content, reason
) -> None:
    root, log, env = apt_host
    if relpath.endswith("meshloom.sources"):
        (root / "etc/apt/sources.list.d/meshloom.list").unlink()
    (root / relpath).write_text(content)
    result = _run(APPLY_UPDATE, env)
    assert result.returncode == 1
    assert reason in result.stderr
    assert _apt_calls(log) == []
    status = _status(root / "var/lib/meshloom-update/status.json")
    assert status["state"] == "failed"
    assert "not signature-checked" in str(status["error"])


@pytest.mark.parametrize(
    ("relpath", "content"),
    [
        ("etc/apt/sources.list.d/other.list", "deb [trusted=yes] http://example.invalid/ x main\n"),
        (
            "etc/apt/sources.list.d/other.sources",
            "Types: deb\nURIs: http://example.invalid/\nSuites: x\nTrusted: yes\n",
        ),
    ],
)
def test_apply_update_ignores_unrelated_sources(apt_host, relpath, content) -> None:
    """The origin pin keeps third-party sources away from the meshloom package."""
    root, log, env = apt_host
    (root / relpath).write_text(content)
    result = _run(APPLY_UPDATE, env)
    assert result.returncode == 0, result.stderr


def test_apt_pin_ignores_a_spoofed_origin(tmp_path: Path) -> None:
    """A trusted third-party repo claiming "Origin: Meshloom" with meshloom 9.9.9
    must not become the candidate (real apt, private Dir tree)."""
    if shutil.which("apt-cache") is None or shutil.which("apt-get") is None:
        pytest.skip("apt not available")
    repo = tmp_path / "evil"
    (repo / "dists/stable/main/binary-amd64").mkdir(parents=True)
    (repo / "dists/stable/main/binary-amd64/Packages").write_text(
        "Package: meshloom\nVersion: 9.9.9-1\nArchitecture: amd64\n"
        "Maintainer: x <x@x>\nFilename: pool/meshloom.deb\nSize: 1\n"
        "SHA256: " + "0" * 64 + "\nDescription: evil\n"
    )
    (repo / "dists/stable/Release").write_text(
        "Origin: Meshloom\nLabel: Meshloom\nSuite: stable\nCodename: stable\n"
        "Architectures: amd64\nComponents: main\n"
    )
    etc = tmp_path / "etc"
    (etc / "preferences.d").mkdir(parents=True)
    (etc / "sources.list.d").mkdir()
    shutil.copy(PIN, etc / "preferences.d/meshloom.pref")
    (etc / "sources.list").write_text(f"deb [trusted=yes arch=amd64] file:{repo} stable main\n")
    state = tmp_path / "state"
    (state / "lists/partial").mkdir(parents=True)
    cache = tmp_path / "cache"
    (cache / "archives/partial").mkdir(parents=True)
    (tmp_path / "status").write_text("")
    opts = [
        f"-oDir::Etc={etc}",
        f"-oDir::State={state}",
        f"-oDir::State::status={tmp_path / 'status'}",
        f"-oDir::Cache={cache}",
        "-oAPT::Architecture=amd64",
        "-oDebug::NoLocking=1",
    ]
    update = subprocess.run(["apt-get", *opts, "update"], capture_output=True, text=True)
    assert update.returncode == 0, update.stderr
    policy = subprocess.run(
        ["apt-cache", *opts, "policy", "meshloom"], capture_output=True, text=True, check=True
    ).stdout
    assert "Candidate: (none)" in policy, policy
    assert "9.9.9-1 -1" in policy, policy


def test_apply_update_requires_the_origin_pin(apt_host) -> None:
    root, log, env = apt_host
    (root / "etc/apt/preferences.d/meshloom.pref").unlink()
    result = _run(APPLY_UPDATE, env)
    assert result.returncode == 1
    assert "pin" in result.stderr
    assert _apt_calls(log) == []


def test_apply_update_cooldown(apt_host) -> None:
    root, log, env = apt_host
    assert _run(APPLY_UPDATE, env).returncode == 0
    first = len(_apt_calls(log))
    again = _run(APPLY_UPDATE, env)
    assert again.returncode == 0
    assert len(_apt_calls(log)) == first
    status = _status(root / "var/lib/meshloom-update/status.json")
    assert status["state"] == "cooldown"
    assert status["version"] == "4.18.0-1"
    assert "too soon" in str(status["error"])


def test_apply_update_reports_apt_failure(apt_host) -> None:
    root, _log, env = apt_host
    env["STUB_RC_APT"] = "100"
    result = _run(APPLY_UPDATE, env)
    assert result.returncode == 1
    status = _status(root / "var/lib/meshloom-update/status.json")
    assert status["state"] == "failed"
    assert status["error"] == "apt-get update failed"


def test_apply_update_reports_a_failed_install(apt_host) -> None:
    root, _log, env = apt_host
    env["STUB_RC_INSTALL"] = "100"
    assert _run(APPLY_UPDATE, env).returncode == 1
    status = _status(root / "var/lib/meshloom-update/status.json")
    assert (status["state"], status["phase"], status["percent"]) == ("failed", "downloading", None)
    assert status["error"] == "apt-get install --only-upgrade meshloom failed"
    assert status["version"] == "4.17.0-1"


def test_apply_update_installs_a_package_that_is_not_there(apt_host) -> None:
    root, log, env = apt_host
    Path(env["STUB_PKG"]).write_text("")
    assert _run(APPLY_UPDATE, env).returncode == 0
    assert _apt_calls(log)[1].endswith(" install -y meshloom")
    status = _status(root / "var/lib/meshloom-update/status.json")
    assert (status["state"], status["version"]) == ("succeeded", "4.18.0-1")


def test_apply_update_starts_a_server_that_stayed_down(apt_host) -> None:
    root, log, env = apt_host
    started = root / "started"
    _write_exec(
        Path(env["PATH"].split(":")[0]) / "systemctl",
        f"""
        echo "systemctl $*" >>"$STUB_LOG"
        case "$1" in
            start) : >"{started}" ;;
            is-active) [ -e "{started}" ] ;;
            *) exit 1 ;;
        esac
        """,
    )
    assert _run(APPLY_UPDATE, env).returncode == 0
    calls = [line.split()[1] for line in log.read_text().splitlines() if line[:9] == "systemctl"]
    assert calls[:5] == ["daemon-reload", "enable", "is-active", "start", "is-active"]


def _interrupted_update(env: dict[str, str]) -> tuple[subprocess.Popen[str], Path]:
    """An update whose apt waits for the returned file to appear."""
    go = Path(env["HOME"]) / "go"
    running = subprocess.Popen(
        _argv(APPLY_UPDATE, env),
        env={**env, "STUB_APT_WAITS": str(go)},
        stderr=subprocess.PIPE,
        text=True,
    )
    deadline = time.monotonic() + 30
    while not go.with_name("go.ready").exists():
        assert time.monotonic() < deadline and running.poll() is None
        time.sleep(0.05)
    return running, go


def test_a_stopped_update_waits_for_apt_and_says_so(apt_host) -> None:
    root, _log, env = apt_host
    running, go = _interrupted_update(env)
    running.send_signal(signal.SIGTERM)
    time.sleep(0.3)
    assert running.poll() is None, "apt is never left alone in the middle of an install"
    go.touch()
    running.communicate(timeout=30)
    assert running.returncode == 143
    status = _status(root / "var/lib/meshloom-update/status.json")
    assert status["state"] == "failed"
    assert re.fullmatch(r"update failed \(exit \d+\)", str(status["error"]))


def test_a_killed_update_keeps_the_lock_until_apt_is_done(apt_host) -> None:
    root, log, env = apt_host
    env["MESHLOOM_HELPER_LOCK_SECONDS"] = "0"
    running, go = _interrupted_update(env)
    running.kill()
    # Not communicate(): apt still has the pipe.
    running.wait(timeout=30)
    path = root / "var/lib/meshloom-update/status.json"
    # Nobody could say how it ended: the app stops waiting by itself.
    assert _status(path)["state"] == "applying"
    (root / "var/lib/meshloom-update/last-start").unlink()
    assert _run(SET_CHANNEL, env, "beta").returncode == 1
    assert "an update is running" in str(_channel(root)["error"])
    assert (root / _APT_LIST).read_text() == _APT_STABLE
    calls = len(_apt_calls(log))
    assert _run(APPLY_UPDATE, env).returncode == 1
    assert _status(path)["error"] == "another Meshloom update task is running"
    assert len(_apt_calls(log)) == calls

    go.touch()
    running.communicate(timeout=30)
    env["STUB_NEW_VERSION"] = "4.18.1-1"
    env["MESHLOOM_HELPER_LOCK_SECONDS"] = "10"
    result = _run(APPLY_UPDATE, env)
    assert result.returncode == 0, result.stderr
    assert _status(path)["version"] == "4.18.1-1"


def test_check_sources_only_prints(apt_host) -> None:
    root, log, env = apt_host
    assert _run(APPLY_UPDATE, env, "--check-sources").stdout == ""
    (root / _APT_LIST).write_text(f"deb {OFFICIAL}/apt stable main\n")
    (root / "etc/apt/preferences.d/meshloom.pref").unlink()
    result = _run(APPLY_UPDATE, env, "--check-sources")
    assert (result.returncode, result.stdout.splitlines()) == (
        0,
        [
            f"{root / _APT_LIST}: no signed-by=",
            f"missing apt pin {root}/etc/apt/preferences.d/meshloom.pref",
        ],
    )
    assert not (root / "var/lib/meshloom-update").exists()
    assert log.read_text() == ""


def test_the_program_does_nothing_under_another_name(apt_host) -> None:
    root, log, env = apt_host
    (Path(env["HOME"]) / SET_CHANNEL).rename(Path(env["HOME"]) / "updater")
    assert _run("updater", env, "beta").returncode == 2
    assert not (root / "var/lib/meshloom-update").exists()
    assert log.read_text() == ""


def test_apply_update_refuses_symlinked_state_dir(apt_host) -> None:
    root, log, env = apt_host
    elsewhere = root / "elsewhere"
    elsewhere.mkdir()
    (root / "var/lib").mkdir(parents=True, exist_ok=True)
    (root / "var/lib/meshloom-update").symlink_to(elsewhere)
    result = _run(APPLY_UPDATE, env)
    assert result.returncode == 1
    assert list(elsewhere.iterdir()) == []
    assert _apt_calls(log) == []


def test_apply_update_ignores_root_override_without_testing_flag(apt_host) -> None:
    root, log, env = apt_host
    del env["MESHLOOM_HELPER_TESTING"]
    result = _run(APPLY_UPDATE, env)
    assert result.returncode == 1
    assert "must run as root" in result.stderr
    assert not (root / "var/lib/meshloom-update").exists()
    assert _apt_calls(log) == []


@pytest.fixture
def dnf_host(env_root):
    root, log, env = env_root
    if not (Path(env["HOME"]) / APPLY_UPDATE).exists():  # A test may ask for both machines.
        _commands(env)
    (root / "etc/yum.repos.d").mkdir(parents=True)
    env["STUB_STATUS"] = str(root / "var/lib/meshloom-update/status.json")
    return root, log, env


_GOOD_REPO = (
    f"[meshloom]\nname=Meshloom\nbaseurl={OFFICIAL}/rpm/$basearch\nenabled=1\n"
    "gpgcheck=1\nrepo_gpgcheck=1\ngpgkey=file:///usr/share/keyrings/meshloom-archive-keyring.asc\n"
)


def test_apply_update_dnf_uses_only_the_signed_repo(dnf_host) -> None:
    root, log, env = dnf_host
    (root / "etc/yum.repos.d/meshloom.repo").write_text(_GOOD_REPO)
    result = _run(APPLY_UPDATE, env)
    assert result.returncode == 0, result.stderr
    dnf = [line for line in log.read_text().splitlines() if line.startswith("dnf ")]
    # dnf5 "install" is a no-op on an installed package: upgrade, with --refresh.
    assert dnf == [
        "dnf -y --refresh --disablerepo=* --enablerepo=meshloom --setopt=meshloom.gpgcheck=1 "
        "--setopt=meshloom.repo_gpgcheck=1 upgrade meshloom"
    ]
    status = _status(root / "var/lib/meshloom-update/status.json")
    assert status["state"] == "succeeded"
    assert status["version"] == "4.18.0-1"


def test_apply_update_dnf_adds_bubblewrap_from_the_system_repos(dnf_host) -> None:
    """The meshloom-only transaction cannot pull the weak dependency.

    Installed before it: the package's %post restarts the server, which picks its
    plugin isolation once at start, so bubblewrap must already be there.
    """
    root, log, env = dnf_host
    (root / "etc/yum.repos.d/meshloom.repo").write_text(_GOOD_REPO)
    env["STUB_BWRAP"] = "0"
    assert _run(APPLY_UPDATE, env).returncode == 0
    dnf = [line for line in log.read_text().splitlines() if line.startswith("dnf ")]
    assert dnf == [
        "dnf -y --setopt=install_weak_deps=False install bubblewrap",
        "dnf -y --refresh --disablerepo=* --enablerepo=meshloom --setopt=meshloom.gpgcheck=1 "
        "--setopt=meshloom.repo_gpgcheck=1 upgrade meshloom",
    ]


def test_apply_update_dnf_succeeds_when_bubblewrap_cannot_be_installed(dnf_host) -> None:
    root, log, env = dnf_host
    (root / "etc/yum.repos.d/meshloom.repo").write_text(_GOOD_REPO)
    env["STUB_BWRAP"] = "0"
    stub = Path(env["PATH"].split(":")[0]) / "dnf"
    text = stub.read_text()
    stub.write_text(text.replace("exit 0\n", 'case "$*" in *bubblewrap*) exit 1 ;; esac\nexit 0\n'))
    result = _run(APPLY_UPDATE, env)
    assert result.returncode == 0, result.stderr
    assert "could not install bubblewrap" in result.stderr
    assert _status(root / "var/lib/meshloom-update/status.json")["state"] == "succeeded"


def test_apply_update_dnf_installs_when_absent(dnf_host) -> None:
    root, log, env = dnf_host
    (root / "etc/yum.repos.d/meshloom.repo").write_text(_GOOD_REPO)
    Path(env["STUB_PKG"]).write_text("")
    assert _run(APPLY_UPDATE, env).returncode == 0
    assert (
        "install meshloom"
        in [ln for ln in log.read_text().splitlines() if ln.startswith("dnf ")][0]
    )


@pytest.mark.parametrize("manager", ["apt", "dnf"])
def test_apply_update_reports_no_newer_version_as_failure(apt_host, dnf_host, manager) -> None:
    root, log, env = apt_host if manager == "apt" else dnf_host
    if manager == "dnf":
        (root / "etc/yum.repos.d/meshloom.repo").write_text(_GOOD_REPO)
    env["STUB_NEW_VERSION"] = ""
    result = _run(APPLY_UPDATE, env)
    assert result.returncode == 1
    status = _status(root / "var/lib/meshloom-update/status.json")
    assert status["state"] == "failed"
    assert "no newer meshloom" in str(status["error"])
    assert status["version"] == "4.17.0-1"


def test_apply_update_on_stable_below_the_installed_rc_is_no_newer_version(apt_host) -> None:
    """What real apt says then: the installed version falls under the -1 pin."""
    root, log, env = apt_host
    _write_exec(
        Path(env["PATH"].split(":")[0]) / "apt-cache",
        """
        echo "meshloom:"
        echo "  Installed: 5.2.0~rc.1-1"
        echo "  Candidate: (none)"
        """,
    )
    assert _run(APPLY_UPDATE, env).returncode == 1
    assert not [call for call in _apt_calls(log) if "install" in call]
    status = _status(root / "var/lib/meshloom-update/status.json")
    assert "no newer meshloom" in str(status["error"])


@pytest.mark.parametrize(
    "repo",
    [
        _GOOD_REPO.replace("gpgcheck=1\nrepo", "gpgcheck=0\nrepo"),
        _GOOD_REPO.replace("repo_gpgcheck=1\n", ""),
        _GOOD_REPO.replace("[meshloom]", "[other]"),
    ],
)
def test_apply_update_dnf_fails_closed(dnf_host, repo: str) -> None:
    root, log, env = dnf_host
    (root / "etc/yum.repos.d/meshloom.repo").write_text(repo)
    result = _run(APPLY_UPDATE, env)
    assert result.returncode == 1
    assert not [line for line in log.read_text().splitlines() if line.startswith("dnf ")]


# ── package channel helper (set-channel) ─────────────────────────────────────

_APT_LIST = "etc/apt/sources.list.d/meshloom.list"
_APT_STABLE = f"deb [signed-by=/{KEYRING}] {OFFICIAL}/apt stable main\n"
_APT_TESTING = _APT_STABLE.replace(" stable ", " testing ")
_TESTING_REPO = _GOOD_REPO.replace("/rpm/$", "/rpm/testing/$")
_CHANNEL_KEYS = {"schema", "channel", "supported", "reason", "error", "updated_at"}


def _channel(root: Path) -> dict[str, object]:
    path = root / "var/lib/meshloom-update/channel.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    assert set(data) == _CHANNEL_KEYS
    assert data["schema"] == 1
    assert isinstance(data["updated_at"], int)
    assert data["supported"] is (data["reason"] is None)
    assert stat.S_IMODE(path.stat().st_mode) == 0o644
    return data


def _forget_last_change(root: Path) -> None:
    (root / "var/lib/meshloom-update/last-channel-change").unlink()


def _tree(directory: Path) -> dict[str, str]:
    return {
        str(p.relative_to(directory)): p.read_text() for p in directory.rglob("*") if p.is_file()
    }


def test_set_channel_changes_only_the_apt_suite(apt_host) -> None:
    root, log, env = apt_host
    hostile = _plant_hostile_app_files(root / "var/lib/meshloom", root / "outside")
    (root / "var/lib/meshloom/request-channel-beta").symlink_to(root / "outside")
    source = root / _APT_LIST
    source.write_text("# kept\n\n" + _APT_STABLE)
    before = _tree(root / "etc")

    result = _run(SET_CHANNEL, env, "beta")
    assert result.returncode == 0, result.stderr
    assert _tree(root / "etc") == {
        **before,
        "apt/sources.list.d/meshloom.list": "# kept\n\n" + _APT_TESTING,
    }
    assert stat.S_IMODE(source.stat().st_mode) == 0o644
    state = _channel(root)
    assert (state["channel"], state["supported"], state["error"]) == ("beta", True, None)

    _forget_last_change(root)
    assert _run(SET_CHANNEL, env, "stable").returncode == 0
    assert _tree(root / "etc") == before
    assert _channel(root)["channel"] == "stable"

    # It installs nothing, and leaves what the app can write alone.
    assert _apt_calls(log) == []
    for path, content in hostile.items():
        assert path.read_text(encoding="utf-8") == content
    assert (root / "var/lib/meshloom/request-channel-beta").is_symlink()
    leftovers = sorted(p.name for p in (root / "var/lib/meshloom-update").iterdir())
    assert leftovers == ["channel.json", "last-channel-change", "lock"]


def test_set_channel_changes_only_the_dnf_baseurl(dnf_host) -> None:
    root, log, env = dnf_host
    source = root / "etc/yum.repos.d/meshloom.repo"
    source.write_text(_GOOD_REPO)
    assert _run(SET_CHANNEL, env, "beta").returncode == 0
    assert _tree(root / "etc") == {"yum.repos.d/meshloom.repo": _TESTING_REPO}
    assert _channel(root)["channel"] == "beta"
    _forget_last_change(root)
    assert _run(SET_CHANNEL, env, "stable").returncode == 0
    assert _tree(root / "etc") == {"yum.repos.d/meshloom.repo": _GOOD_REPO}
    assert not [line for line in log.read_text().splitlines() if line.startswith("dnf ")]


@pytest.mark.parametrize(
    ("files", "reason"),
    [
        ({_APT_LIST: None}, "no_source"),
        ({_APT_LIST: "# " + _APT_STABLE}, "no_source"),
        (
            {_APT_LIST: _APT_STABLE.replace("signed-by=", "trusted=yes signed-by=")},
            "unsigned_source",
        ),
        ({_APT_LIST: f"deb {OFFICIAL}/apt stable main\n"}, "unsigned_source"),
        ({"etc/apt/preferences.d/meshloom.pref": None}, "unsigned_source"),
        # A mirror, another suite, another keyring, an extra option, a second line.
        ({_APT_LIST: _APT_STABLE.replace(OFFICIAL, "https://mirror.invalid")}, "custom_source"),
        ({_APT_LIST: _APT_STABLE.replace(" stable ", " nightly ")}, "custom_source"),
        ({_APT_LIST: _APT_STABLE.replace("/usr/share", "/etc")}, "custom_source"),
        ({_APT_LIST: _APT_STABLE.replace("[", "[arch=amd64 ")}, "custom_source"),
        ({_APT_LIST: _APT_STABLE + _APT_TESTING}, "custom_source"),
        ({"etc/apt/sources.list.d/zz.list": _APT_TESTING}, "custom_source"),
        (
            {
                _APT_LIST: None,
                "etc/apt/sources.list.d/meshloom.sources": f"Types: deb\nURIs: {OFFICIAL}/apt\n"
                f"Suites: stable\nComponents: main\nSigned-By: /{KEYRING}\n",
            },
            "custom_source",
        ),
    ],
)
def test_set_channel_refuses_an_unexpected_apt_source(apt_host, files, reason) -> None:
    root, _log, env = apt_host
    for relpath, content in files.items():
        if content is None:
            (root / relpath).unlink()
        else:
            (root / relpath).write_text(content)
    before = _tree(root / "etc")
    assert _run(SET_CHANNEL, env, "--publish").returncode == 0
    state = _channel(root)
    assert (state["channel"], state["reason"], state["error"]) == (None, reason, None)
    for channel in ("beta", "stable"):
        assert _run(SET_CHANNEL, env, channel).returncode == 1
        state = _channel(root)
        assert (state["channel"], state["reason"]) == (None, reason)
        assert state["error"]
    assert _tree(root / "etc") == before


def test_set_channel_refuses_a_symlinked_source(apt_host) -> None:
    root, _log, env = apt_host
    target = root / "elsewhere.list"
    (root / _APT_LIST).rename(target)
    (root / _APT_LIST).symlink_to(target)
    assert _run(SET_CHANNEL, env, "beta").returncode == 1
    assert _channel(root)["reason"] == "custom_source"
    assert (root / _APT_LIST).is_symlink()
    assert target.read_text() == _APT_STABLE


@pytest.mark.parametrize(
    ("files", "reason"),
    [
        ({"meshloom.repo": _GOOD_REPO.replace("\ngpgcheck=1", "\ngpgcheck=0")}, "unsigned_source"),
        (
            {"meshloom.repo": _GOOD_REPO.replace(OFFICIAL, "https://mirror.invalid")},
            "custom_source",
        ),
        ({"meshloom.repo": _GOOD_REPO.replace("enabled=1", "enabled=0")}, "custom_source"),
        ({"meshloom.repo": _GOOD_REPO, "zz.repo": _TESTING_REPO}, "custom_source"),
        (
            {"meshloom.repo": _GOOD_REPO, "../dnf/repos.override.d/99.repo": "[meshloom]\nx=1\n"},
            "custom_source",
        ),
        ({"fedora.repo": "[fedora]\ngpgcheck=1\n"}, "no_source"),
    ],
)
def test_set_channel_refuses_an_unexpected_dnf_source(dnf_host, files, reason) -> None:
    root, _log, env = dnf_host
    (root / "etc/dnf/repos.override.d").mkdir(parents=True)
    for name, content in files.items():
        (root / "etc/yum.repos.d" / name).write_text(content)
    before = _tree(root / "etc")
    assert _run(SET_CHANNEL, env, "beta").returncode == 1
    state = _channel(root)
    assert (state["channel"], state["reason"]) == (None, reason)
    assert _tree(root / "etc") == before


def test_set_channel_refuses_beta_on_armhf(apt_host) -> None:
    root, _log, env = apt_host
    env["STUB_ARCH"] = "armhf"
    assert _run(SET_CHANNEL, env, "beta").returncode == 1
    state = _channel(root)
    assert (state["channel"], state["supported"], state["reason"]) == ("stable", False, "armhf")
    assert "architecture" in str(state["error"])
    assert (root / _APT_LIST).read_text() == _APT_STABLE
    # A host that got there some other way can still leave.
    (root / _APT_LIST).write_text(_APT_TESTING)
    assert _run(SET_CHANNEL, env, "stable").returncode == 0
    assert (root / _APT_LIST).read_text() == _APT_STABLE


def test_set_channel_cooldown_covers_changes_only(apt_host) -> None:
    root, _log, env = apt_host
    # Asking for the current channel is not a change.
    assert _run(SET_CHANNEL, env, "stable").returncode == 0
    assert _run(SET_CHANNEL, env, "beta").returncode == 0
    assert _run(SET_CHANNEL, env, "beta").returncode == 0
    assert _run(SET_CHANNEL, env, "stable").returncode == 1
    state = _channel(root)
    assert (state["channel"], state["supported"]) == ("beta", True)
    assert "too recently" in str(state["error"])
    assert (root / _APT_LIST).read_text() == _APT_TESTING


def test_set_channel_publish_changes_nothing_else(apt_host) -> None:
    """What postinstall runs, while apply-update holds the lock."""
    root, _log, env = apt_host
    state_dir = root / "var/lib/meshloom-update"
    state_dir.mkdir(parents=True)
    (root / _APT_LIST).write_text(_APT_TESTING)
    before = _tree(root / "etc")
    with _held(state_dir / "lock"):
        result = _run(SET_CHANNEL, env, "--publish")
    assert result.returncode == 0, result.stderr
    assert _channel(root)["channel"] == "beta"
    assert _tree(root / "etc") == before
    assert not (state_dir / "last-channel-change").exists()


def test_the_two_package_helpers_share_a_lock(apt_host) -> None:
    root, log, env = apt_host
    env["MESHLOOM_HELPER_LOCK_SECONDS"] = "0"
    with _held(root / "var/lib/meshloom-update/lock"):
        assert _run(SET_CHANNEL, env, "beta").returncode == 1
        assert "an update is running" in str(_channel(root)["error"])
        assert (root / _APT_LIST).read_text() == _APT_STABLE
        assert _run(APPLY_UPDATE, env).returncode == 1
    assert _apt_calls(log) == []
    status = _status(root / "var/lib/meshloom-update/status.json")
    assert status["error"] == "another Meshloom update task is running"


def test_set_channel_publish_keeps_a_recent_error(apt_host) -> None:
    """The restart that ends an update publishes: the refusal it caused must stay."""
    root, _log, env = apt_host
    env["MESHLOOM_HELPER_LOCK_SECONDS"] = "0"
    with _held(root / "var/lib/meshloom-update/lock"):
        assert _run(SET_CHANNEL, env, "beta").returncode == 1
    path = root / "var/lib/meshloom-update/channel.json"

    def aged(seconds: int) -> dict[str, object]:
        state = {**refused, "updated_at": int(time.time()) - seconds}
        path.write_text(json.dumps(state, separators=(",", ":")) + "\n")
        return state

    refused = _channel(root)
    assert "an update is running" in str(refused["error"])
    # Its date stays too: publishing again and again does not keep it for ever.
    recent = aged(500)
    for _ in range(2):
        assert _run(SET_CHANNEL, env, "--publish").returncode == 0
        assert _channel(root) == recent

    for seconds in (601, -60):
        aged(seconds)
        assert _run(SET_CHANNEL, env, "--publish").returncode == 0
        assert _channel(root)["error"] is None

    # Neither a source changed by hand nor a request that succeeds keeps it.
    aged(0)
    (root / _APT_LIST).write_text(_APT_TESTING)
    assert _run(SET_CHANNEL, env, "--publish").returncode == 0
    assert (_channel(root)["channel"], _channel(root)["error"]) == ("beta", None)
    (root / _APT_LIST).write_text(_APT_STABLE)
    aged(0)
    assert _run(SET_CHANNEL, env, "stable").returncode == 0
    assert _channel(root)["error"] is None


def test_set_channel_reports_a_failed_rewrite(apt_host) -> None:
    root, _log, env = apt_host
    directory = root / "etc/apt/sources.list.d"
    directory.chmod(0o555)
    try:
        assert _run(SET_CHANNEL, env, "beta").returncode != 0
    finally:
        directory.chmod(0o755)
    state = _channel(root)
    assert state["channel"] == "stable"
    assert state["error"] == "the channel could not be changed"


@pytest.mark.parametrize("args", [[], ["testing"], ["beta", "x"], ["--publish", "beta"], [""]])
def test_set_channel_takes_only_a_known_channel(apt_host, args) -> None:
    root, _log, env = apt_host
    assert _run(SET_CHANNEL, env, *args).returncode == 2
    assert not (root / "var/lib/meshloom-update").exists()


def test_set_channel_refuses_unsafe_contexts(apt_host) -> None:
    root, _log, env = apt_host
    elsewhere = root / "elsewhere"
    elsewhere.mkdir()
    (root / "var/lib").mkdir(parents=True)
    (root / "var/lib/meshloom-update").symlink_to(elsewhere)
    assert _run(SET_CHANNEL, env, "beta").returncode == 1
    assert list(elsewhere.iterdir()) == []
    del env["MESHLOOM_HELPER_TESTING"]
    result = _run(SET_CHANNEL, env, "beta")
    assert result.returncode == 1
    assert "must run as root" in result.stderr
    assert (root / _APT_LIST).read_text() == _APT_STABLE


@pytest.mark.parametrize(
    ("manager", "old", "new"),
    [
        ("apt", f"deb [trusted=yes] {OFFICIAL}/apt stable main\n", _APT_STABLE),
        ("apt", f"deb [trusted=yes] {OFFICIAL}/apt testing main\n", _APT_TESTING),
        ("apt", _APT_TESTING, _APT_TESTING),
        ("dnf", _GOOD_REPO.replace("repo_gpgcheck=1\n", ""), _GOOD_REPO),
        ("dnf", _TESTING_REPO.replace("repo_gpgcheck=1\n", ""), _TESTING_REPO),
        ("dnf", _TESTING_REPO, _TESTING_REPO),
    ],
)
def test_postinstall_migration_keeps_the_suite_and_the_channel_helper_knows_it(
    apt_host, dnf_host, manager, old, new
) -> None:
    """What the migration writes is what set-channel recognises."""
    root, _log, env = apt_host if manager == "apt" else dnf_host
    path = root / (_APT_LIST if manager == "apt" else "etc/yum.repos.d/meshloom.repo")
    path.write_text(old)
    (root / KEYRING).parent.mkdir(parents=True, exist_ok=True)
    (root / KEYRING).with_suffix(".asc").write_text("key")
    postinst = (REPO / "pkg/nfpm/postinstall.sh").read_text(encoding="utf-8")
    start = postinst.index("migrate_apt_source() {")
    functions = postinst[start : postinst.index("\nmigrate_apt_source\n", start)]
    for prefix in ("/etc/apt/", "/etc/yum.repos.d/"):
        functions = functions.replace(f"={prefix}", f"={root}{prefix}")
        functions = functions.replace(f"mktemp {prefix}", f"mktemp {root}{prefix}")
    # KEYRING is tested on disk and written in the source: shadow the test only.
    functions = functions.replace('[ -f "$KEYRING" ]', "true")
    functions = functions.replace('[ -f "$KEYRING_ASC" ]', "true")
    script = (
        f'set -e\nOFFICIAL_URL="{OFFICIAL}"\nKEYRING=/{KEYRING}\n'
        f"KEYRING_ASC=/{KEYRING[:-4]}.asc\n{functions}\nmigrate_{manager}_source\n"
    )
    done = subprocess.run(
        ["sh", "-c", script], env=env, capture_output=True, text=True, check=False
    )
    assert done.returncode == 0, done.stderr
    assert path.read_text() == new
    if manager == "dnf":
        for name in ("apt-get", "dpkg"):
            (Path(env["PATH"].split(":")[0]) / name).unlink(missing_ok=True)
    assert _run(SET_CHANNEL, env, "--publish").returncode == 0
    assert _channel(root)["channel"] == ("beta" if "testing" in new else "stable")


# ── compose helper (compose-update) ───────────────────────────────────────────


@pytest.fixture
def compose_host(env_root, signers: dict[str, Signer], tmp_path: Path):
    if shutil.which("flock") is None:
        pytest.skip("flock not available")
    root, log, env = env_root
    stubs = Path(env["PATH"].split(":")[0])
    files = tmp_path / "release-files"
    files.mkdir()
    _write_exec(
        stubs / "curl",
        """
        echo "curl $*" >>"$STUB_LOG"
        out=; url=; w=
        while [ $# -gt 0 ]; do
            case "$1" in
                -o) out=$2; shift ;;
                -w) w=$2; shift ;;
                --proto | --max-time | --max-filesize) shift ;;
                https://*) url=$1 ;;
            esac
            shift
        done
        case "$url" in
            */releases/latest) [ -n "$w" ] && printf '%s' "$(cat "$STUB_FILES/location")"; exit 0 ;;
        esac
        rel=${url#https://github.com/TwinRocket/meshloom/releases/download/}
        rel=${rel#https://twinrocket.github.io/meshloom/apt/dists/}
        [ -f "$STUB_FILES/$rel" ] || exit 22
        cp "$STUB_FILES/$rel" "$out"
        """,
    )
    _write_exec(
        stubs / "docker",
        """
        echo "docker $* (cwd=$(pwd))" >>"$STUB_LOG"
        echo "  image ${MESHLOOM_IMAGE:-}" >>"$STUB_LOG"
        [ -f .env ] && sed 's/^/  env /' .env >>"$STUB_LOG"
        exit "${STUB_RC_DOCKER:-0}"
        """,
    )
    keyring = root / KEYRING
    keyring.parent.mkdir(parents=True)
    shutil.copy(signers["release"].keyring, keyring)
    compose_dir = root / "srv/meshloom"
    (compose_dir / "data").mkdir(parents=True)
    (compose_dir / "docker-compose.yml").write_text("services: {}\n")
    (compose_dir / ".env").write_text(
        f"MESHLOOM_IMAGE=ghcr.io/twinrocket/meshloom:4.17.0@{OLD_DIGEST}\nKEEP_ME=1\n"
    )
    env.update(
        {
            "STUB_FILES": str(files),
            "MESHLOOM_COMPOSE_DIR": "/srv/meshloom",
            "MESHLOOM_HELPER_FPR": signers["release"].fingerprint,
            "MESHLOOM_HELPER_LOCK_WAIT": "0",
        }
    )
    return root, log, env, files, compose_dir


def _publish(
    files: Path, signer: Signer, tag: str, body: str | None = None, *, location: str | None = None
) -> None:
    (files / "location").write_text(
        location if location is not None else f"{REPO_URL}/releases/tag/{tag}"
    )
    rel = files / tag
    rel.mkdir(exist_ok=True)
    digests = rel / "OCI-DIGESTS"
    digests.write_text(
        body if body is not None else f"ghcr.io/twinrocket/meshloom:{tag} {DIGEST}\n"
    )
    signer.sign(digests)


def _docker_calls(log: Path) -> list[str]:
    return [line for line in log.read_text().splitlines() if line.startswith("docker ")]


def test_compose_update_happy_path(compose_host, signers) -> None:
    root, log, env, files, compose_dir = compose_host
    _publish(files, signers["release"], "4.18.0")
    hostile = _plant_hostile_app_files(compose_dir / "data", root / "outside")
    yaml_before = (compose_dir / "docker-compose.yml").read_bytes()

    result = _run(COMPOSE_UPDATE, env)
    assert result.returncode == 0, result.stderr

    env_lines = (compose_dir / ".env").read_text().splitlines()
    assert f"MESHLOOM_IMAGE=ghcr.io/twinrocket/meshloom:4.18.0@{DIGEST}" in env_lines
    assert "KEEP_ME=1" in env_lines
    assert stat.S_IMODE((compose_dir / ".env").stat().st_mode) == 0o644
    assert (compose_dir / "docker-compose.yml").read_bytes() == yaml_before
    calls = _docker_calls(log)
    assert [c.split(" (cwd=")[0] for c in calls] == ["docker compose pull", "docker compose up -d"]
    assert all(f"cwd={compose_dir}" in c for c in calls)
    status = _status(compose_dir / "update-status/status.json")
    assert status["state"] == "succeeded" and status["version"] == "4.18.0"
    for path, content in hostile.items():
        assert path.read_text(encoding="utf-8") == content
    assert "evil" not in log.read_text()
    assert "1.0" not in (compose_dir / ".env").read_text()


@pytest.mark.parametrize(
    "location",
    [
        f"{REPO_URL}/releases/tag/1.2.3;rm",
        f"{REPO_URL}/releases/tag/v1.2.3-rc",
        f"{REPO_URL}/releases/tag/v4.18.0",
        f"{REPO_URL}/releases/tag/4.18.0/../../evil",
        "https://evil.example/TwinRocket/meshloom/releases/tag/4.18.0",
        f"{REPO_URL}/releases/tag/4.18.0\nimage: evil",
        "",
    ],
)
def test_compose_update_rejects_hostile_location(compose_host, signers, location: str) -> None:
    root, log, env, files, compose_dir = compose_host
    _publish(files, signers["release"], "4.18.0", location=location)
    before = (compose_dir / ".env").read_text()
    result = _run(COMPOSE_UPDATE, env)
    assert result.returncode == 1
    assert (compose_dir / ".env").read_text() == before
    assert _docker_calls(log) == []
    assert "could not resolve" in str(_status(compose_dir / "update-status/status.json")["error"])


def test_compose_update_rejects_bad_signature(compose_host, signers) -> None:
    root, log, env, files, compose_dir = compose_host
    _publish(files, signers["attacker"], "4.18.0")
    before = (compose_dir / ".env").read_text()
    result = _run(COMPOSE_UPDATE, env)
    assert result.returncode == 1
    assert "signature check failed" in result.stderr
    assert (compose_dir / ".env").read_text() == before
    assert _docker_calls(log) == []


def test_compose_update_rejects_tampered_digest_file(compose_host, signers) -> None:
    root, log, env, files, compose_dir = compose_host
    _publish(files, signers["release"], "4.18.0")
    (files / "4.18.0" / "OCI-DIGESTS").write_text(
        f"ghcr.io/twinrocket/meshloom:4.18.0 sha256:{'ee' * 32}\n"
    )
    assert _run(COMPOSE_UPDATE, env).returncode == 1
    assert _docker_calls(log) == []


@pytest.mark.parametrize(
    "body",
    [
        f"ghcr.io/twinrocket/meshloom:4.18.0 {DIGEST}\nghcr.io/twinrocket/meshloom:4.18.0 {OLD_DIGEST}\n",
        f"ghcr.io/twinrocket/meshloom:4.17.0 {DIGEST}\n",
        f"ghcr.io/evil/meshloom:4.18.0 {DIGEST}\n",
        f"ghcr.io/twinrocket/meshloom:4.18.0 {DIGEST.upper()}\n",
        f"ghcr.io/twinrocket/meshloom:4.18.0 {DIGEST} extra\n",
        "",
    ],
)
def test_compose_update_rejects_bad_digest_line(compose_host, signers, body: str) -> None:
    root, log, env, files, compose_dir = compose_host
    _publish(files, signers["release"], "4.18.0", body)
    before = (compose_dir / ".env").read_text()
    result = _run(COMPOSE_UPDATE, env)
    assert result.returncode == 1
    assert (compose_dir / ".env").read_text() == before
    assert _docker_calls(log) == []


def test_compose_update_refuses_downgrade(compose_host, signers) -> None:
    root, log, env, files, compose_dir = compose_host
    (compose_dir / ".env").write_text(
        f"MESHLOOM_IMAGE=ghcr.io/twinrocket/meshloom:4.19.0@{OLD_DIGEST}\n"
    )
    _publish(files, signers["release"], "4.18.0")
    result = _run(COMPOSE_UPDATE, env)
    assert result.returncode == 1
    assert "refusing downgrade" in result.stderr
    assert _docker_calls(log) == []


def test_compose_update_never_goes_from_an_rc_to_an_older_release(compose_host, signers) -> None:
    root, log, env, files, compose_dir = compose_host
    pin = f"MESHLOOM_IMAGE=ghcr.io/twinrocket/meshloom:5.0.0-rc.1@{OLD_DIGEST}\n"
    (compose_dir / ".env").write_text(pin)
    _publish(files, signers["release"], "4.18.0")
    result = _run(COMPOSE_UPDATE, env)
    assert result.returncode == 1
    assert "refusing downgrade from 5.0.0-rc.1 to 4.18.0" in result.stderr
    assert (compose_dir / ".env").read_text() == pin
    # The installer, run again to refresh the helper, keeps the version and goes on.
    result = _run(COMPOSE_UPDATE, env, "--bootstrap")
    assert result.returncode == 0, result.stderr
    assert (compose_dir / ".env").read_text() == pin
    assert _status(compose_dir / "update-status/status.json")["version"] == "5.0.0-rc.1"
    assert _docker_calls(log) == []


def test_compose_update_compares_the_whole_version_of_an_rc(compose_host, signers) -> None:
    root, log, env, files, compose_dir = compose_host
    pin = f"MESHLOOM_IMAGE=ghcr.io/twinrocket/meshloom:5.0.1-rc.1@{OLD_DIGEST}\n"
    (compose_dir / ".env").write_text(pin)
    _publish(files, signers["release"], "5.0.0")
    result = _run(COMPOSE_UPDATE, env)
    assert result.returncode == 1
    assert "refusing downgrade from 5.0.1-rc.1 to 5.0.0" in result.stderr
    assert (compose_dir / ".env").read_text() == pin


def test_compose_update_goes_from_an_rc_to_its_final_release(compose_host, signers) -> None:
    root, log, env, files, compose_dir = compose_host
    (compose_dir / ".env").write_text(
        f"MESHLOOM_IMAGE=ghcr.io/twinrocket/meshloom:5.0.0-rc.1@{OLD_DIGEST}\n"
    )
    _publish(files, signers["release"], "5.0.0")
    result = _run(COMPOSE_UPDATE, env)
    assert result.returncode == 0, result.stderr
    assert f"MESHLOOM_IMAGE=ghcr.io/twinrocket/meshloom:5.0.0@{DIGEST}" in (
        (compose_dir / ".env").read_text().splitlines()
    )
    assert _status(compose_dir / "update-status/status.json")["version"] == "5.0.0"


def test_compose_update_keeps_the_pin_when_the_pull_fails(compose_host, signers) -> None:
    root, log, env, files, compose_dir = compose_host
    _publish(files, signers["release"], "4.18.0")
    before = (compose_dir / ".env").read_text()
    result = _run(COMPOSE_UPDATE, {**env, "STUB_RC_DOCKER": "1"})
    assert result.returncode == 1
    assert (compose_dir / ".env").read_text() == before
    assert [c.split(" (cwd=")[0] for c in _docker_calls(log)] == ["docker compose pull"]
    # What was asked for is the new, signed image, not what .env still names.
    assert f"  image ghcr.io/twinrocket/meshloom:4.18.0@{DIGEST}" in log.read_text()
    status = _status(compose_dir / "update-status/status.json")
    assert (status["state"], status["version"]) == ("failed", "4.17.0")


def _version_cmp(a: str, b: str) -> subprocess.CompletedProcess[str]:
    text = COMPOSE_UPDATE.read_text(encoding="utf-8")
    functions = text[text.index("version_fields() {") : text.index("# Latest release tag from")]
    script = f'set -eu\n{functions}\nversion_cmp "$1" "$2"'
    return subprocess.run(
        ["sh", "-c", script, "sh", a, b], capture_output=True, text=True, check=False
    )


def test_compose_versions_are_totally_ordered() -> None:
    ordered = [
        "4.18.3",
        "5.0.0-rc.1",
        "5.0.0-rc.2",
        "5.0.0-rc.10",
        "5.0.0",
        "5.0.1-rc.1",
        "5.0.1",
        "5.1.0-rc.1",
        "5.10.0",
        "10.0.0",
    ]
    for i, a in enumerate(ordered):
        for j, b in enumerate(ordered):
            expected = "lt" if i < j else "gt" if i > j else "eq"
            assert _version_cmp(a, b).stdout.strip() == expected, (a, b)


@pytest.mark.parametrize(
    "bad",
    ["", "5.0", "5.0.0-rc.0", "5.0.0-rc.", "5.0.0-beta.1", "5.0.0-rc.1x", "v5.0.0", "5.0.0\n5.0.1"],
)
def test_compose_version_order_fails_on_anything_else(bad: str) -> None:
    for a, b in ((bad, "5.0.0"), ("5.0.0", bad), (bad, bad)):
        result = _version_cmp(a, b)
        assert result.returncode != 0
        assert result.stdout == ""


def test_compose_update_refuses_a_pin_it_cannot_compare(compose_host, signers) -> None:
    root, log, env, files, compose_dir = compose_host
    pin = f"MESHLOOM_IMAGE=ghcr.io/twinrocket/meshloom:99999999999999999999.0.0@{OLD_DIGEST}\n"
    (compose_dir / ".env").write_text(pin)
    _publish(files, signers["release"], "5.0.0")
    result = _run(COMPOSE_UPDATE, env)
    assert result.returncode == 1
    assert "cannot compare" in result.stderr
    assert (compose_dir / ".env").read_text() == pin
    assert _docker_calls(log) == []


def test_compose_update_cooldown(compose_host, signers) -> None:
    root, log, env, files, compose_dir = compose_host
    _publish(files, signers["release"], "4.18.0")
    assert _run(COMPOSE_UPDATE, env).returncode == 0
    assert len(_docker_calls(log)) == 2
    assert _run(COMPOSE_UPDATE, env).returncode == 0
    assert len(_docker_calls(log)) == 2
    assert "too soon" in str(_status(compose_dir / "update-status/status.json")["error"])


def test_compose_update_refuses_symlinked_status_dir(compose_host, signers) -> None:
    root, log, env, files, compose_dir = compose_host
    _publish(files, signers["release"], "4.18.0")
    elsewhere = root / "elsewhere"
    elsewhere.mkdir()
    (compose_dir / "update-status").symlink_to(elsewhere)
    assert _run(COMPOSE_UPDATE, env).returncode == 1
    assert list(elsewhere.iterdir()) == []
    assert _docker_calls(log) == []


@pytest.mark.parametrize(
    "bad", ["srv/meshloom", "/srv/../etc", "/srv/meshloom\n/etc", "/srv/mesh loom", ""]
)
def test_compose_update_validates_compose_dir(compose_host, bad: str) -> None:
    root, log, env, files, compose_dir = compose_host
    env["MESHLOOM_COMPOSE_DIR"] = bad
    result = _run(COMPOSE_UPDATE, env)
    assert result.returncode == 1
    assert _docker_calls(log) == []


def test_compose_update_bootstrap_pins_without_pull(compose_host, signers) -> None:
    root, log, env, files, compose_dir = compose_host
    (compose_dir / ".env").unlink()
    _publish(files, signers["release"], "4.18.0")
    result = _run(COMPOSE_UPDATE, env, "--bootstrap")
    assert result.returncode == 0, result.stderr
    assert (compose_dir / ".env").read_text().splitlines()[1] == (
        f"MESHLOOM_IMAGE=ghcr.io/twinrocket/meshloom:4.18.0@{DIGEST}"
    )
    assert _docker_calls(log) == []


def test_compose_update_apply_needs_a_valid_pin(compose_host, signers) -> None:
    root, log, env, files, compose_dir = compose_host
    (compose_dir / ".env").write_text("MESHLOOM_IMAGE=ghcr.io/twinrocket/meshloom:latest\n")
    _publish(files, signers["release"], "4.18.0")
    result = _run(COMPOSE_UPDATE, env)
    assert result.returncode == 1
    assert "no valid MESHLOOM_IMAGE pin" in result.stderr
    assert _docker_calls(log) == []


# ── compose update channels ───────────────────────────────────────────────────


def _publish_testing(
    files: Path,
    signer: Signer,
    version: str,
    *,
    packages: str | None = None,
    suite: str = "testing",
    digest: str | None = None,
) -> None:
    """The apt `testing` suite of the project's Pages site, as apt-ftparchive writes it."""
    if packages is None:
        packages = f"Package: meshloom\nVersion: {version}\nArchitecture: amd64\n\n"
    base = files / "testing"
    (base / "main/binary-amd64").mkdir(parents=True, exist_ok=True)
    (base / "main/binary-amd64/Packages").write_text(packages)
    digest = digest or hashlib.sha256(packages.encode()).hexdigest()
    name = "main/binary-amd64/Packages"
    signer.clearsign(
        base / "InRelease",
        f"Origin: Meshloom\nSuite: {suite}\nSHA1:\n {'1' * 40} {len(packages)} {name}\n"
        f"SHA256:\n {'2' * 64} 10 {name}.gz\n {digest} {len(packages)} {name}\n"
        f"SHA512:\n {'3' * 128} {len(packages)} {name}\n",
    )


def _compose_channel(compose_dir: Path) -> dict[str, object]:
    path = compose_dir / "update-status/channel.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    assert set(data) == {"schema", "channel", "supported", "reason", "error", "updated_at"}
    assert data["schema"] == 1 and isinstance(data["updated_at"], int)
    assert stat.S_IMODE(path.stat().st_mode) == 0o644
    return data


def _pin(compose_dir: Path) -> str:
    return next(
        line.split("=", 1)[1]
        for line in (compose_dir / ".env").read_text().splitlines()
        if line.startswith("MESHLOOM_IMAGE=")
    )


def test_channel_switch_records_the_choice_and_installs_nothing(compose_host) -> None:
    root, log, env, files, compose_dir = compose_host
    hostile = _plant_hostile_app_files(compose_dir / "data", root / "outside")
    (compose_dir / "data/request-channel-beta").symlink_to(root / "outside")
    before = (compose_dir / ".env").read_text()
    for channel in ("beta", "stable", "beta"):
        result = _run(COMPOSE_UPDATE, env, "--channel", channel)
        assert result.returncode == 0, result.stderr
        data = _compose_channel(compose_dir)
        assert (data["channel"], data["supported"], data["reason"], data["error"]) == (
            channel,
            True,
            None,
            None,
        )
    assert (compose_dir / ".env").read_text() == before
    # No network, no Docker, and the update's own status stays what it was.
    assert log.read_text() == ""
    assert [p.name for p in (compose_dir / "update-status").iterdir()] == ["channel.json"]
    for path, content in hostile.items():
        assert path.read_text(encoding="utf-8") == content
    assert (compose_dir / "data/request-channel-beta").is_symlink()
    state = root / "var/lib/meshloom-compose-update"
    assert stat.S_IMODE(state.stat().st_mode) == 0o700
    assert sorted(p.name for p in state.iterdir()) == ["channel", "lock"]


@pytest.mark.parametrize(
    "args",
    [["--channel"], ["--channel", "edge"], ["--channel", "beta", "x"], ["--channel=beta"], ["x"]],
)
def test_helper_refuses_unknown_arguments(compose_host, args: list[str]) -> None:
    root, log, env, files, compose_dir = compose_host
    assert _run(COMPOSE_UPDATE, env, *args).returncode == 2
    assert not (compose_dir / "update-status").exists()


def test_channel_is_unsupported_without_a_signed_pin_or_a_key(compose_host, signers) -> None:
    root, log, env, files, compose_dir = compose_host
    (compose_dir / ".env").write_text("MESHLOOM_IMAGE=registry.example/meshloom:mine\n")
    assert _run(COMPOSE_UPDATE, env, "--channel", "beta").returncode == 1
    data = _compose_channel(compose_dir)
    assert (data["channel"], data["supported"], data["reason"]) == (None, False, "custom_source")
    assert "MESHLOOM_IMAGE" in str(data["error"])
    (root / KEYRING).unlink()
    assert _run(COMPOSE_UPDATE, env, "--channel", "beta").returncode == 1
    assert _compose_channel(compose_dir)["reason"] == "unsigned_source"
    assert not (root / "var/lib/meshloom-compose-update/channel").exists()


def test_channel_switch_waits_for_a_running_update(compose_host, signers) -> None:
    root, log, env, files, compose_dir = compose_host
    _publish(files, signers["release"], "4.18.0")
    state = root / "var/lib/meshloom-compose-update"
    state.mkdir(parents=True)
    held = subprocess.Popen(
        ["flock", str(state / "lock"), "sh", "-c", "echo held; read _"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    )
    assert held.stdout is not None and held.stdout.readline() == "held\n"
    try:
        assert _run(COMPOSE_UPDATE, env, "--channel", "beta").returncode == 1
        data = _compose_channel(compose_dir)
        assert data["channel"] == "stable"
        assert "update is running" in str(data["error"])
        assert _run(COMPOSE_UPDATE, env).returncode == 1
        assert not (compose_dir / "update-status/status.json").exists()
        assert _docker_calls(log) == []
    finally:
        held.communicate("\n")
    assert _run(COMPOSE_UPDATE, env, "--channel", "beta").returncode == 0
    assert _compose_channel(compose_dir)["error"] is None


def test_an_update_keeps_the_error_of_the_switch_it_refused(compose_host, signers) -> None:
    root, log, env, files, compose_dir = compose_host
    _publish(files, signers["release"], "4.18.0")
    docker = root.parent / "busy"
    docker.mkdir()
    _write_exec(
        docker / "docker", f'[ "$2" != pull ] || sh "{COMPOSE_UPDATE}" --channel beta || true\n'
    )
    busy = {**env, "PATH": f"{docker}:{env['PATH']}"}
    assert _run(COMPOSE_UPDATE, busy).returncode == 0
    data = _compose_channel(compose_dir)
    assert data["channel"] == "stable"
    assert "an update is running" in str(data["error"])
    # An error from before a run is over.
    path = compose_dir / "update-status/channel.json"
    path.write_text(re.sub(r'"updated_at":\d+', '"updated_at":1', path.read_text()))
    assert _run(COMPOSE_UPDATE, env, "--bootstrap").returncode == 0
    assert _compose_channel(compose_dir)["error"] is None


@pytest.mark.parametrize(
    ("testing", "stable", "expected"),
    [
        ("5.1.0~rc.2-1", "5.0.0", "5.1.0-rc.2"),
        ("5.1.0-1", "5.1.0", "5.1.0"),
        ("5.1.0~rc.2-1", "5.1.0", "5.1.0"),
    ],
)
def test_beta_takes_the_higher_of_testing_and_stable(
    compose_host, signers, testing: str, stable: str, expected: str
) -> None:
    root, log, env, files, compose_dir = compose_host
    release = signers["release"]
    _publish(files, release, expected, location=f"{REPO_URL}/releases/tag/{stable}")
    _publish_testing(files, release, testing)
    assert _run(COMPOSE_UPDATE, env, "--channel", "beta").returncode == 0
    result = _run(COMPOSE_UPDATE, env)
    assert result.returncode == 0, result.stderr
    assert _pin(compose_dir) == f"ghcr.io/twinrocket/meshloom:{expected}@{DIGEST}"
    assert _status(compose_dir / "update-status/status.json")["version"] == expected
    assert _compose_channel(compose_dir)["channel"] == "beta"
    assert "api.github.com" not in log.read_text()


def test_the_stable_installer_pins_no_candidate_on_a_beta_host(compose_host, signers) -> None:
    root, log, env, files, compose_dir = compose_host
    _publish(files, signers["release"], "5.1.0")
    _publish_testing(files, signers["release"], "5.2.0~rc.1-1")
    assert _run(COMPOSE_UPDATE, env, "--channel", "beta").returncode == 0
    result = _run(COMPOSE_UPDATE, env, "--bootstrap")
    assert result.returncode == 0, result.stderr
    assert _pin(compose_dir) == f"ghcr.io/twinrocket/meshloom:5.1.0@{DIGEST}"
    assert "github.io" not in log.read_text()
    assert _compose_channel(compose_dir)["channel"] == "beta"
    # The candidate comes with the next update the user asks for.
    _publish(files, signers["release"], "5.2.0-rc.1", location=f"{REPO_URL}/releases/tag/5.1.0")
    assert _run(COMPOSE_UPDATE, env).returncode == 0
    assert _pin(compose_dir) == f"ghcr.io/twinrocket/meshloom:5.2.0-rc.1@{DIGEST}"


def test_stable_never_reads_the_testing_suite(compose_host, signers) -> None:
    root, log, env, files, compose_dir = compose_host
    _publish(files, signers["release"], "4.18.0")
    _publish_testing(files, signers["release"], "5.0.0~rc.1-1")
    assert _run(COMPOSE_UPDATE, env).returncode == 0
    assert "github.io" not in log.read_text()
    assert _pin(compose_dir).startswith("ghcr.io/twinrocket/meshloom:4.18.0@")
    assert _compose_channel(compose_dir)["channel"] == "stable"


def test_back_to_stable_keeps_the_rc_until_stable_is_higher(compose_host, signers) -> None:
    root, log, env, files, compose_dir = compose_host
    pin = f"ghcr.io/twinrocket/meshloom:5.1.0-rc.2@{OLD_DIGEST}"
    (compose_dir / ".env").write_text(f"MESHLOOM_IMAGE={pin}\n")
    _publish(files, signers["release"], "5.0.0")
    for channel in ("beta", "stable"):
        assert _run(COMPOSE_UPDATE, env, "--channel", channel).returncode == 0
    assert _run(COMPOSE_UPDATE, env).returncode == 1
    assert _pin(compose_dir) == pin
    _publish(files, signers["release"], "5.1.0")
    (root / "var/lib/meshloom-compose-update/last-start").unlink()
    assert _run(COMPOSE_UPDATE, env).returncode == 0
    assert _pin(compose_dir) == f"ghcr.io/twinrocket/meshloom:5.1.0@{DIGEST}"


def _packages(*versions: str) -> str:
    return "".join(f"Package: meshloom\nVersion: {v}\n\n" for v in versions)


@pytest.mark.parametrize(
    "case",
    [
        {"signer": "attacker"},
        {"suite": "stable"},
        {"digest": "0" * 64},
        {"packages": _packages("5.1.0~rc.1-1", "5.1.0~rc.2-1")},
        {"packages": _packages()},
        {"packages": "Package: other\nVersion: 5.1.0~rc.1-1\n\n"},
        {"packages": _packages("5.1.0~rc.0-1")},
        {"packages": _packages("5.1.0~beta.1-1")},
        {"packages": _packages("5.1.0~rc.1")},
        {"packages": _packages("5.1.0~rc.1-1;id")},
        {"packages": _packages("../../evil-1")},
    ],
)
def test_beta_fails_closed_on_a_suite_it_cannot_trust(
    compose_host, signers, case: dict[str, str]
) -> None:
    root, log, env, files, compose_dir = compose_host
    _publish(files, signers["release"], "5.0.0")
    case = dict(case)
    signer = signers[case.pop("signer", "release")]
    _publish_testing(files, signer, "5.1.0~rc.1-1", **case)
    assert _run(COMPOSE_UPDATE, env, "--channel", "beta").returncode == 0
    before = _pin(compose_dir)
    result = _run(COMPOSE_UPDATE, env)
    assert result.returncode == 1
    assert "could not read the beta channel" in result.stderr
    assert _pin(compose_dir) == before
    assert _docker_calls(log) == []


def test_beta_requires_the_pinned_key_and_ignores_unsigned_text(compose_host, signers) -> None:
    root, log, env, files, compose_dir = compose_host
    _publish(files, signers["release"], "5.0.0")
    _publish_testing(files, signers["release"], "5.1.0~rc.1-1")
    assert _run(COMPOSE_UPDATE, env, "--channel", "beta").returncode == 0
    # A key that is in the keyring but is not the release key.
    other = {**env, "MESHLOOM_HELPER_FPR": signers["attacker"].fingerprint}
    assert _run(COMPOSE_UPDATE, other).returncode == 1
    # Text around the signed block names another Packages.
    inrelease = files / "testing/InRelease"
    signed = inrelease.read_text()
    evil = _packages("9.9.9~rc.1-1")
    (files / "testing/main/binary-amd64/Packages").write_text(evil)
    digest = hashlib.sha256(evil.encode()).hexdigest()
    inrelease.write_text(
        f"Suite: testing\nSHA256:\n {digest} {len(evil)} main/binary-amd64/Packages\n\n{signed}"
    )
    (root / "var/lib/meshloom-compose-update/last-start").unlink()
    assert _run(COMPOSE_UPDATE, env).returncode == 1
    assert _docker_calls(log) == []


def test_beta_waits_for_the_digest_of_a_fresh_rc(compose_host, signers) -> None:
    root, log, env, files, compose_dir = compose_host
    _publish(files, signers["release"], "5.0.0")
    _publish_testing(files, signers["release"], "5.1.0~rc.1-1")
    assert _run(COMPOSE_UPDATE, env, "--channel", "beta").returncode == 0
    before = _pin(compose_dir)
    assert _run(COMPOSE_UPDATE, env).returncode == 1
    error = str(_status(compose_dir / "update-status/status.json")["error"])
    assert error == "could not download OCI-DIGESTS for 5.1.0-rc.1; try again later"
    assert _pin(compose_dir) == before
    assert _docker_calls(log) == []


def test_helper_pins_the_published_release_key() -> None:
    fingerprint = (REPO / "pkg/keys/FINGERPRINT").read_text(encoding="utf-8").strip()
    assert f'\nRELEASE_FPR="{fingerprint}"\n' in COMPOSE_UPDATE.read_text(encoding="utf-8")


def test_installer_embeds_the_current_helpers() -> None:
    result = subprocess.run(
        ["python3", str(REPO / "scripts/setup/sync_installer_embeds.py"), "--check"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr


# ── container entrypoint ─────────────────────────────────────────────────────


@pytest.fixture
def entry(tmp_path: Path):
    if shutil.which("unshare") is None:
        pytest.skip("unshare not available")
    probe = subprocess.run(["unshare", "-rm", "true"], capture_output=True, check=False)
    if probe.returncode != 0:
        pytest.skip("unprivileged user namespaces are disabled")
    root = tmp_path / "root"
    (root / "app/data").mkdir(parents=True)
    (root / "dev").mkdir()
    stubs = tmp_path / "stubs"
    stubs.mkdir()
    log = tmp_path / "setpriv.log"
    _write_exec(
        stubs / "setpriv",
        """
        echo "setpriv $*" >>"$STUB_LOG"
        while [ "$1" != "--" ]; do shift; done
        shift
        if [ "$1" = test ] && [ -n "${STUB_DENY:-}" ]; then exit 1; fi
        exec "$@"
        """,
    )
    env = {
        "PATH": f"{stubs}:/usr/bin:/bin",
        "MESHLOOM_HELPER_TESTING": "1",
        "MESHLOOM_HELPER_ROOT": str(root),
        "STUB_LOG": str(log),
    }
    return root, log, env


def _entry(
    env: dict[str, str], root: Path, *, device: bool = False
) -> subprocess.CompletedProcess[str]:
    # Fake root via a user namespace; /dev/null bind-mounted as the radio.
    prep = ""
    if device:
        prep = f'touch "{root}/dev/ttyUSB0" && mount --bind /dev/null "{root}/dev/ttyUSB0" && '
    script = (
        prep + f'exec sh "{ENTRYPOINT}" sh -c \'echo "RAN uid=$(id -u) nosync=${{UV_NO_SYNC:-}}"\''
    )
    return subprocess.run(
        ["unshare", "-rm", "sh", "-c", script],
        env=env,
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )


def test_entrypoint_is_a_passthrough_by_default(entry) -> None:
    root, log, env = entry
    result = _entry(env, root)
    assert result.returncode == 0, result.stderr
    assert "RAN uid=0 nosync=" in result.stdout
    assert not log.exists()


def test_entrypoint_drops_to_requested_uid(entry) -> None:
    root, log, env = entry
    env["MESHLOOM_RUN_AS_USER"] = "10001"
    result = _entry(env, root)
    assert result.returncode == 0, result.stderr
    assert "nosync=1" in result.stdout
    calls = log.read_text().splitlines()
    assert calls[-1].startswith(
        "setpriv --reuid=10001 --regid=10001 --clear-groups"
        " --inh-caps=-all,+setgid,+setuid --ambient-caps=+setgid,+setuid -- "
    )


def test_entrypoint_chown_leaves_the_update_triggers_alone(entry) -> None:
    """PathChanged= fires on a chown: an old channel request would run again."""
    root, log, env = entry
    env["MESHLOOM_RUN_AS_USER"] = "10001"
    data = root / "app/data"
    (data / "backups").mkdir()
    others = {"meshcore.db", "backups", "backups/request-update"}
    for name in (*HELPER_TRIGGER_FILES, "meshcore.db", "backups/request-update"):
        (data / name).touch()
    # The namespace maps no other uid, so a stub records what would change owner.
    chowned = root / "chown.log"
    _write_exec(log.parent / "stubs/chown", f"""printf '%s\\n' "$@" >>"{chowned}"\n""")
    result = _entry(env, root)
    assert result.returncode == 0, result.stderr
    lines = set(chowned.read_text().splitlines())
    assert {str(data / name) for name in others} <= lines
    assert lines.isdisjoint(str(data / name) for name in HELPER_TRIGGER_FILES)


def test_entrypoint_adds_serial_device_group(entry) -> None:
    root, log, env = entry
    env["MESHLOOM_RUN_AS_USER"] = "10001"
    result = _entry(env, root, device=True)
    if "mount" in result.stderr:
        pytest.skip("bind mounts unavailable in this namespace")
    assert result.returncode == 0, result.stderr
    calls = log.read_text().splitlines()
    assert any(" test -r " in c for c in calls)
    assert "--groups=" in calls[-1] and "--reuid=10001" in calls[-1]


def test_entrypoint_falls_back_to_root_when_radio_unreachable(entry) -> None:
    root, log, env = entry
    env["MESHLOOM_RUN_AS_USER"] = "10001"
    env["STUB_DENY"] = "1"
    result = _entry(env, root, device=True)
    if "mount" in result.stderr and "RAN" not in result.stdout:
        pytest.skip("bind mounts unavailable in this namespace")
    assert result.returncode == 0, result.stderr
    assert "running as root instead" in result.stderr
    assert "RAN uid=0" in result.stdout


def test_entrypoint_rejects_non_numeric_uid(entry) -> None:
    root, log, env = entry
    env["MESHLOOM_RUN_AS_USER"] = "10001;id"
    result = _entry(env, root)
    assert "RAN uid=0" in result.stdout
    assert "numeric uid" in result.stderr
    assert not log.exists()


# ── systemd units ────────────────────────────────────────────────────────────


def test_units_pass_systemd_analyze_verify(tmp_path: Path) -> None:
    if shutil.which("systemd-analyze") is None:
        pytest.skip("systemd-analyze not available")
    fake_exec = tmp_path / "helper"
    _write_exec(fake_exec, "exit 0\n")
    units = {
        "meshloom-update.service": (REPO / "pkg/nfpm/meshloom-update.service").read_text(),
        "meshloom-update.path": (REPO / "pkg/nfpm/meshloom-update.path").read_text(),
        **{
            name: (REPO / "pkg/nfpm" / name).read_text()
            for channel in ("stable", "beta")
            for name in (f"meshloom-channel-{channel}.service", f"meshloom-channel-{channel}.path")
        },
        "meshloom-compose-update.service": (
            REPO / "scripts/setup/helpers/meshloom-compose-update.service.in"
        ).read_text(),
        "meshloom-compose-update.path": (
            REPO / "scripts/setup/helpers/meshloom-compose-update.path.in"
        ).read_text(),
    }
    for channel in ("stable", "beta"):
        for kind in ("path", "service"):
            template = REPO / f"scripts/setup/helpers/meshloom-compose-channel.{kind}.in"
            units[f"meshloom-compose-channel-{channel}.{kind}"] = template.read_text().replace(
                "@CHANNEL@", channel
            )
    paths = []
    for name, text in units.items():
        text = text.replace("@COMPOSE_DIR@", "/srv/meshloom")
        text = text.replace("/usr/lib/meshloom/apply-update", str(fake_exec))
        text = text.replace("/usr/lib/meshloom/set-channel", str(fake_exec))
        text = text.replace("/usr/lib/meshloom/compose-update", str(fake_exec))
        text = text.replace("Requires=docker.service\n", "")
        path = tmp_path / name
        path.write_text(text)
        paths.append(str(path))
    result = subprocess.run(
        ["systemd-analyze", "verify", *paths], capture_output=True, text=True, check=False
    )
    # Warnings about the host's own units (a newer systemd on the CI image flags
    # options of stock units it loads as dependencies) are not ours.
    host_units = ("/usr/lib/systemd/", "/lib/systemd/", "/etc/systemd/", "/run/systemd/")
    problems = [
        line
        for line in (result.stdout + result.stderr).splitlines()
        if line.strip()
        and "docker.service" not in line
        and "network-online" not in line
        and not line.startswith(host_units)
    ]
    assert problems == [], problems
