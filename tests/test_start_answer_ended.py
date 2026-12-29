"""The row's ended line after an answered start, read as page text and through /status;
kubectl is reached only through the one fake in tests/conftest.py."""

import json
from pathlib import Path

import pytest
from page_harness import with_contexts
from starlette.testclient import TestClient

from portdeck import cli
from portdeck.forward import Stop, start_one
from portdeck.proxy import (
    CONTROL_ENDED,
    CONTROL_FOLLOW,
    CONTROL_RUNNING,
    REQUEST_HEADER,
    TOKEN_HEADER,
    _gate,
    build_app,
)
from portdeck.registry import Service
from portdeck.settings import Settings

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
FIXED_TOKEN = "invented-page-token-" + "0" * 23
SCRIPT_OPEN = '<script id="portdeck-forward-script">\n'
ENDED_LINE = json.dumps(CONTROL_ENDED) + " + entry.reason));"
STARTED = "dataset.started"
START_ANSWER = (202, "forward start requested: demo-orders")
MISSING = 'error: context "invented-ctx-east" does not exist'
FAILED_ENTRY = {
    "name": "demo-orders",
    "state": "failed",
    "reason": 'failed: context "invented-ctx-east" does not exist',
}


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


@pytest.fixture
def runs(tmp_path, monkeypatch):
    """Writes the invented services file and replaces the server runner with one that reads the
    page once and then interrupts, as Ctrl-C would."""
    path = tmp_path / "services.toml"
    path.write_text(SERVICES_TOML)
    monkeypatch.setenv("PORTDECK_REGISTRY", str(path))
    monkeypatch.setenv("PORTDECK_PORT", "9123")
    monkeypatch.delenv("PORTDECK_CONTEXT_DENY", raising=False)
    pages: list[str] = []

    def runner(app, host, port):
        pages.append(_app_client(app).get("/").text)
        raise KeyboardInterrupt

    monkeypatch.setattr(cli, "_run_server", runner)
    return pages


def _run(command: str) -> int:
    with pytest.raises(SystemExit) as caught:
        cli.main([command])
    return caught.value.code


def _control_script(page: str) -> str:
    return page.split(SCRIPT_OPEN, 1)[1].split("</script>", 1)[0]


def _catalog_script(page: str) -> str:
    return page.split('<script id="portdeck-catalog-script">\n', 1)[1].split("</script>", 1)[0]


def _refresh_body(page: str) -> str:
    return (
        _catalog_script(page)
        .split("async function refreshCatalog() {\n", 1)[1]
        .split("setTimeout(refreshCatalog, CATALOG_EVERY_MS);", 1)[0]
    )


def _on_page() -> str:
    app = build_app(SERVICES, ON, live=dict, page_forward=_recorders()[2])
    return _app_client(app).get("/").text


def test_up_control_page_carries_the_ended_branch(runs, monkeypatch):
    """Fails if `up` with the control on serves no ended line, more than one, or one outside the
    status read's button update."""
    monkeypatch.setenv("PORTDECK_PAGE_FORWARD", "1")
    assert _run("up") == 0
    (page,) = runs
    assert page.count(ENDED_LINE) == 1
    body = _refresh_body(page)
    assert ENDED_LINE in body
    assert ENDED_LINE in body.split("control.textContent = action;", 1)[1]
    assert 'answer.dataset.started === "1" && action === "start"' in CONTROL_FOLLOW


def test_the_press_marks_only_an_answered_start():
    """Fails if the press does not clear the marker first or sets it other than after an ok
    start."""
    script = _control_script(_on_page())
    clear = "delete answer.dataset.started;"
    mark = 'answer.dataset.started = "1";'
    assert script.count(clear) == 1 and script.count(mark) == 1
    assert script.index(clear) < script.index("try {")
    assert script.index("if (response.ok) {") < script.index(mark)
    assert script.index('if (action === "start") {') < script.index(mark)


def test_the_branch_adds_no_request():
    """Fails if the ended branch adds a request, a timer or a path to the page."""
    lowered = CONTROL_FOLLOW.lower()
    assert "fetch" not in lowered
    assert "settimeout" not in lowered and "setinterval" not in lowered
    assert "/" not in CONTROL_FOLLOW
    page = _on_page()
    assert _control_script(page).lower().count("fetch(") == 1
    assert _catalog_script(page).count("customFetch(") == 2


def test_every_other_page_carries_none_of_it(runs, monkeypatch):
    """Fails if the ended line or its marker reaches any page served without the control, or the
    `up` page with the control off is not the gated catalog-alone page."""
    monkeypatch.setattr("portdeck.proxy.secrets.token_urlsafe", lambda _: FIXED_TOKEN)
    pages = [
        _app_client(app).get("/").text
        for app in (
            build_app(SERVICES, OFF),
            build_app(SERVICES, ON, live=dict, page_forward=None),
            build_app(SERVICES, OFF, live=dict, page_forward=_recorders()[2]),
        )
    ]
    alone = pages[0]
    monkeypatch.setenv("PORTDECK_PAGE_FORWARD", "0")
    monkeypatch.setenv("PORTDECK_PAGE_ADD_SERVICE", "0")
    monkeypatch.setenv("PORTDECK_PAGE_DISCOVERY", "0")
    monkeypatch.setenv("PORTDECK_REFUSE_NOT_FORWARDED", "0")
    assert _run("up") == 0
    up_page = runs[-1]
    served: list[str] = []
    monkeypatch.setattr(
        cli, "_run_server", lambda app, host, port: served.append(_app_client(app).get("/").text)
    )
    assert _run("serve") == 0
    for page in [*pages, up_page, *served]:
        assert CONTROL_ENDED not in page
        assert STARTED not in page
    assert len(served) == 1
    assert up_page == with_contexts(_gate(alone))


def test_the_start_route_answer_is_unchanged():
    """Fails if the start route's status or one-line answer changed."""
    started, stopped, page_forward = _recorders()
    client = _app_client(build_app(SERVICES, ON, live=dict, page_forward=page_forward))
    response = _post(client, "/forward/demo-orders/start", _token(client))
    assert (response.status_code, response.text) == START_ANSWER
    assert started == [SERVICES[0]] and stopped == []


def test_a_missing_context_start_ends_failed_with_its_reason(kubectl):
    """Fails if a start for a missing context does not end failed with its fixed reason on
    /status after each press, or reaches kubectl other than once per press with --context."""
    stop = Stop()
    app = build_app(
        SERVICES,
        ON,
        live=stop.live,
        page_forward=(lambda s: start_one(s, (), stop=stop), lambda s: stop.stop_one(s.name)),
    )
    kubectl.respond("svc/demo-orders", *[([MISSING], 1)] * 2)
    client = _app_client(app)
    token = _token(client)
    for _ in range(2):
        response = _post(client, "/forward/demo-orders/start", token)
        assert (response.status_code, response.text) == START_ANSWER
        report = client.get("/status", headers={TOKEN_HEADER: token, REQUEST_HEADER: "1"}).json()
        (entry,) = [e for e in report if e["name"] == "demo-orders"]
        assert entry == FAILED_ENTRY
    assert "failed" not in CONTROL_RUNNING
    assert len(kubectl.calls) == 2
    for argv in kubectl.calls:
        assert argv[argv.index("--context") + 1] == "invented-ctx-east"
