"""Migrations shipped by a release or an rc never change (docs/dev/database.md)."""

import importlib.util
import json
import tomllib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location(
    "freeze_migrations", ROOT / "scripts" / "build" / "freeze_migrations.py"
)
assert _spec and _spec.loader
freeze = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(freeze)

PUBLISHED = {"_001_first.py": "a", "_002_second.py": "b"}


def test_published_migrations_are_frozen() -> None:
    manifest = json.loads(freeze.MANIFEST.read_text(encoding="utf-8"))
    found = freeze.problems(manifest["migrations"], freeze.current_migrations(freeze.MIGRATIONS))
    assert not found, "\n".join(found)
    # 5.1.0 shipped 147 of them: a manifest cut short would freeze nothing.
    numbers = [freeze._number(name) for name in manifest["migrations"]]
    assert numbers == list(range(1, len(numbers) + 1)) and len(numbers) >= 147


def test_the_manifest_covers_the_current_version() -> None:
    version = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"][
        "version"
    ]
    manifest = json.loads(freeze.MANIFEST.read_text(encoding="utf-8"))
    assert manifest["release"] == version, (
        f"{version} was released without freezing its migrations: from that tag, run "
        f"scripts/build/freeze_migrations.py {version} and commit the manifest"
    )


@pytest.mark.parametrize(
    ("current", "message"),
    [
        (PUBLISHED | {"_002_second.py": "edited"}, "_002_second.py was published and has been"),
        ({"_001_first.py": "a"}, "_002_second.py was published and is gone"),
        ({"_001_first.py": "a", "_003_second.py": "b"}, "_002_second.py was published and is gone"),
        (PUBLISHED | {"_002_other.py": "c"}, "Number it 3 or above"),
    ],
)
def test_a_changed_published_migration_is_named(current, message) -> None:
    assert message in "\n".join(freeze.problems(PUBLISHED, current))


def test_migrations_not_published_yet_are_free() -> None:
    assert freeze.problems(PUBLISHED, PUBLISHED | {"_003_next.py": "anything"}) == []


def test_line_endings_do_not_count(tmp_path) -> None:
    (tmp_path / "_001_x.py").write_bytes(b"a\nb\n")
    unix = freeze.current_migrations(tmp_path)
    (tmp_path / "_001_x.py").write_bytes(b"a\r\nb\r\n")
    assert freeze.current_migrations(tmp_path) == unix
