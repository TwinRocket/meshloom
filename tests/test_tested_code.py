"""The same code is tested once: scripts/ci/tested_code.py and the workflows that use it."""

import importlib.util
import json
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
WORKFLOWS = ROOT / ".github" / "workflows"

_spec = importlib.util.spec_from_file_location(
    "tested_code", ROOT / "scripts" / "ci" / "tested_code.py"
)
assert _spec and _spec.loader
tested_code = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(tested_code)

TREE = "a" * 40
SHA = "b" * 40
REPO = "owner/repo"
MAIN_PUSH = {
    "GITHUB_EVENT_NAME": "push",
    "GITHUB_REF": "refs/heads/main",
    "GITHUB_REPOSITORY": REPO,
}


def _jobs(name: str) -> dict[str, dict[str, Any]]:
    return yaml.safe_load((WORKFLOWS / name).read_text(encoding="utf-8"))["jobs"]


def _artifact(**over: Any) -> dict[str, Any]:
    return {
        "name": f"tested-tree-{TREE}",
        "expired": False,
        "workflow_run": {"id": 7, "repository_id": 1, "head_repository_id": 1},
        **over,
    }


def _reader(artifact: dict[str, Any] | None, **run: Any):
    answer = {"path": ".github/workflows/all-quality.yml", "conclusion": "success", **run}

    def read(path: str) -> Any:
        if "/actions/artifacts?" in path:
            assert f"name=tested-tree-{TREE}" in path
            return {"artifacts": [artifact] if artifact else []}
        assert path == f"/repos/{REPO}/actions/runs/7"
        return answer

    return read


def test_main_skips_code_that_passed() -> None:
    assert tested_code.seen(MAIN_PUSH, _reader(_artifact()), TREE) is True


@pytest.mark.parametrize(
    ("artifact", "run"),
    [
        (None, {}),
        (_artifact(expired=True), {}),
        (_artifact(name="tested-tree-other"), {}),
        (_artifact(workflow_run=None), {}),
        # A fork writes its own workflow, so its word is worth nothing.
        (_artifact(workflow_run={"id": 7, "repository_id": 1, "head_repository_id": 2}), {}),
        (_artifact(), {"conclusion": "failure"}),
        (_artifact(), {"conclusion": None}),
        (_artifact(), {"path": ".github/workflows/other.yml"}),
    ],
)
def test_main_runs_everything_without_a_green_run_on_that_code(artifact, run) -> None:
    assert tested_code.seen(MAIN_PUSH, _reader(artifact, **run), TREE) is False


@pytest.mark.parametrize(
    "env",
    [
        {"GITHUB_EVENT_NAME": "pull_request", "GITHUB_REF": "refs/pull/1/merge"},
        {"GITHUB_EVENT_NAME": "push", "GITHUB_REF": "refs/tags/1.2.3"},
        {"GITHUB_EVENT_NAME": "workflow_dispatch", "GITHUB_REF": "refs/heads/main"},
    ],
)
def test_only_a_push_to_main_may_skip(env) -> None:
    assert tested_code.seen(MAIN_PUSH | env, _reader(_artifact()), TREE) is False


def test_an_api_failure_runs_everything(capsys) -> None:
    def broken(_path: str) -> Any:
        raise OSError("api down")

    assert tested_code.seen(MAIN_PUSH, broken, TREE) is False
    assert "::warning::" in capsys.readouterr().err


class _Clock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds


def _wait(answers: list[Any]) -> tuple[str | None, float]:
    """The last answer repeats. An answer is a run, None (no run yet) or an exception."""
    clock = _Clock()

    def read(path: str) -> Any:
        assert f"head_sha={SHA}" in path and "event=push" in path and "branch=main" in path
        answer = answers.pop(0) if len(answers) > 1 else answers[0]
        if isinstance(answer, Exception):
            raise answer
        return {"workflow_runs": [answer] if answer else []}

    problem = tested_code.wait_main(read, REPO, SHA, sleep=clock.sleep, clock=clock)
    return problem, clock.now


def _run(status: str, conclusion: str | None = None, **over: Any) -> dict[str, Any]:
    base = {
        "id": 1,
        "head_sha": SHA,
        "head_branch": "main",
        "event": "push",
        "html_url": "https://run",
    }
    return {**base, "status": status, "conclusion": conclusion, **over}


def test_a_release_waits_for_the_run_of_main() -> None:
    answers = [None, OSError("blip"), _run("queued"), _run("in_progress")]
    problem, waited = _wait([*answers, _run("completed", "success")])
    assert problem is None
    assert waited == len(answers) * tested_code.POLL_S


