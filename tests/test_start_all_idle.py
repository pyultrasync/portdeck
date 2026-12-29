"""POST /forward/start-all and its page button: one start per idle, allowed service and one
answer per service. Starts are recorders; kubectl is reached only through the one fake in
tests/conftest.py."""

from pathlib import Path

from starlette.testclient import TestClient

from portdeck.forward import LiveState
from portdeck.proxy import (
    FILTER_ELEMENT,
    FORWARD_START_NOOP,
    REQUEST_HEADER,
    START_ALL_ELEMENT,
    START_ALL_HOOK,
    START_ALL_OUTCOMES,
    START_ALL_PATH,
    START_ALL_REFUSED,
    START_ALL_SKIPPED,
    START_ALL_STARTED,
    TOKEN_HEADER,
    TOOLBAR_CLOSE,
    build_app,
)
from portdeck.registry import Service
from portdeck.settings import Settings

NAMES = (
    "idle-a",
    "stopped-b",
    "failed-c",
    "starting-d",
    "running-e",
    "retrying-f",
    "denied-g",
)
STATES = {
    "stopped-b": "stopped",
    "failed-c": "failed",
    "starting-d": "starting",
    "running-e": "running",
    "retrying-f": "retrying",
}
IDLE = ("idle-a", "stopped-b", "failed-c")
LIVE = ("starting-d", "running-e", "retrying-f")
SERVICES = tuple(
    Service(
        name=name,
        context="invented-ctx-west" if name == "denied-g" else "invented-ctx-east",
        namespace="demo",
        target=f"svc/{name}",
        remote_port=8080,
        local_port=18300 + i,
        openapi_path="/openapi.json",
        environment="dev",
        read_only=False,
    )
    for i, name in enumerate(NAMES)
)
ON = Settings(
    port=9123,
    registry_path=Path("/nonexistent"),
    page_forward=True,
    context_deny=("invented-ctx-w*",),
)
OFF = Settings(port=9123, registry_path=Path("/nonexistent"), page_forward=False)


def _app(settings: Settings = ON):
    started: list[Service] = []
    stopped: list[Service] = []
    snapshot = {name: LiveState(state, "invented reason") for name, state in STATES.items()}
    app = build_app(
        SERVICES,
        settings,
        live=lambda: snapshot,
        page_forward=(started.append, stopped.append),
    )
    return app, started, stopped


def _client(app) -> TestClient:
    return TestClient(app, base_url="http://127.0.0.1:9123", client=("127.0.0.1", 50000))


def _token(client: TestClient) -> str:
    page = client.get("/").text
    return page.split('name="portdeck-token" content="', 1)[1].split('"', 1)[0]


def _post(client: TestClient, path: str):
    return client.post(path, headers={TOKEN_HEADER: _token(client), REQUEST_HEADER: "1"})


def _by_name(response) -> dict:
    return {entry["name"]: entry for entry in response.json()}


def test_start_all_starts_each_idle_service_once(kubectl):
    app, started, stopped = _app()
    response = _post(_client(app), START_ALL_PATH)
    assert response.status_code == 200
    assert [s.name for s in started] == list(IDLE)
    assert stopped == []
    entries = _by_name(response)
    for name in IDLE:
        assert entries[name]["outcome"] == START_ALL_STARTED
        assert entries[name]["answer"] == f"forward start requested: {name}"
    assert kubectl.calls == []


def test_start_all_skips_live_forwards(kubectl):
    app, started, _ = _app()
    entries = _by_name(_post(_client(app), START_ALL_PATH))
    for name in LIVE:
        assert name not in [s.name for s in started]
        assert entries[name]["outcome"] == START_ALL_SKIPPED
        assert entries[name]["answer"] == FORWARD_START_NOOP.format(name=name, state=STATES[name])
    assert kubectl.calls == []


def test_start_all_refuses_denied_context_without_a_start(kubectl):
    app, started, _ = _app()
    client = _client(app)
    entries = _by_name(_post(client, START_ALL_PATH))
    assert "denied-g" not in [s.name for s in started]
    assert entries["denied-g"]["outcome"] == START_ALL_REFUSED
    single = _post(client, "/forward/denied-g/start")
    assert single.status_code == 403
    assert entries["denied-g"]["answer"] == single.text.split("\n")[0]
    assert "denied-g" not in [s.name for s in started]
    assert kubectl.calls == []


def test_start_all_answers_every_service_in_order(kubectl):
    app, _, _ = _app()
    response = _post(_client(app), START_ALL_PATH)
    body = response.json()
    assert [entry["name"] for entry in body] == list(NAMES)
    for entry in body:
        assert set(entry) == {"name", "outcome", "answer"}
        assert entry["outcome"] in START_ALL_OUTCOMES
    assert response.headers["cache-control"] == "no-store"
    assert kubectl.calls == []


def test_start_all_refuses_without_token(kubectl):
    app, started, stopped = _app()
    response = _client(app).post(START_ALL_PATH, headers={REQUEST_HEADER: "1"})
    assert response.status_code == 403
    assert started == [] and stopped == []
    assert kubectl.calls == []


def test_start_all_route_absent_without_controls(kubectl):
    app, started, _ = _app(OFF)
    assert START_ALL_PATH not in [route.path for route in app.routes]
    assert START_ALL_HOOK not in _client(app).get("/").text
    assert started == []
    assert kubectl.calls == []


def test_page_with_controls_shows_one_start_all_button(kubectl):
    app, started, _ = _app()
    page = _client(app).get("/").text
    assert page.count(START_ALL_ELEMENT) == 1
    catalog = page.split('<section id="portdeck-catalog">', 1)[1].split("</section>", 1)[0]
    assert FILTER_ELEMENT + START_ALL_ELEMENT + TOOLBAR_CLOSE + '<table' in catalog
    assert page.count('<script id="portdeck-start-all-script">\n') == 1
    assert started == []
    assert kubectl.calls == []


def test_start_all_spawns_nothing(kubectl):
    app, started, stopped = _app()
    assert _post(_client(app), START_ALL_PATH).status_code == 200
    assert len(started) == len(IDLE) and stopped == []
    assert kubectl.calls == []
