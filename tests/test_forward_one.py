"""Per-service start and stop on the forward supervisor, through the one kubectl fake in tests/conftest.py."""

import threading

from portdeck import forward
from portdeck.forward import (
    ALREADY_RUNNING,
    REASON_DENIED,
    REASON_FORWARDING,
    REASON_NOT_RUNNING,
    REASON_PORT_TAKEN,
    REASON_STOPPED,
    LiveState,
    Outcome,
    Stop,
    forward_all,
    start_one,
)
from portdeck.registry import Service

FWD_ORDERS = "Forwarding from 127.0.0.1:18080 -> 8080"
FWD_BILLING = "Forwarding from 127.0.0.1:18081 -> 8000"


def _service(name="demo-orders", context="demo-cluster", local=18080, remote=8080) -> Service:
    return Service(
        name=name,
        context=context,
        namespace="demo",
        target=f"svc/{name}",
        remote_port=remote,
        local_port=local,
        openapi_path="/openapi.json",
        environment="dev",
        read_only=False,
    )


def _start_in_thread(service: Service, stop: Stop, results: list) -> threading.Thread:
    thread = threading.Thread(
        target=lambda: results.append(start_one(service, (), stop=stop)), daemon=True
    )
    thread.start()
    return thread


def test_stop_one_ends_only_that_service(kubectl):
    """Fails if stopping one service ends another's forward or leaves its own running."""
    orders = _service()
    billing = _service("sample-billing", local=18081, remote=8000)
    kubectl.respond_live(orders.target, [FWD_ORDERS])
    kubectl.respond_live(billing.target, [FWD_BILLING])
    stop = Stop()
    orders_results: list = []
    billing_results: list = []
    orders_thread = _start_in_thread(orders, stop, orders_results)
    assert kubectl.idle.acquire(timeout=5)
    billing_thread = _start_in_thread(billing, stop, billing_results)
    assert kubectl.idle.acquire(timeout=5)

    stop.stop_one("demo-orders")

    assert kubectl.processes[0].signals == ["terminate"]
    assert kubectl.processes[1].poll() is None
    assert stop.live()["sample-billing"] == LiveState("running", REASON_FORWARDING)
    orders_thread.join(5)
    assert not orders_thread.is_alive()
    assert stop.live()["demo-orders"] == LiveState("stopped", REASON_STOPPED)
    assert orders_results[0].detail == "stopped"

    stop.set()
    billing_thread.join(5)
    assert not billing_thread.is_alive()
    assert len(kubectl.calls) == 2


def test_a_service_stopped_on_request_is_reported_stopped_at_the_end(kubectl):
    """Fails if a forward stopped on request from the page is not reported stopped in the final outcomes."""
    orders = _service()
    billing = _service("sample-billing", local=18081, remote=8000)
    kubectl.respond_live(orders.target, [FWD_ORDERS])
    kubectl.respond_live(billing.target, [FWD_BILLING])
    stop = Stop()
    results: list = []
    thread = threading.Thread(
        target=lambda: results.append(forward_all([orders, billing], (), stop=stop)), daemon=True
    )
    thread.start()
    assert kubectl.idle.acquire(timeout=5)
    assert kubectl.idle.acquire(timeout=5)

    stop.stop_one("demo-orders")
    assert stop.live()["sample-billing"] == LiveState("running", REASON_FORWARDING)
    stop.set()

    thread.join(5)
    assert not thread.is_alive()
    assert results == [
        (
            Outcome("demo-orders", "stopped", 1, "stopped"),
            Outcome("sample-billing", "stopped", 1, "stopped"),
        )
    ]


def test_stop_one_during_backoff_is_never_relaunched(kubectl):
    """Fails if a service stopped on request during its backoff is launched again."""
    service = _service()
    exited = ([FWD_ORDERS, "error: lost connection to pod"], 1)
    kubectl.respond(service.target, exited, exited, exited, exited, exited)
    stop = Stop()

    outcome = start_one(service, (), stop=stop, sleep=lambda _: stop.stop_one("demo-orders"))

    assert len(kubectl.calls) == 1
    assert stop.live()["demo-orders"] == LiveState("stopped", REASON_STOPPED)
    assert outcome.state == "stopped"
    assert outcome.detail == "stopped"


def test_start_one_twice_reaches_the_fake_once(kubectl):
    """Fails if starting a service that is already supervised starts a second kubectl."""
    service = _service()
    kubectl.respond_live(service.target, [FWD_ORDERS])
    stop = Stop()
    results: list = []
    thread = _start_in_thread(service, stop, results)
    assert kubectl.idle.acquire(timeout=5)

    second = start_one(service, (), stop=stop)

    assert (second.name, second.state, second.attempts, second.detail) == (
        "demo-orders",
        "running",
        0,
        ALREADY_RUNNING,
    )
    assert len(kubectl.calls) == 1
    assert stop.live()["demo-orders"] == LiveState("running", REASON_FORWARDING)
    stop.set()
    thread.join(5)
    assert not thread.is_alive()


