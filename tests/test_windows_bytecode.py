"""The compiled files of the Windows package are never written again on the computer.

A usual .pyc is checked against the date of its source, which unpacking changes: any Python
that can write in the program folder then writes a new one, and the installer takes the
version for a damaged one. scripts/build/check_windows_bytecode.py refuses such a package.
"""

import compileall
import importlib.util
import os
import py_compile
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CHECK = ROOT / "scripts" / "build" / "check_windows_bytecode.py"
BUILD = ROOT / "scripts" / "build" / "build_windows_zip.ps1"

_spec = importlib.util.spec_from_file_location("check_windows_bytecode", CHECK)
assert _spec and _spec.loader
check = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(check)


def _package(tmp_path: Path) -> Path:
    stage = tmp_path / "stage"
    (stage / "app").mkdir(parents=True)
    for name in ("one", "two"):
        (stage / "app" / f"{name}.py").write_text(f"NAME = {name!r}\n", encoding="utf-8")
    return stage


def _compile_as_the_build_does(stage: Path) -> None:
    # The build runs compileall in a Python of its own, with -f, without writing bytecode
    # for its own imports.
    env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}
    subprocess.run(
        [
            sys.executable,
            "-m",
            "compileall",
            "-q",
            "-f",
            "--invalidation-mode",
            "unchecked-hash",
            str(stage),
        ],
        check=True,
        env=env,
    )


def test_the_build_compiles_every_file_unchecked(tmp_path: Path) -> None:
    stage = _package(tmp_path)
    _compile_as_the_build_does(stage)
    assert len(list(stage.rglob("*.pyc"))) == 2
    assert check.wrong_files(stage) == []
    assert check.main(["check", str(stage)]) == 0


def test_a_file_checked_against_its_date_is_refused(tmp_path: Path) -> None:
    stage = _package(tmp_path)
    _compile_as_the_build_does(stage)
    # What the interpreter that runs compileall leaves for the modules it imports, and what
    # compileall without -f then keeps: a usual, date-based file.
    source = stage / "app" / "one.py"
    py_compile.compile(str(source), invalidation_mode=py_compile.PycInvalidationMode.TIMESTAMP)
    wrong = check.wrong_files(stage)
    assert [pyc.name for pyc in wrong] == [f"one.{sys.implementation.cache_tag}.pyc"]
    assert check.main(["check", str(stage)]) == 1


def test_compileall_without_force_keeps_a_date_based_file(tmp_path: Path) -> None:
    """Why the build passes -f: this is how 5.2.0-rc.1 shipped 72 date-based files."""
    stage = _package(tmp_path)
    source = stage / "app" / "one.py"
    py_compile.compile(str(source), invalidation_mode=py_compile.PycInvalidationMode.TIMESTAMP)
    compileall.compile_dir(
        str(stage), quiet=1, invalidation_mode=py_compile.PycInvalidationMode.UNCHECKED_HASH
    )
    assert len(check.wrong_files(stage)) == 1


def test_a_package_without_compiled_files_is_refused(tmp_path: Path) -> None:
    assert check.main(["check", str(_package(tmp_path))]) == 1


def test_the_build_script_forces_and_checks() -> None:
    script = BUILD.read_text(encoding="utf-8")
    assert "'compileall', '-q', '-f'," in script
    assert "PYTHONDONTWRITEBYTECODE = '1'" in script
    assert "scripts\\build\\check_windows_bytecode.py'), $stage)" in script
