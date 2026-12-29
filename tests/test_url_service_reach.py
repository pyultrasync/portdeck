"""Relay and spec reach an address service at its address; in-process only, MockTransport, kubectl only through the conftest fake."""

import json
from pathlib import Path

import httpx
import pytest
from starlette.testclient import TestClient

from portdeck import cli, proxy
from portdeck.proxy import REQUEST_HEADER, SPEC_FINAL_STATUS, TOKEN_HEADER, build_app
from portdeck.registry import Service
from portdeck.settings import Settings

SETTINGS = Settings(port=9123, registry_path=Path("/nonexistent"))
HTTP = "http://ledger.example.test:8081/base"
HTTPS = "https://ledger.example.test/base/"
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


def _ledger(address: str, read_only: bool = False) -> Service:
    return Service(
        name="demo-ledger",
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


@pytest.fixture(autouse=True)
def _address_page(monkeypatch):
    """The page does not list an address entry yet (serve refuses one), so for a set holding one
    it renders only the token line; a Kubernetes-only set gets the real page."""
    real = proxy._page

    def page(token, services, *args, **kwargs):
        if any(s.address is not None for s in services):
            return f'<meta name="portdeck-token" content="{token}">'
        return real(token, services, *args, **kwargs)

    monkeypatch.setattr(proxy, "_page", page)


def _ok(request: httpx.Request) -> httpx.Response:
    return httpx.Response(200, content=json.dumps(DOC).encode("utf-8"))


def _client(services, handler, settings=SETTINGS):
    calls = []

    def record(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return handler(request)

    app = build_app(tuple(services), settings, transport=httpx.MockTransport(record))
    client = TestClient(app, base_url="http://127.0.0.1:9123", client=("127.0.0.1", 50000))
    page = client.get("/").text
    token = page.split('name="portdeck-token" content="', 1)[1].split('"', 1)[0]
    return client, calls, token


def _write_headers(token: str) -> dict[str, str]:
    return {TOKEN_HEADER: token, REQUEST_HEADER: "1"}


def test_the_spec_reaches_an_http_address_after_its_path():
    """Fails if the spec fetch does not join openapiPath after the address's own path."""
    client, calls, token = _client((_ledger(HTTP),), _ok)
    response = client.get("/spec/demo-ledger", headers={TOKEN_HEADER: token})
    assert response.status_code == 200
    assert len(calls) == 1
    assert str(calls[0].url) == "http://ledger.example.test:8081/base/openapi.json"


def test_the_spec_and_relay_reach_an_https_address():
    """Fails if a trailing '/' on the address doubles or drops a slash in spec or relay."""
    client, calls, token = _client((_ledger(HTTPS),), _ok)
    spec = client.get("/spec/demo-ledger", headers={TOKEN_HEADER: token})
    assert spec.status_code == 200
    assert str(calls[0].url) == "https://ledger.example.test/base/openapi.json"
    relay = client.get("/proxy/demo-ledger/v1/items?q=1", headers={TOKEN_HEADER: token})
    assert relay.status_code == 200
    assert len(calls) == 2
    assert str(calls[1].url) == "https://ledger.example.test/base/v1/items?q=1"


def test_the_token_never_reaches_the_address():
    """Fails if the portdeck token, request header or cookie is sent to an address."""
    client, calls, token = _client((_ledger(HTTPS),), _ok)
    headers = {**_write_headers(token), "cookie": "a=b"}
    relay = client.post("/proxy/demo-ledger/v1/items", headers=headers, content=b"{}")
    assert relay.status_code == 200
    spec = client.get("/spec/demo-ledger", headers={TOKEN_HEADER: token})
    assert spec.status_code == 200
    assert len(calls) == 2
    for sent in calls:
        assert TOKEN_HEADER not in sent.headers
        assert REQUEST_HEADER not in sent.headers
        assert "cookie" not in sent.headers
        assert all(token not in value for value in sent.headers.values())


def test_a_read_only_address_refuses_a_write_before_any_call():
    """Fails if a readOnly address entry lets a write reach its address."""
    client, calls, token = _client((_ledger(HTTPS, read_only=True),), _ok)
    refused = client.post("/proxy/demo-ledger/v1/items", headers=_write_headers(token))
    assert refused.status_code == 405
    assert refused.text == "refused: demo-ledger is read-only"
    assert calls == []
    allowed = client.get("/proxy/demo-ledger/v1/items", headers={TOKEN_HEADER: token})
    assert allowed.status_code == 200
    assert len(calls) == 1


def test_the_deny_list_is_not_consulted_for_an_address():
    """Fails if an address entry is refused by the deny list, or a Kubernetes one is not."""
    settings = Settings(port=9123, registry_path=Path("/nonexistent"), context_deny=("*",))
    client, calls, token = _client((ORDERS, _ledger(HTTPS)), _ok, settings=settings)
    relay = client.get("/proxy/demo-ledger/v1/items", headers={TOKEN_HEADER: token})
    assert relay.status_code == 200
    spec = client.get("/spec/demo-ledger", headers={TOKEN_HEADER: token})
    assert spec.status_code == 200
    assert [str(sent.url) for sent in calls] == [
        "https://ledger.example.test/base/v1/items",
        "https://ledger.example.test/base/openapi.json",
    ]
    denied = client.get("/spec/demo-orders", headers={TOKEN_HEADER: token})
    assert denied.status_code == 403
    assert denied.text == "refused: context demo-cluster of demo-orders matches deny pattern '*'"
    assert len(calls) == 2


def _raise(error):
    def handler(request: httpx.Request) -> httpx.Response:
        raise error("invented failure", request=request)

    return handler


@pytest.mark.parametrize(
    ("error", "status", "line"),
    [
        (
            httpx.ConnectError,
            502,
            (
                "spec unavailable for demo-ledger: nothing answering on "
                "https://ledger.example.test/base/"
            ),
        ),
        (
            httpx.ReadTimeout,
            SPEC_FINAL_STATUS,
            (
                "spec unavailable for demo-ledger: no answer from "
                "https://ledger.example.test/base/ within 10 s"
            ),
        ),
    ],
)
def test_the_address_lines_name_the_address_and_no_forward(error, status, line):
    """Fails if an address entry's spec failure names a port or a forward, not its address."""
    client, _, token = _client((_ledger(HTTPS),), _raise(error))
    response = client.get("/spec/demo-ledger", headers={TOKEN_HEADER: token})
    assert response.status_code == status
    assert response.text == line
    assert "forward" not in response.text.lower()


@pytest.mark.parametrize(
    ("error", "status", "line"),
    [
        (
            httpx.ConnectError,
            502,
            (
                "spec unavailable for demo-orders: nothing answering on 127.0.0.1:18080; "
                "is portdeck forward running?"
            ),
        ),
        (
            httpx.ReadTimeout,
            422,
            "spec unavailable for demo-orders: no answer from 127.0.0.1:18080 within 10 s",
        ),
    ],
)
def test_the_kubernetes_lines_are_unchanged(error, status, line):
    """Fails if a Kubernetes service's spec lines or relay URL change by one byte."""
    client, _, token = _client((ORDERS,), _raise(error))
    response = client.get("/spec/demo-orders", headers={TOKEN_HEADER: token})
    assert response.status_code == status
    assert response.text == line
    relay_client, calls, relay_token = _client((ORDERS,), _ok)
    relay = relay_client.get("/proxy/demo-orders/x", headers={TOKEN_HEADER: relay_token})
    assert relay.status_code == 200
    assert str(calls[0].url) == "http://127.0.0.1:18080/x"


def test_no_kubectl_runs_for_an_address(kubectl):
    """Fails if reaching an address entry starts kubectl."""
    client, calls, token = _client((_ledger(HTTPS),), _ok)
    assert client.get("/spec/demo-ledger", headers={TOKEN_HEADER: token}).status_code == 200
    relay = client.get("/proxy/demo-ledger/v1/items", headers={TOKEN_HEADER: token})
    assert relay.status_code == 200
    assert len(calls) == 2
    assert kubectl.calls == []
    assert kubectl.processes == []


def test_serve_accepts_an_address_entry_now_its_interim_refusal_is_lifted(
    tmp_path, monkeypatch, kubectl, capsys
):
    """Fails if serve refuses a file holding an address entry. serve refused one only until the
    page could show an address row; that interim refusal is now lifted."""
    path = tmp_path / "services.toml"
    path.write_text(
        "[[services]]\n"
        'name = "demo-ledger"\n'
        f'address = "{HTTPS}"\n'
        'environment = "dev"\n'
        "readOnly = true\n"
    )
    monkeypatch.setenv("PORTDECK_REGISTRY", str(path))
    monkeypatch.setenv("PORTDECK_PORT", "9123")
    monkeypatch.delenv("PORTDECK_CONTEXT_DENY", raising=False)
    recorded = []
    monkeypatch.setattr(cli, "_run_server", lambda app, host, port: recorded.append(app))
    with pytest.raises(SystemExit) as caught:
        cli.main(["serve"])
    assert caught.value.code == 0
    refusal = cli.ADDRESS_NOT_YET.format(name="demo-ledger", command="serve")
    assert refusal not in capsys.readouterr().err
    assert len(recorded) == 1
    client = TestClient(recorded[0], base_url="http://127.0.0.1:9123", client=("127.0.0.1", 50000))
    page = client.get("/").text
    token = page.split('name="portdeck-token" content="', 1)[1].split('"', 1)[0]
    report = client.get("/status", headers={TOKEN_HEADER: token}).json()
    assert [entry["name"] for entry in report] == ["demo-ledger"]
    assert kubectl.calls == []
