"""A spec or relay request for an address service first checks that service alone, through the
one port stand-in in tests/conftest.py; upstreams are an in-process MockTransport, kubectl only
the conftest fake, and no test reaches an address."""

import json
import threading
from pathlib import Path

import httpx
import pytest
from starlette.testclient import TestClient

from portdeck import cli, forward
from portdeck.proxy import (
    ADDRESS_REFUSED,
    ADDRESS_REFUSED_STATUS,
    FORWARD_NOT_RUNNING,
    FORWARD_NOT_RUNNING_STATUS,
    REASON_NOT_STARTED,
    REQUEST_HEADER,
    STATUS_NOT_STARTED,
    TOKEN_HEADER,
    VIEWER_NOTE,
    build_app,
)
from portdeck.registry import Service
from portdeck.settings import Settings

LEDGER = "http://127.0.0.1:18090"
AUDIT = "http://127.0.0.1:18091"
DOC = {"openapi": "3.0.0", "info": {"title": "t", "version": "1"}, "paths": {}}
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
ORDERS_TOML = (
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
)
LEDGER_TOML = (
    "[[services]]\n"
    'name = "demo-ledger"\n'
    f'address = "{LEDGER}"\n'
    'environment = "dev"\n'
    "readOnly = true\n"
)


def _address(name: str, address: str, read_only: bool = False) -> Service:
    return Service(
        name=name,
        context=None,
        namespace=None,
        target=None,
        remote_port=None,
        local_port=None,
        openapi_path="/openapi.json",
        environment="dev",
        read_only=read_only,
        address=address,
    )


def _ledger(read_only: bool = False) -> Service:
    return _address("demo-ledger", LEDGER, read_only)


def _audit() -> Service:
    return _address("demo-audit", AUDIT)


def _token(client: TestClient) -> str:
    page = client.get("/").text
    return page.split('name="portdeck-token" content="', 1)[1].split('"', 1)[0]


def _client(services):
    stop = forward.Stop()
    recorded: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        recorded.append(request)
        return httpx.Response(200, content=json.dumps(DOC).encode("utf-8"))

    app = build_app(
        tuple(services),
        Settings(port=9123, registry_path=Path("/nonexistent")),
        transport=httpx.MockTransport(handler),
        live=stop.live,
        address_check=lambda s: forward.check_address(s, stop),
    )
    client = TestClient(app, base_url="http://127.0.0.1:9123", client=("127.0.0.1", 50000))
    return client, recorded, stop, _token(client)


def _assert_refused(response: httpx.Response) -> None:
    assert response.status_code == ADDRESS_REFUSED_STATUS
    assert response.text == ADDRESS_REFUSED.format(name="demo-ledger", address=LEDGER)
    assert "\n" not in response.text


def test_the_spec_is_refused_until_the_address_answers(port_check):
    """Fails if a spec request for an address that is not answering is sent upstream, is not
    refused in one line naming the address, or does not move the live state both ways."""
    client, recorded, stop, token = _client((_ledger(),))
    headers = {TOKEN_HEADER: token}
    _assert_refused(client.get("/spec/demo-ledger", headers=headers))
    assert recorded == []
    assert stop.live()["demo-ledger"].state == "not-answering"
    port_check.answering.add(LEDGER)
    response = client.get("/spec/demo-ledger", headers=headers)
    assert response.status_code == 200
    assert response.json() == {**DOC, "info": {**DOC["info"], "description": VIEWER_NOTE}}
    assert stop.live()["demo-ledger"].state == "running"


def test_the_relay_checks_only_the_requested_address(port_check):
    """Fails if a relay request checks any service but the one requested, checks it other than
    once per request, or is sent upstream while the address is not answering."""
    client, recorded, _stop, token = _client((_ledger(), _audit()))
    port_check.reached.clear()
    headers = {TOKEN_HEADER: token}
    _assert_refused(client.get("/proxy/demo-ledger/v1/items", headers=headers))
    assert recorded == []
    assert port_check.reached == [LEDGER]
    port_check.answering.add(LEDGER)
    response = client.get("/proxy/demo-ledger/v1/items", headers=headers)
    assert response.status_code == 200
    assert len(recorded) == 1
    assert port_check.reached == [LEDGER, LEDGER]


