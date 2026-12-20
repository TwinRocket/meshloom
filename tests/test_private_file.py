"""``app.private_file``: the bytes of a private file, whatever the platform."""

import csv
import os
import subprocess

import pytest

from app import private_file
from app.private_file import tighten_on_windows, write_private
from tests.platform_support import WINDOWS

# Every byte a text-mode descriptor could touch: line endings, and Ctrl-Z.
AWKWARD = b"\n\r\n\n\r\r\n\x1a\n" + bytes(range(256))


def test_the_file_holds_exactly_the_bytes_given(tmp_path):
    path = tmp_path / "file"
    write_private(path, AWKWARD)
    assert path.read_bytes() == AWKWARD


def test_an_existing_file_is_left_alone(tmp_path):
    path = tmp_path / "file"
    path.write_bytes(b"kept")
    with pytest.raises(FileExistsError):
        write_private(path, b"new")
    assert path.read_bytes() == b"kept"


def test_a_failed_restriction_still_writes_the_file(tmp_path, monkeypatch, caplog):
    def refused(*_args: str) -> str:
        raise subprocess.CalledProcessError(5, "icacls.exe")

    monkeypatch.setattr(private_file, "_run_system32", refused)
    private_file._restrict_on_windows(tmp_path / "file")
    write_private(tmp_path / "file", b"data")
    assert (tmp_path / "file").read_bytes() == b"data"
    assert "Could not restrict access to file" in caplog.text
    tighten_on_windows(tmp_path / "file")
    assert "Could not check or restrict access to file" in caplog.text


def _access(path, tmp_path):
    """The access list of ``path``: its SDDL, and the accounts it names."""
    saved = tmp_path / "acl.txt"
    subprocess.run(["icacls", str(path), "/save", str(saved)], check=True, capture_output=True)
    sddl = saved.read_text(encoding="utf-16-le")
    return sddl, {ace.split(")")[0].split(";")[-1] for ace in sddl.split("(")[1:]}


def _assert_restricted(path, tmp_path):
    sddl, aces = _access(path, tmp_path)
    whoami = subprocess.run(
        ["whoami", "/user", "/fo", "csv", "/nh"], check=True, capture_output=True
    )
    mine = next(csv.reader([whoami.stdout.decode("ascii", "replace")]))[1]
    assert "D:P" in sddl  # nothing is inherited from the folder
    # The built-in administrator account (RID 500) is abbreviated LA.
    assert aces <= {"SY", "BA", mine, "LA"} and {"SY", "BA"} <= aces, sddl


@pytest.mark.skipif(not WINDOWS, reason="Windows access lists")
def test_only_this_account_system_and_administrators_have_access(tmp_path):
    # Entries copied from such a folder are not flagged as inherited.
    folder = tmp_path / "private"
    os.mkdir(folder, 0o700)
    path = folder / "file"
    write_private(path, b"secret")
    _assert_restricted(path, tmp_path)


@pytest.mark.skipif(not WINDOWS, reason="Windows access lists")
def test_the_file_appears_only_once_complete(tmp_path, monkeypatch):
    path = tmp_path / "file"
    real = private_file._run_system32
    seen = []

    def watched(*args: str) -> str:
        seen.append(path.exists())
        return real(*args)

    monkeypatch.setattr(private_file, "_run_system32", watched)
    write_private(path, b"secret")
    assert seen and not any(seen)
    assert path.read_bytes() == b"secret"
    assert os.listdir(tmp_path) == ["file"]


@pytest.mark.skipif(not WINDOWS, reason="the file is prepared under another name on Windows")
def test_a_file_made_meanwhile_by_another_process_wins(tmp_path, monkeypatch):
    path = tmp_path / "file"
    monkeypatch.setattr(
        private_file, "_restrict_on_windows", lambda _temporary: path.write_bytes(b"theirs")
    )
    with pytest.raises(FileExistsError):
        write_private(path, b"ours")
    assert path.read_bytes() == b"theirs"
    assert os.listdir(tmp_path) == ["file"]


@pytest.mark.skipif(not WINDOWS, reason="Windows access lists")
def test_an_existing_file_open_to_others_is_restricted_once(tmp_path, monkeypatch, caplog):
    path = tmp_path / "file"
    path.write_bytes(b"secret")
    subprocess.run(["icacls", str(path), "/grant", "*S-1-1-0:R"], check=True, capture_output=True)
    tighten_on_windows(path)
    _assert_restricted(path, tmp_path)
    assert path.read_bytes() == b"secret"
    assert "Other accounts had access to file" in caplog.text

    def unexpected(*_args) -> None:
        raise AssertionError("already restricted")

    monkeypatch.setattr(private_file, "_set_access_list", unexpected)
    tighten_on_windows(path)


ME = "S-1-5-21-1-2-3-1001"


@pytest.mark.parametrize(
    ("sddl", "account", "wide"),
    [
        (f"D:PAI(A;;FA;;;SY)(A;;FA;;;BA)(A;;FA;;;{ME})", ME, False),
        (f"D:AI(A;ID;FA;;;SY)(A;ID;FA;;;{ME})", ME, False),
        (f"D:PAI(D;;FA;;;WD)(A;;FA;;;{ME})", ME, False),
        ("D:PAI(A;;FA;;;LA)", "S-1-5-21-1-2-3-500", False),
        ("D:PAI(A;;FA;;;LA)", ME, True),
        ("D:PAI(A;;FA;;;LS)", "S-1-5-19", False),
        (f"D:AI(A;ID;FA;;;{ME})(A;ID;0x1200a9;;;BU)", ME, True),
        (f"D:PAI(A;;FA;;;{ME}2)", ME, True),
        ("D:NO_ACCESS_CONTROL", ME, True),
    ],
)
def test_which_access_lists_are_open_to_others(sddl, account, wide):
    sids = [account, *private_file._WINDOWS_TRUSTED_SIDS]
    assert private_file._open_to_others(sddl, sids) is wide
