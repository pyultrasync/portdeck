"""A service removed by hand from the services file while `portdeck up` runs leaves the page,
/status and its routes, and only its forward ends; an unreadable, blank or invalid file, or an
edit that keeps every name, drops nothing."""

from pathlib import Path

import httpx
import pytest
from starlette.testclient import TestClient

from portdeck import cli
from portdeck.proxy import TOKEN_HEADER, build_app
from portdeck.registry import load_registry
from portdeck.settings import Settings

FIXED_TOKEN = "invented-drop-token-" + "0" * 23
PORTS = {
    "demo-orders": (18080, 8080),
    "sample-billing": (18081, 8000),
}
BASE_URL = "http://127.0.0.1:9123"
CLIENT = ("127.0.0.1", 50000)
AUTH = {TOKEN_HEADER: FIXED_TOKEN}


def _toml(*names, ports=None) -> str:
    chosen = ports if ports is not None else PORTS
    return "\n".join(
        "[[services]]\n"
        f'name = "{name}"\n'
        'context = "demo-cluster"\n'
        'namespace = "demo"\n'
        f'target = "svc/{name}"\n'
        f"remotePort = {chosen[name][1]}\n"
        f"localPort = {chosen[name][0]}\n"
        'openapiPath = "/openapi.json"\n'
        'environment = "dev"\n'
        "readOnly = false\n"
        for name in names
    )


def _row(name: str) -> str:
    return (
        f'<tr><td data-col="namespace" title="demo">demo</td>'
        f'<td data-col="service" title="{name}">{name}</td>'
    )


@pytest.fixture
def fixed_token(monkeypatch):
    monkeypatch.setattr("portdeck.proxy.secrets.token_urlsafe", lambda _: FIXED_TOKEN)


@pytest.fixture
def services_path(tmp_path, fixed_token):
    path = tmp_path / "services.toml"
    path.write_text(_toml(*PORTS))
    return path


def _app(path: Path, dropped=None):
    services = load_registry(path)
    extra = {} if dropped is None else {"drop_removed": dropped.append}
    app = build_app(
        services,
        Settings(port=9123, registry_path=Path("/nonexistent")),
        transport=httpx.MockTransport(lambda r: httpx.Response(200, content=b"ok")),
        services_file=path,
        **extra,
    )
    return services, app


def _client(app) -> TestClient:
    return TestClient(app, base_url=BASE_URL, client=CLIENT)


def _assert_both_rows(client) -> str:
    body = client.get("/").text
    assert _row("demo-orders") in body
    assert _row("sample-billing") in body
    return body


def test_removed_service_leaves_page_status_and_routes(services_path):
    """Fails if a hand-removed service stays on the page, in /status or on its routes, if the
    kept service stops relaying, or if the removed service is handed out more than once."""
    dropped = []
    services, app = _app(services_path, dropped)
    client = _client(app)
    _assert_both_rows(client)
    services_path.write_text(_toml("demo-orders"))
    body = client.get("/").text
    assert _row("sample-billing") not in body
    assert "/spec/sample-billing" not in body
    assert _row("demo-orders") in body
    billing = next(s for s in services if s.name == "sample-billing")
    assert dropped == [billing]
    assert client.get("/spec/sample-billing", headers=AUTH).status_code == 404
    assert client.get("/proxy/sample-billing/x", headers=AUTH).status_code == 404
    kept = client.get("/proxy/demo-orders/x", headers=AUTH)
    assert kept.status_code == 200
    assert kept.content == b"ok"
    status = client.get("/status", headers=AUTH)
    assert [entry["name"] for entry in status.json()] == ["demo-orders"]
    client.get("/", headers=AUTH)
    client.get("/status", headers=AUTH)
    client.get("/proxy/sample-billing/x", headers=AUTH)
    assert len(dropped) == 1


def test_unchanged_file_drops_nothing(services_path):
    """Fails if requests against an unchanged services file drop any service."""
    dropped = []
    _, app = _app(services_path, dropped)
    client = _client(app)
    _assert_both_rows(client)
    client.get("/status", headers=AUTH)
    client.get("/proxy/demo-orders/x", headers=AUTH)
    _assert_both_rows(client)
    assert dropped == []


def test_invalid_file_keeps_every_service(services_path):
    """Fails if an invalid services file drops a service, or if it stops a later valid file
    from dropping the service it no longer names."""
    dropped = []
    _, app = _app(services_path, dropped)
    client = _client(app)
    services_path.write_text("[[services]\nname = \n")
    _assert_both_rows(client)
    assert dropped == []
    services_path.write_text(_toml("demo-orders"))
    assert _row("sample-billing") not in client.get("/").text
    assert [s.name for s in dropped] == ["sample-billing"]


