"""Read-write adds: an entry or selection setting readOnly false is written only with confirmWrite.

In-process only, invented names only. Upstream answers come from an httpx.MockTransport, the
listed forward is faked through build_app's own parameter, and kubectl is reached only through the
one fake in tests/conftest.py; no cluster, network or browser is reached.
"""

import json
from contextlib import contextmanager
from pathlib import Path

import httpx
import pytest
from starlette.testclient import TestClient

from portdeck import writer
from portdeck.forward import ListedForward
from portdeck.proxy import (
    DISCOVERY_DENIED,
    DISCOVERY_PATH,
    ONE_PRESS_INVALID,
    ONE_PRESS_PATH,
    SERVICES_READ_HEADER,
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
    "remotePort = 8080\n"
    "localPort = 18080\n"
    'openapiPath = "/openapi.json"\n'
    'environment = "dev"\n'
    "readOnly = false\n"
    "\n"
    "[[services]]\n"
    'name = "sample-billing"\n'
    'context = "invented-ctx-west"\n'
    'namespace = "demo"\n'
    'target = "svc/sample-billing"\n'
    "remotePort = 8000\n"
    "localPort = 18081\n"
    'openapiPath = "/openapi.json"\n'
    'environment = "staging"\n'
    "readOnly = true\n"
)
ENTRY = {
    "name": "invented-new",
    "context": "invented-ctx-east",
    "namespace": "demo",
    "target": "svc/invented-new",
    "remotePort": 8080,
    "localPort": 18090,
    "openapiPath": "/openapi.json",
    "environment": "dev",
}
ROUTES = ["/services/preview", "/services/add"]
RO_TEXT = (
    "\n[[services]]\n"
    'name = "invented-new"\n'
    'context = "invented-ctx-east"\n'
    'namespace = "demo"\n'
    'target = "svc/invented-new"\n'
    "remotePort = 8080\n"
    "localPort = 18090\n"
    'openapiPath = "/openapi.json"\n'
    'environment = "dev"\n'
    "readOnly = true\n"
)
RW_TEXT = RO_TEXT.replace("readOnly = true\n", "readOnly = false\n")
A_RO_TEXT = RO_TEXT.replace("invented-new", "invented-a")
B_RO_TEXT = RO_TEXT.replace("invented-new", "invented-b").replace("18090", "18091")
B_RW_TEXT = B_RO_TEXT.replace("readOnly = true\n", "readOnly = false\n")
UNCONFIRMED = f"refused: invalid: {writer.WRITE_UNCONFIRMED}"

EAST = "invented-ctx-east"
NORTH = "invented-ctx-north"
WEST = "invented-ctx-west"
NAMESPACE = "demo"
REGISTERED = (
    "[[services]]\n"
    'name = "demo-orders"\n'
    f'context = "{EAST}"\n'
    f'namespace = "{NAMESPACE}"\n'
    'target = "service/demo-orders"\n'
    "remotePort = 8080\n"
    "localPort = 18080\n"
    'openapiPath = "/openapi.json"\n'
    'environment = "dev"\n'
    "readOnly = true\n"
)
FOUND_RO_TEXT = (
    "\n[[services]]\n"
    'name = "sample-found"\n'
    'context = "invented-ctx-east"\n'
    'namespace = "demo"\n'
    'target = "service/sample-found"\n'
    "remotePort = 8080\n"
    "localPort = 18081\n"
    'openapiPath = "/openapi.json"\n'
    'environment = "dev"\n'
    "readOnly = true\n"
)
FOUND_RW_TEXT = FOUND_RO_TEXT.replace("readOnly = true\n", "readOnly = false\n")
SPEC = {"openapi": "3.1.0", "info": {"title": "invented", "version": "1"}, "paths": {}}
FOUND_PORT = 41001


class Upstream:
    """The one MockTransport handler: the found port serves SPEC at /openapi.json; every other
    request is recorded and answered 200."""

    def __init__(self):
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if request.url.port == FOUND_PORT:
            if request.url.path == "/openapi.json":
                return httpx.Response(
                    200, headers={"content-type": "application/json"},
                    content=json.dumps(SPEC).encode(),
                )
            return httpx.Response(404)
        self.requests.append(request)
        return httpx.Response(200, content=b"invented answer")

    def posts(self) -> list[httpx.Request]:
        return [r for r in self.requests if r.method == "POST"]