@pytest.mark.parametrize("conclusion", ["failure", "cancelled", "timed_out", "skipped"])
def test_a_release_stops_when_main_is_not_green(conclusion) -> None:
    problem, waited = _wait([_run("completed", conclusion)])
    assert problem and conclusion in problem and "https://run" in problem
    assert waited == 0


@pytest.mark.parametrize("blip", [OSError("HTTP 502"), None])
def test_a_late_bad_answer_does_not_stop_a_release(blip) -> None:
    """After APPEAR_S, with the run already seen."""
    late = tested_code.APPEAR_S // tested_code.POLL_S + 5
    problem, waited = _wait(
        [*[_run("in_progress")] * late, blip, _run("in_progress"), _run("completed", "success")]
    )
    assert problem is None
    assert waited > tested_code.APPEAR_S


def test_an_api_that_fails_from_the_start_is_given_time() -> None:
    late = tested_code.APPEAR_S // tested_code.POLL_S + 5
    problem, _ = _wait([*[OSError("down")] * late, _run("completed", "success")])
    assert problem is None
    problem, waited = _wait([OSError("down")])
    assert problem and "cannot read" in problem
    assert waited == tested_code.FINISH_S


def test_a_release_does_not_wait_forever() -> None:
    problem, waited = _wait([None])
    assert problem and "is this commit on main?" in problem
    assert waited == tested_code.APPEAR_S
    problem, waited = _wait([_run("in_progress")])
    assert problem and "still running" in problem
    assert waited == tested_code.FINISH_S


def test_a_run_of_another_commit_or_branch_does_not_count() -> None:
    for other in ({"head_sha": "c" * 40}, {"head_branch": "feature"}, {"event": "schedule"}):
        problem, _ = _wait([_run("completed", "success", **other)])
        assert problem


def test_every_quality_job_skips_together_and_is_required() -> None:
    jobs = _jobs("all-quality.yml")
    checks = set(jobs) - {"tested", "all-quality"}
    assert len(checks) >= 8
    for name in checks:
        assert jobs[name]["needs"] == "tested", name
        # `!cancelled()`: a broken `tested` job runs them all.
        assert jobs[name]["if"] == ("${{ !cancelled() && needs.tested.outputs.seen != 'true' }}"), (
            name
        )
    assert set(jobs["all-quality"]["needs"]) == checks | {"tested"}


def test_a_tag_waits_for_main_before_anything_is_built() -> None:
    release, docker = _jobs("release.yml"), _jobs("docker.yml")
    for job in (release["quality"], docker["main-quality"]):
        assert "tested_code.py wait-main" in job["steps"][-1]["run"]
        assert job["permissions"] == {"contents": "read", "actions": "read"}
        assert job["timeout-minutes"] * 60 > tested_code.FINISH_S
    assert "quality" in release["preflight"]["needs"]
    assert docker["main-quality"]["if"] == "startsWith(github.ref, 'refs/tags/')"
    assert {"quality", "main-quality"} == set(docker["matrix"]["needs"])


@pytest.mark.skipif(
    sys.platform == "win32" or not shutil.which("jq"),
    reason="needs jq and a real bash (on Windows, bash is the WSL launcher)",
)
@pytest.mark.parametrize(
    ("seen", "tested", "others", "passes"),
    [
        ("false", "success", ["success", "success"], True),
        ("true", "success", ["skipped", "skipped"], True),
        ("false", "success", ["success", "failure"], False),
        ("false", "success", ["success", "cancelled"], False),
        # Skipped without the green run that allows it.
        ("false", "success", ["skipped", "skipped"], False),
        ("", "failure", ["success", "success"], False),
        ("true", "success", ["skipped", "failure"], False),
    ],
)
def test_the_verdict(tmp_path, seen, tested, others, passes) -> None:
    step = next(
        s for s in _jobs("all-quality.yml")["all-quality"]["steps"] if "RESULTS" in s.get("env", {})
    )
    results = {"tested": {"result": tested}} | {
        f"j{i}": {"result": r} for i, r in enumerate(others)
    }
    done = subprocess.run(
        ["bash", "-e", "-c", step["run"]],
        env={
            "PATH": "/usr/bin:/bin:/usr/local/bin",
            "SEEN": seen,
            "RESULTS": json.dumps(results),
            "GITHUB_STEP_SUMMARY": str(tmp_path / "summary"),
        },
        capture_output=True,
        text=True,
    )
    assert (done.returncode == 0) is passes, done.stdout + done.stderr
