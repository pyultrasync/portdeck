"""A service with no API document: loader, writer, add route and spec route, held in tmp_path."""

from pathlib import Path

import httpx
import pytest
from starlette.testclient import TestClient

from portdeck import writer
from portdeck.proxy import SPEC_FINAL_STATUS, SPEC_NO_DOCUMENT, build_app
from portdeck.registry import RegistryError, Service, load_registry
from portdeck.settings import Settings

SERVICES_TOML = (
    "[[services]]\n"
    'name = "demo-orders"\n'
    'context = "invented-ctx-east"\n'
    'namespace = "demo"\n'
    'target = "svc/demo-orders"\n'
    "remotePort = 8080\n"
    "localPort = 18080\n"
    'openapiPath = "/openapi.json"\n'
    'environment = "dev"\n'
    "readOnly = false\n"
)
BARE = {
    "name": "invented-bare",
    "context": "invented-ctx-east",
    "namespace": "demo",
    "target": "svc/invented-bare",
    "remotePort": 8080,
    "localPort": 18090,
    "environment": "dev",
}
BARE_TEXT = (
    "\n[[services]]\n"
    'name = "invented-bare"\n'
    'context = "invented-ctx-east"\n'
    'namespace = "demo"\n'
    'target = "svc/invented-bare"\n'
    "remotePort = 8080\n"
    "localPort = 18090\n"
    'environment = "dev"\n'
    "readOnly = true\n"
)
BOTH = {"openapiPath": "/openapi.json", "openapiFile": "x.json"}
ROUTES = ["/services/preview", "/services/add"]


@pytest.fixture
def path(tmp_path) -> Path:
    services = tmp_path / "services.toml"
    services.write_text(SERVICES_TOML)
    return services


def _client(app) -> TestClient:
    return TestClient(app, base_url="http://127.0.0.1:9123", client=("127.0.0.1", 50000))


def _token(client: TestClient) -> str:
    page = client.get("/").text
    return page.split('name="portdeck-token" content="', 1)[1].split('"', 1)[0]


def _post(client: TestClient, route: str, token: str, body):
    headers = {"x-portdeck-token": token, "x-portdeck-request": "1"}
    return client.post(route, headers=headers, json=body)


def _add_client(path: Path) -> tuple[TestClient, str]:
    settings = Settings(port=9123, registry_path=path, page_add_service=True)
    client = _client(build_app((), settings, services_file=path))
    return client, _token(client)


def _spec_client() -> tuple[TestClient, list]:
    calls = []

    def record(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(200, content=b"ok")

    bare_service = Service(
        name="invented-bare",
        context="invented-ctx-east",
        namespace="demo",
        target="svc/invented-bare",
        remote_port=8080,
        local_port=18090,
        openapi_path=None,
        environment="dev",
        read_only=True,
    )
    assert bare_service.openapi_file is None
    settings = Settings(port=9123, registry_path=Path("/nonexistent"))
    app = build_app((bare_service,), settings, transport=httpx.MockTransport(record))
    return _client(app), calls


def test_a_service_with_neither_document_key_loads(tmp_path):
    """Fails if a service that sets neither openapiPath nor openapiFile is refused."""
    services = tmp_path / "services.toml"
    services.write_text(SERVICES_TOML.replace('openapiPath = "/openapi.json"\n', ""))
    (service,) = load_registry(services)
    assert service.openapi_path is None
    assert service.openapi_file is None


def test_both_document_keys_are_still_refused(tmp_path):
    """Fails if a service that sets both document keys loads or its message changes."""
    services = tmp_path / "services.toml"
    services.write_text(SERVICES_TOML + 'openapiFile = "x.json"\n')
    with pytest.raises(RegistryError) as caught:
        load_registry(services)
    assert str(caught.value) == "service demo-orders: set openapiPath or openapiFile, not both"


def test_an_empty_openapi_path_is_still_refused(tmp_path):
    """Fails if an empty openapiPath is taken as absent instead of refused."""
    services = tmp_path / "services.toml"
    services.write_text(SERVICES_TOML.replace('"/openapi.json"', '""'))
    with pytest.raises(RegistryError) as caught:
        load_registry(services)
    assert "openapiPath must be a non-empty string" in str(caught.value)


def test_the_writer_appends_no_document_key(path):
    """Fails if the writer renders a document key for an entry that sets neither."""
    before = path.read_bytes()
    shown = writer.preview(path, BARE)
    writer.add(path, BARE, shown.proof)
    assert path.read_bytes() == before + shown.text.encode()
    assert "openapi" not in shown.text
    assert shown.text == BARE_TEXT
    added = load_registry(path)[-1]
    assert added.openapi_path is None and added.openapi_file is None


def test_the_writer_still_refuses_both(path):
    """Fails if the writer accepts an entry that sets both document keys."""
    before = path.read_bytes()
    with pytest.raises(writer.AddRefused) as caught:
        writer.preview(path, BARE | BOTH)
    assert caught.value.reason == writer.REFUSED_INVALID
    assert path.read_bytes() == before


def test_the_add_route_registers_a_service_with_no_document(path):
    """Fails if the add route refuses or mis-writes a service with no document key."""
    client, token = _add_client(path)
    before = path.read_bytes()
    shown = _post(client, "/services/preview", token, {"entry": BARE}).json()
    response = _post(client, "/services/add", token, {"entry": BARE, "proof": shown["proof"]})
    assert (response.status_code, response.text) == (200, "service added: invented-bare")
    added = load_registry(path)[-1]
    assert added.name == "invented-bare"
    assert added.openapi_path is None and added.openapi_file is None
    assert b"openapi" not in path.read_bytes()[len(before) :]


def test_the_add_route_still_refuses_both(path):
    """Fails if the add routes accept an entry that sets both document keys."""
    client, token = _add_client(path)
    before = path.read_bytes()
    for route in ROUTES:
        response = _post(client, route, token, {"entry": BARE | BOTH, "proof": "x:y"})
        assert response.status_code == 422
        assert response.text.startswith("refused: invalid: ")
        assert "not both" in response.text
        assert path.read_bytes() == before


def test_the_spec_route_answers_one_line_for_no_document():
    """Fails if a spec request for a service with no document is not one final line."""
    client, calls = _spec_client()
    page = client.get("/")
    assert page.status_code == 200
    token = page.text.split('name="portdeck-token" content="', 1)[1].split('"', 1)[0]
    response = client.get("/spec/invented-bare", headers={"x-portdeck-token": token})
    assert response.status_code == SPEC_FINAL_STATUS
    assert response.text == SPEC_NO_DOCUMENT.format(name="invented-bare")
    assert "\n" not in response.text
    assert calls == []


def test_the_spec_route_checks_come_first_for_no_document():
    """Fails if the no-document answer is given before the proxy checks refuse a tokenless call."""
    client, calls = _spec_client()
    _token(client)
    response = client.get("/spec/invented-bare")
    assert response.status_code == 403
    assert calls == []
