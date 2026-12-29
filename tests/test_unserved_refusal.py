"""A path portdeck does not serve, or a method a served path does not accept, is answered with
portdeck's own refused line; status and Allow are unchanged.
"""

import re
from pathlib import Path

import pytest
from starlette.applications import Starlette
from starlette.testclient import TestClient

from portdeck.proxy import METHOD_REFUSAL, PROXY_METHODS, UNKNOWN_ROUTE_REFUSAL, build_app
from portdeck.registry import Service
from portdeck.settings import Settings

UNACCEPTED = [
    ("POST", "/status"),
    ("POST", "/"),
    ("DELETE", "/spec/demo-orders"),
    ("TRACE", "/proxy/demo-orders/x"),
]


def _setup():
    service = Service(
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
    settings = Settings(port=9123, registry_path=Path("/nonexistent"))
    return build_app((service,), settings)


def _client(app) -> TestClient:
    return TestClient(app, base_url="http://127.0.0.1:9123", client=("127.0.0.1", 50000))


def _single_line(text: str) -> bool:
    return "\n" not in text.removesuffix("\n")


def _allow(response) -> set[str]:
    return set(response.headers.get("allow", "").split(", "))


def test_constants_are_single_refused_lines():
    """Fails if either line drops the refusal prefix or spans lines."""
    for line in (UNKNOWN_ROUTE_REFUSAL, METHOD_REFUSAL):
        assert line.startswith("refused: ")
        assert _single_line(line)


@pytest.mark.parametrize("path", ["/no-such-path", "/proxy", "/forward/demo-orders/start"])
def test_an_unserved_path_gets_the_unknown_route_line(path):
    """Fails if a path portdeck does not serve is not a 404 with its own line."""
    response = _client(_setup()).get(path)
    assert response.status_code == 404
    assert response.text == UNKNOWN_ROUTE_REFUSAL
    assert _single_line(response.text)


@pytest.mark.parametrize(("method", "path"), UNACCEPTED)
def test_an_unaccepted_method_gets_the_method_line(method, path):
    """Fails if a method a served path does not accept is not a 405 with its own line."""
    response = _client(_setup()).request(method, path)
    assert response.status_code == 405
    assert response.text == METHOD_REFUSAL
    assert _single_line(response.text)


@pytest.mark.parametrize(("method", "path"), [*UNACCEPTED, ("GET", "/no-such-path")])
def test_status_and_allow_match_bare_starlette(method, path):
    """Fails if the status or Allow differs from Starlette's default for the same routes."""
    app = _setup()
    bare = _client(Starlette(routes=app.routes)).request(method, path)
    ours = _client(app).request(method, path)
    assert ours.status_code == bare.status_code
    assert _allow(ours) == _allow(bare)
    assert ours.text != bare.text


def test_trace_on_relay_allows_exactly_proxy_methods():
    """Fails if the relay's Allow header is not exactly the proxied methods."""
    response = _client(_setup()).request("TRACE", "/proxy/demo-orders/x")
    assert _allow(response) == set(PROXY_METHODS)


def test_unknown_service_keeps_its_own_line():
    """Fails if the unknown-service 404 is replaced by the unknown-route line."""
    client = _client(_setup())
    page = client.get("/").text
    token = re.search(r'<meta name="portdeck-token" content="([^"]+)">', page).group(1)
    response = client.get("/spec/no-such", headers={"x-portdeck-token": token})
    assert response.status_code == 404
    assert response.text == "unknown service: no-such"
