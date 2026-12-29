"""GET /services/{service}/settings: one registered service's kind and editable settings.

In-process only, invented names only. Upstream answers come from an httpx.MockTransport that
records every request, and kubectl is reached only through the one fake in tests/conftest.py;
no cluster, network or browser is reached.
"""

import json
from pathlib import Path

import httpx
import pytest
from starlette.testclient import TestClient

from portdeck.proxy import (
    METHOD_REFUSAL,
    SETTINGS_ROUTE,
    TYPED_VISIT_REFUSAL,
    UNKNOWN_ROUTE_REFUSAL,
    build_app,
)
from portdeck.registry import load_registry
from portdeck.settings import Settings

SERVICES_TOML = (
    "[[services]]\n"
    'name = "demo-orders"\n'
    'context = "invented-ctx-east"\n'
    'namespace = "demo"\n'
    'target = "svc/demo-orders"\n'
    "remotePort = 47311\n"
    "localPort = 47312\n"
    'openapiPath = "/openapi.json"\n'
    'environment = "dev"\n'
    "readOnly = true\n"
    "\n"
    "[[services]]\n"
    'name = "sample-billing"\n'
    'address = "https://sample-billing.invented.test"\n'
    'openapiFile = "docs/billing.json"\n'
    'environment = "staging"\n'
    "readOnly = false\n"
    "\n"
    "[[services]]\n"
    'name = "demo-denied"\n'
    'context = "invented-ctx-west"\n'
    'namespace = "demo"\n'
    'target = "svc/demo-denied"\n'
    "remotePort = 47321\n"
    "localPort = 47322\n"
    'environment = "dev"\n'
    "readOnly = true\n"
)
NAMES = ["demo-orders", "sample-billing", "demo-denied"]
ORDERS = {
    "kind": "kubernetes",
    "remotePort": 47311,
    "localPort": 47312,
    "readOnly": True,
    "openapiPath": "/openapi.json",
    "openapiFile": None,
    "environment": "dev",
}
DENIED = {
    "kind": "kubernetes",
    "remotePort": 47321,
    "localPort": 47322,
    "readOnly": True,
    "openapiPath": None,
    "openapiFile": None,
    "environment": "dev",
}


def _client(app, host="127.0.0.1") -> TestClient:
    return TestClient(app, base_url="http://127.0.0.1:9123", client=(host, 50000))


def _token(client: TestClient) -> str:
    page = client.get("/").text
    return page.split('name="portdeck-token" content="', 1)[1].split('"', 1)[0]


def _recorder():
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(599)

    return seen, httpx.MockTransport(handler)


def _write(tmp_path: Path) -> Path:
    path = tmp_path / "services.toml"
    path.write_text(SERVICES_TOML)
    return path


def _setup(tmp_path: Path, text: str = SERVICES_TOML, **changes):
    path = tmp_path / "services.toml"
    path.write_text(text)
    seen, transport = _recorder()
    app = build_app(
        load_registry(path),
        Settings(port=9123, registry_path=path, **changes),
        transport=transport,
        services_file=path,
    )
    return app, seen


def _get(client: TestClient, name: str, token: str):
    return client.get(f"/services/{name}/settings", headers={"x-portdeck-token": token})


def _paths(app) -> list[str]:
    return [getattr(route, "path", None) for route in app.routes]


def test_kubernetes_service_answers_its_settings(tmp_path):
    app, _ = _setup(tmp_path)
    client = _client(app)
    answer = _get(client, "demo-orders", _token(client))
    assert answer.status_code == 200
    assert answer.headers["cache-control"] == "no-store"
    assert answer.headers["content-type"] == "application/json"
    assert answer.json() == ORDERS


def test_address_service_answers_its_settings(tmp_path):
    app, _ = _setup(tmp_path)
    client = _client(app)
    answer = _get(client, "sample-billing", _token(client))
    assert answer.status_code == 200
    assert answer.json() == {
        "kind": "address",
        "address": "https://sample-billing.invented.test",
        "readOnly": False,
        "openapiPath": None,
        "openapiFile": str(tmp_path / "docs/billing.json"),
        "environment": "staging",
    }


