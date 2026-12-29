"""Start, stop, start all and the probe for an address service: no-op lines, its own address."""

import json
from pathlib import Path

import httpx
from starlette.testclient import TestClient

from portdeck.forward import LiveState
from portdeck.proxy import (
    ADDRESS_START_NOOP,
    ADDRESS_STOP_NOOP,
    PROBE_PATHS,
    REQUEST_HEADER,
    START_ALL_PATH,
    START_ALL_REFUSED,
    START_ALL_SKIPPED,
    START_ALL_STARTED,
    TOKEN_HEADER,
    build_app,
)
from portdeck.registry import Service
from portdeck.settings import Settings

ORDERS = Service(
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
LEDGER = Service(
    name="demo-ledger",
    context=None,
    namespace=None,
    target=None,
    remote_port=None,
    local_port=None,
    openapi_path="/openapi.json",
    environment="dev",
    read_only=False,
    address="http://ledger.example.test:8081/base/",
)
BASE = "http://ledger.example.test:8081/base"
SETTINGS = Settings(port=9123, registry_path=Path("/nonexistent"))
DENY_ALL = Settings(port=9123, registry_path=Path("/nonexistent"), context_deny=("*",))
DOCUMENT = {"openapi": "3.0.0", "info": {"title": "t", "version": "1"}, "paths": {}}


def _not_found(request: httpx.Request) -> httpx.Response:
    return httpx.Response(404)


def _setup(settings: Settings = SETTINGS, handler=_not_found, states=None):
    started: list[Service] = []
    stopped: list[Service] = []
    requests: list[httpx.Request] = []
    snapshot = {} if states is None else states

    def record(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return handler(request)

    app = build_app(
        (LEDGER, ORDERS),
        settings,
        transport=httpx.MockTransport(record),
        live=lambda: snapshot,
        page_forward=(started.append, stopped.append),
        spec_probe=True,
    )
    client = TestClient(app, base_url="http://127.0.0.1:9123", client=("127.0.0.1", 50000))
    return client, started, stopped, requests


def _post(client: TestClient, path: str) -> httpx.Response:
    page = client.get("/").text
    token = page.split('name="portdeck-token" content="', 1)[1].split('"', 1)[0]
    return client.post(path, headers={TOKEN_HEADER: token, REQUEST_HEADER: "1"})


def _quiet(kubectl) -> None:
    assert kubectl.calls == []
    assert kubectl.processes == []


def test_start_on_an_address_service_is_a_no_op_line(kubectl):
    client, started, _, requests = _setup()
    response = _post(client, "/forward/demo-ledger/start")
    assert response.status_code == 202
    assert response.text == ADDRESS_START_NOOP.format(name="demo-ledger")
    assert response.text == "demo-ledger is reached at its address; nothing was started"
    assert started == []
    assert requests == []
    _quiet(kubectl)


def test_stop_on_an_address_service_is_a_no_op_line(kubectl):
    client, _, stopped, _ = _setup()
    response = _post(client, "/forward/demo-ledger/stop")
    assert response.status_code == 200
    assert response.text == ADDRESS_STOP_NOOP.format(name="demo-ledger")
    assert stopped == []
    _quiet(kubectl)


def test_a_recorded_live_state_does_not_change_the_address_answers(kubectl):
    states = {"demo-ledger": LiveState("running", "invented reason")}
    client, started, stopped, _ = _setup(states=states)
    start = _post(client, "/forward/demo-ledger/start")
    assert start.text == ADDRESS_START_NOOP.format(name="demo-ledger")
    stop = _post(client, "/forward/demo-ledger/stop")
    assert stop.text == ADDRESS_STOP_NOOP.format(name="demo-ledger")
    assert started == []
    assert stopped == []
    _quiet(kubectl)


def test_start_all_skips_the_address_service(kubectl):
    client, started, _, _ = _setup()
    response = _post(client, START_ALL_PATH)
    assert response.status_code == 200
    assert response.json() == [
        {
            "name": "demo-ledger",
            "outcome": START_ALL_SKIPPED,
            "answer": ADDRESS_START_NOOP.format(name="demo-ledger"),
        },
        {
            "name": "demo-orders",
            "outcome": START_ALL_STARTED,
            "answer": "forward start requested: demo-orders",
        },
    ]
    assert [s.name for s in started] == ["demo-orders"]
    _quiet(kubectl)


def test_the_probe_asks_each_path_at_the_address(kubectl):
    client, _, _, requests = _setup()
    response = _post(client, "/probe/demo-ledger")
    assert response.status_code == 200
    assert response.json() == {"state": "no-document"}
    assert sorted(str(r.url) for r in requests) == sorted(BASE + p for p in PROBE_PATHS)
    assert all(TOKEN_HEADER not in r.headers for r in requests)
    _quiet(kubectl)


def test_the_probe_finds_a_document_at_the_address(kubectl):
    def handler(request: httpx.Request) -> httpx.Response:
        if str(request.url) == BASE + "/openapi.json":
            return httpx.Response(200, content=json.dumps(DOCUMENT).encode())
        return httpx.Response(404)

    client, _, _, _ = _setup(handler=handler)
    response = _post(client, "/probe/demo-ledger")
    assert response.json() == {
        "state": "found",
        "path": "/openapi.json",
        "title": "t",
        "version": "1",
    }
    _quiet(kubectl)


def test_the_deny_list_does_not_touch_the_address_service(kubectl):
    client, started, stopped, _ = _setup(settings=DENY_ALL)
    start = _post(client, "/forward/demo-ledger/start")
    assert start.status_code == 202
    assert start.text == ADDRESS_START_NOOP.format(name="demo-ledger")
    stop = _post(client, "/forward/demo-ledger/stop")
    assert stop.status_code == 200
    assert stop.text == ADDRESS_STOP_NOOP.format(name="demo-ledger")
    entries = {e["name"]: e for e in _post(client, START_ALL_PATH).json()}
    assert entries["demo-ledger"]["outcome"] == START_ALL_SKIPPED
    assert entries["demo-orders"]["outcome"] == START_ALL_REFUSED
    assert _post(client, "/probe/demo-ledger").json() == {"state": "no-document"}
    assert started == []
    assert stopped == []
    _quiet(kubectl)


def test_a_kubernetes_probe_still_asks_the_local_port(kubectl):
    client, _, _, requests = _setup()
    _post(client, "/probe/demo-orders")
    expected = sorted(f"http://127.0.0.1:18080{p}" for p in PROBE_PATHS)
    assert sorted(str(r.url) for r in requests) == expected
    _quiet(kubectl)