def test_start_one_refuses_a_denied_context_before_kubectl(kubectl):
    """Fails if a denied context reaches kubectl or is not marked denied."""
    stop = Stop()

    outcome = start_one(_service(context="prod-east"), ("prod-*",), stop=stop)

    assert outcome.state == "denied"
    assert outcome.attempts == 0
    assert "'prod-*'" in outcome.detail
    assert kubectl.calls == []
    assert stop.live() == {"demo-orders": LiveState("denied", REASON_DENIED)}


def test_a_start_after_stop_one_clears_the_hold(kubectl):
    """Fails if a service stopped on request cannot be started again."""
    service = _service()
    exited = ([FWD_ORDERS, "error: lost connection to pod"], 1)
    kubectl.respond(service.target, exited, exited, exited, exited, exited)
    stop = Stop()
    start_one(service, (), stop=stop, sleep=lambda _: stop.stop_one("demo-orders"))
    kubectl.respond(service.target)

    outcome = start_one(service, (), stop=stop, sleep=lambda _: None)

    assert len(kubectl.calls) == 2
    assert outcome.state == "needs-login"


def test_a_held_service_child_is_ended_on_track(kubectl):
    """Fails if a child tracked for a service stopped on request is left running."""
    stop = Stop()
    stop.stop_one("demo-orders")
    kubectl.respond_live("svc/demo-orders", [FWD_ORDERS])
    lines: list[str] = []
    p = kubectl.start(forward.kubectl_argv(_service()))

    stop.track(p, "demo-orders", lines.append)

    assert p.signals == ["terminate"]


def test_forward_all_runs_through_start_one(kubectl, monkeypatch):
    """Fails if forward_all supervises a service other than through start_one."""
    original = forward.start_one
    recorded: list[str] = []
    lock = threading.Lock()

    def recording(service, *args, **kwargs):
        with lock:
            recorded.append(service.name)
        return original(service, *args, **kwargs)

    monkeypatch.setattr(forward, "start_one", recording)
    stop = Stop()

    outcomes = forward_all(
        [_service(context="prod-east"), _service("sample-billing", local=18081, remote=8000)],
        ("prod-*",),
        stop=stop,
    )

    assert sorted(recorded) == ["demo-orders", "sample-billing"]
    assert tuple(o.state for o in outcomes) == ("denied", "needs-login")
    assert len(kubectl.calls) == 1 and kubectl.calls[0][-2] == "svc/sample-billing"
    assert stop.live()["demo-orders"].state == "denied"
    assert forward_all([], ()) == ()


def test_stop_all_runs_through_stop_one(kubectl):
    """Fails if stopping everything does not stop each tracked service through stop_one."""
    recorded: list[str] = []

    class RecordingStop(Stop):
        def stop_one(self, name: str) -> None:
            recorded.append(name)
            super().stop_one(name)

    orders = _service()
    billing = _service("sample-billing", local=18081, remote=8000)
    kubectl.respond_live(orders.target, [FWD_ORDERS])
    kubectl.respond_live(billing.target, [FWD_BILLING])
    stop = RecordingStop()
    results: list = []
    orders_thread = _start_in_thread(orders, stop, results)
    assert kubectl.idle.acquire(timeout=5)
    billing_thread = _start_in_thread(billing, stop, results)
    assert kubectl.idle.acquire(timeout=5)

    stop.set()

    assert recorded == ["demo-orders", "sample-billing"]
    assert kubectl.processes[0].signals == ["terminate"]
    assert kubectl.processes[1].signals == ["terminate"]
    orders_thread.join(5)
    billing_thread.join(5)
    assert not orders_thread.is_alive() and not billing_thread.is_alive()
    assert stop.live()["demo-orders"] == LiveState("stopped", REASON_STOPPED)
    assert stop.live()["sample-billing"] == LiveState("stopped", REASON_STOPPED)


LOST = (["error: lost connection to pod"], 1)


def _retrying_in_thread(service: Service, stop: Stop, results: list):
    """Starts the service on a thread and returns the thread and an Event set when it reports its retry wait."""
    waiting = threading.Event()

    def report(line: str) -> None:
        if "retrying in" in line:
            waiting.set()

    thread = threading.Thread(
        target=lambda: results.append(start_one(service, (), report=report, stop=stop)),
        daemon=True,
    )
    thread.start()
    return thread, waiting


