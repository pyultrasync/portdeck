"""An edit applied from the page is live in the running app at once: the next page, status report,
settings read and relay use the new values, a ports change ends a live forward once, any other
change leaves it running, and a refused apply changes nothing held.

In-process only, invented names only, every file under tmp_path. Upstream answers come from an
httpx.MockTransport that records every request; kubectl and ports are reached only through the
fakes in tests/conftest.py.
"""

import hashlib
import threading
import time
from pathlib import Path

import httpx
import pytest
from starlette.testclient import TestClient

from portdeck import cli, services_rewrite
from portdeck.forward import LiveState
from portdeck.proxy import (
    EDIT_APPLY_PATH,
    EDIT_PREVIEW_PATH,
    REQUEST_HEADER,
    TOKEN_HEADER,
    build_app,
)
from portdeck.registry import load_registry
from portdeck.settings import Settings

FIXED_TOKEN = "invented-live-token-" + "0" * 23
BASE_URL = "http://127.0.0.1:9123"
CLIENT = ("127.0.0.1", 50000)
GET_HEADERS = {TOKEN_HEADER: FIXED_TOKEN}
POST_HEADERS = {TOKEN_HEADER: FIXED_TOKEN, REQUEST_HEADER: "1"}
NEW_ADDRESS = "http://ledger-new.example.test:8082/base"
SERVICES_TOML = (
    "[[services]]\n"
    'name = "demo-orders"\n'
    'context = "demo-cluster"\n'
    'namespace = "demo"\n'
    'target = "svc/demo-orders"\n'
    "remotePort = 8080\n"
    "localPort = 18080\n"
    'openapiPath = "/openapi.json"\n'
    'environment = "dev"\n'
    "readOnly = false\n"
    "\n"
    "[[services]]\n"
    'name = "demo-ledger"\n'
    'address = "http://ledger-old.example.test:8081/base"\n'
    'environment = "dev"\n'
    "readOnly = true\n"
)


@pytest.fixture
def fixed_token(monkeypatch):
    monkeypatch.setattr("portdeck.proxy.secrets.token_urlsafe", lambda _: FIXED_TOKEN)


@pytest.fixture
def services_path(tmp_path, fixed_token):
    path = tmp_path / "services.toml"
    path.write_text(SERVICES_TOML)
    return path


def _recorder():
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, content=b"ok")

    return seen, httpx.MockTransport(handler)


def _app(path: Path, **extra):
    seen, transport = _recorder()
    app = build_app(
        load_registry(path),
        Settings(port=9123, registry_path=path),
        transport=transport,
        services_file=path,
        **extra,
    )
    return seen, _client(app)


def _client(app) -> TestClient:
    return TestClient(app, base_url=BASE_URL, client=CLIENT)


def _edit(client: TestClient, name: str, values: dict, proof: str | None = None):
    body = {"name": name, "values": values}
    preview = client.post(EDIT_PREVIEW_PATH, headers=POST_HEADERS, json=body)
    assert preview.status_code == 200
    chosen = preview.json()["proof"] if proof is None else proof
    return client.post(EDIT_APPLY_PATH, headers=POST_HEADERS, json={**body, "proof": chosen})


def _apply(client: TestClient, name: str, values: dict) -> None:
    assert _edit(client, name, values).status_code == 200


def _settings(client: TestClient, name: str) -> dict:
    answer = client.get(f"/services/{name}/settings", headers=GET_HEADERS)
    assert answer.status_code == 200
    return answer.json()


def _status(client: TestClient) -> dict:
    report = client.get("/status", headers=GET_HEADERS).json()
    return {entry["name"]: entry["state"] for entry in report}


def _orders(path: Path):
    return next(s for s in load_registry(path) if s.name == "demo-orders")


