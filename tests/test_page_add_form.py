"""The page's add-service form, read as text; kubectl is reached only through the one fake in
tests/conftest.py."""

import json
from pathlib import Path

import pytest
from page_harness import with_contexts
from starlette.testclient import TestClient

from portdeck import cli
from portdeck.proxy import (
    ADD_CONFIRM_PATH,
    ADD_OPEN,
    ADD_PREVIEW_PATH,
    ADD_SCRIPT,
    ADD_SECTION,
    ADD_SECTION_OPEN,
    ADDRESS_ADD_SCRIPT,
    ADDRESS_ADD_SECTION,
    ADDRESS_LIST_SCRIPT,
    ADDRESS_LIST_SECTION,
    EMPTY_CARD_ELEMENT,
    EMPTY_CARD_FIND_ELEMENT,
    EMPTY_MESSAGE,
    LISTING_SCRIPT,
    SOURCE_ADDRESS,
    SOURCE_DEFAULT_AT,
    SOURCE_KUBERNETES,
    SOURCE_SCRIPT,
    _edit_page,
    _gate,
    _source_page,
    build_app,
)
from portdeck.registry import Service
from portdeck.settings import Settings

ROOT = Path(__file__).resolve().parent.parent
FIXED_TOKEN = "invented-page-token-" + "0" * 23
OFF = Settings(
    port=9123,
    registry_path=Path("/nonexistent"),
    page_forward=False,
    page_add_service=False,
    page_discovery=False,
)
SCRIPT_OPEN = '<script id="portdeck-add-script">\n'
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
SERVICE_FIELDS = {
    "name": "invented-listed",
    "context": "invented-ctx-east",
    "namespace": "demo",
    "target": "svc/invented-listed",
    "remote_port": 8080,
    "local_port": 18091,
    "openapi_path": "/openapi.json",
    "environment": "dev",
    "read_only": True,
}


def _client(app) -> TestClient:
    return TestClient(app, base_url="http://127.0.0.1:9123", client=("127.0.0.1", 50000))


@pytest.fixture
def runs(tmp_path, monkeypatch):
    """Points the commands at an invented services file and records the page each one serves."""
    monkeypatch.setenv("PORTDECK_REGISTRY", str(tmp_path / "services.toml"))
    monkeypatch.setenv("PORTDECK_PORT", "9123")
    monkeypatch.delenv("PORTDECK_CONTEXT_DENY", raising=False)
    monkeypatch.setenv("PORTDECK_PAGE_FORWARD", "0")
    monkeypatch.setenv("PORTDECK_PAGE_ADD_SERVICE", "0")
    monkeypatch.setenv("PORTDECK_PAGE_DISCOVERY", "0")
    monkeypatch.delenv("PORTDECK_DISCOVERY_CONTEXTS", raising=False)
    monkeypatch.setenv("PORTDECK_REFUSE_NOT_FORWARDED", "0")
    monkeypatch.setattr("portdeck.proxy.secrets.token_urlsafe", lambda _: FIXED_TOKEN)
    pages = []

    def runner(app, host, port):
        pages.append(_client(app).get("/").content)
        raise KeyboardInterrupt

    monkeypatch.setattr(cli, "_run_server", runner)
    return pages


def _run(command: str) -> int:
    with pytest.raises(SystemExit) as caught:
        cli.main([command])
    return caught.value.code


def _baseline() -> bytes:
    return _client(build_app((), OFF)).get("/").content


def _up_baseline() -> bytes:
    return with_contexts(_gate(_baseline().decode())).encode()


def _on(path: Path, **changes) -> Settings:
    return Settings(port=9123, registry_path=path, page_add_service=True, **changes)


def _file(tmp_path: Path) -> Path:
    path = tmp_path / "services.toml"
    path.write_text(cli.EMPTY_SERVICES)
    return path


def _script(page: str) -> str:
    return page.split(SCRIPT_OPEN, 1)[1].split("</script>", 1)[0]


