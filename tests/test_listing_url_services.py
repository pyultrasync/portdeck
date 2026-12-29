"""The Kubernetes listing and the port proposal with address (URL) services in the file.

In-process only, invented names only. kubectl is reached only through the conftest `kubectl`
fake (the autouse fixture in tests/conftest.py); listed_forward is faked through build_app's own
parameter and the probe answers through an httpx.MockTransport. No socket is opened and no host
name is resolved.
"""

import json
from contextlib import contextmanager
from pathlib import Path

import httpx
from starlette.testclient import TestClient

from portdeck import writer
from portdeck.forward import ListedForward
from portdeck.proxy import DISCOVERY_PATH, ONE_PRESS_PATH, SERVICES_READ_HEADER, build_app
from portdeck.registry import load_registry
from portdeck.settings import Settings

CONTEXT = "invented-ctx-east"
NAMESPACE = "demo"
KUBE = (
    "[[services]]\n"
    'name = "demo-orders"\n'
    f'context = "{CONTEXT}"\n'
    f'namespace = "{NAMESPACE}"\n'
    'target = "service/demo-orders"\n'
    "remotePort = 8080\n"
    "localPort = 18080\n"
    'openapiPath = "/openapi.json"\n'
    'environment = "dev"\n'
    "readOnly = true\n"
)
LOOPBACK_URL = (
    "[[services]]\n"
    'name = "sample-local"\n'
    'address = "http://127.0.0.1:18081"\n'
    'environment = "dev"\n'
    "readOnly = true\n"
)
FOUND_PORT = 41001
SPEC = {"openapi": "3.1.0", "info": {"title": "invented", "version": "1"}, "paths": {}}


def _answer(request: httpx.Request) -> httpx.Response:
    if request.url.port == FOUND_PORT and request.url.path == "/openapi.json":
        return httpx.Response(
            200, headers={"content-type": "application/json"}, content=json.dumps(SPEC).encode()
        )
    return httpx.Response(404)


@contextmanager
def _forward(context: str, namespace: str, name: str):
    yield ListedForward(port=8080, local_port=FOUND_PORT)


def _setup(tmp_path: Path, text: str):
    path = tmp_path / "services.toml"
    path.write_text(text)
    app = build_app(
        load_registry(path),
        Settings(port=9123, registry_path=path, discovery_contexts=(CONTEXT,)),
        transport=httpx.MockTransport(_answer),
        services_file=path,
        list_services=lambda context, namespace: ("demo-orders", "sample-found"),
        read_readiness=lambda context, namespace, names: ("ready",) * len(names),
        spec_probe=True,
        listed_forward=_forward,
    )
    client = TestClient(app, base_url="http://127.0.0.1:9123", client=("127.0.0.1", 50000))
    return client, path


def _headers(client: TestClient) -> dict:
    page = client.get("/").text
    token = page.split('name="portdeck-token" content="', 1)[1].split('"', 1)[0]
    return {"x-portdeck-token": token, "x-portdeck-request": "1"}


def _listing(client: TestClient) -> httpx.Response:
    return client.get(
        DISCOVERY_PATH, params={"context": CONTEXT, "namespace": NAMESPACE},
        headers=_headers(client),
    )


def test_a_url_service_keeps_the_kubernetes_mark(tmp_path, kubectl):
    client, _ = _setup(tmp_path, KUBE + "\n" + LOOPBACK_URL)
    answer = _listing(client)
    assert answer.status_code == 200
    assert answer.json() == [
        {"name": "demo-orders", "readiness": "ready", "reason": None, "registered": True},
        {"name": "sample-found", "readiness": "ready", "reason": None, "registered": False},
    ]
    assert kubectl.calls == []


def test_a_url_service_named_like_a_listed_entry_does_not_mark_it(tmp_path, kubectl):
    named_like = (
        "[[services]]\n"
        'name = "sample-found"\n'
        'address = "http://127.0.0.1:18082"\n'
        'environment = "dev"\n'
        "readOnly = true\n"
    )
    client, _ = _setup(tmp_path, KUBE + "\n" + LOOPBACK_URL + "\n" + named_like)
    answer = _listing(client)
    assert answer.status_code == 200
    marks = {row["name"]: row["registered"] for row in answer.json()}
    assert marks == {"demo-orders": True, "sample-found": False}
    assert kubectl.calls == []


def test_the_proposed_port_skips_a_loopback_url_port(tmp_path, kubectl):
    client, path = _setup(tmp_path, KUBE + "\n" + LOOPBACK_URL)
    read = _listing(client).headers[SERVICES_READ_HEADER]
    body = {
        "selected": [{"context": CONTEXT, "namespace": NAMESPACE, "service": "sample-found"}],
        "environment": "dev",
        "read": read,
    }
    answer = client.post(ONE_PRESS_PATH, content=json.dumps(body), headers=_headers(client))
    assert answer.status_code == 200
    assert answer.json()["written"] is True
    found = [s for s in load_registry(path) if s.name == "sample-found"]
    assert [s.local_port for s in found] == [18082]
    assert kubectl.calls == []


def test_preview_all_skips_loopback_url_ports_only(tmp_path, kubectl):
    path = tmp_path / "services.toml"
    path.write_text(
        "[[services]]\n"
        'name = "sample-local"\n'
        'address = "http://localhost:18080"\n'
        'environment = "dev"\n'
        "readOnly = true\n"
        "\n[[services]]\n"
        'name = "sample-remote"\n'
        'address = "https://sample-remote.invented.test:18081"\n'
        'environment = "dev"\n'
        "readOnly = true\n"
    )
    before = path.read_bytes()
    entry = {
        "name": "sample-new",
        "context": CONTEXT,
        "namespace": NAMESPACE,
        "target": "service/sample-new",
        "remotePort": 8080,
        "environment": "dev",
    }
    preview = writer.preview_all(path, [entry])
    assert preview.entries[0]["localPort"] == 18081
    assert path.read_bytes() == before
    assert kubectl.calls == []
