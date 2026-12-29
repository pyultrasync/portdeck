"""The page's service listing view, read as text; kubectl is reached only through the one fake
in tests/conftest.py."""

import json
from pathlib import Path

import pytest
from page_harness import with_contexts
from starlette.testclient import TestClient

from portdeck import cli
from portdeck.proxy import (
    DISCOVERY_PATH,
    LISTING_OPEN,
    PAGE_STYLE,
    REQUIRED_MARKUP,
    _gate,
    build_app,
)
from portdeck.settings import Settings

ROOT = Path(__file__).resolve().parent.parent
CONTEXTS = ("invented-ctx-east", "invented-ctx-west")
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
    discovery_contexts=CONTEXTS,
    page_forward=False,
    page_add_service=False,
    page_discovery=False,
)
FIXED_TOKEN = "invented-page-token-" + "0" * 23
SCRIPT_OPEN = '<script id="portdeck-listing-script">\n'


def _client(app) -> TestClient:
    return TestClient(app, base_url="http://127.0.0.1:9123", client=("127.0.0.1", 50000))


def _lister(context, namespace):
    return ()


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
    return _gate(_baseline().decode()).encode()


def _script(page: str) -> str:
    return page.split(SCRIPT_OPEN, 1)[1].split("</script>", 1)[0]


@pytest.mark.parametrize("value", [None, "", "  "])
def test_up_with_the_setting_blank_offers_no_context(runs, kubectl, monkeypatch, value):
    """Fails if `up` with the setting unset or blank does not serve the contexts section and a
    listing view offering no context."""
    if value is not None:
        monkeypatch.setenv("PORTDECK_DISCOVERY_CONTEXTS", value)
    assert _run("up") == 0
    assert runs == [with_contexts(_up_baseline().decode()).encode()]
    assert kubectl.calls == []


def test_serve_with_the_setting_set_serves_the_page_unchanged(runs, kubectl, monkeypatch, tmp_path):
    """Fails if `serve` with the setting set serves a page other than the plain page."""
    (tmp_path / "services.toml").write_text("")
    monkeypatch.setenv("PORTDECK_DISCOVERY_CONTEXTS", "invented-ctx-east,invented-ctx-west")
    monkeypatch.setattr(
        cli, "_run_server", lambda app, host, port: runs.append(_client(app).get("/").content)
    )
    assert _run("serve") == 0
    assert runs == [_baseline()]
    assert b"portdeck-listing" not in runs[0].replace(PAGE_STYLE.encode(), b"")


def test_up_with_the_setting_set_shows_the_view(runs, kubectl, monkeypatch):
    """Fails if `up` with the setting set does not append exactly the view after the plain page."""
    monkeypatch.setenv("PORTDECK_DISCOVERY_CONTEXTS", "invented-ctx-east,invented-ctx-west")
    assert _run("up") == 0
    (page,) = runs
    text = page.decode()
    assert text == with_contexts(_up_baseline().decode(), CONTEXTS)
    assert text.count(LISTING_OPEN) == 1
    for context in CONTEXTS:
        assert f'<option value="{context}">{context}</option>' in text
    assert f'<input id="portdeck-listing-namespace" type="text" {REQUIRED_MARKUP}>' in text
    assert kubectl.calls == []


def test_the_view_requests_only_the_relative_route_through_custom_fetch():
    """Fails if the view sends other than through customFetch to the served relative route."""
    app = build_app((), ON, list_services=_lister)
    page = _client(app).get("/").text
    script = _script(page)
    assert script.lower().count("fetch(") == 1 and script.count("customFetch(") == 1
    query = ' + "?" + new URLSearchParams({ context, namespace })'
    assert json.dumps(DISCOVERY_PATH) + query in script
    assert "http" not in script and "//" not in script
    assert DISCOVERY_PATH in [route.path for route in app.routes]
    assert page.count("https://") == 0


def test_the_view_writes_text_only():
    """Fails if the view writes listed data into the page other than through textContent."""
    script = _script(_client(build_app((), ON, list_services=_lister)).get("/").text)
    for writer in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write"):
        assert writer not in script
    assert "cell.textContent = text;" in script
    assert 'answer.textContent = (await response.text()).split("\\n")[0];' in script


def test_the_view_escapes_context_names():
    """Fails if a context name reaches the view unescaped or is taken for a page placeholder."""
    odd = 'ctx-"<x>&'
    settings = Settings(
        port=9123,
        registry_path=Path("/nonexistent"),
        discovery_contexts=(odd, "__CONFIG__"),
        page_forward=False,
        page_add_service=False,
        page_discovery=False,
    )
    page = _client(build_app((), settings, list_services=_lister)).get("/").text
    section = page.split(LISTING_OPEN, 1)[1]
    assert 'value="ctx-&quot;&lt;x&gt;&amp;"' in section
    assert odd not in page
    assert '<option value="__CONFIG__">__CONFIG__</option>' in section


def test_the_setting_without_a_lister_shows_no_view(monkeypatch):
    """Fails if the setting alone, with no listing served, changes the page."""
    monkeypatch.setattr("portdeck.proxy.secrets.token_urlsafe", lambda _: FIXED_TOKEN)
    on = _client(build_app((), ON)).get("/").content
    assert on == _client(build_app((), OFF)).get("/").content


def test_the_design_describes_the_view():
    """Fails if docs/DESIGN.md does not describe the listing view and when the page lacks it."""
    flat = " ".join((ROOT / "docs" / "DESIGN.md").read_text().split())
    assert "the page shows no view of it" not in flat
    for phrase in (
        "the page shows a listing view after the catalog",
        "requests the relative `/discovery/services` through `customFetch`",
        "through `textContent` only",
        "Under `serve` the page is byte-for-byte the page without the view",
    ):
        assert phrase in flat
