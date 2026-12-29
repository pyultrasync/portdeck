"""Redundant page start and stop answer that nothing changed, through the one kubectl fake."""

import threading
import time
from pathlib import Path

import pytest
from starlette.testclient import TestClient

from portdeck.forward import LIVE_STATES, REASON_FORWARDING, LiveState, Stop, start_one
from portdeck.proxy import (
    CONTROL_RUNNING,
    FORWARD_START_NOOP,
    FORWARD_STOP_NOOP,
    STATUS_NOT_STARTED,
    build_app,
)
from portdeck.registry import Service
from portdeck.settings import Settings

ON = Settings(
    port=9123,
    registry_path=Path("/nonexistent"),
    page_forward=True,
    page_add_service=False,
    page_discovery=False,
)
SERVICES = (
    Service(
        name="demo-orders",
        context="invented-ctx-east",
        namespace="demo",
        target="svc/demo-orders",
        remote_port=8080,
        local_port=18080,
        openapi_path="/openapi.json",
        environment="dev",
        read_only=False,
    ),
)
START = "/forward/demo-orders/start"
STOP = "/forward/demo-orders/stop"
STARTED_LINE = "forward start requested: demo-orders"
STOPPED_LINE = "forward stopped: demo-orders"
FORWARDING = "Forwarding from 127.0.0.1:18080 -> 8080"
NO_LIVE = tuple(s for s in LIVE_STATES if s not in CONTROL_RUNNING)


def _app_client(app) -> TestClient:
    return TestClient(app, base_url="http://127.0.0.1:9123", client=("127.0.0.1", 50000))


def _token(client: TestClient) -> str:
    page = client.get("/").text
    return page.split('name="portdeck-token" content="', 1)[1].split('"', 1)[0]


def _post(client: TestClient, path: str, token: str):
    headers = {"x-portdeck-token": token, "x-portdeck-request": "1"}
    return client.post(path, headers=headers)


def test_a_stop_with_no_forward_ever_started_says_so():
    """Fails if a stop before any start claims a stop, calls one or records a state."""
    stop = Stop()
    started: list[Service] = []
    stopped: list[Service] = []
    app = build_app(SERVICES, ON, live=stop.live, page_forward=(started.append, stopped.append))
    client = _app_client(app)
    response = _post(client, STOP, _token(client))
    expected = FORWARD_STOP_NOOP.format(name="demo-orders", state=STATUS_NOT_STARTED)
    assert (response.status_code, response.text) == (200, expected)
    assert response.text != STOPPED_LINE
    assert stopped == [] and started == []
    assert stop.live() == {}


@pytest.mark.parametrize("state", NO_LIVE)
def test_a_stop_with_no_live_forward_leaves_the_state(state):
    """Fails if a stop of a forward that is not live answers a stop or rewrites its state."""
    assert "failed" in NO_LIVE
    stop = Stop()
    stop.mark("demo-orders", state, "invented reason")
    started: list[Service] = []
    page_forward = (started.append, lambda s: stop.stop_one(s.name))
    client = _app_client(build_app(SERVICES, ON, live=stop.live, page_forward=page_forward))
    response = _post(client, STOP, _token(client))
    expected = FORWARD_STOP_NOOP.format(name="demo-orders", state=state)
    assert (response.status_code, response.text) == (200, expected)
    assert started == []
    assert stop.live()["demo-orders"] == LiveState(state, "invented reason")


@pytest.mark.parametrize("state", CONTROL_RUNNING)
def test_a_start_of_a_live_forward_launches_nothing(state):
    """Fails if a start of a live forward calls the start, claims one or rewrites its state."""
    stop = Stop()
    stop.mark("demo-orders", state, "invented reason")
    started: list[Service] = []
    stopped: list[Service] = []
    app = build_app(SERVICES, ON, live=stop.live, page_forward=(started.append, stopped.append))
    client = _app_client(app)
    response = _post(client, START, _token(client))
    expected = FORWARD_START_NOOP.format(name="demo-orders", state=state)
    assert (response.status_code, response.text) == (202, expected)
    assert "start requested" not in response.text
    assert started == [] and stopped == []
    assert stop.live()["demo-orders"] == LiveState(state, "invented reason")


def test_a_second_start_of_a_running_forward_starts_no_kubectl(kubectl):
    """Fails if a second start of a running forward launches kubectl or claims a start."""
    stop = Stop()
    threads: list[threading.Thread] = []

    def start(service: Service) -> None:
        thread = threading.Thread(
            target=start_one, args=(service, ()), kwargs={"stop": stop}, daemon=True
        )
        threads.append(thread)
        thread.start()

    kubectl.respond_live("svc/demo-orders", [FORWARDING])
    page_forward = (start, lambda s: stop.stop_one(s.name))
    client = _app_client(build_app(SERVICES, ON, live=stop.live, page_forward=page_forward))
    token = _token(client)
    try:
        first = _post(client, START, token)
        assert (first.status_code, first.text) == (202, STARTED_LINE)
        assert kubectl.idle.acquire(timeout=5)
        for _ in range(500):
            current = stop.live().get("demo-orders")
            if current is not None and current.state == "running":
                break
            time.sleep(0.01)
        assert stop.live()["demo-orders"] == LiveState("running", REASON_FORWARDING)
        second = _post(client, START, token)
        expected = FORWARD_START_NOOP.format(name="demo-orders", state="running")
        assert (second.status_code, second.text) == (202, expected)
        assert len(kubectl.calls) == 1
    finally:
        stop.set()
        for thread in threads:
            thread.join(timeout=5)
            assert not thread.is_alive()


def test_without_live_the_routes_answer_as_before():
    """Fails if an app built without live answers or calls start and stop differently."""
    started: list[Service] = []
    stopped: list[Service] = []
    app = build_app(SERVICES, ON, page_forward=(started.append, stopped.append))
    client = _app_client(app)
    token = _token(client)
    start = _post(client, START, token)
    assert (start.status_code, start.text) == (202, STARTED_LINE)
    stop = _post(client, STOP, token)
    assert (stop.status_code, stop.text) == (200, STOPPED_LINE)
    assert started == [SERVICES[0]] and stopped == [SERVICES[0]]
