"""The page's left rail: icon hide/show button, the one h1, two tabs with their panels, and the
mode-and-address line."""

import json
from contextlib import nullcontext
from pathlib import Path

import pytest
from page_harness import SERVICES, page_tree, run_page, served_page
from starlette.testclient import TestClient

from portdeck import cli
from portdeck.proxy import (
    CATALOG_HEAD,
    CONTROL_FOLLOW_AT,
    DROP_DOCUMENT_AT,
    DROP_LEFT_AT,
    DROP_LOAD_AT,
    DROP_SHOW_AT,
    EMPTY_CARD_ELEMENT,
    GATE_LOAD_AT,
    GATE_POLL_AT,
    GATE_START_AT,
    RAIL_HIDE,
    RAIL_SCRIPT,
    RAIL_SHOW,
    REFUSED_ROW_AT,
    START_ALL_AT,
    build_app,
)
from portdeck.settings import Settings

SETTINGS = Settings(port=9123, registry_path=Path("/nonexistent"))
FIXED_TOKEN = "invented-page-token-" + "0" * 23
SERVICES_TAB = "portdeck-tab-services"
DISCOVERY_TAB = "portdeck-tab-discovery"
SERVICES_PANEL = "portdeck-panel-services"
DISCOVERY_PANEL = "portdeck-panel-discovery"
SWITCHES = (
    "PORTDECK_CONTEXT_DENY",
    "PORTDECK_PAGE_FORWARD",
    "PORTDECK_PAGE_ADD_SERVICE",
    "PORTDECK_DISCOVERY_CONTEXTS",
)
STATE = """
const tab = (id) => document.getElementById(id);
const state = () => ({
  services: [tab("portdeck-tab-services").getAttribute("aria-selected"),
    tab("portdeck-tab-services").getAttribute("tabindex")],
  discovery: [tab("portdeck-tab-discovery").getAttribute("aria-selected"),
    tab("portdeck-tab-discovery").getAttribute("tabindex")],
  servicesHidden: tab("portdeck-panel-services").getAttribute("hidden"),
  discoveryHidden: tab("portdeck-panel-discovery").getAttribute("hidden"),
  active: document.activeElement === null ? null : document.activeElement.id,
});
"""
ON_SERVICES = {
    "services": ["true", "0"],
    "discovery": ["false", "-1"],
    "servicesHidden": None,
    "discoveryHidden": "",
}
ON_DISCOVERY = {
    "services": ["false", "-1"],
    "discovery": ["true", "0"],
    "servicesHidden": "",
    "discoveryHidden": None,
}


def _elements(node: dict):
    for child in node["children"]:
        if isinstance(child, dict):
            yield child
            yield from _elements(child)


def _text(node: dict) -> str:
    return "".join(c if isinstance(c, str) else _text(c) for c in node["children"])


def _tagged(node: dict, tag: str) -> list[dict]:
    return [e for e in _elements(node) if e["tag"] == tag]


def _by_id(tree: dict, id_: str) -> dict:
    found = [e for e in _elements(tree) if e["attrs"].get("id") == id_]
    assert len(found) == 1, id_
    return found[0]


def _tabs(tree: dict) -> list[dict]:
    return [e for e in _tagged(tree, "button") if e["attrs"].get("role") == "tab"]


def _inside(tree: dict, outer: str, inner: str) -> bool:
    return any(e["attrs"].get("id") == inner for e in _elements(_by_id(tree, outer)))


def _app():
    return build_app(SERVICES, SETTINGS)


def _client(app) -> TestClient:
    return TestClient(app, base_url="http://127.0.0.1:9123", client=("127.0.0.1", 50000))


@pytest.fixture
def runs(tmp_path, monkeypatch):
    """Points the commands at an invented services file and records the page each one serves."""
    monkeypatch.setenv("PORTDECK_REGISTRY", str(tmp_path / "services.toml"))
    monkeypatch.setenv("PORTDECK_PORT", "9123")
    for name in SWITCHES:
        monkeypatch.delenv(name, raising=False)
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


def test_serve_page_shows_two_tabs_with_the_count():
    tree = page_tree(served_page(_app()).text)
    lists = [e for e in _elements(tree) if e["attrs"].get("role") == "tablist"]
    assert len(lists) == 1
    tabs = _tabs(tree)
    assert [_text(t) for t in tabs] == ["portdeck services 2", "Discovery"]
    for tab in tabs:
        panel = _by_id(tree, tab["attrs"]["aria-controls"])
        assert panel["attrs"]["role"] == "tabpanel"
        assert panel["attrs"]["aria-labelledby"] == tab["attrs"]["id"]
    assert _inside(tree, SERVICES_PANEL, "portdeck-catalog")
    assert _inside(tree, SERVICES_PANEL, "app")
    for inner in ("portdeck-rail", SERVICES_PANEL, DISCOVERY_PANEL):
        assert _inside(tree, "portdeck-shell", inner)


def test_up_page_shows_two_tabs_and_discovery_holds_its_sections(
    runs, kubectl, monkeypatch, tmp_path
):
    (tmp_path / "services.toml").write_text(cli.EMPTY_SERVICES)
    monkeypatch.setenv("PORTDECK_DISCOVERY_CONTEXTS", "invented-ctx-east")
    monkeypatch.setenv("PORTDECK_PAGE_ADD_SERVICE", "1")
    assert _run("up") == 0
    tree = page_tree(runs[0].decode())
    assert [_text(t) for t in _tabs(tree)] == ["portdeck services 0", "Discovery"]
    assert _inside(tree, DISCOVERY_PANEL, "portdeck-listing")
    assert _inside(tree, DISCOVERY_PANEL, "portdeck-add")
    for section in _tagged(tree, "section"):
        if section["attrs"]["id"] not in (
            "portdeck-catalog", "portdeck-edit", "portdeck-history", "portdeck-free",
        ):
            assert _inside(tree, DISCOVERY_PANEL, section["attrs"]["id"])
    assert kubectl.calls == []


