"""The parsed page declares its language, holds its one h1 in the rail, opens each section and
panel with a lower heading and scopes its table."""

from pathlib import Path

import pytest
from page_harness import SERVICES, page_tree, served_page

from portdeck.proxy import _page, build_app
from portdeck.settings import Settings

SETTINGS = Settings(port=9123, registry_path=Path("/nonexistent"))

HEADINGS = ("h1", "h2", "h3", "h4", "h5", "h6")


def _children(node: dict) -> list[dict]:
    return [c for c in node["children"] if isinstance(c, dict)]


def _elements(node: dict):
    for child in _children(node):
        yield child
        yield from _elements(child)


def _text(node: dict) -> str:
    return "".join(c if isinstance(c, str) else _text(c) for c in node["children"])


def _served() -> str:
    return served_page(build_app(SERVICES, SETTINGS)).text


def _full() -> str:
    return _page(
        "invented-token",
        SERVICES,
        "127.0.0.1:9123",
        live={},
        listing=("invented-ctx-east",),
        add=True,
        probe=True,
        gated=True,
        refusing=True,
        end_leftovers=False,
    )


def _empty() -> str:
    return _page("invented-token", (), "127.0.0.1:9123", end_leftovers=True)


@pytest.fixture(params=(_served, _full, _empty), ids=("served", "full", "empty"))
def tree(request) -> dict:
    return page_tree(request.param())


def _tagged(node: dict, tag: str) -> list[dict]:
    return [e for e in _elements(node) if e["tag"] == tag]


def _catalog(tree: dict) -> dict:
    sections = _tagged(tree, "section")
    assert sections
    assert sections[0]["attrs"].get("id") == "portdeck-catalog"
    return sections[0]


def test_the_page_root_is_one_html_element_in_english(tree):
    htmls = _tagged(tree, "html")
    assert len(htmls) == 1
    assert _children(tree) == htmls
    assert htmls[0]["attrs"]["lang"] == "en"


def test_each_section_opens_with_a_heading_and_the_rail_holds_the_one_h1(tree):
    catalog = _catalog(tree)
    for section in _tagged(tree, "section"):
        first = _children(section)[0]
        if section is catalog:
            assert first["attrs"].get("id") == "portdeck-services-head"
            first = _children(first)[0]
        assert first["tag"] in HEADINGS
        assert _text(first).strip()
    h1s = _tagged(tree, "h1")
    assert len(h1s) == 1
    assert _text(h1s[0]) == "portdeck"
    (rail,) = [e for e in _elements(tree) if e["attrs"].get("id") == "portdeck-rail"]
    assert any(child is h1s[0] for child in _children(rail))
    assert _children(_children(catalog)[0])[0]["tag"] == "h2"


def _panels(tree: dict) -> dict[str, dict]:
    return {
        e["attrs"]["id"]: e for e in _elements(tree) if e["attrs"].get("role") == "tabpanel"
    }


def _first_heading(node: dict) -> dict | None:
    return next((e for e in _elements(node) if e["tag"] in HEADINGS), None)


def test_each_panel_opens_with_an_h2(tree):
    panels = _panels(tree)
    for panel in panels.values():
        heading = _first_heading(panel)
        if heading is not None:
            assert heading["tag"] == "h2"
    assert _first_heading(panels["portdeck-panel-services"]) is not None
    full = _panels(page_tree(_full()))
    heading = _first_heading(full["portdeck-panel-discovery"])
    assert heading is not None
    assert heading["tag"] == "h2"


def test_the_full_page_sections_come_in_order():
    tree = page_tree(_full())
    ids = tuple(s["attrs"].get("id") for s in _tagged(tree, "section"))
    assert ids == (
        "portdeck-catalog",
        "portdeck-edit",
        "portdeck-history",
        "portdeck-free",
        "portdeck-source",
        "portdeck-listing",
        "portdeck-batch",
        "portdeck-add",
        "portdeck-add-address",
        "portdeck-add-address-list",
    )


def test_the_services_table_is_described_by_the_summary(tree):
    catalog = _catalog(tree)
    tables = _tagged(catalog, "table")
    assert len(tables) == 1
    assert tables[0]["attrs"]["aria-describedby"] == "portdeck-summary"
    assert not _tagged(catalog, "caption")
    summaries = [e for e in _elements(catalog) if e["attrs"].get("id") == "portdeck-summary"]
    assert len(summaries) == 1
    assert _text(summaries[0]).strip()


def test_every_header_cell_is_scoped_to_its_column(tree):
    heads = _tagged(tree, "th")
    assert len(heads) in (5, 6)
    for head in heads:
        assert head["attrs"].get("scope") == "col"
