#!/usr/bin/env python3
"""Freezes the migrations a release ships: scripts/build/freeze_migrations.py X.Y.Z[-rc.N]

Run by publish.sh. Adds the sha256 of every migration not listed yet to
tests/fixtures/published_migrations.json and records the version. Refuses, writing
nothing, when a listed migration changed: databases already ran it.
tests/test_published_migrations.py runs the same check in CI (docs/dev/database.md).
"""

import hashlib
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MIGRATIONS = ROOT / "app" / "migrations"
MANIFEST = ROOT / "tests" / "fixtures" / "published_migrations.json"


def current_migrations(directory: Path) -> dict[str, str]:
    """File name to sha256, read with LF line endings whatever the checkout wrote."""
    return {
        path.name: hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()
        for path in sorted(directory.glob("_*.py"))
        if re.match(r"_\d+_", path.name)
    }


def _number(name: str) -> int:
    return int(name.split("_")[1])


def problems(published: dict[str, str], current: dict[str, str]) -> list[str]:
    """What breaks the rule "a published migration never changes", one line each."""
    found = []
    highest = max(map(_number, published), default=0)
    for name, digest in published.items():
        if name not in current:
            found.append(f"{name} was published and is gone (removed, renamed or renumbered)")
        elif current[name] != digest:
            found.append(f"{name} was published and has been edited")
    for name in current:
        if name not in published and _number(name) <= highest:
            found.append(
                f"{name} is new but databases are already at schema {highest}: it would never "
                f"run there. Number it {highest + 1} or above"
            )
    if found:
        found.append(
            "Databases already ran the published migrations. Restore these files and put the "
            "change in a new migration (docs/dev/database.md)"
        )
    return found


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print(__doc__, file=sys.stderr)
        return 2
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    current = current_migrations(MIGRATIONS)
    found = problems(manifest["migrations"], current)
    if found:
        print("Error: " + "\n".join(found), file=sys.stderr)
        return 1
    added = len(current) - len(manifest["migrations"])
    manifest = {"release": argv[1], "migrations": current}
    MANIFEST.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(f"{added} new migration(s) frozen, {len(current)} in all")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
