"""The services tab's empty lines, run in Node through tests/page_harness.py."""

import json
from pathlib import Path

from page_harness import DOC, SERVICES, page_tree, run_page, served_page

from portdeck import cli
from portdeck.proxy import (
    CATALOG_EMPTY_ELEMENT,
    CATALOG_EMPTY_ID,
    CATALOG_NO_MATCH_CLOSE,
    CATALOG_NO_MATCH_OPEN,
    EMPTY_CARD_BUTTON,
    EMPTY_CARD_ELEMENT,
    EMPTY_CARD_LINE,
    EMPTY_CARD_TITLE,
    FREE_SECTION,
    HISTORY_SECTION,
    LOAD_EVERY_MS,
    VIEWER_EMPTY,
    VIEWER_EMPTY_ELEMENT,
    VIEWER_EMPTY_ID,
    VIEWER_HEADING,
    build_app,
)
from portdeck.settings import Settings

ROOT = Path(__file__).resolve().parents[1]
SETTINGS = Settings(port=9123, registry_path=Path("/nonexistent"))
LINE = '$("#portdeck-catalog-empty").textContent'
VIEWER = (
    '({text: $("#portdeck-viewer-empty").textContent,'
    ' hidden: $("#portdeck-viewer-empty").getAttribute("hidden") !== null})'
)


def _elements(node):
    for child in node["children"]:
        if isinstance(child, dict):
            yield child
            yield from _elements(child)


def test_the_wording_is_exact_and_distinct():
    assert CATALOG_NO_MATCH_OPEN == 'No services match "'
    assert CATALOG_NO_MATCH_CLOSE == '".'
    assert VIEWER_EMPTY == (
        "No API document is loaded yet. Start a forward and its document loads here."
    )
    assert f'id="{CATALOG_EMPTY_ID}"' in CATALOG_EMPTY_ELEMENT
    assert f'id="{VIEWER_EMPTY_ID}"' in VIEWER_EMPTY_ELEMENT
    assert VIEWER_EMPTY in VIEWER_EMPTY_ELEMENT


def test_the_lines_sit_below_the_table_and_above_the_viewer():
    page = served_page(build_app(SERVICES, SETTINGS)).text
    assert (
        "</table>\n"
        + EMPTY_CARD_ELEMENT
        + CATALOG_EMPTY_ELEMENT
        + "</section>\n"
        + HISTORY_SECTION
        + FREE_SECTION
        + VIEWER_HEADING
        + VIEWER_EMPTY_ELEMENT
        + '<div id="app"></div>\n'
    ) in page
    assert page.count(f'id="{CATALOG_EMPTY_ID}"') == 1
    assert page.count(f'id="{VIEWER_EMPTY_ID}"') == 1


def test_no_services_leaves_the_line_empty():
    steps = (
        "const first = " + LINE + ";\n"
        'await typeInto($("#portdeck-filter"), "x");\n'
        "emit({first, typed: " + LINE + "});"
    )
    out = run_page(build_app((), SETTINGS), {}, steps)
    assert out["errors"] == []
    assert out["result"] == {"first": "", "typed": ""}


def test_the_no_services_line_clears_when_a_row_is_added(tmp_path):
    f = tmp_path / "services.toml"
    f.write_text(cli.EMPTY_SERVICES)
    settings = Settings(port=9123, registry_path=f, page_add_service=True)
    entry = {"namespace": "demo", "name": "invented-new", "environment": "dev"}
    steps = (
        "const before = " + LINE + ";\n"
        "addRow(" + json.dumps(entry) + ");\n"
        "emit({before, after: " + LINE + "});"
    )
    out = run_page(build_app((), settings, services_file=f), {}, steps)
    assert out["errors"] == []
    assert out["result"] == {"before": "", "after": ""}


def test_a_filter_matching_nothing_shows_the_no_match_line():
    steps = (
        'const box = $("#portdeck-filter");\n'
        "const first = " + LINE + ";\n"
        'await typeInto(box, "zzz-none");\n'
        "const none = " + LINE + ";\n"
        'await typeInto(box, "billing");\n'
        "const some = " + LINE + ";\n"
        'await typeInto(box, "");\n'
        "emit({first, none, some, cleared: " + LINE + "});"
    )
    out = run_page(build_app(SERVICES, SETTINGS), {}, steps)
    assert out["errors"] == []
    assert out["result"] == {
        "first": "",
        "none": CATALOG_NO_MATCH_OPEN + "zzz-none" + CATALOG_NO_MATCH_CLOSE,
        "some": "",
        "cleared": "",
    }


def test_the_viewer_line_shows_until_a_document_loads():
    routes = {f"GET /spec/{s.name}": [[502, "upstream down"], [200, DOC]] for s in SERVICES}
    routes["GET /status"] = [[200, []]]
    steps = (
        "const before = " + VIEWER + ";\n"
        "await tick(" + str(LOAD_EVERY_MS) + ");\n"
        "emit({before, after: " + VIEWER + "});"
    )
    out = run_page(build_app(SERVICES, SETTINGS), routes, steps)
    assert out["errors"] == []
    assert out["result"]["before"] == {"text": VIEWER_EMPTY, "hidden": False}
    assert out["result"]["after"]["hidden"] is True
    assert out["scalar"]


def test_the_viewer_line_stays_while_no_document_loads():
    routes = {
        f"GET /spec/{s.name}": [[404, "spec unavailable for invented: none"]] for s in SERVICES
    }
    routes["GET /status"] = [[200, []]]
    out = run_page(build_app(SERVICES, SETTINGS), routes, "emit(" + VIEWER + ");")
    assert out["errors"] == []
    assert out["result"] == {"text": VIEWER_EMPTY, "hidden": False}


def test_with_no_services_the_viewer_line_is_hidden():
    steps = "emit({viewer: " + VIEWER + ', app: $("#app").textContent});'
    out = run_page(build_app((), SETTINGS), {}, steps)
    assert out["errors"] == []
    assert out["result"]["viewer"]["hidden"] is True
    assert out["result"]["app"] == ""


def test_the_design_describes_the_lines():
    design = " ".join((ROOT / "docs" / "DESIGN.md").read_text().split())
    for phrase in (
        'No services match "<typed text>".',
        VIEWER_EMPTY,
        EMPTY_CARD_TITLE,
        EMPTY_CARD_LINE,
        EMPTY_CARD_BUTTON,
        "`CATALOG_EMPTY_ELEMENT`",
        "`VIEWER_EMPTY_ELEMENT`",
        "`EMPTY_CARD_ELEMENT`",
        "`EMPTY_CARD_FIND_ELEMENT`",
    ):
        assert phrase in design


def test_the_viewer_line_is_not_a_paragraph():
    tree = page_tree(served_page(build_app(SERVICES, SETTINGS)).text)
    found = [e for e in _elements(tree) if e["attrs"].get("id") == VIEWER_EMPTY_ID]
    assert [e["tag"] for e in found] == ["div"]
