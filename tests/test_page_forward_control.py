"""The page's per-row forward control, read as text; kubectl is reached only through the one fake
in tests/conftest.py."""

import json
import time
from pathlib import Path

import pytest
from page_harness import with_contexts
from starlette.testclient import TestClient

from portdeck import cli
from portdeck.forward import LIVE_STATES, LiveState
from portdeck.proxy import (
    ANSWER_LIVE_MARKUP,
    CONTROL_FOLLOW,
    CONTROL_FOLLOW_AT,
    CONTROL_HEAD,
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
ON_PASS = Settings(
    port=9123,
    registry_path=Path("/nonexistent"),
    page_forward=True,
    refuse_not_forwarded=False,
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
FIXED_TOKEN = "invented-page-token-" + "0" * 23
SCRIPT_OPEN = '<script id="portdeck-forward-script">\n'
ANSWER_SPAN = f'<span class="portdeck-forward-answer"{ANSWER_LIVE_MARKUP}></span>'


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


def _rows(page: str) -> list[str]:
    body = page.split("<tbody>", 1)[1].split("</tbody>", 1)[0]
    return [line for line in body.split("\n") if line]


def _actions(page: str) -> dict[str, str]:
    actions = {}
    for row in _rows(page):
        assert row.count("<button") == 1
        service = row.split('data-service="', 1)[1].split('"', 1)[0]
        actions[service] = row.split('data-action="', 1)[1].split('"', 1)[0]
    return actions


def _control_script(page: str) -> str:
    return page.split(SCRIPT_OPEN, 1)[1].split("</script>", 1)[0]


def _catalog_script(page: str) -> str:
    return page.split('<script id="portdeck-catalog-script">\n', 1)[1].split("</script>", 1)[0]


def _catalog_alone(monkeypatch) -> bytes:
    monkeypatch.setattr("portdeck.proxy.secrets.token_urlsafe", lambda _: FIXED_TOKEN)
    return _app_client(build_app(SERVICES, OFF)).get("/").content


def _on_app(live=None, page_forward=None):
    if page_forward is None:
        page_forward = _recorders()[2]
    return build_app(SERVICES, ON, live=live, page_forward=page_forward)


@pytest.mark.parametrize("state", [*LIVE_STATES, None])
def test_each_row_shows_stop_exactly_while_its_forward_is_live(kubectl, state):
    """Fails if a row's button is not stop exactly for CONTROL_RUNNING, or GET / starts anything."""
    assert set(CONTROL_RUNNING) <= set(LIVE_STATES)
    snapshot = {} if state is None else {"demo-orders": LiveState(state, "r")}
    started, stopped, page_forward = _recorders()
    client = _app_client(_on_app(live=lambda: snapshot, page_forward=page_forward))
    actions = _actions(client.get("/").text)
    assert actions["demo-orders"] == ("stop" if state in CONTROL_RUNNING else "start")
    assert actions["sample-billing"] == "start"
    assert started == [] and stopped == []
    assert kubectl.calls == []


def test_up_page_buttons_follow_the_live_state(runs, kubectl, monkeypatch):
    """Fails if `up` with the setting on serves buttons that do not follow the forwards' state."""
    monkeypatch.setenv("PORTDECK_PAGE_FORWARD", "1")
    kubectl.respond_live("svc/demo-orders", [FORWARDING])

    def runner(app, host, port):
        assert kubectl.idle.acquire(timeout=5)
        client = _app_client(app)
        token = _token(client)
        states = {}
        for _ in range(500):
            report = client.get("/status", headers={TOKEN_HEADER: token}).json()
            states = {entry["name"]: entry["state"] for entry in report}
            if states.get("sample-billing") == "needs-login":
                break
            time.sleep(0.01)
        assert states == {"demo-orders": "running", "sample-billing": "needs-login"}
        assert _actions(client.get("/").text) == {"demo-orders": "stop", "sample-billing": "start"}
        assert _post(client, "/forward/demo-orders/stop", token).status_code == 200
        assert _actions(client.get("/").text)["demo-orders"] == "start"
        raise KeyboardInterrupt

    monkeypatch.setattr(cli, "_run_server", runner)
    assert _run("up") == 0


@pytest.mark.parametrize("value", ["1", None])
def test_serve_page_is_the_catalog_page(runs, monkeypatch, value):
    """Fails if `serve` serves a page other than the catalog-alone page, whatever the setting."""
    if value is None:
        monkeypatch.delenv("PORTDECK_PAGE_FORWARD", raising=False)
    else:
        monkeypatch.setenv("PORTDECK_PAGE_FORWARD", value)
    alone = _catalog_alone(monkeypatch)
    assert _run("serve") == 0
    page = _app_client(runs[0]).get("/").content
    assert page == alone
    assert b"data-service=" not in page and b"/forward/" not in page


def test_up_with_the_setting_off_serves_the_catalog_page(runs, monkeypatch):
    """Fails if `up` with the setting off serves a page other than the catalog-alone page."""
    monkeypatch.setenv("PORTDECK_REFUSE_NOT_FORWARDED", "0")
    monkeypatch.setenv("PORTDECK_PAGE_FORWARD", "0")
    monkeypatch.setenv("PORTDECK_PAGE_ADD_SERVICE", "0")
    monkeypatch.setenv("PORTDECK_PAGE_DISCOVERY", "0")
    alone = _catalog_alone(monkeypatch)
    pages = []

    def runner(app, host, port):
        pages.append(_app_client(app).get("/").content)
        raise KeyboardInterrupt

    monkeypatch.setattr(cli, "_run_server", runner)
    assert _run("up") == 0
    assert pages == [with_contexts(_gate(alone.decode())).encode()]
    assert b"data-service=" not in pages[0]


def test_the_control_posts_only_through_custom_fetch_to_a_relative_route():
    """Fails if the control sends other than through customFetch to a served relative route."""
    app = _on_app(live=dict)
    page = _app_client(app).get("/").text
    script = _control_script(page)
    assert script.lower().count("fetch(") == 1 and script.count("customFetch(") == 1
    assert '"/forward/" + encodeURIComponent(button.dataset.service) + "/" + action' in script
    assert '{ method: "POST" }' in script
    for text in [script, *_rows(page)]:
        assert "http" not in text and "//" not in text and "<form" not in text
    paths = [route.path for route in app.routes]
    for service, action in _actions(page).items():
        assert action in {"start", "stop"}
        assert f"/forward/{{service}}/{action}" in paths
        assert service in {s.name for s in SERVICES}
    assert page.count("https://") == 0


def test_a_press_answers_in_its_row_through_the_tokened_fetch():
    """Fails if the control's request lacks the token headers or its answer has nowhere to show."""
    started, stopped, page_forward = _recorders()
    client = _app_client(_on_app(live=dict, page_forward=page_forward))
    page = client.get("/").text
    assert f'request.headers.set("{TOKEN_HEADER}", token);' in page
    assert f'request.headers.set("{REQUEST_HEADER}", "1");' in page
    for row in _rows(page):
        assert row.count(ANSWER_SPAN) == 1
        assert f"</button> {ANSWER_SPAN}" in row
    script = _control_script(page)
    assert 'answer.replaceChildren(wordsSpan((await response.text()).split("\\n")[0]))' in script
    token = page.split('name="portdeck-token" content="', 1)[1].split('"', 1)[0]
    response = client.post(
        "/forward/demo-orders/start", headers={TOKEN_HEADER: token, REQUEST_HEADER: "1"}
    )
    assert (response.status_code, response.text) == (202, "forward start requested: demo-orders")
    assert started == [SERVICES[0]] and stopped == []


def test_the_control_column_heads_only_the_on_page():
    """Fails if the control header is missing from the on page or present on the off page."""
    on_page = _app_client(_on_app(live=dict)).get("/").text
    off_page = _app_client(build_app(SERVICES, OFF)).get("/").text
    assert on_page.count(CONTROL_HEAD) == 1
    assert '<th scope="col">action</th>' not in off_page


def test_the_control_escapes_the_service_name():
    """Fails if a service name reaches the button's data-service attribute unescaped."""
    name = 'demo-"<x>&'
    odd = Service(
        name=name,
        context="invented-ctx-east",
        namespace="demo",
        target="svc/demo-odd",
        remote_port=8080,
        local_port=18082,
        openapi_path="/openapi.json",
        environment="dev",
        read_only=False,
    )
    app = build_app((odd,), ON, live=dict, page_forward=_recorders()[2])
    (row,) = _rows(_app_client(app).get("/").text)
    assert 'data-service="demo-&quot;&lt;x&gt;&amp;"' in row
    assert name not in row


def test_each_status_read_sets_the_row_button_from_its_state():
    """Fails if the button update is missing from, or outside, the catalog's status read."""
    page = _app_client(_on_app(live=dict)).get("/").text
    body = (
        _catalog_script(page)
        .split("async function refreshCatalog() {\n", 1)[1]
        .split("setTimeout(refreshCatalog, CATALOG_EVERY_MS);", 1)[0]
    )
    before = body.split(CONTROL_FOLLOW, 1)[0]
    assert page.count(CONTROL_FOLLOW) == 1 and CONTROL_FOLLOW in body
    assert "const entry = report.get(c.slug);\n" in before and "if (response.ok) {" in before
    assert CONTROL_FOLLOW_AT + CONTROL_FOLLOW in body
    assert "control.dataset.action = action;" in CONTROL_FOLLOW
    assert "control.textContent = action;" in CONTROL_FOLLOW
    assert CONTROL_FOLLOW not in page.split("async function refreshCatalog() {", 1)[0]
    assert CONTROL_FOLLOW not in _control_script(page)


def test_the_status_read_picks_stop_exactly_for_control_running():
    """Fails if the status read picks stop on any list but CONTROL_RUNNING or skips no press."""
    running = json.dumps(list(CONTROL_RUNNING))
    assert running + '.includes(entry.state) ? "stop" : "start"' in CONTROL_FOLLOW
    assert "!control.disabled" in CONTROL_FOLLOW


def test_the_button_update_makes_no_new_request(monkeypatch):
    """Fails if the button update adds a request, a timer or any other script change."""
    monkeypatch.setattr("portdeck.proxy.secrets.token_urlsafe", lambda _: FIXED_TOKEN)
    on_app = build_app(SERVICES, ON_PASS, live=dict, page_forward=_recorders()[2])
    on = _catalog_script(_app_client(on_app).get("/").text)
    off = _catalog_script(_app_client(build_app(SERVICES, OFF)).get("/").text)
    assert on == _gate(off).replace(CONTROL_FOLLOW_AT, CONTROL_FOLLOW_AT + CONTROL_FOLLOW, 1)
    assert off.count(CONTROL_FOLLOW_AT) == 1
    lowered = CONTROL_FOLLOW.lower()
    assert "fetch" not in lowered and "settimeout" not in lowered
    assert "setinterval" not in lowered and "/" not in CONTROL_FOLLOW
    assert on.count("customFetch(") == _gate(off).count("customFetch(") == 2


def test_the_off_page_carries_none_of_the_button_update():
    """Fails if any of the button update reaches a page served without the forward control."""
    apps = (
        build_app(SERVICES, OFF),
        build_app(SERVICES, ON, live=dict, page_forward=None),
        build_app(SERVICES, OFF, live=dict, page_forward=_recorders()[2]),
    )
    for app in apps:
        page = _app_client(app).get("/").text
        assert CONTROL_FOLLOW not in page
        assert 'querySelector("button[data-action]")' not in page
        assert ".includes(entry.state)" not in page
        assert "control.dataset.action" not in page