class Forwards:
    """The fake listed_forward: every listed service opens the found port."""

    def __init__(self):
        self.entered: list[tuple[str, str, str]] = []

    @contextmanager
    def __call__(self, context: str, namespace: str, name: str):
        self.entered.append((context, namespace, name))
        yield ListedForward(port=8080, local_port=FOUND_PORT)


def _client(app) -> TestClient:
    return TestClient(app, base_url="http://127.0.0.1:9123", client=("127.0.0.1", 50000))


def _token(client: TestClient) -> str:
    page = client.get("/").text
    return page.split('name="portdeck-token" content="', 1)[1].split('"', 1)[0]


def _post(client: TestClient, path: str, token: str, body=None):
    headers = {"x-portdeck-token": token, "x-portdeck-request": "1"}
    return client.post(path, headers=headers, json=body)


def _add_setup(tmp_path: Path, **changes):
    path = tmp_path / "services.toml"
    path.write_text(SERVICES_TOML)
    upstream = Upstream()
    settings = Settings(port=9123, registry_path=path, page_add_service=True, **changes)
    app = build_app(
        load_registry(path), settings, transport=httpx.MockTransport(upstream), services_file=path
    )
    client = _client(app)
    return client, _token(client), path, upstream


def _preview_then_add(client: TestClient, token: str, body: dict) -> httpx.Response:
    shown = _post(client, "/services/preview", token, body)
    assert shown.status_code == 200, shown.text
    return _post(client, "/services/add", token, body | {"proof": shown.json()["proof"]})


def _press_setup(tmp_path: Path):
    path = tmp_path / "services.toml"
    path.write_text(REGISTERED)
    upstream, forwards = Upstream(), Forwards()
    settings = Settings(
        port=9123,
        registry_path=path,
        discovery_contexts=(EAST, NORTH, WEST),
        context_deny=(WEST,),
        page_add_service=True,
    )
    app = build_app(
        load_registry(path),
        settings,
        transport=httpx.MockTransport(upstream),
        services_file=path,
        list_services=lambda context, namespace: ("demo-orders", "sample-found"),
        spec_probe=True,
        listed_forward=forwards,
    )
    client = _client(app)
    return client, _token(client), path, upstream, forwards


def _pick(service: str, context: str = EAST) -> dict:
    return {"context": context, "namespace": NAMESPACE, "service": service}


def _read(client: TestClient, token: str) -> str:
    listed = client.get(
        DISCOVERY_PATH, params={"context": EAST, "namespace": NAMESPACE},
        headers={"x-portdeck-token": token, "x-portdeck-request": "1"},
    )
    return listed.headers[SERVICES_READ_HEADER]


def _press(client: TestClient, token: str, selected, **extra) -> httpx.Response:
    body = {"selected": selected, "environment": "dev", "read": _read(client, token), **extra}
    return _post(client, ONE_PRESS_PATH, token, body)


@pytest.mark.parametrize(
    "entries, confirmed",
    [([{}], None), ([{"readOnly": True}], None), ([{"readOnly": False}], True)],
)
def test_check_access_passes_read_only_or_confirmed(entries, confirmed):
    """Fails if a read-only entry, or a confirmed read-write one, is refused."""
    writer.check_access(entries, confirmed)


@pytest.mark.parametrize("confirmed", [None, False, 1, "true"])
def test_check_access_refuses_unconfirmed_read_write(confirmed):
    """Fails if anything but exactly True confirms a read-write entry."""
    with pytest.raises(writer.AddRefused) as caught:
        writer.check_access([{"readOnly": False}], confirmed)
    assert caught.value.reason == writer.REFUSED_INVALID
    assert str(caught.value) == writer.WRITE_UNCONFIRMED