def test_apply_shows_new_values_on_next_page_settings_and_status(services_path):
    """Fails if an applied edit does not show on the next page, the settings route or /status,
    or if the held order of services changes."""
    _, client = _app(services_path)
    _apply(client, "demo-orders", {"environment": "staging", "localPort": 18090})
    assert '<td data-col="environment"><span title="staging' in client.get("/").text
    shown = _settings(client, "demo-orders")
    assert shown["environment"] == "staging"
    assert shown["localPort"] == 18090
    report = client.get("/status", headers=GET_HEADERS).json()
    assert [entry["name"] for entry in report] == ["demo-orders", "demo-ledger"]


def test_address_change_relays_to_new_address(services_path):
    """Fails if a relay after an applied address change still goes to the old address."""
    seen, client = _app(services_path)
    _apply(client, "demo-ledger", {"address": NEW_ADDRESS})
    before = len(seen)
    answer = client.get("/proxy/demo-ledger/x", headers=GET_HEADERS)
    assert answer.status_code == 200
    after = seen[before:]
    assert after
    assert after[-1].url.host == "ledger-new.example.test"
    assert after[-1].url.port == 8082
    assert all(r.url.host != "ledger-old.example.test" for r in after)


@pytest.mark.parametrize("values", [{"localPort": 18090}, {"remotePort": 8081}])
def test_ports_change_with_running_forward_ends_it_once(services_path, values):
    """Fails if a ports change on a running forward does not hand the held pre-apply entry to
    end_forward exactly once."""
    held = _orders(services_path)
    ended = []
    _, client = _app(
        services_path,
        live=lambda: {"demo-orders": LiveState("running", "r")},
        end_forward=ended.append,
    )
    _apply(client, "demo-orders", values)
    assert ended == [held]


@pytest.mark.parametrize(
    "states", [{}, {"demo-orders": LiveState("stopped", "r")}], ids=["not-started", "stopped"]
)
def test_ports_change_without_live_forward_ends_nothing(services_path, states):
    """Fails if a ports change ends a forward that is not starting, running or retrying."""
    ended = []
    _, client = _app(services_path, live=lambda: states, end_forward=ended.append)
    _apply(client, "demo-orders", {"localPort": 18090})
    assert ended == []


@pytest.mark.parametrize(
    ("name", "values"),
    [
        ("demo-orders", {"environment": "staging"}),
        ("demo-orders", {"readOnly": True}),
        ("demo-orders", {"openapiPath": "/v3/openapi.json"}),
        ("demo-ledger", {"address": NEW_ADDRESS}),
    ],
    ids=["environment", "readOnly", "openapiPath", "address"],
)
def test_other_changes_leave_running_forward(services_path, name, values):
    """Fails if a change that keeps a service's ports ends a running forward."""
    ended = []
    running = {
        "demo-orders": LiveState("running", "r"),
        "demo-ledger": LiveState("running", "r"),
    }
    _, client = _app(services_path, live=lambda: running, end_forward=ended.append)
    _apply(client, name, values)
    assert ended == []


def test_refused_apply_ends_nothing_and_keeps_held_entry(services_path):
    """Fails if a refused apply ends a forward or changes the held entry."""
    ended = []
    _, client = _app(
        services_path,
        live=lambda: {"demo-orders": LiveState("running", "r")},
        end_forward=ended.append,
    )
    answer = _edit(client, "demo-orders", {"localPort": 18090}, proof="0" * 64 + ":0")
    assert answer.status_code == 409
    assert ended == []
    assert _settings(client, "demo-orders")["localPort"] == 18080


def _process(kubectl, target: str):
    return next(p for p in kubectl.processes if p.args[-2] == target)


def _launch(monkeypatch, kubectl, path: Path, runner) -> None:
    monkeypatch.setenv("PORTDECK_REGISTRY", str(path))
    monkeypatch.setenv("PORTDECK_PORT", "9123")
    monkeypatch.delenv("PORTDECK_CONTEXT_DENY", raising=False)
    kubectl.respond_live("svc/demo-orders", ["Forwarding from 127.0.0.1:18080 -> 8080"])
    monkeypatch.setattr(cli, "_run_server", runner)
    with pytest.raises(SystemExit) as caught:
        cli.main(["up"])
    assert caught.value.code == 0


