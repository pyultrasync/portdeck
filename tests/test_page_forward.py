"""The page-forward routes, through the one kubectl fake in tests/conftest.py."""

import threading
from pathlib import Path

import pytest
from starlette.testclient import TestClient

from portdeck import cli
from portdeck.forward import REASON_PORT_TAKEN
from portdeck.proxy import UNKNOWN_ROUTE_REFUSAL, build_app
from portdeck.registry import Service
from portdeck.settings import SWITCH_OFF, SWITCH_ON, Settings, SettingsError, load_settings

OFF = Settings(
    port=9123,
    registry_path=Path("/nonexistent"),
    page_forward=False,
    page_add_service=False,
    page_discovery=False,
)
ON = Settings(
    port=9123,
    registry_path=Path("/nonexistent"),
    page_forward=True,
    page_add_service=False,
    page_discovery=False,
)
SERVICES = (
    Service(
        name="demo-orders",
        context="invented-ctx-east",
        namespace="demo",
        target="svc/demo-orders",
        remote_port=8080,
        local_port=18080,
        openapi_path="/openapi.json",
        environment="dev",
        read_only=False,
    ),
    Service(
        name="sample-billing",
        context="invented-ctx-west",
        namespace="demo",
        target="svc/sample-billing",
        remote_port=8000,
        local_port=18081,
        openapi_path="/openapi.json",
        environment="staging",
        read_only=True,
    ),
)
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
FORWARDING = "Forwarding from 127.0.0.1:18080 -> 8080"
PATHS = ["/forward/demo-orders/start", "/forward/demo-orders/stop"]


def _client(settings: Settings, page_forward) -> TestClient:
    app = build_app(SERVICES, settings, page_forward=page_forward)
    return TestClient(app, base_url="http://127.0.0.1:9123", client=("127.0.0.1", 50000))


def _app_client(app) -> TestClient:
    return TestClient(app, base_url="http://127.0.0.1:9123", client=("127.0.0.1", 50000))


def _token(client: TestClient) -> str:
    page = client.get("/").text
    return page.split('name="portdeck-token" content="', 1)[1].split('"', 1)[0]


def _post(client: TestClient, path: str, token: str, **extra: str):
    headers = {"x-portdeck-token": token, "x-portdeck-request": "1"} | extra
    return client.post(path, headers=headers)


def _recorders():
    started: list[Service] = []
    stopped: list[Service] = []
    return started, stopped, (started.append, stopped.append)


def _join_worker():
    for worker in [t for t in threading.enumerate() if t.name == "portdeck-up-forward"]:
        worker.join(timeout=5)
        assert not worker.is_alive()


@pytest.fixture
def runs(tmp_path, monkeypatch):
    """Writes the invented services file and replaces the server runner with a recorder."""
    path = tmp_path / "services.toml"
    path.write_text(SERVICES_TOML)
    monkeypatch.setenv("PORTDECK_REGISTRY", str(path))
    monkeypatch.setenv("PORTDECK_PORT", "9123")
    monkeypatch.delenv("PORTDECK_CONTEXT_DENY", raising=False)
    recorded = []
    monkeypatch.setattr(cli, "_run_server", lambda app, host, port: recorded.append(app))
    return recorded


def _run(command: str) -> int:
    with pytest.raises(SystemExit) as caught:
        cli.main([command])
    return caught.value.code


@pytest.mark.parametrize("env", [{}, {"PORTDECK_PAGE_FORWARD": ""}, {"PORTDECK_PAGE_FORWARD": " "}])
def test_absent_or_blank_page_forward_is_on(env):
    """Fails if an absent or blank PORTDECK_PAGE_FORWARD switches the routes off."""
    assert load_settings(env).page_forward is True


@pytest.mark.parametrize(
    ("raw", "expected"),
    [(word, True) for word in (*SWITCH_ON, "ON")] + [(word, False) for word in SWITCH_OFF],
)
def test_switch_words_turn_page_forward_on_or_off(raw, expected):
    """Fails if a SWITCH_ON word, in any case, is not on or a SWITCH_OFF word is not off."""
    assert load_settings({"PORTDECK_PAGE_FORWARD": raw}).page_forward is expected