@pytest.mark.parametrize("stated", [{}, {"readOnly": True}], ids=["unstated", "true"])
def test_a_single_add_is_read_only_by_default(tmp_path, stated):
    """Fails if an entry not asking for read-write is written other than readOnly = true."""
    client, token, path, _ = _add_setup(tmp_path)
    before = path.read_bytes()
    answer = _preview_then_add(client, token, {"entry": ENTRY | stated})
    assert answer.status_code == 200
    assert path.read_bytes() == before + RO_TEXT.encode()


def test_a_confirmed_single_add_is_read_write(tmp_path):
    """Fails if a confirmed read-write entry is not written readOnly = false and relays a POST."""
    client, token, path, upstream = _add_setup(tmp_path)
    before = path.read_bytes()
    body = {"entry": ENTRY | {"readOnly": False}, writer.WRITE_CONFIRM: True}
    answer = _preview_then_add(client, token, body)
    assert answer.status_code == 200
    assert path.read_bytes() == before + RW_TEXT.encode()
    relayed = _post(client, "/proxy/invented-new/x", token)
    assert relayed.status_code == 200
    assert len(upstream.posts()) == 1


@pytest.mark.parametrize("route", ROUTES)
@pytest.mark.parametrize("confirm", ["absent", False, "true", 1])
def test_an_unconfirmed_single_add_is_refused(tmp_path, route, confirm):
    """Fails if a read-write entry without confirmWrite exactly true is previewed or written."""
    client, token, path, _ = _add_setup(tmp_path)
    before = path.read_bytes()
    body = {"entry": ENTRY | {"readOnly": False}, "proof": "x:y"}
    if confirm != "absent":
        body[writer.WRITE_CONFIRM] = confirm
    answer = _post(client, route, token, body)
    assert answer.status_code == 422
    assert answer.text == UNCONFIRMED
    assert "\n" not in answer.text
    assert path.read_bytes() == before


@pytest.mark.parametrize("route", ROUTES)
def test_a_denied_context_is_refused_before_the_confirmation(tmp_path, route):
    """Fails if a confirmed read-write entry in a denied context is anything but 403."""
    client, token, path, _ = _add_setup(tmp_path, context_deny=("invented-ctx-*",))
    before = path.read_bytes()
    body = {"entry": ENTRY | {"readOnly": False}, writer.WRITE_CONFIRM: True, "proof": "x:y"}
    answer = _post(client, route, token, body)
    assert answer.status_code == 403
    assert path.read_bytes() == before


def _batch_entry(name: str, port: int, **changes) -> dict:
    return ENTRY | {"name": name, "target": f"svc/{name}", "localPort": port} | changes


def test_a_batch_is_read_only_by_default(tmp_path):
    """Fails if a batch not asking for read-write is written other than read-only."""
    client, token, path, _ = _add_setup(tmp_path)
    before = path.read_bytes()
    entries = [_batch_entry("invented-a", 18090), _batch_entry("invented-b", 18091)]
    answer = _preview_then_add(client, token, {"entries": entries})
    assert answer.status_code == 200
    assert path.read_bytes() == before + (A_RO_TEXT + B_RO_TEXT).encode()


def test_a_confirmed_batch_writes_each_access_as_given(tmp_path):
    """Fails unless one confirmation writes the read-write entry and keeps the other read-only."""
    client, token, path, upstream = _add_setup(tmp_path)
    before = path.read_bytes()
    entries = [
        _batch_entry("invented-a", 18090),
        _batch_entry("invented-b", 18091, readOnly=False),
    ]
    answer = _preview_then_add(client, token, {"entries": entries, writer.WRITE_CONFIRM: True})
    assert answer.status_code == 200
    assert path.read_bytes() == before + (A_RO_TEXT + B_RW_TEXT).encode()
    assert _post(client, "/proxy/invented-b/x", token).status_code == 200
    assert len(upstream.posts()) == 1
    refused = _post(client, "/proxy/invented-a/x", token)
    assert (refused.status_code, refused.text) == (405, "refused: invented-a is read-only")
    assert len(upstream.posts()) == 1


