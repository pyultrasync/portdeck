"""The page's add-service routes, in-process only; kubectl is reached only through the one fake in
tests/conftest.py."""

import threading
from pathlib import Path

import pytest
from page_harness import with_contexts
from starlette.testclient import TestClient

from portdeck import cli, writer
from portdeck.forward import FORWARDING
from portdeck.proxy import (
    ADD_SCRIPT,
    ADD_SECTION,
    ADD_SECTION_OPEN,
    DISCOVERY_EMPTY_LINE,
    EMPTY_CARD_ELEMENT,
    EMPTY_CARD_FIND_ELEMENT,
    _edit_page,
    _gate,
    _source_page,
    build_app,
)
from portdeck.registry import Service, load_registry
from portdeck.settings import Settings, SettingsError, load_settings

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
OFF = Settings(
    port=9123,
    registry_path=Path("/nonexistent"),
    page_forward=False,
    page_add_service=False,
    page_discovery=False,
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


def _app_client(app) -> TestClient:
    return TestClient(app, base_url="http://127.0.0.1:9123", client=("127.0.0.1", 50000))


def _token(client: TestClient) -> str:
    page = client.get("/").text
    return page.split('name="portdeck-token" content="', 1)[1].split('"', 1)[0]


def _post(client: TestClient, path: str, token: str, body=None, **extra: str):
    headers = {"x-portdeck-token": token, "x-portdeck-request": "1"} | extra
    return client.post(path, headers=headers, json=body)


@pytest.fixture
def services_file(tmp_path) -> Path:
    path = tmp_path / "services.toml"
    path.write_text(SERVICES_TOML)
    return path


def _add_on(path: Path, **changes) -> Settings:
    return Settings(port=9123, registry_path=path, page_add_service=True, **changes)


def _on_client(path: Path, **changes) -> tuple[TestClient, str]:
    client = _app_client(build_app(SERVICES, _add_on(path, **changes), services_file=path))
    return client, _token(client)


@pytest.fixture
def runs(services_file, monkeypatch):
    """Points the commands at the invented services file and records the server runner."""
    monkeypatch.setenv("PORTDECK_REGISTRY", str(services_file))
    monkeypatch.setenv("PORTDECK_PORT", "9123")
    monkeypatch.delenv("PORTDECK_CONTEXT_DENY", raising=False)
    monkeypatch.delenv("PORTDECK_PAGE_FORWARD", raising=False)
    recorded = []
    monkeypatch.setattr(cli, "_run_server", lambda app, host, port: recorded.append(app))
    return recorded


def _run(command: str) -> int:
    with pytest.raises(SystemExit) as caught:
        cli.main([command])
    return caught.value.code


def test_the_setting_is_on_by_default_and_parsed_as_a_switch():
    """Fails if PORTDECK_PAGE_ADD_SERVICE is off by default or accepts a non-switch value."""
    assert load_settings({}).page_add_service is True
    for raw in ["0", "off"]:
        assert load_settings({"PORTDECK_PAGE_ADD_SERVICE": raw}).page_add_service is False
    for raw in ["1", "on"]:
        assert load_settings({"PORTDECK_PAGE_ADD_SERVICE": raw}).page_add_service is True
    with pytest.raises(SettingsError, match="^PORTDECK_PAGE_ADD_SERVICE ") as caught:
        load_settings({"PORTDECK_PAGE_ADD_SERVICE": "maybe"})
    assert "\n" not in str(caught.value)


@pytest.mark.parametrize("half", ["setting-off", "no-file"])
def test_the_routes_are_unknown_until_both_halves_are_on(services_file, half):
    """Fails if either route answers with the setting off or without the services file."""
    if half == "setting-off":
        app = build_app(SERVICES, OFF, services_file=services_file)
    else:
        app = build_app(SERVICES, _add_on(services_file))
    client = _app_client(app)
    token = _token(client)
    before = services_file.read_bytes()
    unknown = _post(client, "/no-such-route", token, {"entry": ENTRY})
    assert unknown.status_code == 404
    for path in ROUTES:
        response = _post(client, path, token, {"entry": ENTRY, "proof": "x:y"})
        assert (response.status_code, response.text) == (unknown.status_code, unknown.text)
    assert services_file.read_bytes() == before


def test_the_page_gains_only_the_form_with_the_setting_on(services_file, monkeypatch):
    """Fails if the setting changes the page other than by appending the form, or without the file."""
    monkeypatch.setattr("portdeck.proxy.secrets.token_urlsafe", lambda _: FIXED_TOKEN)
    on = build_app(SERVICES, _add_on(services_file), services_file=services_file)
    off = build_app(SERVICES, OFF)
    off_page = _app_client(off).get("/").content
    assert _app_client(on).get("/").content == _edit_page(_source_page(
        off_page.decode().removesuffix(DISCOVERY_EMPTY_LINE).replace(
            EMPTY_CARD_ELEMENT, EMPTY_CARD_FIND_ELEMENT, 1
        )
        + ADD_SECTION_OPEN
        + ADD_SCRIPT,
        False,
    )).encode()
    no_file = build_app(SERVICES, _add_on(services_file))
    assert _app_client(no_file).get("/").content == off_page


def test_up_page_and_serve_routes_with_the_setting_on(runs, monkeypatch):
    """Fails if `up` serves other than the page plus the form, or `serve` serves the routes,
    with the setting on."""
    monkeypatch.setattr("portdeck.proxy.secrets.token_urlsafe", lambda _: FIXED_TOKEN)
    alone = _app_client(build_app(SERVICES, OFF)).get("/").content
    monkeypatch.setenv("PORTDECK_PAGE_ADD_SERVICE", "1")
    monkeypatch.setenv("PORTDECK_PAGE_FORWARD", "0")
    monkeypatch.setenv("PORTDECK_PAGE_DISCOVERY", "0")
    monkeypatch.setenv("PORTDECK_REFUSE_NOT_FORWARDED", "0")
    pages = []

    def runner(app, host, port):
        pages.append(_app_client(app).get("/").content)
        raise KeyboardInterrupt

    monkeypatch.setattr(cli, "_run_server", runner)
    assert _run("up") == 0
    assert pages == [
        _edit_page(_source_page(
            with_contexts(_gate(alone.decode())) + ADD_SECTION + ADD_SCRIPT, True
        )).encode()
    ]
    served = []
    monkeypatch.setattr(cli, "_run_server", lambda app, host, port: served.append(app))
    assert _run("serve") == 0
    (app,) = served
    assert [r.path for r in app.routes if r.path.startswith("/services/")] == []
    client = _app_client(app)
    response = _post(client, "/services/preview", _token(client), {"entry": ENTRY})
    assert response.status_code == 404


def test_preview_answers_the_entry_and_its_proof(services_file):
    """Fails if preview answers other than the writer's text and proof, or writes."""
    client, token = _on_client(services_file)
    before = services_file.read_bytes()
    response = _post(client, "/services/preview", token, {"entry": ENTRY})
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    shown = writer.preview(services_file, ENTRY)
    assert response.json() == {"entry": shown.text, "proof": shown.proof}
    assert services_file.read_bytes() == before


def test_add_refuses_a_wrong_proof_or_a_changed_file(services_file):
    """Fails if add appends without this entry's proof or after the file changed."""
    client, token = _on_client(services_file)
    before = services_file.read_bytes()
    for body in [{"entry": ENTRY}, {"entry": ENTRY, "proof": "x:y"}]:
        response = _post(client, "/services/add", token, body)
        assert response.status_code == 409
        assert response.text.startswith("refused: proof: ")
        assert services_file.read_bytes() == before
    proof = _post(client, "/services/preview", token, {"entry": ENTRY}).json()["proof"]
    with services_file.open("a") as file:
        file.write("# edit\n")
    edited = services_file.read_bytes()
    response = _post(client, "/services/add", token, {"entry": ENTRY, "proof": proof})
    assert response.status_code == 409
    assert response.text.startswith("refused: changed: ")
    assert services_file.read_bytes() == edited


def test_an_invalid_entry_or_body_is_refused(services_file):
    """Fails if a duplicate entry, a non-JSON body or a body without an entry is not 422."""
    client, token = _on_client(services_file)
    before = services_file.read_bytes()
    duplicate = {"entry": ENTRY | {"name": "demo-orders"}, "proof": "x:y"}
    for path in ROUTES:
        response = _post(client, path, token, duplicate)
        assert response.status_code == 422
        assert response.text.startswith("refused: invalid: ")
        headers = {"x-portdeck-token": token, "x-portdeck-request": "1"}
        for content in [b"not json", b'{"entry": "x"}', b"[]"]:
            answer = client.post(path, headers=headers, content=content)
            assert answer.status_code == 422
            assert answer.text.startswith("refused: invalid: ")
    assert services_file.read_bytes() == before


def test_a_valid_preview_then_add_appends_a_read_only_service(services_file):
    """Fails if preview then add does not append exactly the previewed read-only entry."""
    client, token = _on_client(services_file)
    before = services_file.read_bytes()
    shown = _post(client, "/services/preview", token, {"entry": ENTRY}).json()
    response = _post(client, "/services/add", token, {"entry": ENTRY, "proof": shown["proof"]})
    assert (response.status_code, response.text) == (200, "service added: invented-new")
    assert services_file.read_bytes() == before + shown["entry"].encode()
    new = load_registry(services_file)[-1]
    assert new.name == "invented-new" and new.read_only is True


@pytest.mark.parametrize("path", ROUTES)
def test_the_request_checks_come_first(services_file, path):
    """Fails if a cross-site, untokened or headerless request reaches the writer."""
    client, token = _on_client(services_file)
    before = services_file.read_bytes()
    body = {"entry": ENTRY}
    cross = _post(client, path, token, body, **{"sec-fetch-site": "cross-site"})
    assert (cross.status_code, cross.text) == (403, "refused: cross-site request")
    assert client.post(path, headers={"x-portdeck-request": "1"}, json=body).status_code == 403
    assert client.post(path, headers={"x-portdeck-token": token}, json=body).status_code == 403
    assert services_file.read_bytes() == before


def test_a_denied_context_is_refused(services_file):
    """Fails if an entry whose context matches the deny-list is previewed or appended."""
    client, token = _on_client(services_file, context_deny=("invented-ctx-*",))
    before = services_file.read_bytes()
    proof = writer.preview(services_file, ENTRY).proof
    for path in ROUTES:
        response = _post(client, path, token, {"entry": ENTRY, "proof": proof})
        assert response.status_code == 403
        assert "'invented-ctx-*'" in response.text
    assert services_file.read_bytes() == before


def test_up_with_the_setting_on_appends_through_the_page_routes(runs, services_file, monkeypatch):
    """Fails if `up` with the setting on cannot preview then add a service that later loads."""
    monkeypatch.setenv("PORTDECK_PAGE_ADD_SERVICE", "1")
    answers = []

    def runner(app, host, port):
        client = _app_client(app)
        token = _token(client)
        proof = _post(client, "/services/preview", token, {"entry": ENTRY}).json()["proof"]
        answers.append(_post(client, "/services/add", token, {"entry": ENTRY, "proof": proof}))
        raise KeyboardInterrupt

    monkeypatch.setattr(cli, "_run_server", runner)
    assert _run("up") == 0
    assert [a.status_code for a in answers] == [200]
    loaded = load_registry(services_file)
    assert loaded[:-1] == SERVICES
    assert loaded[-1].name == "invented-new" and loaded[-1].read_only is True


def _join_worker():
    for worker in [t for t in threading.enumerate() if t.name == "portdeck-up-forward"]:
        worker.join(timeout=5)
        assert not worker.is_alive()


def _status(client: TestClient, token: str):
    return client.get("/status", headers={"x-portdeck-token": token}).json()


def test_up_joins_an_added_service_live(runs, kubectl, monkeypatch):
    """Fails if `up` needs a restart to list, report, start or stop an added service."""
    monkeypatch.setenv("PORTDECK_PAGE_ADD_SERVICE", "1")
    monkeypatch.setenv("PORTDECK_PAGE_FORWARD", "1")

    def runner(app, host, port):
        _join_worker()
        client = _app_client(app)
        token = _token(client)
        proof = _post(client, "/services/preview", token, {"entry": ENTRY}).json()["proof"]
        added = _post(client, "/services/add", token, {"entry": ENTRY, "proof": proof})
        assert (added.status_code, added.text) == (200, "service added: invented-new")
        page = client.get("/").text
        assert '<td data-col="service" title="invented-new">invented-new</td>' in page
        assert 'data-service="invented-new" data-action="start"' in page
        assert _status(client, token)[-1] == {
            "name": "invented-new", "state": "not-started", "reason": "forward not started"
        }
        assert all(argv[-2] != "svc/invented-new" for argv in kubectl.calls)
        kubectl.respond_live("svc/invented-new", [FORWARDING])
        started = _post(client, "/forward/invented-new/start", token)
        assert (started.status_code, started.text) == (202, "forward start requested: invented-new")
        assert kubectl.idle.acquire(timeout=5)
        stopped = _post(client, "/forward/invented-new/stop", token)
        assert (stopped.status_code, stopped.text) == (200, "forward stopped: invented-new")
        raise KeyboardInterrupt

    monkeypatch.setattr(cli, "_run_server", runner)
    assert _run("up") == 0
    assert [argv[-2] for argv in kubectl.calls].count("svc/invented-new") == 1


def test_up_with_page_forward_off_shows_the_joined_service_without_a_control(
    runs, kubectl, monkeypatch
):
    """Fails if a joined service gains a control or a forward with PORTDECK_PAGE_FORWARD off."""
    monkeypatch.setenv("PORTDECK_PAGE_ADD_SERVICE", "1")
    monkeypatch.setenv("PORTDECK_PAGE_FORWARD", "0")
    monkeypatch.setenv("PORTDECK_PAGE_DISCOVERY", "0")

    def runner(app, host, port):
        _join_worker()
        client = _app_client(app)
        token = _token(client)
        proof = _post(client, "/services/preview", token, {"entry": ENTRY}).json()["proof"]
        added = _post(client, "/services/add", token, {"entry": ENTRY, "proof": proof})
        assert added.status_code == 200
        page = client.get("/").text
        assert '<td data-col="service" title="invented-new">invented-new</td>' in page
        assert "data-service=" not in page
        assert _post(client, "/forward/invented-new/start", token).status_code == 404
        raise KeyboardInterrupt

    monkeypatch.setattr(cli, "_run_server", runner)
    assert _run("up") == 0
    assert all(argv[-2] != "svc/invented-new" for argv in kubectl.calls)


def test_a_joined_service_passes_the_same_checks(services_file):
    """Fails if a preview joins a service, or a joined service escapes the start or read-only checks."""
    started, stopped = [], []
    app = build_app(
        SERVICES,
        _add_on(services_file, page_forward=True),
        page_forward=(started.append, stopped.append),
        services_file=services_file,
    )
    client = _app_client(app)
    token = _token(client)
    proof = _post(client, "/services/preview", token, {"entry": ENTRY}).json()["proof"]
    assert [e["name"] for e in _status(client, token)] == ["demo-orders", "sample-billing"]
    assert _post(client, "/services/add", token, {"entry": ENTRY, "proof": proof}).status_code == 200
    assert _post(client, "/forward/invented-new/start", token).status_code == 202
    assert started == [load_registry(services_file)[-1]]
    refused = _post(client, "/proxy/invented-new/x", token)
    assert (refused.status_code, refused.text) == (405, "refused: invented-new is read-only")


@pytest.mark.parametrize(
    "entry", [ENTRY | {"name": "sample-billing"}, ENTRY | {"localPort": 18081}]
)
def test_a_clash_with_memory_is_appended_but_not_joined(tmp_path, entry):
    """Fails if an entry clashing with a service in memory is refused, or joined as a duplicate."""
    path = tmp_path / "services.toml"
    path.write_text(SERVICES_TOML.split("\n\n")[0] + "\n")
    client = _app_client(build_app(SERVICES, _add_on(path), services_file=path))
    token = _token(client)
    before = path.read_bytes()
    shown = _post(client, "/services/preview", token, {"entry": entry}).json()
    response = _post(client, "/services/add", token, {"entry": entry, "proof": shown["proof"]})
    assert (response.status_code, response.text) == (
        200, f"service added: {entry['name']}; served from the next start"
    )
    assert path.read_bytes() == before + shown["entry"].encode()
    assert [e["name"] for e in _status(client, token)] == ["demo-orders", "sample-billing"]
    assert client.get("/").text.count('<td data-col="service" title="sample-billing">sample-billing</td>') == 1