@pytest.mark.parametrize("value", [None, "off"])
def test_up_with_the_setting_off_serves_the_page_unchanged(
    runs, kubectl, monkeypatch, tmp_path, value
):
    """Fails if `up` with the setting off serves a page other than the `up` page without the
    form."""
    _file(tmp_path)
    if value is not None:
        monkeypatch.setenv("PORTDECK_PAGE_ADD_SERVICE", value)
    assert _run("up") == 0
    assert runs == [_up_baseline()]
    assert b"portdeck-add" not in runs[0]
    assert kubectl.calls == []


@pytest.mark.parametrize("value", [None, "1"])
def test_serve_serves_the_page_unchanged(runs, kubectl, monkeypatch, tmp_path, value):
    """Fails if `serve`, with the setting on or off, serves a page other than the plain page."""
    _file(tmp_path)
    if value is not None:
        monkeypatch.setenv("PORTDECK_PAGE_ADD_SERVICE", value)
    monkeypatch.setattr(
        cli, "_run_server", lambda app, host, port: runs.append(_client(app).get("/").content)
    )
    assert _run("serve") == 0
    assert runs == [_baseline()]
    assert b"portdeck-add" not in runs[0]


def test_up_with_the_setting_on_shows_the_form(runs, kubectl, monkeypatch, tmp_path):
    """Fails if `up` with the setting on does not append exactly the form after the plain page."""
    _file(tmp_path)
    monkeypatch.setenv("PORTDECK_PAGE_ADD_SERVICE", "1")
    assert _run("up") == 0
    text = runs[0].decode()
    assert text == _edit_page(_source_page(
        _up_baseline().decode() + ADD_SECTION + ADD_SCRIPT, True
    ))
    assert text.count(ADD_OPEN) == 1
    for key in [
        "name",
        "context",
        "namespace",
        "target",
        "remotePort",
        "localPort",
        "openapiPath",
        "environment",
    ]:
        assert f'data-field="{key}"' in text
    assert 'data-field="readOnly"' not in text
    assert text.count('type="number"') == 2
    assert kubectl.calls == []


def test_the_form_requests_only_the_two_relative_routes_through_custom_fetch(tmp_path):
    """Fails if the form sends other than through customFetch to the two served relative routes."""
    f = _file(tmp_path)
    app = build_app((), _on(f), services_file=f)
    page = _client(app).get("/").text
    script = _script(page)
    assert script.lower().count("fetch(") == 1
    assert script.count("customFetch(") == 1
    assert "XMLHttpRequest" not in script
    assert "http" not in script
    assert "//" not in script
    assert script.count("/services/") == 2
    assert json.dumps(ADD_PREVIEW_PATH) in script
    assert json.dumps(ADD_CONFIRM_PATH) in script
    paths = [route.path for route in app.routes]
    assert ADD_PREVIEW_PATH in paths
    assert ADD_CONFIRM_PATH in paths
    assert page.count("https://") == 0


def test_add_is_sent_only_from_the_confirmation_with_the_previewed_proof(tmp_path):
    """Fails if add can be sent other than by the enabled add button with the previewed proof."""
    f = _file(tmp_path)
    app = build_app((), _on(f), services_file=f)
    page = _client(app).get("/").text
    script = _script(page)
    assert 'id="portdeck-add-confirm" disabled>' in page
    assert script.count("ADD_CONFIRM_PATH") == 2
    assert "const response = await addSend(ADD_CONFIRM_PATH, sent);" in script
    assert "previewed = { entry, proof: shown.proof };" in script
    assert script.count("addConfirm.disabled = false;") == 1
    assert script.count("addConfirmed") == 2
    assert 'addConfirm.addEventListener("click", addConfirmed);' in script
    body = script.split("async function addConfirmed() {", 1)[1].split("\n}\n", 1)[0]
    assert "if (sent === null)" in body


def test_the_form_writes_text_only(tmp_path):
    """Fails if the form writes the entry or an answer other than through textContent."""
    f = _file(tmp_path)
    app = build_app((), _on(f), services_file=f)
    script = _script(_client(app).get("/").text)
    for sink in ["innerHTML", "outerHTML", "insertAdjacentHTML", "document.write"]:
        assert sink not in script
    assert "addEntry.textContent = shown.entry;" in script
    answer = 'addAnswer.textContent = (await response.text()).split("\\n")[0];'
    assert script.count(answer) == 2