def test_a_bad_page_forward_value_raises_one_line():
    """Fails if an unknown PORTDECK_PAGE_FORWARD value is accepted or its error spans lines."""
    with pytest.raises(SettingsError, match=r"^PORTDECK_PAGE_FORWARD") as caught:
        load_settings({"PORTDECK_PAGE_FORWARD": "maybe"})
    assert "\n" not in str(caught.value)


def test_setting_off_serves_no_route_even_with_page_forward_given(kubectl):
    """Fails if the routes are served while the setting is off."""
    started, stopped, page_forward = _recorders()
    client = _client(OFF, page_forward)
    token = _token(client)
    for path in PATHS:
        response = _post(client, path, token)
        assert (response.status_code, response.text) == (404, UNKNOWN_ROUTE_REFUSAL)
    assert started == [] and stopped == []
    assert kubectl.calls == []


def test_setting_on_without_page_forward_serves_no_route():
    """Fails if the routes are served when no start and stop callables are given."""
    client = _client(ON, None)
    token = _token(client)
    for path in PATHS:
        response = _post(client, path, token)
        assert (response.status_code, response.text) == (404, UNKNOWN_ROUTE_REFUSAL)


@pytest.mark.parametrize("value", ["1", None])
def test_serve_never_serves_the_routes(runs, kubectl, monkeypatch, value):
    """Fails if `portdeck serve` serves the routes, whatever the setting."""
    if value is None:
        monkeypatch.delenv("PORTDECK_PAGE_FORWARD", raising=False)
    else:
        monkeypatch.setenv("PORTDECK_PAGE_FORWARD", value)
    assert _run("serve") == 0
    client = _app_client(runs[0])
    token = _token(client)
    for path in PATHS:
        assert _post(client, path, token).status_code == 404
    assert kubectl.calls == []


def test_up_with_the_setting_off_serves_no_route(runs, kubectl, monkeypatch):
    """Fails if `portdeck up` serves the routes, or starts a forward, while the setting is off."""
    monkeypatch.setenv("PORTDECK_PAGE_FORWARD", "0")
    seen = []

    def runner(app, host, port):
        _join_worker()
        count = len(kubectl.calls)
        client = _app_client(app)
        token = _token(client)
        for path in PATHS:
            response = _post(client, path, token)
            seen.append((response.status_code, response.text))
        assert len(kubectl.calls) == count
        raise KeyboardInterrupt

    monkeypatch.setattr(cli, "_run_server", runner)
    assert _run("up") == 0
    assert seen == [(404, UNKNOWN_ROUTE_REFUSAL), (404, UNKNOWN_ROUTE_REFUSAL)]


def test_unknown_service_is_refused_before_any_call(kubectl):
    """Fails if a start or stop for an unregistered service reaches the callables."""
    started, stopped, page_forward = _recorders()
    client = _client(ON, page_forward)
    token = _token(client)
    for action in ("start", "stop"):
        response = _post(client, f"/forward/nope/{action}", token)
        assert (response.status_code, response.text) == (404, "unknown service: nope")
    assert started == [] and stopped == []
    assert kubectl.calls == []


def test_denied_context_is_refused_before_any_call(kubectl):
    """Fails if a start or stop for a deny-listed context reaches the callables."""
    started, stopped, page_forward = _recorders()
    settings = Settings(
        port=9123,
        registry_path=Path("/nonexistent"),
        context_deny=("invented-ctx-east",),
        page_forward=True,
        page_add_service=False,
        page_discovery=False,
    )
    client = _client(settings, page_forward)
    token = _token(client)
    for path in PATHS:
        assert _post(client, path, token).status_code == 403
    assert started == [] and stopped == []
    assert kubectl.calls == []


