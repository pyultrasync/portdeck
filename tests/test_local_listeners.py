"""The local listening ports: loopback TCP listeners from one lsof run, with no process id kept.

lsof is reached only through the conftest os_commands fake, kubectl only through the conftest
kubectl fake, and the app runs under TestClient. No connection is opened. Every name, host and
port here is invented.
"""

import dataclasses
import socket
from pathlib import Path

import pytest
from starlette.testclient import TestClient

from portdeck import cli
from portdeck.forward import LISTENING_FAILED, listening_argv, local_listeners
from portdeck.proxy import (
    HOST_REFUSAL,
    LISTENING_PATH,
    METHOD_REFUSAL,
    TYPED_VISIT_REFUSAL,
    UNKNOWN_ROUTE_REFUSAL,
    build_app,
)
from portdeck.registry import Service
from portdeck.settings import Settings

ROOT = Path(__file__).resolve().parent.parent
OWN_PORT = 9123
SERVICES = (
    Service(
        name="demo-orders",
        context="demo-cluster",
        namespace="demo",
        target="svc/demo-orders",
        remote_port=8080,
        local_port=18080,
        openapi_path="/openapi.json",
        environment="dev",
        read_only=False,
    ),
    Service(
        name="invented-ledger",
        context=None,
        namespace=None,
        target=None,
        remote_port=None,
        local_port=None,
        openapi_path="/openapi.json",
        environment="dev",
        read_only=True,
        address="http://ledger.invented.test:8443/",
    ),
)
OFF = Settings(
    port=OWN_PORT,
    registry_path=Path("/nonexistent"),
    page_forward=False,
    page_add_service=False,
    page_discovery=False,
)
ON = dataclasses.replace(OFF, page_discovery=True)
PIDS = ("40001", "40002", "40003", "40004", "40005")
LSOF_OUT = (
    "p40001\ncpython\nf5\nn127.0.0.1:7003\nf6\nn[::1]:7003\n"
    "p40002\ncnode\nf7\nn*:7001\nf8\nn[::1]:7002\n"
    "p40003\ncothersrv\nf3\nn192.0.2.7:7000\n"
    "p40004\ncportdeck\nf4\nn127.0.0.1:9123\n"
    "p40005\nckubectl\nf9\nn127.0.0.1:18080\n"
)
EXPECTED = ((7001, "node"), (7002, "node"), (7003, "python"))


@pytest.fixture
def no_connect(monkeypatch):
    """Fails the test if anything tries to open a connection."""

    def refuse(*args, **kwargs):
        raise AssertionError("a connection was attempted")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket.socket, "connect_ex", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)


@pytest.fixture
def lsof(os_commands):
    os_commands.answer(listening_argv(), (0, LSOF_OUT))
    return os_commands


def test_the_listening_argv_is_exact():
    """Fails if the lsof argv changes."""
    assert listening_argv() == ["lsof", "-nP", "-iTCP", "-sTCP:LISTEN", "-Fcn"]


def test_the_loopback_listeners_are_answered_in_port_order(lsof):
    """Fails if the answer differs from the loopback listeners in port order."""
    assert local_listeners(OWN_PORT, SERVICES) == EXPECTED


def test_the_own_port_is_omitted(lsof):
    """Fails if the dashboard's own port is listed."""
    assert OWN_PORT not in [port for port, _ in local_listeners(OWN_PORT, SERVICES)]


def test_a_kubernetes_local_port_is_omitted(lsof):
    """Fails if a Kubernetes service's localPort is listed."""
    assert 18080 not in [port for port, _ in local_listeners(OWN_PORT, SERVICES)]


def test_a_non_loopback_port_is_omitted(lsof):
    """Fails if a listener off loopback is listed."""
    result = local_listeners(OWN_PORT, SERVICES)
    assert 7000 not in [port for port, _ in result]
    assert "othersrv" not in repr(result)


@pytest.mark.parametrize("answer", [None, (1, "p1\ncleaked-out\n")])
def test_a_failed_lsof_answers_the_fixed_line(os_commands, answer):
    """Fails if a failed lsof answers anything but the fixed line, or carries its output."""
    os_commands.answer(listening_argv(), answer)
    result = local_listeners(OWN_PORT, SERVICES)
    assert result == LISTENING_FAILED
    assert "leaked-out" not in result


def test_lsof_runs_once_with_the_listening_argv(lsof):
    """Fails if any other command runs, or lsof runs more than once."""
    local_listeners(OWN_PORT, SERVICES)
    assert lsof.calls == [listening_argv()]


def test_no_connection_is_opened(lsof, no_connect):
    """Fails if the core opens a connection."""
    assert local_listeners(OWN_PORT, SERVICES) == EXPECTED


def test_no_process_id_is_answered(lsof):
    """Fails if any process id reaches the answer."""
    result = repr(local_listeners(OWN_PORT, SERVICES))
    assert not any(pid in result for pid in PIDS)


def test_a_duplicate_listener_appears_once(lsof):
    """Fails if one process listening on IPv4 and IPv6 at the same port is listed twice."""
    result = local_listeners(OWN_PORT, SERVICES)
    assert result.count((7003, "python")) == 1
    assert len(result) == len(set(result))


def _setup(settings: Settings = ON, spec_probe=True, listening=local_listeners):
    app = build_app(SERVICES, settings, spec_probe=spec_probe, listening=listening)
    return TestClient(app, base_url=f"http://127.0.0.1:{OWN_PORT}", client=("127.0.0.1", 50000))


def _token(client: TestClient) -> str:
    page = client.get("/").text
    return page.split('name="portdeck-token" content="', 1)[1].split('"', 1)[0]


