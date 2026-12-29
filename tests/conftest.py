"""The one kubectl fake and the one port-check fake: every test runs with
portdeck.forward._start, portdeck.ports.port_free, portdeck.ports.bindable and
portdeck.ports.answers replaced, so no test can start kubectl, open a socket or reach an
address. Every test also runs under the time limit
portdeck_test_timeout in pyproject.toml: a hung test fails with every thread's stack.
Every test also reads its settings with the per-user settings file pointed at a path that never
exists. Every test also runs with portdeck.forward._run_once
replaced by the one ps, kill and lsof fake, so no test looks up or signals a real process.
Every test also starts with PORTDECK_UP_DEFER_FORWARD set to an explicit off."""

import io
import signal
import subprocess
import sys
import threading
import traceback
from dataclasses import dataclass

import pytest

from portdeck import forward, ports, settings

TIME_LIMIT_KEY = "portdeck_test_timeout"
MESSAGE = "portdeck: test passed its time limit of {limit:g} s; every thread's stack follows\n"


class _LiveStdout:
    """Gives each queued line, then reports idle once and blocks until the process ends."""

    def __init__(self, lines: list[str], ended: threading.Event, idle):
        self._lines = [f"{line}\n" for line in lines]
        self._ended = ended
        self._idle = idle

    def readline(self) -> str:
        if self._lines:
            return self._lines.pop(0)
        if self._idle is not None:
            self._idle.release()
            self._idle = None
        self._ended.wait()
        return ""


class FakeProcess:
    def __init__(self, lines, returncode, *, live=False, ignores_terminate=False, idle=None):
        self.returncode = returncode
        self.signals: list[str] = []
        self._live = live
        self._ignores_terminate = ignores_terminate
        self._ended = threading.Event()
        if live:
            self.stdout = _LiveStdout(lines, self._ended, idle)
        else:
            self.stdout = io.StringIO("".join(f"{line}\n" for line in lines))
            self._ended.set()

    def poll(self):
        return self.returncode

    def terminate(self) -> None:
        self.signals.append("terminate")
        if self._live and not self._ignores_terminate and self.returncode is None:
            self.returncode = -15
            self._ended.set()

    def kill(self) -> None:
        self.signals.append("kill")
        if self.returncode is None:
            self.returncode = -9
        self._ended.set()

    def wait(self, timeout=None):
        if self._ended.is_set():
            return self.returncode
        if timeout is not None:
            raise subprocess.TimeoutExpired("kubectl", timeout)
        self._ended.wait()
        return self.returncode


@dataclass(frozen=True)
class _Live:
    lines: list[str]
    ignores_terminate: bool


class FakeKubectl:
    """Records every argv and answers by target (argv[-2]), never by call order."""

    def __init__(self):
        self.calls: list[list[str]] = []
        self.processes: list = []
        self.idle = threading.Semaphore(0)
        self._responses: dict[str, list] = {}
        self._lock = threading.Lock()
        self.default = (["error: You must be logged in to the server (Unauthorized)"], 1)

    def respond(self, target: str, *entries) -> None:
        """Each entry is (lines, returncode) or an exception instance to raise."""
        self._responses[target] = list(entries)

    def respond_live(self, target: str, lines: list[str], ignores_terminate=False) -> None:
        """One process that prints lines, then runs until terminated or killed."""
        self._responses[target] = [_Live(lines, ignores_terminate)]

    def start(self, argv: list[str], stderr: int = subprocess.STDOUT):
        with self._lock:
            self.calls.append(list(argv))
            queue = self._responses.get(argv[-2])
            entry = queue.pop(0) if queue else self.default
        if isinstance(entry, BaseException):
            raise entry
        if isinstance(entry, _Live):
            process = FakeProcess(
                entry.lines,
                None,
                live=True,
                ignores_terminate=entry.ignores_terminate,
                idle=self.idle,
            )
        else:
            process = FakeProcess(*entry)
        process.args = list(argv)
        with self._lock:
            process.pid = 40001 + len(self.processes)
            self.processes.append(process)
        return process


@pytest.fixture(autouse=True)
def kubectl(monkeypatch):
    fake = FakeKubectl()
    monkeypatch.setattr(forward, "_start", fake.start)
    return fake


