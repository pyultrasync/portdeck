"""SIGTERM ends up and forward exactly as an interrupt does, through the one kubectl fake in
tests/conftest.py."""

import functools
import signal
import threading
from pathlib import Path

import pytest
import uvicorn

from portdeck import cli
from portdeck.forward import WAKE_EVERY, forward_all

ROOT = Path(__file__).resolve().parent.parent

SERVICES_TOML = (
    "[[services]]\n"
    'name = "demo-orders"\n'
    'context = "demo-cluster"\n'
    'namespace = "demo"\n'
    'target = "svc/demo-orders"\n'
    "remotePort = 8080\n"
    "localPort = 18080\n"
    'openapiPath = "/openapi.json"\n'
    'environment = "dev"\n'
    "readOnly = false\n"
    "\n"
    "[[services]]\n"
    'name = "sample-billing"\n'
    'context = "demo-cluster"\n'
    'namespace = "demo"\n'
    'target = "svc/sample-billing"\n'
    "remotePort = 8000\n"
    "localPort = 18081\n"
    'openapiPath = "/openapi.json"\n'
    'environment = "staging"\n'
    "readOnly = true\n"
)

FORWARDING_18080 = "Forwarding from 127.0.0.1:18080 -> 8080"
FORWARDING_18081 = "Forwarding from 127.0.0.1:18081 -> 8000"
UP_FINAL = "demo-orders\tstopped\t1\tstopped\nsample-billing\tstopped\t1\tstopped\n"
RUNNING = [
    "portdeck: demo-orders: running on 127.0.0.1:18080",
    "portdeck: sample-billing: running on 127.0.0.1:18081",
]


@pytest.fixture
def registry(tmp_path, monkeypatch):
    """Writes the invented services file and points PORTDECK_REGISTRY at it."""
    path = tmp_path / "services.toml"
    path.write_text(SERVICES_TOML)
    monkeypatch.setenv("PORTDECK_REGISTRY", str(path))
    monkeypatch.delenv("PORTDECK_CONTEXT_DENY", raising=False)
    return path


@pytest.fixture
def sentinel():
    """Installs a recording SIGTERM handler, so a missing command handler never kills pytest,
    and puts the earlier handler back afterwards."""
    seen = []

    def handler(signum, frame):
        seen.append(signum)

    previous = signal.signal(signal.SIGTERM, handler)
    try:
        yield handler, seen
    finally:
        signal.signal(signal.SIGTERM, previous)


def _run(argv) -> int:
    with pytest.raises(SystemExit) as caught:
        cli.main(argv)
    return caught.value.code


def _both_live(kubectl) -> None:
    kubectl.respond_live("svc/demo-orders", [FORWARDING_18080])
    kubectl.respond_live("svc/sample-billing", [FORWARDING_18081])


def _assert_up_stopped(kubectl, capsys, code) -> None:
    assert code == 0
    assert len(kubectl.processes) == 2
    for process in kubectl.processes:
        assert process.signals == ["terminate"] and process.returncode == -15
    captured = capsys.readouterr()
    assert captured.err.endswith("portdeck: up stopped\n") and "Traceback" not in captured.err
    assert captured.out.endswith(UP_FINAL)


@pytest.mark.parametrize("signum", [signal.SIGINT, signal.SIGTERM])
def test_up_ends_every_forward_on_sigterm_as_on_interrupt(
    signum, registry, kubectl, sentinel, monkeypatch, capsys
):
    """Fails if SIGTERM during `portdeck up` leaves a forward running, prints differently or
    exits differently from SIGINT, or leaves the command's handler installed."""
    handler, seen = sentinel
    assert signal.getsignal(signal.SIGINT) is signal.default_int_handler
    _both_live(kubectl)

    def runner(app, host, port):
        assert signal.getsignal(signal.SIGTERM) is signal.default_int_handler
        assert kubectl.idle.acquire(timeout=5)
        assert kubectl.idle.acquire(timeout=5)
        signal.raise_signal(signum)
        raise AssertionError("signal did not interrupt the server")

    monkeypatch.setattr(cli, "_run_server", runner)
    _assert_up_stopped(kubectl, capsys, _run(["up"]))
    assert seen == []
    assert signal.getsignal(signal.SIGTERM) is handler