def test_up_ports_change_ends_live_forward_once(services_path, monkeypatch, kubectl):
    """Fails if `up` does not end a live forward exactly once after a ports change, reports it
    other than stopped, or starts kubectl again."""
    finished = []

    def runner(app, host, port):
        assert kubectl.idle.acquire(timeout=5)
        client = _client(app)
        _apply(client, "demo-orders", {"localPort": 18090})
        assert _process(kubectl, "svc/demo-orders").signals == ["terminate"]
        assert _status(client)["demo-orders"] == "stopped"
        assert len(kubectl.calls) == 1
        finished.append(True)

    _launch(monkeypatch, kubectl, services_path, runner)
    assert finished == [True]
    assert _process(kubectl, "svc/demo-orders").signals == ["terminate"]


def test_up_other_change_leaves_live_forward(services_path, monkeypatch, kubectl):
    """Fails if `up` signals, ends or restarts a live forward after changes that keep its
    ports."""
    finished = []

    def runner(app, host, port):
        assert kubectl.idle.acquire(timeout=5)
        client = _client(app)
        _apply(client, "demo-orders", {"environment": "staging"})
        _apply(client, "demo-ledger", {"address": NEW_ADDRESS})
        orders = _process(kubectl, "svc/demo-orders")
        assert orders.signals == []
        assert orders.returncode is None
        assert _status(client)["demo-orders"] == "running"
        assert len(kubectl.calls) == 1
        finished.append(True)

    _launch(monkeypatch, kubectl, services_path, runner)
    assert finished == [True]


def test_up_start_after_ports_change_uses_new_ports(services_path, monkeypatch, kubectl):
    """Fails if a page start after an applied ports change forwards the old ports."""
    monkeypatch.setenv("PORTDECK_UP_DEFER_FORWARD", "1")
    finished = []

    def runner(app, host, port):
        client = _client(app)
        _apply(client, "demo-orders", {"localPort": 18090})
        client.post("/forward/demo-orders/start", headers=POST_HEADERS)
        for _ in range(500):
            if kubectl.calls:
                break
            time.sleep(0.01)
        assert kubectl.calls
        assert kubectl.calls[0][-1] == "18090:8080"
        finished.append(True)

    _launch(monkeypatch, kubectl, services_path, runner)
    assert finished == [True]


RENAME = {"name": "demo-renamed"}
OLD_CELL = '<td data-col="service" title="demo-orders">demo-orders</td>'
NEW_CELL = '<td data-col="service" title="demo-renamed">demo-renamed</td>'


def _running() -> dict:
    return {"demo-orders": LiveState("running", "r")}


def test_rename_preview_changes_nothing_held(services_path):
    """Fails if a previewed rename changes a held name or the page, or ends a forward."""
    ended = []
    _, client = _app(services_path, live=_running, end_forward=ended.append)
    body = {"name": "demo-orders", "values": RENAME}
    assert client.post(EDIT_PREVIEW_PATH, headers=POST_HEADERS, json=body).status_code == 200
    assert list(_status(client)) == ["demo-orders", "demo-ledger"]
    assert OLD_CELL in client.get("/", headers=GET_HEADERS).text
    assert ended == []


