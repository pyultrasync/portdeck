"""The listed-service forward and its probe route, in-process only; kubectl is reached only
through the one fake in tests/conftest.py."""

import dataclasses
import inspect
import json
from pathlib import Path

import httpx
import pytest
from starlette.testclient import TestClient

from portdeck import cli, proxy
from portdeck.forward import (
    LISTED_REASONS,
    LISTED_START_WAIT,
    REASON_BAD_NAMESPACE,
    REASON_BAD_SERVICE,
    REASON_LISTED_FAILED,
    REASON_LISTED_FORBIDDEN,
    REASON_LISTED_TIMEOUT,
    REASON_LOGIN_EXPIRED,
    REASON_NO_CONTEXT,
    REASON_UNREACHABLE,
    ListedForward,
    list_service_names,
    listed_forward,
    service_argv,
)
from portdeck.proxy import (
    DISCOVERY_BAD_NAMESPACE,
    DISCOVERY_DENIED,
    DISCOVERY_NOT_ALLOWED,
    LISTED_BAD_SERVICE,
    LISTED_PROBE_PATH,
    PROBE_PATHS,
    build_app,
)
from portdeck.settings import Settings

ROOT = Path(__file__).resolve().parent.parent

CONTEXT = "invented-ctx-east"
DENIED = "invented-ctx-west"
CONTEXTS = (CONTEXT, DENIED)
NAMESPACE = "demo"
NAME = "demo-orders"
TARGET = f"service/{NAME}"
SERVICE_DOC = {"kind": "Service", "spec": {"ports": [{"port": 8080}]}}
FORWARDING = "Forwarding from 127.0.0.1:43123 -> 8080"
SPEC = {"openapi": "3.1.0", "info": {"title": "demo-orders", "version": "1"}, "paths": {}}
FORBIDDEN_SAMPLE = 'Error from server (Forbidden): services is forbidden: User "admin" cannot list resource "services" in API group "" in the namespace "kube-system"'
LOGIN_SAMPLE = "error: You must be logged in to the server (Unauthorized)"
REFUSED = (
    "The connection to the server 127.0.0.1:6443 was refused - "
    "did you specify the right host or port?"
)
PLUGIN_EXIT = (
    "Unable to connect to the server: getting credentials: "
    "exec: executable example-login failed with exit code 1"
)
UNRECOGNISED = "invented-unrecognised-kubectl-line-5c1e"
BAD_FORWARDING = "Forwarding from 127.0.0.1:abc -> 8080"
SETTINGS = Settings(
    port=9123,
    registry_path=Path("/nonexistent"),
    discovery_contexts=CONTEXTS,
    page_discovery=True,
    context_deny=(DENIED,),
)
# (live, sample, reason): one forward-step outcome each
FORWARD_OUTCOMES = [
    (False, LOGIN_SAMPLE, REASON_LOGIN_EXPIRED),
    (False, PLUGIN_EXIT, REASON_LOGIN_EXPIRED),
    (False, REFUSED, REASON_UNREACHABLE),
    (False, UNRECOGNISED, REASON_LISTED_FAILED),
    (True, BAD_FORWARDING, REASON_LISTED_FAILED),
]


def _declares(kubectl, document=SERVICE_DOC) -> None:
    kubectl.respond(NAME, ([json.dumps(document)], 0))


def _forwards(kubectl, live: bool = True, sample: str = FORWARDING) -> None:
    if live:
        kubectl.respond_live(TARGET, [sample])
    else:
        kubectl.respond(TARGET, ([sample], 1))


def _open(context=CONTEXT, namespace=NAMESPACE, name=NAME, **kwargs):
    with listed_forward(context, namespace, name, **kwargs) as opened:
        return opened