def test_stop_one_ends_a_pending_retry_wait_and_frees_the_service(kubectl, monkeypatch):
    """Fails if a stop during the retry wait leaves the service waiting or still claimed."""
    monkeypatch.setattr(forward, "FIRST_WAIT", forward.WAIT_CAP)
    service = _service()
    kubectl.respond(service.target, LOST)
    stop = Stop()
    results: list = []
    thread, waiting = _retrying_in_thread(service, stop, results)
    assert waiting.wait(5)

    stop.stop_one("demo-orders")

    thread.join(5)
    assert not thread.is_alive()
    assert stop.live()["demo-orders"] == LiveState("stopped", REASON_STOPPED)
    assert results[0].state == "stopped" and results[0].detail == "stopped"
    second = start_one(service, (), stop=stop)
    assert second.detail != ALREADY_RUNNING
    assert second.state == "needs-login"
    assert len(kubectl.calls) == 2


def test_stop_all_ends_a_pending_retry_wait(kubectl, monkeypatch):
    """Fails if stopping everything leaves a service waiting before its next attempt."""
    monkeypatch.setattr(forward, "FIRST_WAIT", forward.WAIT_CAP)
    service = _service()
    kubectl.respond(service.target, LOST)
    stop = Stop()
    results: list = []
    thread, waiting = _retrying_in_thread(service, stop, results)
    assert waiting.wait(5)

    stop.set()

    thread.join(5)
    assert not thread.is_alive()
    assert stop.live()["demo-orders"] == LiveState("stopped", REASON_STOPPED)
    assert results[0].detail == "stopped"
    assert len(kubectl.calls) == 1


def test_pause_returns_at_once_after_a_stop(kubectl):
    """Fails if pause blocks once the service or the whole supervisor has stopped."""
    one = Stop()
    one.stop_one("demo-orders")
    one.pause("demo-orders", 3600)
    every = Stop()
    every.set()
    every.pause("demo-orders", 3600)
    claimed = Stop()
    assert claimed.claim("demo-orders")
    claimed.stop_one("demo-orders")
    claimed.pause("demo-orders", 3600)


def test_a_taken_local_port_starts_no_forward_and_records_the_reason(kubectl, port_check):
    """Fails if a taken local port starts kubectl, or its outcome, state or line drift."""
    stop = Stop()
    lines: list[str] = []
    port_check.taken.add(18080)
    outcome = start_one(_service(), (), report=lines.append, stop=stop)
    assert outcome == Outcome("demo-orders", "failed", 0, REASON_PORT_TAKEN)
    assert stop.live() == {"demo-orders": LiveState("failed", REASON_PORT_TAKEN)}
    assert REASON_PORT_TAKEN == "local port already in use"
    assert REASON_PORT_TAKEN != REASON_NOT_RUNNING
    assert lines == ["demo-orders: local port 18080 is already in use; not started"]
    assert kubectl.calls == []


def test_a_port_clash_releases_the_claim_and_stop_one_does_not_block(kubectl, port_check):
    """Fails if a port clash leaves the service claimed or a later stop blocks."""
    stop = Stop()
    port_check.taken.add(18080)
    start_one(_service(), (), stop=stop)
    assert stop.claim("demo-orders") is True
    stop.release("demo-orders")
    stop.stop_one("demo-orders")
    assert stop.live()["demo-orders"] == LiveState("stopped", REASON_STOPPED)


def test_an_already_supervised_service_is_not_port_checked(port_check):
    """Fails if a service already supervised is port-checked instead of answered as running."""
    stop = Stop()
    assert stop.claim("demo-orders")
    port_check.taken.add(18080)
    assert start_one(_service(), (), stop=stop) == Outcome(
        "demo-orders", "running", 0, ALREADY_RUNNING
    )
    assert port_check.asked == []


def test_a_denied_context_is_refused_before_the_port_check(kubectl, port_check):
    """Fails if a denied context reaches the port check or kubectl."""
    assert start_one(_service(context="demo-cluster"), ("demo-*",)).state == "denied"
    assert port_check.asked == []
    assert kubectl.calls == []


def test_forward_all_skips_only_the_clashed_service(kubectl, port_check):
    """Fails if a clash on one service's port stops another service from starting."""
    port_check.taken.add(18080)
    outcomes = forward_all(
        [_service(), _service("sample-billing", local=18081, remote=8000)],
        (),
        sleep=lambda s: None,
    )
    assert outcomes[0] == Outcome("demo-orders", "failed", 0, REASON_PORT_TAKEN)
    assert [argv[-2] for argv in kubectl.calls] == ["svc/sample-billing"]
