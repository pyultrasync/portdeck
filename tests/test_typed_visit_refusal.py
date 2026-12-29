"""A typed visit (Sec-Fetch-Site: none) to a checked route is refused with its own line.

No socket is opened: the app runs under TestClient and upstream calls reach a mock transport.
"""

import re
from pathlib import Path

import httpx
import pytest
from starlette.testclient import TestClient

import portdeck.proxy
from portdeck.proxy import TYPED_VISIT_REFUSAL, build_app
from portdeck.registry import Service
from portdeck.settings import Settings

TYPED = {"sec-fetch-site": "none", "sec-fetch-mode": "navigate", "sec-fetch-user": "?1"}
PATHS = ["/proxy/demo-orders/x", "/spec/demo-orders", "/status"]


def _setup():
    calls = []

    def record(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(200, content=b"ok")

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
    app = build_app((service,), settings, transport=httpx.MockTransport(record))
    return TestClient(app, base_url="http://127.0.0.1:9123", client=("127.0.0.1", 50000)), calls


def _token(client: TestClient) -> str:
    page = client.get("/").text
    return re.search(r'<meta name="portdeck-token" content="([^"]+)">', page).group(1)


@pytest.mark.parametrize("path", PATHS)
def test_typed_visit_without_token_gets_the_typed_visit_line(path):
    """Fails if a typed visit to a checked route is relayed or gets another line."""
    client, calls = _setup()
    response = client.get(path, headers=TYPED)
    assert response.status_code == 403
    assert response.text == TYPED_VISIT_REFUSAL
    assert calls == []


def test_typed_visit_with_valid_token_is_still_refused():
    """Fails if a valid token lets a typed visit through."""
    client, calls = _setup()
    headers = TYPED | {"x-portdeck-token": _token(client)}
    response = client.get("/proxy/demo-orders/x", headers=headers)
    assert response.status_code == 403
    assert response.text == TYPED_VISIT_REFUSAL
    assert calls == []


def test_typed_visit_line_does_not_name_a_cross_site_request():
    """Fails if the typed-visit line calls the visit cross-site or drops the refusal prefix."""
    assert "cross-site" not in TYPED_VISIT_REFUSAL
    assert TYPED_VISIT_REFUSAL.startswith("refused: ")


@pytest.mark.parametrize("path", PATHS)
def test_cross_site_request_keeps_its_line(path):
    """Fails if a cross-site request is let through or its refusal line changes."""
    client, calls = _setup()
    headers = {"sec-fetch-site": "cross-site", "x-portdeck-token": _token(client)}
    response = client.get(path, headers=headers)
    assert response.status_code == 403
    assert response.text == "refused: cross-site request"
    assert calls == []


def test_same_origin_request_is_relayed():
    """Fails if a same-origin request with a valid token is not relayed once."""
    client, calls = _setup()
    headers = {"sec-fetch-site": "same-origin", "x-portdeck-token": _token(client)}
    response = client.get("/proxy/demo-orders/x", headers=headers)
    assert response.status_code == 200
    assert len(calls) == 1


def test_request_without_fetch_metadata_falls_through_to_the_token_check():
    """Fails if a missing Sec-Fetch-Site is treated as a typed visit."""
    client, calls = _setup()
    response = client.get("/proxy/demo-orders/x")
    assert response.status_code == 403
    assert response.text == "refused: missing or wrong token"
    assert calls == []


def test_typed_visit_to_the_page_still_opens_it():
    """Fails if typing the dashboard address no longer opens the page."""
    client, _ = _setup()
    assert client.get("/", headers={"sec-fetch-site": "none"}).status_code == 200


def test_typed_visit_line_is_declared_once():
    """Fails if the line is re-typed as a literal instead of used by reference."""
    source = Path(portdeck.proxy.__file__).read_text(encoding="utf-8")
    assert source.count(TYPED_VISIT_REFUSAL) == 1