def test_denied_context_still_answers_without_kubectl(tmp_path, kubectl):
    app, _ = _setup(tmp_path, context_deny=("invented-ctx-west",))
    client = _client(app)
    answer = _get(client, "demo-denied", _token(client))
    assert answer.status_code == 200
    assert answer.json() == DENIED
    assert kubectl.calls == []


def test_unregistered_name_is_refused_in_one_line(tmp_path):
    app, _ = _setup(tmp_path)
    client = _client(app)
    answer = _get(client, "invented-missing", _token(client))
    assert answer.status_code == 404
    assert answer.text == "unknown service: invented-missing"
    assert len(answer.text.splitlines()) == 1


REFUSALS = ["remote-client", "host", "typed-visit", "cross-site", "no-token", "wrong-token"]


@pytest.mark.parametrize("case", REFUSALS)
def test_request_checks_refuse(tmp_path, case):
    app, _ = _setup(tmp_path)
    loopback = _client(app)
    token = _token(loopback)
    client = loopback
    headers = {"x-portdeck-token": token}
    if case == "remote-client":
        client = _client(app, host="192.0.2.10")
    elif case == "host":
        headers["host"] = "evil.example:9123"
    elif case == "typed-visit":
        headers["sec-fetch-site"] = "none"
    elif case == "cross-site":
        headers["sec-fetch-site"] = "cross-site"
    elif case == "no-token":
        del headers["x-portdeck-token"]
    elif case == "wrong-token":
        headers["x-portdeck-token"] = "invented-wrong-token"
    answer = client.get("/services/demo-orders/settings", headers=headers)
    assert answer.status_code == 403
    assert ("remotePort" in answer.text) is False
    assert ("47311" in answer.text) is False
    if case == "typed-visit":
        assert answer.text == TYPED_VISIT_REFUSAL


def test_post_is_refused_by_method(tmp_path):
    app, _ = _setup(tmp_path)
    client = _client(app)
    headers = {"x-portdeck-token": _token(client), "x-portdeck-request": "1"}
    answer = client.post("/services/demo-orders/settings", headers=headers)
    assert answer.status_code == 405
    assert answer.text == METHOD_REFUSAL
    assert ("47311" in answer.text) is False


def test_reads_start_nothing_and_reach_nothing(tmp_path, kubectl):
    app, seen = _setup(tmp_path)
    client = _client(app)
    token = _token(client)
    statuses = [_get(client, name, token).status_code for name in NAMES]
    assert statuses == [200, 200, 200]
    assert kubectl.calls == []
    assert seen == []


def test_first_paint_holds_no_ports(tmp_path):
    app, _ = _setup(tmp_path)
    page = _client(app).get("/").text
    assert [port for port in ("47311", "47312", "47321", "47322") if port in page] == []


def test_serve_never_serves_the_route(tmp_path):
    path = _write(tmp_path)
    _, transport = _recorder()
    app = build_app(
        load_registry(path),
        Settings(port=9123, registry_path=path, page_add_service=True),
        transport=transport,
    )
    client = _client(app)
    token = _token(client)
    answer = _get(client, "demo-orders", token)
    fallback = client.get("/no-such-path", headers={"x-portdeck-token": token})
    assert (answer.status_code, answer.text) == (fallback.status_code, fallback.text)
    assert (fallback.status_code, fallback.text) == (404, UNKNOWN_ROUTE_REFUSAL)
    assert (SETTINGS_ROUTE in _paths(app)) is False


def test_switch_off_answers_as_unknown_route(tmp_path):
    app, _ = _setup(tmp_path, page_add_service=False)
    client = _client(app)
    token = _token(client)
    answer = _get(client, "demo-orders", token)
    fallback = client.get("/no-such-path", headers={"x-portdeck-token": token})
    assert (answer.status_code, answer.text) == (fallback.status_code, fallback.text)
    assert (fallback.status_code, fallback.text) == (404, UNKNOWN_ROUTE_REFUSAL)
    assert (SETTINGS_ROUTE in _paths(app)) is False


def test_route_is_on_by_default(tmp_path):
    app, _ = _setup(tmp_path)
    assert (SETTINGS_ROUTE in _paths(app)) is True


def test_answer_is_plain_json(tmp_path):
    app, _ = _setup(tmp_path)
    client = _client(app)
    answer = _get(client, "demo-orders", _token(client))
    assert json.loads(answer.text) == ORDERS