def test_a_running_address_that_stops_answering_is_refused(port_check):
    """Fails if a stale running state lets a spec or relay request through after the address
    stops answering, or the state does not move to not-answering."""
    ledger = _ledger()
    client, recorded, stop, token = _client((ledger,))
    headers = {TOKEN_HEADER: token}
    port_check.answering.add(LEDGER)
    forward.check_address(ledger, stop)
    assert stop.live()["demo-ledger"].state == "running"
    port_check.answering.discard(LEDGER)
    _assert_refused(client.get("/spec/demo-ledger", headers=headers))
    assert stop.live()["demo-ledger"].state == "not-answering"
    assert recorded == []
    port_check.answering.add(LEDGER)
    forward.check_address(ledger, stop)
    assert stop.live()["demo-ledger"].state == "running"
    port_check.answering.discard(LEDGER)
    _assert_refused(client.get("/proxy/demo-ledger/v1/items", headers=headers))
    assert stop.live()["demo-ledger"].state == "not-answering"
    assert recorded == []


def test_a_read_only_address_refuses_a_write_before_the_check(port_check):
    """Fails if the address check runs before the read-only rule refuses a write."""
    client, recorded, _stop, token = _client((_ledger(read_only=True),))
    port_check.reached.clear()
    headers = {TOKEN_HEADER: token, REQUEST_HEADER: "1"}
    response = client.post("/proxy/demo-ledger/v1/items", headers=headers, content=b"{}")
    assert response.status_code == 405
    assert port_check.reached == []
    assert recorded == []


def test_a_kubernetes_service_keeps_its_forward_refusal(port_check):
    """Fails if a Kubernetes service relay runs an address check or loses its unchanged
    forward-not-running refusal."""
    client, recorded, _stop, token = _client((ORDERS, _ledger()))
    port_check.reached.clear()
    response = client.get("/proxy/demo-orders/v1/items", headers={TOKEN_HEADER: token})
    assert response.status_code == FORWARD_NOT_RUNNING_STATUS
    assert response.text == FORWARD_NOT_RUNNING.format(
        name="demo-orders", state=STATUS_NOT_STARTED, reason=REASON_NOT_STARTED
    )
    assert port_check.reached == []
    assert recorded == []


def test_up_checks_the_address_at_request_time(tmp_path, monkeypatch, kubectl, port_check):
    """Fails if up does not wire the request-time check, so a spec request for an address that
    is not answering is not checked again and refused, or kubectl is run for the address."""
    path = tmp_path / "services.toml"
    path.write_text(ORDERS_TOML + "\n" + LEDGER_TOML)
    monkeypatch.setenv("PORTDECK_REGISTRY", str(path))
    monkeypatch.setenv("PORTDECK_PORT", "9123")
    monkeypatch.setenv("PORTDECK_PAGE_FORWARD", "1")
    monkeypatch.setenv("PORTDECK_UP_DEFER_FORWARD", "1")
    monkeypatch.delenv("PORTDECK_CONTEXT_DENY", raising=False)

    def runner(app, host, port):
        for worker in [t for t in threading.enumerate() if t.name == "portdeck-up-forward"]:
            worker.join(timeout=5)
            assert not worker.is_alive()
        client = TestClient(app, base_url="http://127.0.0.1:9123", client=("127.0.0.1", 50000))
        response = client.get("/spec/demo-ledger", headers={TOKEN_HEADER: _token(client)})
        _assert_refused(response)
        assert port_check.reached == [LEDGER, LEDGER, LEDGER]
        assert not any("demo-ledger" in a or LEDGER in a for argv in kubectl.calls for a in argv)
        raise KeyboardInterrupt

    monkeypatch.setattr(cli, "_run_server", runner)
    with pytest.raises(SystemExit) as caught:
        cli.main(["up"])
    assert caught.value.code == 0
