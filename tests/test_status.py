"""The status route, through the one kubectl fake in tests/conftest.py.

No socket is opened: the app runs under TestClient and upstream calls reach a mock transport.
"""

from pathlib import Path

import httpx
import pytest
from starlette.testclient import TestClient

from portdeck import cli
from portdeck.forward import (
    LIVE_REASONS,
    LIVE_STATES,
    REASON_DENIED,
    REASON_EXITED,
    REASON_FORWARDING,
    REASON_LAUNCHING,
    REASON_LOGIN_EXPIRED,
    REASON_NOT_RUNNING,
    REASON_STOPPED,
    LiveState,
    Stop,
    forward_all,
    supervise,
)
from portdeck.proxy import REASON_NOT_STARTED, STATUS_NOT_STARTED, build_app
from portdeck.registry import Service
from portdeck.settings import Settings

SETTINGS = Settings(port=9123, registry_path=Path("/nonexistent"))
SERVICES = (
    Service(
        name="demo-orders",
        context="invented-ctx-east",
        namespace="invented-ns",
        target="deploy/orders-backend",
        remote_port=8091,
        local_port=18091,
        openapi_path="/openapi.json",
        environment="sandbox-a",
        read_only=False,
    ),
    Service(
        name="sample-billing",
        context="invented-ctx-west",
        namespace="invented-ns",
        target="deploy/billing-backend",
        remote_port=8092,
        local_port=18092,
        openapi_path="/openapi.json",
        environment="sandbox-b",
        read_only=True,
    ),
)
SERVICES_TOML = (
    "[[services]]\n"
    'name = "demo-orders"\n'
    'context = "invented-ctx-east"\n'
    'namespace = "invented-ns"\n'
    'target = "deploy/orders-backend"\n'
    "remotePort = 8091\n"
    "localPort = 18091\n"
    'openapiPath = "/openapi.json"\n'
    'environment = "sandbox-a"\n'
    "readOnly = false\n"
    "\n"
    "[[services]]\n"
    'name = "sample-billing"\n'
    'context = "invented-ctx-west"\n'
    'namespace = "invented-ns"\n'
    'target = "deploy/billing-backend"\n'
    "remotePort = 8092\n"
    "localPort = 18092\n"
    'openapiPath = "/openapi.json"\n'
    'environment = "sandbox-b"\n'
    "readOnly = true\n"
)
ROOT = Path(__file__).resolve().parents[1]


