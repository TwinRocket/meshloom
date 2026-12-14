"""This repository is public: no tracker keys, no private infrastructure, no private repos.

Every tracked text file is scanned for the project tracker's issue keys and host, the
maintainers' host names and LAN range, the name of their test stack, the
names of the maintainers' private repositories, and the paths, task and decision
ids of their private planning documents. Write the reason in plain words
instead of a key, and describe a service by its public name and URL (Meshloom
Community at api.meshloom.app, "the Community API contract").

The patterns are assembled from pieces so this file does not match itself.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]

_PRIVATE_REPOS = ("community", "remote", "links", "website", "workspace", "flasher", "dip")
FORBIDDEN = re.compile(
    "|".join(
        (
            "MSHL" + r"-[0-9]",  # tracker keys
            r"\bTR" + r"-[0-9]+\b",  # tracker keys of the previous tracker
            r"(?i:twinrocket\." + r"atlassian\.net)",  # the tracker's host
            # names, in any case
            "(?i:mini" + "node)",
            "(?i:pma" + "cri)",
            r"192\.168" + r"\.42\.",
            "(?i:meshloom" + "-next)",
            "(?i:meshloom-(?:" + "|".join(_PRIVATE_REPOS) + "))",
            "(?i:mesh" + "enger)",
            # task and decision ids of the private planning documents
            # the design document cited by section or id; the plain French word stays usable
            r"(?i:cad" + r"rage)(?: §| [A-Z]?[0-9])",
            r"\bQ-[A-Z]+" + r"[0-9]+\b",
            r"\b(?:Store|Access|Feed|Links|Notifications|Remote) " + r"T[0-9]+[a-z]?\b",
            # paths of the private planning documents
            "(?i:plans/" + "chantiers)",
            "(?i:lead" + "-state)",
        )
    )
)

# (path, exact text containing a match): each entry says why it must stay.
ALLOWED = {
    # A cryptographic input of the copied Remote vectors: the seeds are sha256 of these
    # strings, so rewording them would change every key in the file.
    ("tests/fixtures/remote_frames_vectors.json", "meshloom" + "-remote test vector seed v1"),
    ("tests/fixtures/remote_frames_vectors.json", "meshloom" + "-remote test vector other seed v1"),
    # A localStorage key already stored in browsers: renaming it would show a banner the
    # user dismissed again. It names the Community feature, not a repository.
    (
        "frontend/src/utils/communityBannerPreference.ts",
        "meshloom" + "-community-opt-out-banner-dismissed",
    ),
}


def _tracked_files() -> list[str]:
    try:
        out = subprocess.run(
            ["git", "-C", str(REPO_ROOT), "ls-files", "-z"],
            check=True,
            capture_output=True,
        ).stdout
    except (OSError, subprocess.CalledProcessError):
        pytest.skip("not a git checkout")
    return [name for name in out.decode("utf-8").split("\0") if name]


def test_no_tracker_keys_private_hosts_or_private_repos():
    hits: list[str] = []
    for name in _tracked_files():
        path = REPO_ROOT / name
        if not path.is_file():
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue  # binary
        allowed = [snippet for allowed_path, snippet in ALLOWED if allowed_path == name]
        for lineno, line in enumerate(text.splitlines(), 1):
            for match in FORBIDDEN.finditer(line):
                if any(
                    snippet in line
                    and line.find(snippet) <= match.start() < line.find(snippet) + len(snippet)
                    for snippet in allowed
                ):
                    continue
                hits.append(f"{name}:{lineno}: {match.group(0)}")
    assert not hits, "private references in a public repository:\n" + "\n".join(hits)
