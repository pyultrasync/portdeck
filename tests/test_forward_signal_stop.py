"""A kubectl forward ended by SIGINT, SIGTERM or exit 0 that portdeck did not send is stopped,
not retried."""

import threading
from pathlib import Path

import pytest

from portdeck.forward import (
    LIVE_REASONS,
    MAX_ATTEMPTS,
    REASON_SIGNALLED,
    REASON_STOPPED,
    SIGNAL_STOP_CODES,
    LiveState,
    Outcome,
    Stop,
    supervise,
)
from portdeck.registry import Service

ROOT = Path(__file__).resolve().parents[1]
FWD = "Forwarding from 127.0.0.1:18080 -> 8080"
NOT_RETRYING = "demo-orders: kubectl ended by a stop signal; not retrying"
DESIGN_SENTENCE = (
    "A forward whose `kubectl` ends with exit status 0, or is ended by SIGINT or SIGTERM, when "
    "portdeck did not stop it itself, is a stop: it is reported `stopped` with reason `kubectl "
    "ended by a stop signal`, after that attempt, with no retry and no wait, and prints `<name>: "
    "kubectl ended by a stop signal; not retrying` once. Every other exit is retried as above."
)


def _service() -> Service:
    return Service(
        name="demo-orders",
        context="demo-cluster",
        namespace="demo",
        target="svc/demo-orders",
        remote_port=8080,
        local_port=18080,
        openapi_path="/openapi.json",
        environment="dev",
        read_only=False,
    )


def test_signal_stop_codes_are_exact():
    """Fails if the stop codes are not exactly -SIGINT, -SIGTERM and 0, or the reason is not live."""
    assert SIGNAL_STOP_CODES == (-2, -15, 0)
    assert REASON_SIGNALLED in LIVE_REASONS


@pytest.mark.parametrize("lines", [[FWD], []], ids=["ran", "not-ran"])
@pytest.mark.parametrize("returncode", [-2, -15, 0])
def test_a_signal_end_is_stopped_after_one_attempt(kubectl, returncode, lines):
    """Fails if a kubectl ended by a stop signal or exit 0 is retried or not reported stopped."""
    service = _service()
    kubectl.respond(service.target, (lines, returncode))
    stop = Stop()
    waits, out = [], []
    outcome = supervise(service, stop=stop, sleep=waits.append, report=out.append)
    assert not any("attempt 1 of 5 ended" in line for line in out)
    assert len(kubectl.calls) == 1
    assert waits == []
    assert stop.live()["demo-orders"] == LiveState("stopped", REASON_SIGNALLED)
    assert out.count(NOT_RETRYING) == 1
    assert outcome == Outcome("demo-orders", "stopped", 1, "")


def test_exit_one_still_retries(kubectl):
    """Fails if a kubectl that exits 1 after running is no longer retried."""
    service = _service()
    kubectl.respond(service.target, ([FWD], 1))
    waits, out = [], []
    outcome = supervise(service, sleep=waits.append, report=out.append)
    assert "demo-orders: attempt 1 of 5 ended (exited); retrying in 1 s" in out
    assert len(kubectl.calls) == 2
    assert waits == [1]
    assert outcome.state == "needs-login"
    assert not any("not retrying" in line for line in out)


def test_a_signal_on_the_last_attempt_is_a_stop(kubectl):
    """Fails if a signal end on the last attempt is reported failed instead of stopped."""
    service = _service()
    kubectl.respond(service.target, *[([FWD], 1)] * (MAX_ATTEMPTS - 1), ([FWD], -2))
    stop = Stop()
    waits = []
    outcome = supervise(service, stop=stop, sleep=waits.append)
    assert outcome == Outcome("demo-orders", "stopped", MAX_ATTEMPTS, "")
    assert waits == [1, 2, 4, 8]
    assert stop.live()["demo-orders"] == LiveState("stopped", REASON_SIGNALLED)
    assert len(kubectl.calls) == MAX_ATTEMPTS


@pytest.mark.parametrize("how", ["set", "stop_one"])
def test_portdecks_own_stop_keeps_the_stopped_reason(kubectl, how):
    """Fails if portdeck's own stop of a live forward is reported as a signal end."""
    service = _service()
    kubectl.respond_live(service.target, [FWD])
    stop = Stop()
    out, results = [], []
    thread = threading.Thread(
        target=lambda: results.append(supervise(service, stop=stop, report=out.append)),
        daemon=True,
    )
    thread.start()
    assert kubectl.idle.acquire(timeout=5)
    if how == "set":
        stop.set()
    else:
        stop.stop_one("demo-orders")
    thread.join(5)
    assert not thread.is_alive()
    assert kubectl.processes[0].returncode == -15
    assert stop.live()["demo-orders"] == LiveState("stopped", REASON_STOPPED)
    assert results[0].state == "stopped"
    assert results[0].detail == "stopped"
    assert not any("not retrying" in line for line in out)
    assert len(kubectl.calls) == 1


def test_design_states_a_signal_end_is_a_stop():
    """Fails if the design no longer states that a signal end is a stop without a retry."""
    text = " ".join((ROOT / "docs" / "DESIGN.md").read_text(encoding="utf-8").split())
    assert " ".join(DESIGN_SENTENCE.split()) in text