def _client(live=None, settings: Settings = SETTINGS):
    calls = []

    def record(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(200, content=b"ok")

    app = build_app(SERVICES, settings, transport=httpx.MockTransport(record), live=live)
    return TestClient(app, base_url="http://127.0.0.1:9123", client=("127.0.0.1", 50000)), calls


def _token(client: TestClient) -> str:
    page = client.get("/").text
    return page.split('name="portdeck-token" content="', 1)[1].split('"', 1)[0]


def _get(client: TestClient, token: str) -> httpx.Response:
    return client.get("/status", headers={"x-portdeck-token": token})


def _not_started(name: str) -> dict[str, str]:
    return {"name": name, "state": STATUS_NOT_STARTED, "reason": REASON_NOT_STARTED}


class _Watched(Stop):
    """A Stop that reads the status route each time a live state is marked."""

    def __init__(self):
        super().__init__()
        self.client = None
        self.token = None
        self.seen: list[httpx.Response] = []

    def mark(self, name: str, state: str, reason: str) -> None:
        super().mark(name, state, reason)
        self.seen.append(_get(self.client, self.token))


def _watched() -> tuple[_Watched, TestClient, list]:
    stop = _Watched()
    client, calls = _client(live=stop.live)
    stop.client, stop.token = client, _token(client)
    return stop, client, calls


def _scripted_run(kubectl, stop: Stop) -> None:
    kubectl.respond(
        "deploy/orders-backend",
        (["Forwarding from 127.0.0.1:18091 -> 8091", "error: lost connection to pod"], 1),
    )
    supervise(SERVICES[0], stop=stop, sleep=lambda _: stop.set())


def test_without_live_every_service_is_not_started_in_registry_order():
    """Fails if /status without live state is not a no-store JSON list of not-started entries."""
    client, calls = _client()
    response = _get(client, _token(client))
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/json")
    assert response.headers["cache-control"] == "no-store"
    assert response.json() == [_not_started("demo-orders"), _not_started("sample-billing")]
    assert calls == []


def test_a_service_with_live_state_reports_it_and_the_rest_are_not_started():
    """Fails if a live state is not reported, or a service without one is not not-started."""
    client, _ = _client(live=lambda: {"demo-orders": LiveState("running", REASON_FORWARDING)})
    assert _get(client, _token(client)).json() == [
        {"name": "demo-orders", "state": "running", "reason": REASON_FORWARDING},
        _not_started("sample-billing"),
    ]


def test_the_status_route_follows_each_live_state_the_supervisor_marks(kubectl):
    """Fails if /status does not show every state the supervisor marks, as it marks it."""
    stop, _, _ = _watched()
    _scripted_run(kubectl, stop)
    seen = [r.json()[0] for r in stop.seen]
    assert all(entry["name"] == "demo-orders" for entry in seen)
    assert [(e["state"], e["reason"]) for e in seen] == [
        ("starting", REASON_LAUNCHING),
        ("running", REASON_FORWARDING),
        ("retrying", REASON_EXITED),
        ("stopped", REASON_STOPPED),
    ]


def test_a_failed_forward_is_failed_without_its_kubectl_output(kubectl):
    """Fails if a failed forward is not failed with its fixed reason, or kubectl output leaks."""
    kubectl.respond("deploy/orders-backend", *[(["error: invented-failure-line"], 1)] * 5)
    stop = Stop()
    client, _ = _client(live=stop.live)
    supervise(SERVICES[0], stop=stop, sleep=lambda _: None)
    response = _get(client, _token(client))
    assert response.json()[0] == {
        "name": "demo-orders",
        "state": "failed",
        "reason": REASON_NOT_RUNNING,
    }
    assert "invented-failure-line" not in response.text


def test_a_denied_service_is_listed_as_denied_and_still_refused_by_the_relay(kubectl):
    """Fails if a deny-listed service is refused by /status, or reaches kubectl or upstream."""
    settings = Settings(
        port=9123, registry_path=Path("/nonexistent"), context_deny=("invented-ctx-west",)
    )
    stop = Stop()
    client, calls = _client(live=stop.live, settings=settings)
    forward_all([SERVICES[1]], ("invented-ctx-west",), stop=stop)
    token = _token(client)
    response = _get(client, token)
    assert response.status_code == 200
    assert response.json()[1] == {
        "name": "sample-billing",
        "state": "denied",
        "reason": REASON_DENIED,
    }
    assert kubectl.calls == []
    relayed = client.get("/proxy/sample-billing/x", headers={"x-portdeck-token": token})
    assert relayed.status_code == 403
    assert calls == []


def test_an_expired_login_is_needs_login(kubectl):
    """Fails if an expired login is not reported as needs-login, or the read is refused."""
    stop = Stop()
    client, _ = _client(live=stop.live)
    supervise(SERVICES[0], stop=stop)
    response = _get(client, _token(client))
    assert response.status_code == 200
    assert response.json()[0] == {
        "name": "demo-orders",
        "state": "needs-login",
        "reason": REASON_LOGIN_EXPIRED,
    }


@pytest.mark.parametrize(
    ("headers", "peer"),
    [
        ("missing", "127.0.0.1"),
        ("wrong", "127.0.0.1"),
        ("valid", "192.0.2.10"),
        ("foreign-host", "127.0.0.1"),
        ("cross-site", "127.0.0.1"),
    ],
)
def test_the_status_route_refuses_what_the_relay_refuses(headers, peer):
    """Fails if /status and the relay disagree on a refusal, or a refusal names a service."""
    client, calls = _client()
    token = _token(client)
    valid = {"x-portdeck-token": token}
    sent = {
        "missing": {},
        "wrong": {"x-portdeck-token": "wrong"},
        "valid": valid,
        "foreign-host": valid | {"host": "evil.example:9123"},
        "cross-site": valid | {"sec-fetch-site": "cross-site"},
    }[headers]
    caller = TestClient(client.app, base_url="http://127.0.0.1:9123", client=(peer, 50000))
    status = caller.get("/status", headers=sent)
    relayed = caller.get("/proxy/demo-orders/x", headers=sent)
    assert status.status_code == relayed.status_code == 403
    assert "demo-orders" not in status.text
    assert "sample-billing" not in status.text
    assert calls == []


@pytest.mark.parametrize("method", ["POST", "PUT", "PATCH", "DELETE"])
def test_the_status_route_answers_only_get(method):
    """Fails if /status accepts any method that writes."""
    client, _ = _client()
    headers = {"x-portdeck-token": _token(client), "x-portdeck-request": "1"}
    assert client.request(method, "/status", headers=headers).status_code == 405


def test_the_request_checks_are_written_once():
    """Fails if the request checks are copied rather than shared by admit and status."""
    source = (ROOT / "src" / "portdeck" / "proxy.py").read_text()
    assert source.count("secrets.compare_digest(") == 1
    assert source.count("refused: missing {REQUEST_HEADER} header") == 1
    assert source.count("refused: missing or wrong token") == 1


def test_the_status_report_carries_only_name_state_and_reason(kubectl):
    """Fails if a status entry carries any field, value or kubectl output beyond its three."""
    stop, client, _ = _watched()
    _scripted_run(kubectl, stop)
    forward_all([SERVICES[1]], ("invented-ctx-west",), stop=stop)
    responses = [*stop.seen, _get(client, stop.token)]
    forbidden = [
        "invented-ctx-east",
        "invented-ctx-west",
        "invented-ns",
        "deploy/orders-backend",
        "deploy/billing-backend",
        "18091",
        "8091",
        "18092",
        "8092",
        "sandbox-a",
        "sandbox-b",
        stop.token,
        "Forwarding from",
        "lost connection",
    ]
    for response in responses:
        for entry in response.json():
            assert set(entry) == {"name", "state", "reason"}
            assert entry["state"] in LIVE_STATES + (STATUS_NOT_STARTED,)
            assert entry["reason"] in LIVE_REASONS + (REASON_NOT_STARTED,)
        for value in forbidden:
            assert value not in response.text
    assert responses[-1].json()[1]["state"] == "denied"


def test_up_hands_the_supervisor_live_state_to_the_status_route(tmp_path, monkeypatch, kubectl):
    """Fails if `portdeck up` does not serve each forward's live state at /status."""
    path = tmp_path / "services.toml"
    path.write_text(SERVICES_TOML)
    monkeypatch.setenv("PORTDECK_REGISTRY", str(path))
    monkeypatch.setenv("PORTDECK_PORT", "9123")
    monkeypatch.delenv("PORTDECK_CONTEXT_DENY", raising=False)
    kubectl.respond_live("deploy/orders-backend", ["Forwarding from 127.0.0.1:18091 -> 8091"])
    kubectl.respond_live("deploy/billing-backend", ["Forwarding from 127.0.0.1:18092 -> 8092"])
    recorded = []

    def runner(app, host, port):
        assert kubectl.idle.acquire(timeout=5)
        assert kubectl.idle.acquire(timeout=5)
        client = TestClient(app, base_url="http://127.0.0.1:9123", client=("127.0.0.1", 50000))
        recorded.append(_get(client, _token(client)).json())
        raise KeyboardInterrupt

    monkeypatch.setattr(cli, "_run_server", runner)
    with pytest.raises(SystemExit) as caught:
        cli.main(["up"])
    assert caught.value.code == 0
    assert recorded == [
        [
            {"name": "demo-orders", "state": "running", "reason": REASON_FORWARDING},
            {"name": "sample-billing", "state": "running", "reason": REASON_FORWARDING},
        ]
    ]


def test_serve_reports_every_service_not_started(tmp_path, monkeypatch, kubectl):
    """Fails if `portdeck serve` reports a live state, or starts kubectl."""
    path = tmp_path / "services.toml"
    path.write_text(SERVICES_TOML)
    monkeypatch.setenv("PORTDECK_REGISTRY", str(path))
    monkeypatch.setenv("PORTDECK_PORT", "9123")
    apps = []
    monkeypatch.setattr(cli, "_run_server", lambda app, host, port: apps.append(app))
    with pytest.raises(SystemExit) as caught:
        cli.main(["serve"])
    assert caught.value.code == 0
    client = TestClient(apps[0], base_url="http://127.0.0.1:9123", client=("127.0.0.1", 50000))
    assert _get(client, _token(client)).json() == [
        _not_started("demo-orders"),
        _not_started("sample-billing"),
    ]
    assert kubectl.calls == []


def test_the_design_documents_the_status_route():
    """Fails if docs/DESIGN.md does not name the status route's fields, states and reasons."""
    text = (ROOT / "docs" / "DESIGN.md").read_text()
    start = text.index("The status route, `GET /status`,")
    paragraph = " ".join(text[start : text.index("\n\n", start)].split())
    assert "exactly three fields: `name`, `state` and `reason`" in paragraph
    for state in LIVE_STATES:
        assert f"`{state}`" in paragraph
    for reason in LIVE_REASONS:
        assert f"`{reason}`" in paragraph
    assert f"`{STATUS_NOT_STARTED}`" in paragraph
    assert f"`{REASON_NOT_STARTED}`" in paragraph
    assert "never carries the context, namespace, target, local or remote port" in paragraph
    assert "`failed: context \"<name>\" does not exist`" in paragraph
    assert "`failed: <resource> \"<name>\" not found`" in paragraph
    assert "appears only there and nowhere else" in paragraph
    normalised = " ".join(text.split())
    assert "carries only each service's name, live state and that state's reason" in normalised
    assert (
        "`kubectl` output beyond the parsed name and resource kind in the two missing-context"
        " and not-found wordings above"
    ) in normalised