def test_page_opens_on_services_without_an_address():
    app = _app()
    tree = page_tree(served_page(app).text)
    services = _by_id(tree, SERVICES_TAB)["attrs"]
    discovery = _by_id(tree, DISCOVERY_TAB)["attrs"]
    assert (services["aria-selected"], services["tabindex"]) == ("true", "0")
    assert (discovery["aria-selected"], discovery["tabindex"]) == ("false", "-1")
    assert "hidden" in _by_id(tree, DISCOVERY_PANEL)["attrs"]
    assert "hidden" not in _by_id(tree, SERVICES_PANEL)["attrs"]
    out = run_page(app, {}, STATE + "emit(state());")
    assert out["result"] == {**ON_SERVICES, "active": None}


def test_toggle_hides_and_shows_the_rail_keeping_one_h1():
    app = _app()
    rail = _by_id(page_tree(served_page(app).text), "portdeck-rail")
    first = next(c for c in rail["children"] if isinstance(c, dict))
    assert first["attrs"]["id"] == "portdeck-rail-toggle"
    assert first["attrs"]["aria-label"] == RAIL_HIDE == "Hide sections"
    assert RAIL_SHOW == "Show sections"
    assert _text(first) == ""
    (svg,) = [c for c in first["children"] if isinstance(c, dict)]
    assert svg["tag"] == "svg"
    assert svg["attrs"]["aria-hidden"] == "true"
    rects = [c for c in svg["children"] if isinstance(c, dict)]
    assert len(rects) == 3
    assert all(r["tag"] == "rect" for r in rects)
    second = [c for c in rail["children"] if isinstance(c, dict)][1]
    assert second["tag"] == "h1"
    assert _text(second) == "portdeck"
    steps = """
const toggle = $("#portdeck-rail-toggle");
const body = $("#portdeck-rail-body");
const look = () => [body.getAttribute("hidden"), toggle.getAttribute("aria-expanded"),
  toggle.getAttribute("aria-label"), toggle.textContent, $$("h1").length];
const seen = [];
await click(toggle);
seen.push(look());
await click(toggle);
seen.push(look());
emit(seen);
"""
    out = run_page(app, {}, steps)
    assert out["result"] == [
        ["", "false", RAIL_SHOW, "", 1],
        [None, "true", RAIL_HIDE, "", 1],
    ]


def test_keys_move_select_and_focus():
    keys = ["ArrowDown", "ArrowDown", "ArrowUp", "ArrowRight", "ArrowLeft", "Home", "End"]
    steps = STATE + f"""
const seen = [];
let at = tab("portdeck-tab-services");
for (const key of {json.dumps(keys)}) {{
  const prevented = await press(at, key);
  at = document.activeElement;
  seen.push({{ ...state(), prevented }});
}}
const prevented = await press(at, "a");
seen.push({{ ...state(), prevented }});
await click(tab("portdeck-tab-services"));
seen.push({{ ...state(), prevented: null }});
emit(seen);
"""
    out = run_page(_app(), {}, steps)
    to_discovery = {**ON_DISCOVERY, "active": DISCOVERY_TAB, "prevented": True}
    to_services = {**ON_SERVICES, "active": SERVICES_TAB, "prevented": True}
    moves = [to_discovery, to_services, to_discovery, to_services, to_discovery, to_services]
    assert out["result"] == [
        *moves,
        to_discovery,
        {**to_discovery, "prevented": False},
        {**ON_SERVICES, "active": DISCOVERY_TAB, "prevented": None},
    ]


def test_the_rail_holds_no_jump_link(tmp_path):
    settings = Settings(
        port=9123,
        registry_path=Path("/nonexistent"),
        discovery_contexts=("invented-ctx-east",),
    )
    app = build_app(
        SERVICES,
        settings,
        services_file=tmp_path / "services.toml",
        list_services=lambda context, namespace: (),
        spec_probe=True,
        listed_forward=lambda *args: nullcontext(),
    )
    rail = _by_id(page_tree(served_page(app).text), "portdeck-rail")
    assert _tagged(rail, "a") == []
    assert _tagged(rail, "nav") == []
    assert "nav a" not in RAIL_SCRIPT
    out = run_page(app, {}, STATE + "emit(state());")
    assert out["result"] == {**ON_SERVICES, "active": None}
    assert out["errors"] == []


def test_rail_script_has_no_page_anchor():
    anchors = (
        GATE_LOAD_AT,
        GATE_POLL_AT,
        GATE_START_AT,
        DROP_LOAD_AT,
        DROP_SHOW_AT,
        DROP_LEFT_AT,
        DROP_DOCUMENT_AT,
        REFUSED_ROW_AT,
        CONTROL_FOLLOW_AT,
        START_ALL_AT,
        CATALOG_HEAD,
        EMPTY_CARD_ELEMENT,
    )
    for anchor in anchors:
        assert anchor not in RAIL_SCRIPT
    assert ".hidden" not in RAIL_SCRIPT
