"""Every service's viewer document carries VIEWER_NOTE in info.description, keeping any upstream
description. kubectl is reached only through the one fake in tests/conftest.py; upstream is an
httpx.MockTransport."""

import dataclasses
import json
from pathlib import Path

import httpx
import pytest
from starlette.testclient import TestClient

from portdeck.proxy import VIEWER_NOTE, build_app
from portdeck.registry import Service
from portdeck.settings import Settings

SETTINGS = Settings(port=9123, registry_path=Path("/nonexistent"))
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
BILLING = dataclasses.replace(
    ORDERS,
    name="sample-billing",
    target="svc/sample-billing",
    local_port=18081,
    environment="staging",
    read_only=True,
)
SERVICES = (ORDERS, BILLING)
DESCRIPTION = "Orders for the invented demo shop."
ORDERS_DOC = {
    "openapi": "3.1.0",
    "info": {"title": "demo-orders", "version": "1", "description": DESCRIPTION},
    "paths": {},
}
BILLING_DOC = {"openapi": "3.1.0", "paths": {}}
DOCUMENTS = {ORDERS.local_port: ORDERS_DOC, BILLING.local_port: BILLING_DOC}


def _setup(services=SERVICES, documents=DOCUMENTS):
    calls = []

    def record(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(200, content=json.dumps(documents[request.url.port]).encode())

    app = build_app(services, SETTINGS, transport=httpx.MockTransport(record))
    return TestClient(app, base_url="http://127.0.0.1:9123", client=("127.0.0.1", 50000)), calls


def _token(client: TestClient) -> str:
    page = client.get("/").text
    return page.split('name="portdeck-token" content="', 1)[1].split('"', 1)[0]


def _spec(client: TestClient, name: str) -> httpx.Response:
    response = client.get(f"/spec/{name}", headers={"x-portdeck-token": _token(client)})
    assert response.status_code == 200
    return response


def test_the_note_says_requests_work_only_from_the_page():
    """Fails if the note stops naming the page, the token or curl, or spans lines."""
    for words in ["portdeck page", "token", "curl"]:
        assert words in VIEWER_NOTE
    assert "\n" not in VIEWER_NOTE


def test_every_registered_service_gets_the_note():
    """Fails if any registered service's viewer document lacks the leading note."""
    client, _ = _setup()
    for service in SERVICES:
        description = _spec(client, service.name).json()["info"]["description"]
        assert description.startswith(VIEWER_NOTE)


def test_a_document_without_info_gets_the_note_as_its_description():
    """Fails if a document with no info lacks the note or another key changes."""
    client, _ = _setup()
    body = _spec(client, BILLING.name).json()
    assert body == {**BILLING_DOC, "info": {"description": VIEWER_NOTE}}


def test_an_existing_description_is_kept_after_the_note():
    """Fails if an upstream description is replaced, changed or put before the note."""
    client, _ = _setup()
    info = _spec(client, ORDERS.name).json()["info"]
    assert info == {**ORDERS_DOC["info"], "description": VIEWER_NOTE + "\n\n" + DESCRIPTION}


@pytest.mark.parametrize("extra", [{}, {"description": ""}])
def test_an_info_without_description_and_an_empty_description_get_the_note(extra):
    """Fails if a missing or empty description does not become the note alone."""
    info = {"title": "t", "version": "1", **extra}
    documents = {ORDERS.local_port: {**BILLING_DOC, "info": info}}
    client, _ = _setup(services=(ORDERS,), documents=documents)
    answered = _spec(client, ORDERS.name).json()["info"]
    assert answered == {"title": "t", "version": "1", "description": VIEWER_NOTE}


def test_a_local_document_gets_the_note(tmp_path):
    """Fails if a local document lacks the note or is fetched from the forward."""
    path = tmp_path / "spec.json"
    path.write_text(json.dumps(BILLING_DOC))
    local = dataclasses.replace(BILLING, openapi_path=None, openapi_file=path)
    client, calls = _setup(services=(local,))
    assert _spec(client, local.name).json()["info"] == {"description": VIEWER_NOTE}
    assert calls == []


def test_the_token_value_never_appears_in_the_document():
    """Fails if the page's token value reaches a viewer document."""
    client, _ = _setup()
    token = _token(client)
    for service in SERVICES:
        assert token not in _spec(client, service.name).text