def _get(client: TestClient, path=LISTENING_PATH, **headers):
    return client.get(path, headers={"x-portdeck-token": _token(client)} | headers)


def test_the_route_answers_the_listeners(lsof, no_connect):
    """Fails if the route's answer differs from the core's, is cached, or carries a pid."""
    answer = _get(_setup())
    assert answer.status_code == 200
    assert answer.headers["cache-control"] == "no-store"
    assert answer.json() == [
        {"port": 7001, "process": "node"},
        {"port": 7002, "process": "node"},
        {"port": 7003, "process": "python"},
    ]
    assert not any(pid in answer.text for pid in PIDS)
    assert lsof.calls == [listening_argv()]


@pytest.mark.parametrize("answer", [None, (1, LSOF_OUT)])
def test_the_route_answers_502_when_lsof_fails(os_commands, answer):
    """Fails if a failed lsof is answered other than 502 and the fixed line."""
    os_commands.answer(listening_argv(), answer)
    reply = _get(_setup())
    assert (reply.status_code, reply.text) == (502, LISTENING_FAILED)
    assert "python" not in reply.text and "40001" not in reply.text


@pytest.mark.parametrize(
    ("change", "text"),
    [
        ({"x-portdeck-token": "invented-wrong"}, "refused: missing or wrong token"),
        ({"host": "invented.test:9123"}, HOST_REFUSAL),
        ({"sec-fetch-site": "cross-site"}, "refused: cross-site request"),
        ({"sec-fetch-site": "none"}, TYPED_VISIT_REFUSAL),
    ],
)
def test_the_route_runs_the_request_checks(lsof, change, text):
    """Fails if a request failing a shared check runs lsof."""
    answer = _get(_setup(), **change)
    assert answer.status_code == 403
    assert answer.text.startswith(text)
    assert lsof.calls == []


def test_a_non_loopback_client_is_refused(lsof):
    """Fails if a client off loopback runs lsof."""
    client = _setup()
    token = _token(client)
    outside = TestClient(
        client.app, base_url=f"http://127.0.0.1:{OWN_PORT}", client=("192.0.2.7", 50000)
    )
    answer = outside.get(LISTENING_PATH, headers={"x-portdeck-token": token})
    assert (answer.status_code, answer.text) == (403, "refused: client is not loopback")
    assert lsof.calls == []


def test_post_is_refused(lsof):
    """Fails if the route answers a POST."""
    client = _setup()
    answer = client.post(
        LISTENING_PATH, headers={"x-portdeck-token": _token(client), "x-portdeck-request": "1"}
    )
    assert (answer.status_code, answer.text) == (405, METHOD_REFUSAL)
    assert lsof.calls == []


@pytest.mark.parametrize(
    ("settings", "spec_probe", "listening"),
    [(OFF, True, local_listeners), (ON, False, local_listeners), (ON, True, None)],
)
def test_the_route_is_unserved_without_the_gate(lsof, settings, spec_probe, listening):
    """Fails if the path answers other than an unknown path while the gate is off."""
    client = _setup(settings, spec_probe, listening)
    served = _get(client)
    unknown = _get(client, path="/invented-unknown")
    assert (served.status_code, served.text) == (unknown.status_code, unknown.text)
    assert (served.status_code, served.text) == (404, UNKNOWN_ROUTE_REFUSAL)
    assert lsof.calls == []


@pytest.fixture
def runs(tmp_path, monkeypatch):
    """Points the commands at an invented services file and records the server runner."""
    monkeypatch.setenv("PORTDECK_REGISTRY", str(tmp_path / "services.toml"))
    monkeypatch.setenv("PORTDECK_PORT", str(OWN_PORT))
    for name in (
        "PORTDECK_CONTEXT_DENY",
        "PORTDECK_DISCOVERY_CONTEXTS",
        "PORTDECK_UP_DEFER_FORWARD",
    ):
        monkeypatch.delenv(name, raising=False)
    for name in ("PORTDECK_PAGE_FORWARD", "PORTDECK_PAGE_ADD_SERVICE", "PORTDECK_PAGE_DISCOVERY"):
        monkeypatch.setenv(name, "0")
    recorded = []
    monkeypatch.setattr(cli, "_run_server", lambda app, host, port: recorded.append(app))
    return recorded


def _command(command: str) -> int:
    with pytest.raises(SystemExit) as caught:
        cli.main([command])
    return caught.value.code


def test_up_serves_the_route_and_serve_never_does(runs, kubectl, monkeypatch):
    """Fails if `up` does not serve the path with discovery on, or `serve` serves it."""
    monkeypatch.setenv("PORTDECK_PAGE_DISCOVERY", "1")
    assert _command("up") == 0
    assert _command("serve") == 0
    up, serve = runs
    assert LISTENING_PATH in [r.path for r in up.routes]
    assert LISTENING_PATH not in [r.path for r in serve.routes]
    assert kubectl.calls == []


def test_up_without_the_setting_serves_no_route(runs, kubectl):
    """Fails if `up` serves the path while PORTDECK_PAGE_DISCOVERY is off."""
    assert _command("up") == 0
    (up,) = runs
    assert LISTENING_PATH not in [r.path for r in up.routes]
    assert kubectl.calls == []


def test_the_design_describes_the_listening_ports():
    """Fails if docs/DESIGN.md stops describing the listening ports."""
    design = " ".join((ROOT / "docs" / "DESIGN.md").read_text().split())
    for marker in (
        "`lsof -nP -iTCP -sTCP:LISTEN -Fcn`",
        "`GET /discovery/listening`",
        "no process id is kept",
    ):
        assert marker in design