def test_applied_rename_serves_only_the_new_name(services_path):
    """Fails if an applied rename is not served under the new name at once, in its old place, or
    if the old name is answered other than as a name never registered."""
    _, client = _app(services_path)
    assert client.get("/proxy/demo-orders/x", headers=GET_HEADERS).status_code == 200
    assert client.get("/calls/demo-orders", headers=GET_HEADERS).json() != []
    _apply(client, "demo-orders", RENAME)
    page = client.get("/", headers=GET_HEADERS).text
    assert NEW_CELL in page
    assert OLD_CELL not in page
    assert list(_status(client)) == ["demo-renamed", "demo-ledger"]
    # Read before the relay below, which is itself kept as a call of the new name.
    assert client.get("/calls/demo-renamed", headers=GET_HEADERS).json() == []
    for path in ("/services/demo-renamed/settings", "/proxy/demo-renamed/x"):
        assert client.get(path, headers=GET_HEADERS).status_code == 200
    for route in ("/services/{}/settings", "/proxy/{}/x", "/spec/{}", "/calls/{}"):
        old = client.get(route.format("demo-orders"), headers=GET_HEADERS)
        never = client.get(route.format("invented-never"), headers=GET_HEADERS)
        assert old.status_code == 404
        assert old.text == never.text.replace("invented-never", "demo-orders")


@pytest.mark.parametrize(
    "values", [RENAME, {**RENAME, "localPort": 18090}], ids=["name", "name-and-port"]
)
def test_status_read_during_rename_does_not_drop_service(services_path, monkeypatch, values):
    """Fails if a status read between the file write and the held swap drops the renamed service,
    or if its forward is not ended exactly once."""
    ended, dropped, threads = [], [], []
    held = _orders(services_path)
    _, client = _app(
        services_path, live=_running, end_forward=ended.append, drop_removed=dropped.append
    )
    second = _client(client.app)
    real_apply = services_rewrite.apply

    def apply_then_read(*args, **kwargs):
        copy = real_apply(*args, **kwargs)
        thread = threading.Thread(target=_status, args=(second,), daemon=True)
        threads.append(thread)
        thread.start()
        thread.join(timeout=0.5)
        return copy

    monkeypatch.setattr(services_rewrite, "apply", apply_then_read)
    _apply(client, "demo-orders", values)
    assert len(threads) == 1
    threads[0].join(timeout=5)
    assert not threads[0].is_alive()
    assert list(_status(client)) == ["demo-renamed", "demo-ledger"]
    assert ended == [held]
    assert dropped == []


def test_rename_to_taken_name_is_refused_and_changes_nothing(services_path):
    """Fails if a rename to another service's name is accepted, changes a held name or ends a
    forward."""
    ended = []
    _, client = _app(services_path, live=_running, end_forward=ended.append)
    proof = hashlib.sha256(services_path.read_bytes()).hexdigest() + ":0"
    body = {"name": "demo-orders", "values": {"name": "demo-ledger"}, "proof": proof}
    for path in (EDIT_PREVIEW_PATH, EDIT_APPLY_PATH):
        assert client.post(path, headers=POST_HEADERS, json=body).status_code == 422
    assert list(_status(client)) == ["demo-orders", "demo-ledger"]
    assert ended == []


def test_renamed_address_service_is_checked_under_its_new_name(services_path):
    """Fails if an applied rename of an address service does not check it once by its new name."""
    checked = []
    _, client = _app(services_path, address_check=checked.append)
    checked.clear()
    _apply(client, "demo-ledger", RENAME)
    assert [s.name for s in checked] == ["demo-renamed"]


def test_up_rename_ends_live_forward_once(services_path, monkeypatch, kubectl):
    """Fails if `up` does not end a renamed service's forward exactly once, still reports the old
    name, or starts kubectl again."""
    finished = []

    def runner(app, host, port):
        assert kubectl.idle.acquire(timeout=5)
        client = _client(app)
        _apply(client, "demo-orders", RENAME)
        states = _status(client)
        assert "demo-orders" not in states
        assert states["demo-renamed"] == "not-started"
        assert _process(kubectl, "svc/demo-orders").signals == ["terminate"]
        assert len(kubectl.calls) == 1
        finished.append(True)

    _launch(monkeypatch, kubectl, services_path, runner)
    assert finished == [True]
    assert _process(kubectl, "svc/demo-orders").signals == ["terminate"]
    assert len(kubectl.calls) == 1
