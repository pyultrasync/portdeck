"""Every test runs under the time limit in pyproject.toml; a hung test fails with every thread's
stack and the session goes on."""

import os
import signal
import subprocess
import sys
from pathlib import Path
from xml.etree import ElementTree

ROOT = Path(__file__).resolve().parents[1]
LONGEST_BOUNDED_WAIT = 20
CHILD_LIMIT = 1
MARGIN = 2
CHILD_CAP = 30

HANGING = """import signal
import threading


def test_hangs_forever():
    threading.Thread(
        target=threading.Event().wait, name="portdeck-hang-helper", daemon=True
    ).start()
    threading.Event().wait()


def test_after_the_hang():
    assert True


def test_zero_arms_nothing():
    assert signal.getitimer(signal.ITIMER_REAL)[0] == 0
"""


def _run_child(tmp_path, limit: str, *select):
    (tmp_path / "conftest.py").write_text((ROOT / "tests" / "conftest.py").read_text())
    (tmp_path / "pytest.ini").write_text(f"[pytest]\nportdeck_test_timeout = {limit}\n")
    (tmp_path / "test_hang.py").write_text(HANGING)
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "-q",
            "-p",
            "no:cacheprovider",
            f"--junitxml={tmp_path / 'report.xml'}",
            *select,
        ],
        check=False,
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=CHILD_CAP,
        env={**os.environ, "PYTHONPATH": str(ROOT / "src")},
    )
    report = ElementTree.parse(tmp_path / "report.xml").getroot()
    return result, {case.get("name"): case for case in report.iter("testcase")}


def test_the_configured_limit_is_longer_than_the_longest_bounded_wait(pytestconfig):
    """Fails if the configured limit is not 60 s or not above the suite's longest bounded wait."""
    limit = float(pytestconfig.getini("portdeck_test_timeout"))
    assert limit == 60 and limit > LONGEST_BOUNDED_WAIT


def test_every_test_runs_with_the_alarm_armed():
    """Fails if a test in the real suite runs without the alarm armed."""
    remaining = signal.getitimer(signal.ITIMER_REAL)[0]
    assert 0 < remaining <= 60


def test_a_hung_test_fails_with_every_threads_stack_and_the_session_goes_on(tmp_path):
    """Fails if a hung test does not fail on time with every thread's stack, or the next test
    does not run."""
    result, cases = _run_child(
        tmp_path,
        str(CHILD_LIMIT),
        "test_hang.py::test_hangs_forever",
        "test_hang.py::test_after_the_hang",
    )
    assert result.returncode == 1
    out = result.stdout
    assert "portdeck: test passed its time limit of 1 s; every thread's stack follows" in out
    assert "Thread MainThread (" in out and "Thread portdeck-hang-helper (" in out
    assert ", in test_hangs_forever\n" in out
    hung = cases["test_hangs_forever"]
    assert hung.find("failure") is not None
    assert CHILD_LIMIT <= float(hung.get("time")) < CHILD_LIMIT + MARGIN
    assert list(cases["test_after_the_hang"]) == []


def test_a_limit_of_zero_arms_nothing(tmp_path):
    """Fails if a limit of 0 still arms the alarm."""
    result, cases = _run_child(tmp_path, "0", "test_hang.py::test_zero_arms_nothing")
    assert result.returncode == 0 and list(cases["test_zero_arms_nothing"]) == []