class FakePorts:
    """Answers every port free unless a test adds it to taken (held on 127.0.0.1) or to wildcard
    (held on 0.0.0.0 only); records each port asked and each (host, port) bound. Answers every
    address check not answering unless a test adds the address to answering; records each
    address checked in reached."""

    def __init__(self, commands):
        self.taken: set[int] = set()
        self.wildcard: set[int] = set()
        self.asked: list[int] = []
        self.bound: list[tuple[str, int]] = []
        self.answering: set[str] = set()
        self.reached: list[str] = []
        self._commands = commands
        self._lock = threading.Lock()

    def free(self, port: int) -> bool:
        with self._lock:
            self.asked.append(port)
            return port not in self.taken

    def bindable(self, host: str, port: int) -> bool:
        with self._lock:
            self.bound.append((host, port))
            held = {ports.LOOPBACK_HOST: self.taken, ports.WILDCARD_HOST: self.wildcard}
            return port not in held[host]

    def answers(self, address: str) -> bool:
        with self._lock:
            self.reached.append(address)
            return address in self.answering

    def holder(self, port: int, name: str | None) -> None:
        """Scripts lsof for `port`: a listener named `name`, or nothing readable."""
        answer = (0, f"p40001\nc{name}\n") if name is not None else (1, "")
        self._commands.answer(forward.lsof_argv(port), answer)


@pytest.fixture(autouse=True)
def port_check(monkeypatch, os_commands):
    fake = FakePorts(os_commands)
    monkeypatch.setattr(ports, "port_free", fake.free)
    monkeypatch.setattr(ports, "bindable", fake.bindable)
    monkeypatch.setattr(ports, "answers", fake.answers)
    return fake


class FakeCommands:
    """Answers ps and kill by exact argv; any argv not given an answer fails the test loudly."""

    def __init__(self):
        self.calls: list[list[str]] = []
        self.answers: dict[tuple[str, ...], tuple[int, str] | None] = {}
        self._lock = threading.Lock()

    def answer(self, argv: list[str], result: tuple[int, str] | None) -> None:
        self.answers[tuple(argv)] = result

    def run(self, argv: list[str]):
        with self._lock:
            self.calls.append(list(argv))
        if tuple(argv) not in self.answers:
            raise AssertionError(f"unexpected command {argv}")
        return self.answers[tuple(argv)]


@pytest.fixture(autouse=True)
def os_commands(monkeypatch):
    fake = FakeCommands()
    monkeypatch.setattr(forward, "_run_once", fake.run)
    return fake


@pytest.fixture(autouse=True)
def start_every_forward(monkeypatch):
    """Sets PORTDECK_UP_DEFER_FORWARD to an explicit off, so a test that runs `up` starts every
    forward at launch unless it unsets or sets the setting itself."""
    monkeypatch.setenv("PORTDECK_UP_DEFER_FORWARD", "0")


@pytest.fixture(autouse=True)
def user_settings(monkeypatch, tmp_path):
    """Points the per-user settings file at a path that never exists, so a developer's own
    ~/.config/portdeck/settings.env cannot change any test result."""
    path = tmp_path / "unread-user-settings.env"
    monkeypatch.setattr(settings, "USER_FILE", path)
    return path


def pytest_addoption(parser):
    parser.addini(
        TIME_LIMIT_KEY,
        "Seconds before a hung test fails with every thread's stack; 0 is off.",
        default="0",
    )


def _stacks() -> str:
    """Every thread's stack, the current one included, each headed by its name and ident."""
    names = {thread.ident: thread.name for thread in threading.enumerate()}
    parts = []
    for ident, frame in sys._current_frames().items():
        parts.append(f"Thread {names.get(ident, 'unknown')} ({ident}):\n")
        parts.extend(traceback.format_stack(frame))
    return "".join(parts)


@pytest.hookimpl(wrapper=True)
def pytest_runtest_protocol(item, nextitem):
    """Arms one SIGALRM per test for its setup, call and teardown; on expiry the test fails."""
    limit = float(item.config.getini(TIME_LIMIT_KEY))
    if limit <= 0:
        return (yield)

    def on_alarm(signum, frame):
        pytest.fail(MESSAGE.format(limit=limit) + _stacks(), pytrace=False)

    previous = signal.signal(signal.SIGALRM, on_alarm)
    signal.setitimer(signal.ITIMER_REAL, limit)
    try:
        return (yield)
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, previous)
