"""The services toolbar holds the filter and start-all above the table; the port-taken
line above it is a banner hidden while empty."""

from pathlib import Path

from page_harness import DOC, SERVICES, page_tree, run_page, served_page

from portdeck.proxy import (
    BANNER_CLASS,
    FILTER_ELEMENT,
    NARROW_OPEN,
    PAGE,
    PAGE_SPACING,
    PAGE_STYLE,
    PORT_TAKEN_ELEMENT,
    PORT_TAKEN_LINE,
    PORT_TAKEN_REASON,
    START_ALL_AT,
    START_ALL_ELEMENT,
    START_ALL_HOOK,
    TOOLBAR_CLOSE,
    TOOLBAR_ID,
    TOOLBAR_OPEN,
    TOOLBAR_STYLE,
    build_app,
)
from portdeck.settings import Settings

SETTINGS = Settings(port=9123, registry_path=Path("/nonexistent"))
CONTROLS = Settings(port=9123, registry_path=Path("/nonexistent"), page_forward=True)
SUMMARY = '<span id="portdeck-summary">services: 2</span>\n'


def _elements(node: dict):
    for child in node["children"]:
        if isinstance(child, dict):
            yield child
            yield from _elements(child)


def _served() -> str:
    return served_page(build_app(SERVICES, SETTINGS)).text


def _controls() -> str:
    app = build_app(SERVICES, CONTROLS, live=dict, page_forward=([].append, [].append))
    return served_page(app).text


def test_the_toolbar_holds_the_filter_before_the_table():
    page = _served()
    assert (
        TOOLBAR_OPEN
        + FILTER_ELEMENT
        + TOOLBAR_CLOSE
        + '<table aria-describedby="portdeck-summary">\n'
    ) in page
    assert page.count(TOOLBAR_OPEN) == 1
    assert START_ALL_HOOK not in page
    assert TOOLBAR_OPEN + SUMMARY not in page


def test_the_toolbar_holds_filter_and_start_all_with_controls():
    page = _controls()
    toolbar = page.split(TOOLBAR_OPEN, 1)[1].split(TOOLBAR_CLOSE, 1)[0]
    assert toolbar == FILTER_ELEMENT + START_ALL_ELEMENT
    assert page.count(START_ALL_ELEMENT) == 1
    assert "</table>\n" + START_ALL_ELEMENT not in page


def test_the_toolbar_comes_before_the_table_in_document_order():
    elements = list(_elements(page_tree(_controls())))
    ids = [e["attrs"].get("id") for e in elements]
    at = ids.index(TOOLBAR_ID)
    catalog = elements[ids.index("portdeck-catalog")]
    table = next(e for e in _elements(catalog) if e["tag"] == "table")
    assert at < next(i for i, e in enumerate(elements) if e is table)
    inside = {e["attrs"].get("id") for e in _elements(elements[at])}
    assert {"portdeck-filter", START_ALL_HOOK} <= inside
    assert "portdeck-summary" not in inside


def test_the_start_all_anchor_is_unique():
    assert START_ALL_AT == TOOLBAR_CLOSE + "<table"
    assert PAGE.count(START_ALL_AT) == 1


def test_the_port_taken_line_is_a_banner():
    assert BANNER_CLASS == "portdeck-banner"
    assert f'class="{BANNER_CLASS}"' in PORT_TAKEN_ELEMENT
    elements = list(_elements(page_tree(_served())))
    ids = [e["attrs"].get("id") for e in elements]
    banner = elements[ids.index("portdeck-port-taken")]
    assert banner["attrs"].get("class") == BANNER_CLASS
    assert "role" not in banner["attrs"]
    assert "aria-live" not in banner["attrs"]
    assert ids.index("portdeck-port-taken") < ids.index(TOOLBAR_ID)


def test_the_banner_shows_the_port_taken_notice():
    routes = {
        "GET /status": [
            [200, [{"name": s.name, "state": "failed", "reason": PORT_TAKEN_REASON} for s in SERVICES]]
        ],
    }
    for s in SERVICES:
        routes[f"GET /spec/{s.name}"] = [[200, DOC]]
    steps = (
        "await settle();\n"
        'const el = $("#portdeck-port-taken");\n'
        'emit({cls: el.getAttribute("class"), text: el.textContent});'
    )
    out = run_page(build_app(SERVICES, SETTINGS, live=dict), routes, steps)
    assert out["errors"] == []
    assert out["result"]["cls"] == BANNER_CLASS
    assert out["result"]["text"].startswith("2" + PORT_TAKEN_LINE)


def test_the_banner_style_hides_it_while_empty_and_sets_no_colour():
    assert PAGE_STYLE.count(TOOLBAR_STYLE) == 1
    assert f".{BANNER_CLASS}:empty {{ display: none; }}" in TOOLBAR_STYLE
    spacing = PAGE_STYLE.index(PAGE_SPACING)
    assert spacing < PAGE_STYLE.index(TOOLBAR_STYLE) < PAGE_STYLE.index(NARROW_OPEN)
    for word in ("color:", "background", "@media", "url("):
        assert word not in TOOLBAR_STYLE