def _setup(handler=None, settings: Settings = SETTINGS, **changes):
    calls = []

    async def record(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(404) if handler is None else handler(request)

    options = {
        "transport": httpx.MockTransport(record),
        "list_services": list_service_names,
        "spec_probe": True,
        "listed_forward": listed_forward,
        **changes,
    }
    app = build_app((), settings, **options)
    client = TestClient(app, base_url="http://127.0.0.1:9123", client=("127.0.0.1", 50000))
    return client, calls


def _token(client: TestClient) -> str:
    page = client.get("/").text
    return page.split('name="portdeck-token" content="', 1)[1].split('"', 1)[0]


def _post(client: TestClient, context=CONTEXT, namespace=NAMESPACE, service=NAME, **headers):
    sent = {"x-portdeck-token": _token(client), "x-portdeck-request": "1", **headers}
    sent = {k: v for k, v in sent.items() if v is not None}
    return client.post(
        LISTED_PROBE_PATH,
        params={"context": context, "namespace": namespace, "service": service},
        headers=sent,
    )


def _json(document) -> httpx.Response:
    return httpx.Response(
        200, headers={"content-type": "application/json"}, content=json.dumps(document).encode()
    )


def test_no_parameter_carries_a_port():
    """Fails if listed_forward takes any parameter beyond the names and the timer."""
    assert list(inspect.signature(listed_forward).parameters) == [
        "context",
        "namespace",
        "name",
        "timer",
    ]


def test_a_forward_yields_the_declared_and_chosen_ports_and_ends(kubectl):
    """Fails if the forward does not read the declared port, let kubectl choose the local one,
    or end kubectl after the block."""
    _declares(kubectl)
    _forwards(kubectl)
    assert _open() == ListedForward(8080, 43123)
    assert kubectl.calls[0] == service_argv(CONTEXT, NAMESPACE, NAME)
    assert kubectl.calls[1] == [
        "kubectl",
        "--context",
        CONTEXT,
        "--namespace",
        NAMESPACE,
        "port-forward",
        "--address",
        "127.0.0.1",
        TARGET,
        ":8080",
    ]
    assert kubectl.processes[1].signals == ["terminate"]


@pytest.mark.parametrize(("live", "sample", "reason"), FORWARD_OUTCOMES)
def test_each_forward_failure_is_one_fixed_reason(kubectl, live, sample, reason):
    """Fails if a forward that does not report a port gives anything but its fixed reason."""
    _declares(kubectl)
    _forwards(kubectl, live, sample)
    opened = _open()
    assert opened == reason
    assert opened in LISTED_REASONS
    assert sample not in LISTED_REASONS


@pytest.mark.parametrize(
    ("document", "lines", "reason"),
    [
        (None, [FORBIDDEN_SAMPLE], REASON_LISTED_FORBIDDEN),
        ({"kind": "Service", "spec": {"ports": []}}, None, REASON_LISTED_FAILED),
        ({"kind": "Service", "spec": {"ports": [{"port": "80"}]}}, None, REASON_LISTED_FAILED),
        ({"kind": "Pod", "spec": {"ports": [{"port": 8080}]}}, None, REASON_LISTED_FAILED),
    ],
)
def test_a_failed_service_read_starts_no_forward(kubectl, document, lines, reason):
    """Fails if a forbidden or malformed service read does not stop before the forward."""
    if document is None:
        kubectl.respond(NAME, (lines, 1))
    else:
        _declares(kubectl, document)
    assert _open() == reason
    assert len(kubectl.calls) == 1


@pytest.mark.parametrize(
    ("context", "namespace", "name", "reason"),
    [
        ("  ", NAMESPACE, NAME, REASON_NO_CONTEXT),
        (CONTEXT, "Bad_NS", NAME, REASON_BAD_NAMESPACE),
        (CONTEXT, NAMESPACE, "Bad_Name", REASON_BAD_SERVICE),
    ],
)
def test_a_refused_input_starts_no_kubectl(kubectl, context, namespace, name, reason):
    """Fails if a blank context or a malformed namespace or name reaches kubectl."""
    assert _open(context, namespace, name) == reason
    assert kubectl.calls == []


def test_a_raise_inside_the_block_still_ends_the_forward(kubectl):
    """Fails if an exception inside the block leaves kubectl running."""
    _declares(kubectl)
    _forwards(kubectl)
    with pytest.raises(RuntimeError), listed_forward(CONTEXT, NAMESPACE, NAME) as opened:
        assert opened == ListedForward(8080, 43123)
        raise RuntimeError("invented")
    assert kubectl.processes[1].signals == ["terminate"]


def test_a_forward_never_reported_is_ended_at_the_deadline(kubectl):
    """Fails if the start-up wait is not bounded by LISTED_START_WAIT through the timer."""
    armed = []

    class Timer:
        def __init__(self, seconds, action):
            armed.append(seconds)
            self._action = action

        def start(self):
            self._action()

        def cancel(self):
            pass

    _declares(kubectl)
    _forwards(kubectl, True, "invented: waiting for the pod")
    opened = _open(timer=Timer)
    assert opened == REASON_LISTED_TIMEOUT
    assert "did not become ready in time" in opened
    assert "kubectl could not forward" not in opened
    assert opened in LISTED_REASONS
    assert armed == [LISTED_START_WAIT]
    process = kubectl.processes[1]
    assert process.signals == ["terminate"]
    assert process.poll() is not None


def test_kubectl_missing_is_the_failed_reason(kubectl):
    """Fails if a forward that cannot be started is not the fixed failed reason."""
    _declares(kubectl)
    kubectl.respond(TARGET, FileNotFoundError())
    assert _open() == REASON_LISTED_FAILED


def test_a_forward_that_really_fails_keeps_the_kubectl_wording(kubectl):
    """Fails if a kubectl that exits before the deadline is reported as a timeout."""
    armed = []

    class Timer:
        def __init__(self, seconds, action):
            armed.append(seconds)

        def start(self):
            pass

        def cancel(self):
            pass

    _declares(kubectl)
    _forwards(kubectl, False, UNRECOGNISED)
    opened = _open(timer=Timer)
    assert opened == "kubectl could not forward the service"
    assert opened == REASON_LISTED_FAILED
    assert armed == [LISTED_START_WAIT]


def test_the_route_answers_the_timeout_reason(kubectl):
    """Fails if the probe route does not answer the timeout reason when the deadline fires."""

    class Timer:
        def __init__(self, seconds, action):
            self._action = action

        def start(self):
            self._action()

        def cancel(self):
            pass

    _declares(kubectl)
    _forwards(kubectl, True, "invented: waiting for the pod")
    client, calls = _setup(listed_forward=lambda c, n, s: listed_forward(c, n, s, timer=Timer))
    assert _post(client).json() == {"state": "forward-failed", "reason": REASON_LISTED_TIMEOUT}
    assert calls == []
    assert kubectl.processes[1].signals == ["terminate"]


@pytest.mark.parametrize(
    ("context", "namespace", "service", "status", "message"),
    [
        ("invented-ctx-other", NAMESPACE, NAME, 403, DISCOVERY_NOT_ALLOWED),
        (DENIED, NAMESPACE, NAME, 403, DISCOVERY_DENIED),
        (CONTEXT, "Bad_NS", NAME, 422, DISCOVERY_BAD_NAMESPACE),
        (CONTEXT, NAMESPACE, "Bad_Name", 422, LISTED_BAD_SERVICE),
    ],
)
def test_the_route_refuses_before_any_kubectl(kubectl, context, namespace, service, status,
                                              message):
    """Fails if the route lets a refused context, namespace or name reach kubectl."""
    client, calls = _setup()
    response = _post(client, context, namespace, service)
    assert response.status_code == status
    assert response.text == message
    assert kubectl.calls == []
    assert calls == []


def test_the_route_runs_the_request_checks(kubectl):
    """Fails if a post without the custom header is not refused before kubectl."""
    client, _ = _setup()
    response = _post(client, **{"x-portdeck-request": None})
    assert response.status_code == 403
    assert kubectl.calls == []


def test_the_route_finds_the_document_over_the_forward(kubectl):
    """Fails if a found answer lacks its path and declared port, or asks another port."""
    _declares(kubectl)
    _forwards(kubectl)
    client, calls = _setup(
        lambda r: _json(SPEC) if r.url.path == PROBE_PATHS[0] else httpx.Response(404)
    )
    body = _post(client).json()
    assert body["state"] == "found"
    assert body["path"] == PROBE_PATHS[0]
    assert body["port"] == 8080
    assert calls and all(f"{r.url.host}:{r.url.port}" == "127.0.0.1:43123" for r in calls)
    assert kubectl.processes[1].signals == ["terminate"]


@pytest.mark.parametrize(("live", "sample", "reason"), FORWARD_OUTCOMES)
def test_the_route_answers_forward_failed_with_a_fixed_reason(kubectl, live, sample, reason):
    """Fails if a forward that cannot start leaks kubectl text or makes an upstream request."""
    _declares(kubectl)
    _forwards(kubectl, live, sample)
    client, calls = _setup()
    response = _post(client)
    assert response.status_code == 200
    assert response.json() == {"state": "forward-failed", "reason": reason}
    assert sample not in response.text
    assert calls == []


@pytest.mark.parametrize(
    ("handler", "expected"),
    [
        (
            lambda r: (_ for _ in ()).throw(httpx.ConnectError("invented")),
            {"state": "refused"},
        ),
        (lambda r: httpx.Response(404), {"state": "no-document", "port": 8080}),
    ],
)
def test_the_forward_ends_however_the_probe_ends(kubectl, handler, expected):
    """Fails if the forward stays up after a refused or empty probe."""
    _declares(kubectl)
    _forwards(kubectl)
    client, _ = _setup(handler)
    assert _post(client).json() == expected
    assert kubectl.processes[1].signals == ["terminate"]


@pytest.mark.parametrize(
    ("error", "state"),
    [
        (httpx.ReadTimeout, "timed-out"),
        (httpx.RemoteProtocolError, "not-http"),
        (httpx.ConnectError, "refused"),
        (httpx.ConnectTimeout, "refused"),
    ],
)
def test_a_listed_probe_failure_has_its_own_state(kubectl, error, state):
    """Fails if a listed probe's read timeout, non-HTTP answer or connect failure is mislabelled."""
    _declares(kubectl)
    _forwards(kubectl)

    def handler(request):
        raise error("invented failure", request=request)

    client, _ = _setup(handler)
    assert _post(client).json() == {"state": state}
    assert kubectl.processes[1].signals == ["terminate"]


def test_a_no_document_answer_carries_the_declared_port(kubectl):
    """Fails if a no-document answer does not carry the service's declared port."""
    _declares(kubectl)
    _forwards(kubectl)
    client, _ = _setup(lambda r: httpx.Response(404))
    assert _post(client).json() == {"state": "no-document", "port": 8080}


def test_a_web_page_answer_carries_the_declared_port(kubectl):
    """Fails if a web-page answer does not carry the service's declared port."""
    _declares(kubectl)
    _forwards(kubectl)
    client, _ = _setup(
        lambda r: httpx.Response(
            200,
            headers={"content-type": "text/html; charset=utf-8"},
            content=b"<html></html>",
        )
    )
    assert _post(client).json() == {"state": "web-page", "port": 8080}


def test_a_found_answer_carries_the_declared_port(kubectl):
    """Fails if a found answer does not carry the service's declared port."""
    _declares(kubectl)
    _forwards(kubectl)
    client, _ = _setup(
        lambda r: _json(SPEC) if r.url.path == PROBE_PATHS[0] else httpx.Response(404)
    )
    body = _post(client).json()
    assert body["state"] == "found" and body["port"] == 8080


@pytest.mark.parametrize(
    ("error", "state"),
    [
        (httpx.ConnectError, "refused"),
        (httpx.ConnectTimeout, "refused"),
        (httpx.ReadTimeout, "timed-out"),
        (httpx.RemoteProtocolError, "not-http"),
    ],
)
def test_an_unreached_answer_carries_no_port(kubectl, error, state):
    """Fails if a refused, timed-out or not-http answer carries a port."""
    _declares(kubectl)
    _forwards(kubectl)

    def handler(request):
        raise error("invented failure", request=request)

    client, _ = _setup(handler)
    body = _post(client).json()
    assert body == {"state": state} and "port" not in body


def test_the_route_reuses_the_one_probe(kubectl, monkeypatch):
    """Fails if the route does not run the shared probe against the forward's local port."""
    seen = []

    async def recorder(name, port, transport):
        seen.append((name, port, transport))
        return {"state": "no-document"}

    monkeypatch.setattr(proxy, "_probe", recorder)
    _declares(kubectl)
    _forwards(kubectl)
    transport = httpx.MockTransport(lambda r: httpx.Response(404))
    client, _ = _setup(transport=transport)
    _post(client)
    assert seen == [(NAME, 43123, transport)]


@pytest.mark.parametrize(
    ("settings", "changes"),
    [
        (dataclasses.replace(SETTINGS, page_discovery=False), {}),
        (dataclasses.replace(SETTINGS, discovery_contexts=()), {}),
        (SETTINGS, {"spec_probe": False}),
        (SETTINGS, {"listed_forward": None}),
    ],
)
def test_the_route_is_served_only_with_every_half_on(settings, changes):
    """Fails if the route is served while any setting or callable is missing."""
    client, _ = _setup(settings=settings, **changes)
    assert LISTED_PROBE_PATH not in [r.path for r in client.app.routes]


@pytest.fixture
def runs(tmp_path, monkeypatch):
    """Points the commands at an invented services file and records the server runner."""
    monkeypatch.setenv("PORTDECK_REGISTRY", str(tmp_path / "services.toml"))
    monkeypatch.setenv("PORTDECK_PORT", "9123")
    for name in (
        "PORTDECK_CONTEXT_DENY",
        "PORTDECK_PAGE_FORWARD",
        "PORTDECK_PAGE_ADD_SERVICE",
        "PORTDECK_DISCOVERY_CONTEXTS",
        "PORTDECK_UP_DEFER_FORWARD",
        "PORTDECK_PAGE_DISCOVERY",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("PORTDECK_PAGE_DISCOVERY", "1")
    recorded = []
    monkeypatch.setattr(cli, "_run_server", lambda app, host, port: recorded.append(app))
    return recorded


def _run(command: str) -> int:
    with pytest.raises(SystemExit) as caught:
        cli.main([command])
    return caught.value.code


def test_up_serves_the_route_and_serve_never_does(runs, kubectl, monkeypatch):
    """Fails if `up` does not serve the route with both settings on, or `serve` serves it."""
    monkeypatch.setenv("PORTDECK_DISCOVERY_CONTEXTS", CONTEXT)
    assert _run("up") == 0
    assert _run("serve") == 0
    up, serve = runs
    assert LISTED_PROBE_PATH in [r.path for r in up.routes]
    assert LISTED_PROBE_PATH not in [r.path for r in serve.routes]
    assert kubectl.calls == []


def test_up_without_discovery_contexts_refuses_every_context(runs, kubectl):
    """Fails if `up` probes a listed service while PORTDECK_DISCOVERY_CONTEXTS is unset."""
    assert _run("up") == 0
    (up,) = runs
    client = TestClient(up, base_url="http://127.0.0.1:9123", client=("127.0.0.1", 50000))
    answer = _post(client)
    assert (answer.status_code, answer.text) == (403, DISCOVERY_NOT_ALLOWED)
    assert kubectl.calls == []


def test_the_design_describes_the_route():
    """Fails if DESIGN.md does not describe the listed-service probe and its settings."""
    design = " ".join((ROOT / "docs" / "DESIGN.md").read_text().split())
    assert "one listed service by context, namespace and service name" in design
    assert (
        "Built: with `PORTDECK_PAGE_DISCOVERY` on and `PORTDECK_DISCOVERY_CONTEXTS` naming one or"
        " more contexts, `portdeck up` serves `POST /discovery/probe" in design
    )


def test_the_design_names_which_answers_carry_the_port():
    """Fails if DESIGN.md does not say which listed-probe answers carry the declared port."""
    design = " ".join((ROOT / "docs" / "DESIGN.md").read_text().split())
    assert (
        "A `found`, `no-document` or `web-page` answer, each meaning the service answered,"
        " also carries `port`, the service's declared port; `refused`, `timed-out` and"
        " `not-http` answers carry no `port`."
    ) in design
