"""Has All Quality already passed on exactly this code?

The Git tree of a commit (`git rev-parse HEAD^{tree}`) is the fingerprint of its whole
content. A pull request is tested on its merge with main, so when main has not moved
since, the merge commit carries the very tree that passed.

`seen` (all-quality.yml): writes `tree=` and `seen=` for $GITHUB_OUTPUT. `seen` is true
only on a push to main whose tree has a `tested-tree-<tree>` artifact left by a successful
All Quality run of this repository, never of a fork. At the slightest doubt (API error,
expired artifact, any other event) it is false, and everything runs.

`wait-main` (release.yml, docker.yml, on a tag): waits for the All Quality run of main on
the tagged commit, and fails unless it is green. publish.sh pushes main just before the
tag, so that run exists and is usually still going.

Standard library only: run with `python3 -I`.
"""

import json
import os
import subprocess
import sys
import time
import urllib.parse
import urllib.request
from collections.abc import Callable, Mapping
from typing import Any

ARTIFACT_PREFIX = "tested-tree-"
WORKFLOW = "all-quality.yml"
WORKFLOW_PATH = f".github/workflows/{WORKFLOW}"
HTTP_TIMEOUT_S = 15
POLL_S = 30
# The run of main appears seconds after the push.
APPEAR_S = 5 * 60
# Longer than the longest job of All Quality (45 minutes), plus the queue.
FINISH_S = 75 * 60

Reader = Callable[[str], Any]
"""GitHub API path -> decoded JSON."""


def github_reader(env: Mapping[str, str]) -> Reader:
    def read(path: str) -> Any:
        request = urllib.request.Request(
            env["GITHUB_API_URL"] + path,
            headers={
                "Accept": "application/vnd.github+json",
                "Authorization": f"Bearer {env['GH_TOKEN']}",
            },
        )
        with urllib.request.urlopen(request, timeout=HTTP_TIMEOUT_S) as response:
            return json.load(response)

    return read


def git(revision: str) -> str:
    result = subprocess.run(
        ["git", "rev-parse", "--verify", revision],
        capture_output=True,
        text=True,
        check=True,
        timeout=HTTP_TIMEOUT_S,
    )
    return result.stdout.strip()


def is_tested(read: Reader, repo: str, tree: str) -> bool:
    name = ARTIFACT_PREFIX + tree
    query = urllib.parse.urlencode({"name": name, "per_page": 100})
    for artifact in read(f"/repos/{repo}/actions/artifacts?{query}")["artifacts"]:
        origin = artifact.get("workflow_run") or {}
        if (
            artifact.get("name") != name
            or artifact.get("expired") is not False
            or origin.get("repository_id") is None
            or origin.get("head_repository_id") != origin["repository_id"]
        ):
            continue
        # The artifact only names the tree: the verdict is the one of its run.
        run = read(f"/repos/{repo}/actions/runs/{origin['id']}")
        if run.get("path") == WORKFLOW_PATH and run.get("conclusion") == "success":
            return True
    return False


def seen(env: Mapping[str, str], read: Reader, tree: str) -> bool:
    if env.get("GITHUB_EVENT_NAME") != "push" or env.get("GITHUB_REF") != "refs/heads/main":
        return False
    try:
        return is_tested(read, env["GITHUB_REPOSITORY"], tree)
    except Exception as error:  # a failure here must only cost a full run
        print(
            f"::warning::cannot tell if this code was tested, running all: {error!r}",
            file=sys.stderr,
        )
        return False


def main_run(read: Reader, repo: str, sha: str) -> dict[str, Any] | None:
    query = urllib.parse.urlencode({"head_sha": sha, "event": "push", "branch": "main"})
    runs = read(f"/repos/{repo}/actions/workflows/{WORKFLOW}/runs?{query}")["workflow_runs"]
    expected = {"head_sha": sha, "head_branch": "main", "event": "push"}
    runs = [r for r in runs if all(r.get(key) == value for key, value in expected.items())]
    return max(runs, key=lambda r: r["id"], default=None)


def wait_main(
    read: Reader,
    repo: str,
    sha: str,
    *,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
) -> str | None:
    """None once green, otherwise why not."""
    start = clock()
    # Only GitHub answering that there is no run, ever, ends the wait early: once a run
    # was seen, or while the API fails, one bad answer must not stop a release.
    patient = False
    while True:
        run: dict[str, Any] | None = None
        try:
            run = main_run(read, repo, sha)
            problem = f"no All Quality run of main on {sha}: is this commit on main?"
        except Exception as error:  # a passing API error: try again
            problem = f"cannot read the All Quality runs: {error!r}"
            failed = True
        else:
            failed = False
        if run is not None:
            patient = True
            if run["status"] == "completed":
                if run["conclusion"] == "success":
                    print(f"All Quality is green on {sha}: {run.get('html_url')}")
                    return None
                return (
                    f"All Quality ended as '{run['conclusion']}' on {sha}: re-run its failed jobs "
                    f"({run.get('html_url')}), then the failed jobs of this workflow"
                )
            problem = f"All Quality is still running on {sha}: {run.get('html_url')}"
        if clock() - start >= (FINISH_S if patient or failed else APPEAR_S):
            return problem
        print(problem, flush=True)
        sleep(POLL_S)


def main(argv: list[str]) -> int:
    read = github_reader(os.environ)
    if argv == ["seen"]:
        tree = git("HEAD^{tree}")
        found = seen(os.environ, read, tree)
        print(f"tree={tree}\nseen={'true' if found else 'false'}")
        return 0
    if argv == ["wait-main"]:
        problem = wait_main(read, os.environ["GITHUB_REPOSITORY"], git("HEAD^{commit}"))
        if problem:
            print(f"::error::{problem}")
        return 1 if problem else 0
    print("Usage: tested_code.py seen|wait-main", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
