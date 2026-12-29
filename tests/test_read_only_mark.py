"""The page's read-only mark held against the proxy's refusal, in-process, with no socket."""

import dataclasses
import html
import json
from pathlib import Path

import httpx
from starlette.testclient import TestClient

from portdeck.proxy import (
    PROXY_METHODS,
    READ_ONLY_MARK,
    READ_ONLY_METHODS,
    REQUEST_HEADER,
    TOKEN_HEADER,
    build_app,
)
from portdeck.registry import Service
from portdeck.settings import Settings

SETTINGS = Settings(port=9123, registry_path=Path("/nonexistent"))


def _service(name: str, local_port: int, environment: str, read_only: bool) -> Service:
    return Service(
        name=name,
        context="invented-ctx",
        namespace="invented-ns",
        target=f"svc/{name}",
        remote_port=8080,
        local_port=local_port,
        openapi_path="/openapi.json",
        environment=environment,
        read_only=read_only,
    )


SERVICES = (
    _service("demo-orders", 18080, "dev", False),
    _service("sample-billing", 18081, "staging", True),
    _service("demo-ledger", 18082, "dev", True),
    _service("sample-search", 18083, "staging", False),
)
CONFIG_OPEN = '<script id="portdeck-config" type="application/json">'


def _client(services, live=None) -> TestClient:
    transport = httpx.MockTransport(lambda request: httpx.Response(200, content=b"ok"))
    if live is None:
        app = build_app(services, SETTINGS, transport=transport, live=live)
    else:
        app = build_app(
            services,
            dataclasses.replace(SETTINGS, page_forward=True),
            transport=transport,
            live=live,
            page_forward=(lambda service: None, lambda service: None),
        )
    return TestClient(app, base_url="http://127.0.0.1:9123", client=("127.0.0.1", 50000))


def _rows(page: str) -> list[str]:
    catalog = page.split('<section id="portdeck-catalog">', 1)[1].split("</section>", 1)[0]
    body = catalog.split("<tbody>", 1)[1].split("</tbody>", 1)[0]
    return [line for line in body.split("\n") if line]


def _configs(page: str) -> list[dict]:
    return json.loads(page.split(CONFIG_OPEN, 1)[1].split("</script>", 1)[0])


def _check_rows(page: str) -> list[str]:
    rows = _rows(page)
    assert len(rows) == len(SERVICES)
    for service, row in zip(SERVICES, rows, strict=True):
        assert (READ_ONLY_MARK in row) == service.read_only
        assert f'<td data-col="service" title="{service.name}">{service.name}</td>' in row
    return rows


def test_the_mark_states_the_refused_rule():
    """Fails if the mark does not name exactly the methods a read-only service admits."""
    for method in READ_ONLY_METHODS:
        assert method in READ_ONLY_MARK
    for method in PROXY_METHODS:
        if method not in READ_ONLY_METHODS:
            assert method not in READ_ONLY_MARK
    assert READ_ONLY_MARK.startswith("read-only")
    assert html.escape(READ_ONLY_MARK) == READ_ONLY_MARK


def test_the_table_marks_every_read_only_row_and_no_writable_row():
    """Fails if a catalog row's mark disagrees with its service's read_only field."""
    _check_rows(_client(SERVICES).get("/").text)


def test_the_forward_control_page_marks_the_same_rows():
    """Fails if the forward-control page's rows lose or misplace the read-only mark."""
    rows = _check_rows(_client(SERVICES, live=dict).get("/").text)
    for row in rows:
        assert 'data-action="start"' in row


def test_the_viewer_configuration_carries_the_mark():
    """Fails if a viewer title's mark disagrees with its service's read_only field."""
    titles = [c["title"] for c in _configs(_client(SERVICES).get("/").text)]
    assert titles == [
        f"{s.name} ({s.environment}) {READ_ONLY_MARK}" if s.read_only
        else f"{s.name} ({s.environment})"
        for s in SERVICES
    ]


def test_the_mark_agrees_with_the_refusal():
    """Fails if a marked service is not refused a write or an unmarked one is refused it."""
    client = _client(SERVICES)
    page = client.get("/").text
    token = page.split('name="portdeck-token" content="', 1)[1].split('"', 1)[0]
    rows = _rows(page)
    configs = _configs(page)
    assert len(rows) == len(configs) == len(SERVICES)
    for service, row, config in zip(SERVICES, rows, configs, strict=True):
        marked = READ_ONLY_MARK in row
        assert marked == (READ_ONLY_MARK in config["title"])
        response = client.post(
            f"/proxy/{service.name}/x", headers={TOKEN_HEADER: token, REQUEST_HEADER: "1"}
        )
        assert (response.status_code == 405) == marked
        if marked:
            assert response.text == f"refused: {service.name} is read-only"
        else:
            assert response.status_code == 200


def test_an_all_writable_registry_shows_no_mark():
    """Fails if the page shows the read-only mark when no service is read-only."""
    writable = tuple(s for s in SERVICES if not s.read_only)
    assert READ_ONLY_MARK not in _client(writable).get("/").text
