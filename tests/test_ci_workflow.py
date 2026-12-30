"""The CI workflow's test-running jobs carry a time limit of a few minutes; held here."""

import re
from pathlib import Path

import pytest
import yaml
from test_setup_doc import README

ROOT = Path(__file__).resolve().parents[1]
CI = (ROOT / ".github" / "workflows" / "ci.yml").read_text()
TEST_STEP = "- run: uv run pytest -q"
LIMIT_PREFIX = "    timeout-minutes: "
FLOOR = 5
CEILING = 15


def _jobs(text: str) -> dict[str, list[str]]:
    """Each job under `jobs:` mapped to its lines, split on two-space-indented `name:` headers."""
    jobs: dict[str, list[str]] = {}
    current = None
    for line in text.split("\njobs:\n", 1)[1].splitlines():
        if line and not line.startswith(" "):
            break
        if line.startswith("  ") and not line.startswith("   ") and line.endswith(":"):
            current = line.strip().removesuffix(":")
            jobs[current] = []
        elif current is not None:
            jobs[current].append(line)
    return jobs


def _test_jobs(text: str) -> dict[str, list[str]]:
    """The jobs with a step exactly equal to TEST_STEP."""
    return {
        name: lines
        for name, lines in _jobs(text).items()
        if TEST_STEP in [line.strip() for line in lines]
    }


def _limit(lines: list[str]) -> int | None:
    """The job's one `timeout-minutes` value, or None when absent, repeated or not a number."""
    values = [line.removeprefix(LIMIT_PREFIX) for line in lines if line.startswith(LIMIT_PREFIX)]
    if len(values) != 1 or not values[0].isdigit():
        return None
    return int(values[0])


def _violations(text: str) -> list[str]:
    """Names of test-running jobs whose limit is missing or outside FLOOR..CEILING minutes."""
    violations = []
    for name, lines in _test_jobs(text).items():
        limit = _limit(lines)
        if limit is None or not FLOOR <= limit <= CEILING:
            violations.append(name)
    return violations


def test_the_workflow_has_a_test_running_job():
    """Fails if no job runs the suite, which would let the limit check pass on nothing."""
    assert list(_test_jobs(CI)) == ["test"]


def test_every_test_running_job_has_a_time_limit_within_the_ceiling():
    """Fails if a job that runs the suite has no `timeout-minutes` or one above CEILING."""
    assert _violations(CI) == []


def test_the_check_fails_when_the_limit_is_removed():
    """Fails if deleting the `timeout-minutes` line would go unnoticed."""
    removed = "\n".join(line for line in CI.splitlines() if not line.startswith(LIMIT_PREFIX))
    assert removed != CI
    assert _violations(removed) == ["test"]


def test_the_check_fails_when_the_limit_is_raised():
    """Fails if raising the limit above CEILING would go unnoticed."""
    raised = CI.replace(f"{LIMIT_PREFIX}10\n", f"{LIMIT_PREFIX}{CEILING + 1}\n")
    assert raised != CI
    assert _violations(raised) == ["test"]


NODE_STEP = "- uses: actions/setup-node@v4"
NODE_PREFIX = 'node-version: "'


def _node_pin(lines: list[str]) -> str | None:
    """The job's exact x.y.z Node version when one setup-node step precedes TEST_STEP, else None."""
    steps = [line.strip() for line in lines]
    if steps.count(NODE_STEP) != 1 or TEST_STEP not in steps:
        return None
    if steps.index(NODE_STEP) > steps.index(TEST_STEP):
        return None
    values = [
        s.removeprefix(NODE_PREFIX).removesuffix('"') for s in steps if s.startswith(NODE_PREFIX)
    ]
    if len(values) != 1:
        return None
    parts = values[0].split(".")
    return values[0] if len(parts) == 3 and all(p.isdigit() for p in parts) else None


def test_the_test_job_installs_an_exact_node_before_the_suite():
    """Fails if the test job stops installing Node 24.11.1 before it runs the suite."""
    assert _node_pin(_test_jobs(CI)["test"]) == "24.11.1"


def test_the_node_check_fails_on_a_floating_major():
    """Fails if pinning only the Node major version would go unnoticed."""
    floating = CI.replace(f'{NODE_PREFIX}24.11.1"', f'{NODE_PREFIX}24"')
    assert floating != CI
    assert _node_pin(_test_jobs(floating)["test"]) is None


def test_the_node_check_fails_when_the_step_is_removed():
    """Fails if deleting the setup-node step would go unnoticed."""
    kept = [line for line in CI.splitlines(keepends=True) if line.strip() != NODE_STEP]
    removed = "".join(kept)
    assert removed != CI
    assert _node_pin(_test_jobs(removed)["test"]) is None


def test_the_suite_runs_on_each_named_python_and_the_3_12_check_keeps_its_name():
    """Fails if CI drops Python 3.12 or 3.14, renames a check or stops installing the version."""
    job = yaml.safe_load(CI)["jobs"]["test"]
    assert job["name"] == "${{ matrix.check }}"
    assert job["strategy"]["matrix"] == {
        "include": [
            {"check": "test", "python": "3.12"},
            {"check": "test-3.14", "python": "3.14"},
        ]
    }
    [setup] = [s for s in job["steps"] if s.get("uses", "").startswith("astral-sh/setup-uv@")]
    assert setup["with"] == {"python-version": "${{ matrix.python }}"}


# The README's name for each runner label; a label missing here fails the check.
SYSTEMS = {"ubuntu-latest": "Ubuntu"}


def _tested(text: str) -> tuple[str, str]:
    """The system and Python versions the workflow runs the suite on, as README.md names them."""
    [name] = _test_jobs(text)
    job = yaml.safe_load(text)["jobs"][name]
    versions = " and ".join(entry["python"] for entry in job["strategy"]["matrix"]["include"])
    assert versions
    return SYSTEMS[job["runs-on"]], versions


def test_the_readme_states_the_system_and_python_versions_ci_tests():
    """Fails if README.md claims as tested another system or other versions than ci.yml runs."""
    flat = " ".join(README.split())
    stated = re.findall(r"tests run on (\w+) with Python (3\.\d+(?:(?:, | and )3\.\d+)*)", flat)
    assert stated == [_tested(CI)]


def test_the_tested_versions_follow_the_workflow():
    """Fails if a changed Python version or runner in ci.yml would go unnoticed."""
    changed = CI.replace('python: "3.14"', 'python: "3.13"')
    assert changed != CI
    assert _tested(changed) != _tested(CI)
    moved = CI.replace("runs-on: ubuntu-latest", "runs-on: macos-latest")
    assert moved != CI
    with pytest.raises(KeyError):
        _tested(moved)