def test_the_request_checks_guard_the_routes():
    """Fails if a request missing the token, header, Host or same-site passes, or GET is served."""
    started, stopped, page_forward = _recorders()
    client = _client(ON, page_forward)
    token = _token(client)
    path = PATHS[0]
    assert client.post(path, headers={"x-portdeck-request": "1"}).status_code == 403
    assert client.post(path, headers={"x-portdeck-token": token}).status_code == 403
    assert _post(client, path, token, host="evil.example:9123").status_code == 403
    assert _post(client, path, token, **{"sec-fetch-site": "cross-site"}).status_code == 403
    assert client.get(path, headers={"x-portdeck-token": token}).status_code == 405
    assert started == [] and stopped == []


def test_a_read_only_service_may_be_started():
    """Fails if starting a read-only service is refused or does not reach the start callable."""
    started, stopped, page_forward = _recorders()
    client = _client(ON, page_forward)
    response = _post(client, "/forward/sample-billing/start", _token(client))
    assert (response.status_code, response.text) == (
        202,
        "forward start requested: sample-billing",
    )
    assert started == [SERVICES[1]] and stopped == []


def test_up_page_start_runs_one_forward_and_interrupt_ends_it(runs, kubectl, monkeypatch, capsys):
    """Fails if a page start launches twice for one service or survives the interrupt."""
    monkeypatch.setenv("PORTDECK_PAGE_FORWARD", "1")

    def runner(app, host, port):
        _join_worker()
        kubectl.respond_live("svc/demo-orders", [FORWARDING])
        client = _app_client(app)
        token = _token(client)
        assert _post(client, PATHS[0], token).status_code == 202
        assert kubectl.idle.acquire(timeout=5)
        assert _post(client, PATHS[0], token).status_code == 202
        raise KeyboardInterrupt

    monkeypatch.setattr(cli, "_run_server", runner)
    assert _run("up") == 0
    targets = [argv[-2] for argv in kubectl.calls]
    assert targets.count("svc/demo-orders") == 2
    assert targets.count("svc/sample-billing") == 1
    page = kubectl.processes[2]
    assert page.signals == ["terminate"] and page.returncode == -15
    assert capsys.readouterr().err.endswith("portdeck: up stopped\n")


def test_up_page_stop_ends_the_page_started_forward(runs, kubectl, monkeypatch):
    """Fails if a page stop answers before the page-started child has ended."""
    monkeypatch.setenv("PORTDECK_PAGE_FORWARD", "1")

    def runner(app, host, port):
        _join_worker()
        kubectl.respond_live("svc/demo-orders", [FORWARDING])
        client = _app_client(app)
        token = _token(client)
        assert _post(client, PATHS[0], token).status_code == 202
        assert kubectl.idle.acquire(timeout=5)
        response = _post(client, PATHS[1], token)
        assert (response.status_code, response.text) == (200, "forward stopped: demo-orders")
        page = kubectl.processes[2]
        assert page.poll() is not None and page.signals == ["terminate"]
        raise KeyboardInterrupt

    monkeypatch.setattr(cli, "_run_server", runner)
    assert _run("up") == 0


def test_up_page_start_of_a_taken_port_starts_no_forward(runs, kubectl, port_check, monkeypatch):
    """Fails if a page start of a service whose local port is taken starts kubectl or hides it."""
    monkeypatch.setenv("PORTDECK_PAGE_FORWARD", "1")
    recorded = []

    def runner(app, host, port):
        _join_worker()
        port_check.taken.add(18080)
        client = _app_client(app)
        token = _token(client)
        assert _post(client, PATHS[0], token).status_code == 202
        for thread in threading.enumerate():
            if thread.name == "portdeck-up-page-forward":
                thread.join(timeout=5)
                assert not thread.is_alive()
        statuses = client.get("/status", headers={"x-portdeck-token": token}).json()
        recorded.append([e for e in statuses if e["name"] == "demo-orders"])
        raise KeyboardInterrupt

    monkeypatch.setattr(cli, "_run_server", runner)
    assert _run("up") == 0
    assert recorded == [[{"name": "demo-orders", "state": "failed", "reason": REASON_PORT_TAKEN}]]
    assert [argv[-2] for argv in kubectl.calls].count("svc/demo-orders") == 1
