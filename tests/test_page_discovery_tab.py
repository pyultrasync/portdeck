"""The Discovery tab: one plain line when none of its sections is served, and the add form folded
while the listing is served, open while it is not."""

from contextlib import nullcontext
from pathlib import Path

import pytest
from page_harness import SERVICES, page_tree, served_page
from starlette.testclient import TestClient

from portdeck import cli
from portdeck.proxy import (
    ADD_SUMMARY,
    CONTEXTS_ID,
    DISCOVERY_EMPTY,
    DISCOVERY_EMPTY_ID,
    DISCOVERY_INTRO,
    DISCOVERY_INTRO_ID,
    DISCOVERY_SETTINGS,
    build_app,
)
from portdeck.settings import Settings, load_settings

FIXED_TOKEN = "invented-page-token-" + "0" * 23
CONTEXTS = ("invented-ctx-east",)
DISCOVERY_TAB = "portdeck-tab-discovery"
DISCOVERY_PANEL = "portdeck-panel-discovery"
SECTIONS = ("portdeck-listing", "portdeck-batch", "portdeck-add")
SWITCHES = (
    "PORTDECK_CONTEXT_DENY",
    "PORTDECK_PAGE_FORWARD",
    "PORTDECK_PAGE_ADD_SERVICE",
    "PORTDECK_DISCOVERY_CONTEXTS",
    "PORTDECK_PAGE_DISCOVERY",
)
LOADER = {
    "PORTDECK_DISCOVERY_CONTEXTS": ("invented-ctx-east", "discovery_contexts", CONTEXTS),
    "PORTDECK_PAGE_ADD_SERVICE": ("0", "page_add_service", False),
    "PORTDECK_PAGE_DISCOVERY": ("0", "page_discovery", False),
}


def _elements(node: dict):
    for child in node["children"]:
        if isinstance(child, dict):
            yield child
            yield from _elements(child)


def _text(node: dict) -> str:
    return "".join(c if isinstance(c, str) else _text(c) for c in node["children"])


def _by_id(tree: dict, id_: str) -> dict:
    found = [e for e in _elements(tree) if e["attrs"].get("id") == id_]
    assert len(found) == 1, id_
    return found[0]


def _ids(node: dict) -> set[str]:
    return {e["attrs"]["id"] for e in _elements(node) if "id" in e["attrs"]}


def _children(node: dict) -> list[dict]:
    return [c for c in node["children"] if isinstance(c, dict)]


def _file(tmp_path: Path) -> Path:
    path = tmp_path / "services.toml"
    path.write_text(cli.EMPTY_SERVICES)
    return path


def _assert_one_line(tree: dict) -> None:
    tab = _by_id(tree, DISCOVERY_TAB)
    assert _text(tab) == "Discovery"
    panel = _by_id(tree, DISCOVERY_PANEL)
    heading, intro, line = _children(panel)
    assert heading["tag"] == "h2"
    assert _text(heading) == "Discovery"
    assert intro["tag"] == "div"
    assert intro["attrs"] == {"id": DISCOVERY_INTRO_ID}
    assert _text(intro) == DISCOVERY_INTRO
    assert line["tag"] == "div"
    assert line["attrs"] == {"id": DISCOVERY_EMPTY_ID}
    assert _children(line) == []
    assert _text(line) == DISCOVERY_EMPTY
    assert not _ids(tree) & set(SECTIONS)


def _fold(tree: dict) -> dict:
    section = _by_id(tree, "portdeck-add")
    first, fold = _children(section)[:2]
    assert first["tag"] == "h2"
    assert fold["tag"] == "details"
    summary = _children(fold)[0]
    assert summary["tag"] == "summary"
    assert _text(summary) == ADD_SUMMARY
    fields = [e for e in _elements(section) if "data-field" in e["attrs"]]
    assert fields and all(f in list(_elements(fold)) for f in fields)
    return fold


@pytest.fixture
def runs(tmp_path, monkeypatch):
    """Points `up` at an invented services file and records the page it serves."""
    _file(tmp_path)
    monkeypatch.setenv("PORTDECK_REGISTRY", str(tmp_path / "services.toml"))
    monkeypatch.setenv("PORTDECK_PORT", "9123")
    for name in SWITCHES:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr("portdeck.proxy.secrets.token_urlsafe", lambda _: FIXED_TOKEN)
    pages = []

    def runner(app, host, port):
        client = TestClient(app, base_url="http://127.0.0.1:9123", client=("127.0.0.1", 50000))
        pages.append(client.get("/").text)
        raise KeyboardInterrupt

    monkeypatch.setattr(cli, "_run_server", runner)
    return pages


