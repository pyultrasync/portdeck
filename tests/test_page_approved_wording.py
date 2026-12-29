"""The page and the design carry the approved wording, spelled out here as literals so a
change to a constant cannot quietly change what a person reads."""

from pathlib import Path

import pytest
from page_harness import SERVICES, page_tree, run_page, served_page

from portdeck.proxy import _page, build_app
from portdeck.settings import Settings

SETTINGS = Settings(port=9123, registry_path=Path("/nonexistent"))

DESIGN = Path(__file__).resolve().parents[1] / "docs" / "DESIGN.md"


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


VARIANTS = pytest.mark.parametrize(
    "build", (_served, _full, _empty), ids=("served", "full", "empty")
)


def test_no_match_line_names_the_typed_text():
    steps = (
        'await typeInto($("#portdeck-filter"), "zzz-none");\n'
        'const first = $("#portdeck-catalog-empty").textContent;\n'
        'await typeInto($("#portdeck-filter"), "  <b>zzz</b> ");\n'
        'const second = $("#portdeck-catalog-empty").textContent;\n'
        "emit([first, second]);"
    )
    out = run_page(build_app(SERVICES, SETTINGS), {}, steps)
    assert out["errors"] == []
    assert out["result"] == ['No services match "zzz-none".', 'No services match "<b>zzz</b>".']


def test_viewer_heading_and_placeholder():
    assert (
        "</section>\n"
        '<h2 id="portdeck-viewer-heading">API viewer</h2>\n'
        '<div id="portdeck-viewer-empty">'
        "No API document is loaded yet. Start a forward and its document loads here."
        "</div>\n"
        '<div id="app"></div>\n'
    ) in _served()


def test_filter_label():
    assert '<label>filter by name or namespace <input id="portdeck-filter"' in _served()


def test_by_hand_summary():
    assert "<summary>add a service by hand</summary>" in _full()


@VARIANTS
def test_tablist_name(build):
    tree = page_tree(build())
    (tablist,) = [e for e in _elements(tree) if e["attrs"].get("role") == "tablist"]
    assert tablist["attrs"]["aria-label"] == "Sections"


@VARIANTS
def test_discovery_panel_opens_with_heading_and_intro(build):
    tree = page_tree(build())
    (panel,) = [e for e in _elements(tree) if e["attrs"].get("id") == "portdeck-panel-discovery"]
    heading, intro = _children(panel)[:2]
    assert heading["tag"] == "h2"
    assert _text(heading) == "Discovery"
    assert intro["tag"] == "div"
    assert _text(intro) == "Find services in a cluster and add them to portdeck services."


@VARIANTS
def test_old_wording_is_gone(build):
    page = build()
    for old in (
        "No service matches the filter.",
        "filter services by name or namespace",
        "enter a service by hand",
        "portdeck views",
        ">No API document is loaded yet.<",
    ):
        assert old not in page


def test_design_records_the_approved_wording():
    text = " ".join(DESIGN.read_text().split())
    for approved in (
        'No services match "<typed text>".',
        "`API viewer`",
        "No API document is loaded yet. Start a forward and its document loads here.",
        "`filter by name or namespace`",
        "`add a service by hand`",
        "`Sections`",
        "Find services in a cluster and add them to portdeck services.",
    ):
        assert approved in text
    for old in (
        "No service matches the filter.",
        "filter services by name or namespace",
        "`No API document is loaded yet.`",
    ):
        assert old not in text