def test_blank_file_keeps_every_service(services_path):
    """Fails if a blank services file drops a service."""
    dropped = []
    _, app = _app(services_path, dropped)
    client = _client(app)
    services_path.write_text("  \n\n")
    _assert_both_rows(client)
    client.get("/status", headers=AUTH)
    assert dropped == []


def test_missing_file_keeps_every_service(services_path):
    """Fails if a services file that cannot be read drops a service."""
    dropped = []
    _, app = _app(services_path, dropped)
    client = _client(app)
    services_path.unlink()
    _assert_both_rows(client)
    client.get("/status", headers=AUTH)
    assert dropped == []


def test_edited_fields_keep_the_held_service(services_path):
    """Fails if a hand edit that keeps every name drops a service or changes the page."""
    dropped = []
    _, app = _app(services_path, dropped)
    client = _client(app)
    before = _assert_both_rows(client)
    edited = dict(PORTS, **{"demo-orders": (18090, 8080)})
    services_path.write_text(_toml(*PORTS, ports=edited))
    assert client.get("/").text == before
    assert dropped == []


def test_without_drop_removed_the_file_is_not_reread(services_path):
    """Fails if an app given a services file but no drop_removed drops a hand-removed service."""
    _, app = _app(services_path)
    client = _client(app)
    services_path.write_text(_toml("demo-orders"))
    _assert_both_rows(client)
    assert client.get("/proxy/sample-billing/x", headers=AUTH).status_code == 200


def test_a_refused_request_drops_nothing(services_path):
    """Fails if a request refused by its checks re-reads the file and drops a service."""
    dropped = []
    _, app = _app(services_path, dropped)
    client = _client(app)
    services_path.write_text(_toml("demo-orders"))
    assert client.get("/status").status_code == 403
    assert dropped == []
    status = client.get("/status", headers=AUTH)
    assert [entry["name"] for entry in status.json()] == ["demo-orders"]
    assert [s.name for s in dropped] == ["sample-billing"]


def _process(kubectl, target: str):
    return next(p for p in kubectl.processes if p.args[-2] == target)


def test_up_drops_a_hand_removed_service_and_ends_only_its_forward(
    tmp_path, monkeypatch, kubectl, fixed_token
):
    """Fails if `up` keeps a hand-removed service on the page or its routes, signals its forward
    other than once, or signals, restarts or drops the kept service's forward."""
    path = tmp_path / "services.toml"
    path.write_text(_toml(*PORTS))
    monkeypatch.setenv("PORTDECK_REGISTRY", str(path))
    monkeypatch.setenv("PORTDECK_PORT", "9123")
    monkeypatch.delenv("PORTDECK_CONTEXT_DENY", raising=False)
    for name, (local, remote) in PORTS.items():
        kubectl.respond_live(f"svc/{name}", [f"Forwarding from 127.0.0.1:{local} -> {remote}"])
    finished = []

    def runner(app, host, port):
        assert kubectl.idle.acquire(timeout=5)
        assert kubectl.idle.acquire(timeout=5)
        client = _client(app)
        page = client.get("/").text
        token = page.split('name="portdeck-token" content="')[1].split('"')[0]
        auth = {TOKEN_HEADER: token}
        path.write_text(_toml("demo-orders"))
        page = client.get("/").text
        assert _row("sample-billing") not in page
        assert _row("demo-orders") in page
        report = client.get("/status", headers=auth).json()
        status = {entry["name"]: entry["state"] for entry in report}
        assert status == {"demo-orders": "running"}
        assert client.get("/spec/sample-billing", headers=auth).status_code == 404
        assert client.get("/proxy/sample-billing/x", headers=auth).status_code == 404
        assert _process(kubectl, "svc/sample-billing").signals == ["terminate"]
        orders = _process(kubectl, "svc/demo-orders")
        assert orders.signals == []
        assert orders.returncode is None
        targets = sorted(argv[-2] for argv in kubectl.calls)
        assert targets == ["svc/demo-orders", "svc/sample-billing"]
        finished.append(True)

    monkeypatch.setattr(cli, "_run_server", runner)
    with pytest.raises(SystemExit) as caught:
        cli.main(["up"])
    assert caught.value.code == 0
    assert finished == [True]
    assert _process(kubectl, "svc/sample-billing").signals == ["terminate"]
    assert len(kubectl.calls) == 2