def _run(command: str) -> int:
    with pytest.raises(SystemExit) as caught:
        cli.main([command])
    return caught.value.code


def test_serve_page_shows_the_tab_with_one_plain_line():
    """Fails if the serve page hides the tab or its panel holds other than the one line."""
    app = build_app(SERVICES, Settings(port=9123, registry_path=Path("/nonexistent")))
    _assert_one_line(page_tree(served_page(app).text))


def test_up_with_no_listing_contexts_shows_the_contexts_section(runs, kubectl, monkeypatch):
    """Fails if `up` with no listing contexts hides the contexts section or the listing view."""
    monkeypatch.setenv("PORTDECK_PAGE_ADD_SERVICE", "0")
    assert _run("up") == 0
    (page,) = runs
    tree = page_tree(page)
    assert {CONTEXTS_ID, "portdeck-listing"} <= _ids(_by_id(tree, DISCOVERY_PANEL))
    assert DISCOVERY_EMPTY_ID not in _ids(tree)
    assert kubectl.calls == []


def test_the_line_names_portdeck_up_and_each_setting_as_the_loader_reads_it():
    """Fails if the line misses portdeck up or a setting name the loader does not read."""
    assert "\n" not in DISCOVERY_EMPTY
    assert "portdeck up" in DISCOVERY_EMPTY
    assert set(DISCOVERY_SETTINGS) == set(LOADER)
    plain = load_settings({})
    for name in DISCOVERY_SETTINGS:
        assert name in DISCOVERY_EMPTY
        raw, field, value = LOADER[name]
        assert getattr(load_settings({name: raw}), field) == value
        assert getattr(plain, field) != value


def test_listing_served_folds_the_add_form(tmp_path):
    """Fails if the add form opens, or the line shows, while the listing is served."""
    f = _file(tmp_path)
    settings = Settings(port=9123, registry_path=f, discovery_contexts=CONTEXTS)
    app = build_app((), settings, services_file=f, list_services=lambda c, n: ())
    tree = page_tree(served_page(app).text)
    assert "open" not in _fold(tree)["attrs"]
    assert DISCOVERY_EMPTY_ID not in _ids(tree)


def test_listing_not_served_opens_the_add_form(tmp_path):
    """Fails if the add form is folded, or the line shows, while the listing is not served."""
    f = _file(tmp_path)
    app = build_app((), Settings(port=9123, registry_path=f), services_file=f)
    tree = page_tree(served_page(app).text)
    assert _fold(tree)["attrs"]["open"] == ""
    assert DISCOVERY_EMPTY_ID not in _ids(tree)


def test_up_serves_all_three_sections_with_the_form_folded(runs, kubectl, monkeypatch):
    """Fails if `up` with listing contexts set lacks a section, shows the line or opens the form."""
    monkeypatch.setenv("PORTDECK_DISCOVERY_CONTEXTS", CONTEXTS[0])
    assert _run("up") == 0
    (page,) = runs
    tree = page_tree(page)
    panel = _by_id(tree, DISCOVERY_PANEL)
    assert set(SECTIONS) <= _ids(panel)
    assert DISCOVERY_EMPTY_ID not in _ids(tree)
    assert "open" not in _fold(tree)["attrs"]
    assert kubectl.calls == []


def test_everything_served_holds_the_three_sections_in_order(tmp_path):
    """Fails if the fully served panel lacks a section, orders them otherwise or shows the line."""
    f = _file(tmp_path)
    settings = Settings(port=9123, registry_path=f, discovery_contexts=CONTEXTS)
    app = build_app(
        (),
        settings,
        services_file=f,
        list_services=lambda c, n: (),
        spec_probe=True,
        listed_forward=lambda *args: nullcontext(),
    )
    tree = page_tree(served_page(app).text)
    panel = _by_id(tree, DISCOVERY_PANEL)
    sections = [e["attrs"]["id"] for e in _children(panel) if e["tag"] == "section"]
    assert sections == [
        "portdeck-source",
        *SECTIONS,
        "portdeck-add-address",
        "portdeck-add-address-list",
    ]
    assert DISCOVERY_EMPTY_ID not in _ids(tree)
    assert "open" not in _fold(tree)["attrs"]
