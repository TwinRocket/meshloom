"""``app.private_file``: the bytes of a private file, whatever the platform."""

import csv
import os
import subprocess

import pytest

from app import private_file
from app.private_file import write_private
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


@pytest.mark.skipif(not WINDOWS, reason="Windows access lists")
def test_only_this_account_system_and_administrators_have_access(tmp_path):
    # Entries copied from such a folder are not flagged as inherited.
    folder = tmp_path / "private"
    os.mkdir(folder, 0o700)
    path = folder / "file"
    write_private(path, b"secret")
    saved = tmp_path / "acl.txt"
    subprocess.run(["icacls", str(path), "/save", str(saved)], check=True, capture_output=True)
    sddl = saved.read_text(encoding="utf-16-le")
    whoami = subprocess.run(
        ["whoami", "/user", "/fo", "csv", "/nh"], check=True, capture_output=True
    )
    mine = next(csv.reader([whoami.stdout.decode("ascii", "replace")]))[1]
    aces = {ace.split(")")[0].split(";")[-1] for ace in sddl.split("(")[1:]}
    assert "D:P" in sddl  # nothing is inherited from the folder
    # The built-in administrator account (RID 500) is abbreviated LA.
    assert aces <= {"SY", "BA", mine, "LA"} and {"SY", "BA"} <= aces, sddl