def test_up_sigterm_through_the_server_signal_capture_ends_every_forward(
    registry, kubectl, sentinel, monkeypatch, capsys
):
    """Fails if a SIGTERM captured by the server's own signal capture, then raised again once
    it has shut down, does not end every forward as an interrupt does."""
    handler, seen = sentinel
    _both_live(kubectl)

    def runner(app, host, port):
        assert kubectl.idle.acquire(timeout=5)
        assert kubectl.idle.acquire(timeout=5)
        server = uvicorn.Server(uvicorn.Config(app, log_config=None))
        with server.capture_signals():
            signal.raise_signal(signal.SIGTERM)
            assert server.should_exit
        raise AssertionError("the captured SIGTERM was not raised again")

    monkeypatch.setattr(cli, "_run_server", runner)
    _assert_up_stopped(kubectl, capsys, _run(["up"]))
    assert seen == []
    assert signal.getsignal(signal.SIGTERM) is handler


@pytest.mark.parametrize("signum", [signal.SIGINT, signal.SIGTERM])
def test_forward_ends_every_forward_on_sigterm_as_on_interrupt(
    signum, registry, kubectl, sentinel, monkeypatch, capsys
):
    """Fails if SIGTERM during `portdeck forward` leaves a child running, prints differently or
    exits differently from SIGINT, or leaves the command's handler installed."""
    handler, seen = sentinel
    _both_live(kubectl)
    timeouts = []

    def signalling_wait(fs, timeout):
        timeouts.append(timeout)
        assert threading.current_thread() is threading.main_thread()
        assert signal.getsignal(signal.SIGTERM) is signal.default_int_handler
        assert kubectl.idle.acquire(timeout=5)
        assert kubectl.idle.acquire(timeout=5)
        signal.raise_signal(signum)
        raise AssertionError("signal did not interrupt the wait")

    monkeypatch.setattr(cli, "forward_all", functools.partial(forward_all, wait=signalling_wait))
    code = _run(["forward"])
    assert code == 130
    assert timeouts == [WAKE_EVERY]
    captured = capsys.readouterr()
    assert captured.out == ""
    lines = captured.err.splitlines()
    assert lines[-1] == "portdeck: forward stopped"
    assert all(line in lines for line in RUNNING)
    assert len(kubectl.processes) == 2
    for process in kubectl.processes:
        assert process.signals == ["terminate"] and process.returncode == -15
    assert seen == []
    assert signal.getsignal(signal.SIGTERM) is handler


def test_both_commands_put_back_the_earlier_handler_on_normal_return(
    registry, sentinel, monkeypatch
):
    """Fails if `portdeck forward` or `portdeck up` returning normally leaves the command's
    SIGTERM handler installed, or up's server runs without it."""
    handler, seen = sentinel
    assert _run(["forward"]) == 1
    assert signal.getsignal(signal.SIGTERM) is handler
    recorded = []

    def runner(app, host, port):
        recorded.append(signal.getsignal(signal.SIGTERM))

    monkeypatch.setattr(cli, "_run_server", runner)
    assert _run(["up"]) == 0
    assert recorded == [signal.default_int_handler]
    assert signal.getsignal(signal.SIGTERM) is handler
    assert seen == []


def test_up_puts_back_the_earlier_handler_when_the_server_raises(
    registry, sentinel, monkeypatch
):
    """Fails if a server that raises leaves the command's SIGTERM handler installed."""
    handler, _ = sentinel

    def runner(app, host, port):
        raise RuntimeError("boom")

    monkeypatch.setattr(cli, "_run_server", runner)
    with pytest.raises(RuntimeError):
        cli.main(["up"])
    assert signal.getsignal(signal.SIGTERM) is handler


def test_the_terminate_handler_is_only_installed_on_the_main_thread(sentinel):
    """Fails if the handler is installed (or raises) off the main thread, or is not put back
    when the block raises on the main thread."""
    handler, _ = sentinel
    recorded = []
    errors = []

    def body():
        try:
            with cli._terminate_as_interrupt():
                recorded.append(signal.getsignal(signal.SIGTERM))
        except Exception as error:  # noqa: BLE001 - the main thread asserts none was raised
            errors.append(error)

    thread = threading.Thread(target=body)
    thread.start()
    thread.join(5)
    assert recorded == [handler]
    assert errors == []
    with pytest.raises(ValueError), cli._terminate_as_interrupt():
        raise ValueError("inside")
    assert signal.getsignal(signal.SIGTERM) is handler


def test_design_states_sigterm_is_an_interrupt():
    """Fails if docs/DESIGN.md stops stating that SIGTERM is treated as an interrupt and the
    earlier handler is put back."""
    text = (ROOT / "docs" / "DESIGN.md").read_text()
    flat = " ".join(text.split())
    assert "treat a terminate signal (SIGTERM, a plain `kill`) exactly as an interrupt" in flat
    assert "is put back when it returns, on every path" in flat