def test_the_form_follows_every_other_view(tmp_path):
    """Fails if the form is not appended once, after the listing view and the controls."""
    f = _file(tmp_path)
    settings = _on(f, discovery_contexts=("invented-ctx-east",), page_forward=True)
    app = build_app(
        (),
        settings,
        live=dict,
        page_forward=(lambda s: None, lambda s: None),
        services_file=f,
        list_services=lambda c, n: (),
    )
    text = _client(app).get("/").text
    assert text.endswith(
        LISTING_SCRIPT + ADD_SECTION + ADD_SCRIPT + ADDRESS_ADD_SECTION + ADDRESS_ADD_SCRIPT
        + ADDRESS_LIST_SECTION + ADDRESS_LIST_SCRIPT
        + SOURCE_SCRIPT.replace(SOURCE_DEFAULT_AT, json.dumps(SOURCE_KUBERNETES), 1)
    )
    assert text.count(ADD_OPEN) == 1


def test_the_form_stays_after_an_add(tmp_path):
    """Fails if the page after an add loses the form, repeats it, or omits the added service."""
    f = _file(tmp_path)
    app = build_app((), _on(f), services_file=f)
    client = _client(app)
    page = client.get("/").text
    token = page.split('name="portdeck-token" content="', 1)[1].split('"', 1)[0]
    headers = {"x-portdeck-token": token, "x-portdeck-request": "1"}
    preview = client.post("/services/preview", json={"entry": ENTRY}, headers=headers)
    added = client.post(
        "/services/add",
        json={"entry": ENTRY, "proof": preview.json()["proof"]},
        headers=headers,
    )
    assert added.status_code == 200
    text = client.get("/").text
    assert text.endswith(
        ADD_SECTION_OPEN + ADD_SCRIPT + ADDRESS_ADD_SECTION + ADDRESS_ADD_SCRIPT
        + ADDRESS_LIST_SECTION + ADDRESS_LIST_SCRIPT
        + SOURCE_SCRIPT.replace(SOURCE_DEFAULT_AT, json.dumps(SOURCE_ADDRESS), 1)
    )
    assert text.count(ADD_OPEN) == 1
    assert '<td data-col="service" title="invented-new">invented-new</td>' in text


def test_the_design_describes_the_form():
    """Fails if the design of record does not describe the built form and its off-mode page."""
    text = " ".join((ROOT / "docs" / "DESIGN.md").read_text().split())
    for phrase in [
        "the page shows an add-service form",
        "through `customFetch` to the relative `/services/preview`",
        "only its add button",
        "with the answered proof to the relative `/services/add`",
        "through `textContent` only",
        (
            "Under `serve`, or with the setting off, the page is byte-for-byte the page"
            " without the form"
        ),
    ]:
        assert phrase in text


def test_with_no_services_and_the_form_served_shows_the_find_card(tmp_path):
    """Fails if an empty page with the form served does not show the find card, once."""
    f = _file(tmp_path)
    page = _client(build_app((), _on(f), services_file=f)).get("/").text
    assert page.count(EMPTY_CARD_FIND_ELEMENT) == 1
    assert EMPTY_CARD_ELEMENT not in page
    assert "below" not in page
    assert "<h2>add a service</h2>" in ADD_SECTION


def test_with_no_services_and_no_form_the_empty_message_names_only_the_file(tmp_path):
    """Fails if an empty page without the form names anything but the services file."""
    f = _file(tmp_path)
    for app in (build_app((), OFF), build_app((), _on(f))):
        page = _client(app).get("/").text
        assert EMPTY_CARD_ELEMENT in page
        assert EMPTY_CARD_FIND_ELEMENT not in page
    assert "form" not in EMPTY_MESSAGE


def test_with_services_and_the_form_served_the_card_is_the_find_card(tmp_path):
    """Fails if a page listing services, with the form served, carries the services file card, so
    removing the last row would show it in place of the find card."""
    f = _file(tmp_path)
    app = build_app((Service(**SERVICE_FIELDS),), _on(f), services_file=f)
    page = _client(app).get("/").text
    assert page.count(EMPTY_CARD_FIND_ELEMENT) == 1
    assert EMPTY_CARD_ELEMENT not in page