@pytest.mark.parametrize("route", ROUTES)
def test_an_unconfirmed_batch_writes_nothing(tmp_path, route):
    """Fails if an unconfirmed read-write entry lets any entry of the batch be written."""
    client, token, path, _ = _add_setup(tmp_path)
    before = path.read_bytes()
    entries = [
        _batch_entry("invented-a", 18090),
        _batch_entry("invented-b", 18091, readOnly=False),
    ]
    answer = _post(client, route, token, {"entries": entries, "proof": "x:y"})
    assert answer.status_code == 422
    assert answer.text == f"refused: invalid: entry 2: {writer.WRITE_UNCONFIRMED}"
    assert "\n" not in answer.text
    assert path.read_bytes() == before


@pytest.mark.parametrize("route", ROUTES)
def test_a_denied_context_in_a_confirmed_batch_is_refused(tmp_path, route):
    """Fails if a confirmed read-write batch entry in a denied context is anything but 403."""
    client, token, path, _ = _add_setup(tmp_path, context_deny=("invented-ctx-*",))
    before = path.read_bytes()
    entries = [_batch_entry("invented-a", 18090, readOnly=False)]
    body = {"entries": entries, writer.WRITE_CONFIRM: True, "proof": "x:y"}
    answer = _post(client, route, token, body)
    assert answer.status_code == 403
    assert path.read_bytes() == before


def test_a_press_is_read_only_by_default(tmp_path):
    """Fails if a press not asking for read-write writes other than readOnly = true."""
    client, token, path, _, _ = _press_setup(tmp_path)
    before = path.read_bytes()
    answer = _press(client, token, [_pick("sample-found")])
    assert answer.status_code == 200, answer.text
    assert answer.json()["written"] is True
    assert path.read_bytes() == before + FOUND_RO_TEXT.encode()


def test_a_confirmed_press_adds_read_write(tmp_path):
    """Fails if a confirmed read-write selection is not written readOnly = false and relays a POST."""
    client, token, path, upstream, _ = _press_setup(tmp_path)
    before = path.read_bytes()
    selected = [_pick("sample-found") | {"readOnly": False}]
    answer = _press(client, token, selected, **{writer.WRITE_CONFIRM: True})
    assert answer.status_code == 200, answer.text
    assert answer.json()["written"] is True
    assert path.read_bytes() == before + FOUND_RW_TEXT.encode()
    relayed = _post(client, "/proxy/sample-found/x", token)
    assert relayed.status_code == 200
    assert len(upstream.posts()) == 1


def test_an_unconfirmed_press_probes_and_writes_nothing(tmp_path):
    """Fails if an unconfirmed read-write selection opens a forward or writes."""
    client, token, path, _, forwards = _press_setup(tmp_path)
    before = path.read_bytes()
    selected = [_pick("sample-found"), _pick("demo-orders") | {"readOnly": False}]
    answer = _press(client, token, selected)
    assert answer.status_code == 422
    assert answer.text == UNCONFIRMED
    assert "\n" not in answer.text
    assert forwards.entered == []
    assert path.read_bytes() == before


def test_a_denied_context_is_refused_before_a_confirmed_press(tmp_path):
    """Fails if a confirmed read-write selection in a denied context is not refused first."""
    client, token, path, _, forwards = _press_setup(tmp_path)
    before = path.read_bytes()
    selected = [_pick("sample-found", context=WEST) | {"readOnly": False}]
    answer = _press(client, token, selected, **{writer.WRITE_CONFIRM: True})
    assert (answer.status_code, answer.text) == (403, DISCOVERY_DENIED)
    assert forwards.entered == []
    assert path.read_bytes() == before


def test_a_text_read_only_in_a_selection_is_invalid(tmp_path):
    """Fails if a selection's readOnly that is not a boolean is accepted."""
    client, token, path, _, forwards = _press_setup(tmp_path)
    before = path.read_bytes()
    selected = [_pick("sample-found") | {"readOnly": "false"}]
    answer = _press(client, token, selected, **{writer.WRITE_CONFIRM: True})
    assert (answer.status_code, answer.text) == (422, ONE_PRESS_INVALID)
    assert forwards.entered == []
    assert path.read_bytes() == before
