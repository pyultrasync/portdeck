"""The API viewer's calls carry the document's base path exactly once, and a free-form request
does not. In-process only, invented names only."""

import json
from dataclasses import replace
from pathlib import Path

import httpx
import pytest
from page_harness import PAGE_ORIGIN, SERVICES, run_page
from starlette.testclient import TestClient

from portdeck.page import BASE_PATH_HEADER
from portdeck.proxy import REQUEST_HEADER, TOKEN_HEADER, build_app
from portdeck.settings import Settings

SETTINGS = Settings(port=9123, registry_path=Path("/nonexistent"))
ORDERS = replace(SERVICES[0], openapi_path="/docs/openapi.json")
OWN = PAGE_ORIGIN + "/proxy/" + ORDERS.name
INFO = {"info": {"title": "demo-orders", "version": "1"}, "paths": {}}


def _openapi(*servers) -> dict:
    """An OpenAPI 3 document with these servers and, after them, one that must never be used."""
    return {"openapi": "3.0.0", **INFO, "servers": [*servers, {"url": "/second"}]}


def _swagger(**fields) -> dict:
    return {"swagger": "2.0", **INFO, **fields}


def _app(service, document) -> tuple:
    """The app for one service, and the list of every address it sends a request to."""
    recorded: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        recorded.append(str(request.url))
        return httpx.Response(200, json=document)

    app = build_app((service,), SETTINGS, transport=httpx.MockTransport(handler))
    return app, recorded


def _client(app) -> TestClient:
    """A loopback client that sends the served page's own token."""
    client = TestClient(app, base_url=PAGE_ORIGIN, client=("127.0.0.1", 50000))
    page = client.get("/").text
    token = page.split('name="portdeck-token" content="', 1)[1].split('"', 1)[0]
    client.headers.update({TOKEN_HEADER: token, REQUEST_HEADER: "1"})
    return client


def _viewer_url(out: dict) -> str:
    return out["scalar"][-1]["servers"][0][0]["url"]


def _sent(document, service=ORDERS) -> tuple[str, list[str]]:
    """The server address the viewer is given, and where a call to its /pets is sent."""
    app, recorded = _app(service, document)
    client = _client(app)
    spec = client.get(f"/spec/{service.name}")
    assert spec.status_code == 200
    headers = {BASE_PATH_HEADER: spec.headers[BASE_PATH_HEADER]}
    routes = {
        "GET /status": [[200, []]],
        f"GET /spec/{service.name}": [[200, spec.text, headers]],
    }
    url = _viewer_url(run_page(app, routes, "emit(null);\n"))
    recorded.clear()
    client.get(url + "/pets")
    return url, recorded


@pytest.mark.parametrize(
    ("document", "base"),
    [
        (_openapi({"url": "https://api.example.test/api/v1"}), "/api/v1"),
        (_openapi({"url": "/api/v1"}), "/api/v1"),
        (_openapi({"url": "/api/v1/"}), "/api/v1"),
        (_openapi({"url": "//api.example.test/v1"}), "/v1"),
        (_openapi({"url": "v1"}), "/docs/v1"),
        (_openapi({"url": "../v1"}), "/v1"),
        (
            _openapi(
                {
                    "url": "https://{host}/{version}",
                    "variables": {"host": {"default": "x.test"}, "version": {"default": "v2"}},
                }
            ),
            "/v2",
        ),
        (_openapi({"url": "/api?x=1#y"}), "/api"),
        ({"openapi": "3.0.0", **INFO}, ""),
        ({"openapi": "3.0.0", **INFO, "servers": []}, ""),
        (_openapi("x"), ""),
        (_openapi({"url": 7}), ""),
        (_openapi({"url": ""}), ""),
        (_openapi({"url": "/"}), ""),
        (_openapi({"url": "https://api.example.test"}), ""),
        (_openapi({"url": "/{version}"}), ""),
        (_openapi({"url": "/a/%2e%2e/%2e%2e/x"}), ""),
        (_openapi({"url": "/a\\..\\..\\x"}), ""),
        (_openapi({"url": "https://api.example.test//other/x"}), ""),
        (_openapi({"url": "http://api.example.test:port/x"}), ""),
        (_openapi({"url": "mailto:x"}), ""),
        (_swagger(basePath="/api/v1"), "/api/v1"),
        (_swagger(basePath="/api/v1/", host="api.example.test"), "/api/v1"),
        (_swagger(), ""),
        (_swagger(basePath="/"), ""),
    ],
)
def test_a_viewer_call_carries_the_documents_base_path(document, base):
    """Fails if a viewer call misses the declared base path, or an unusable one changes it."""
    url, recorded = _sent(document)
    assert url == OWN + base
    assert recorded == ["http://127.0.0.1:18080" + base + "/pets"]


@pytest.mark.parametrize("declared", ["https://api.example.test/api/v1", "/api/v1", "./"])
def test_a_base_path_the_registered_address_carries_is_not_doubled(declared):
    """Fails if the path of a registered address is added to a viewer call a second time."""
    service = replace(
        ORDERS,
        context=None,
        namespace=None,
        target=None,
        remote_port=None,
        local_port=None,
        openapi_path="/openapi.json",
        address="http://127.0.0.1:18090/api/v1",
    )
    url, recorded = _sent(_openapi({"url": declared}), service)
    assert url == OWN
    assert recorded == ["http://127.0.0.1:18090/api/v1/pets"]


def test_a_local_document_resolves_against_the_services_base_address(tmp_path):
    """Fails if a relative server in a local document is dropped or resolved elsewhere."""
    document = _openapi({"url": "v1"})
    f = tmp_path / "openapi.json"
    f.write_text(json.dumps(document))
    url, recorded = _sent(document, replace(ORDERS, openapi_path=None, openapi_file=f))
    assert url == OWN + "/v1"
    assert recorded == ["http://127.0.0.1:18080/v1/pets"]


def test_a_free_form_request_is_sent_as_typed():
    """Fails if the document's base path is added to a path typed in the free-form request."""
    document = {"openapi": "3.0.0", **INFO}
    app, recorded = _app(ORDERS, document)
    routes = {
        "GET /status": [[200, []]],
        "GET /spec/demo-orders": [[200, document, {BASE_PATH_HEADER: "/api/v1"}]],
        "GET /proxy/demo-orders/pets": [[200, ""]],
    }
    out = run_page(
        app,
        routes,
        "await click($('#portdeck-catalog span[data-part=\"free\"] button'));\n"
        "await typeInto($('#portdeck-free-path'), '/pets');\n"
        "await click($('#portdeck-free-send'));\n"
        "emit(null);\n",
    )
    assert _viewer_url(out) == OWN + "/api/v1"
    paths = [c["path"] for c in out["calls"] if c["path"].startswith("/proxy")]
    assert paths == ["/proxy/demo-orders/pets"]
    _client(app).get(paths[0])
    assert recorded == ["http://127.0.0.1:18080/pets"]
