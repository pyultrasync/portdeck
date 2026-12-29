"""Every services-table cell names its column, and the page scripts find a cell only by that name,
run through tests/page_harness.py; kubectl is reached only through the one fake in
tests/conftest.py."""

import re

import pytest
from page_harness import SERVICES, page_tree, run_page, served_page

from portdeck import cli
from portdeck.proxy import (
    ADD_SCRIPT,
    CATALOG_COLUMNS,
    FILTER_SCRIPT,
    READ_ONLY_MARK,
    REFUSED_ROW,
    build_app,
)
from portdeck.settings import Settings

CATALOG_SCRIPT_OPEN = '<script id="portdeck-catalog-script">'


def _elements(node: dict):
    for child in node["children"]:
        if isinstance(child, dict):
            yield child
            yield from _elements(child)


def _text(node: dict) -> str:
    return "".join(c if isinstance(c, str) else _text(c) for c in node["children"])


def _serve(tmp_path):
    return build_app(SERVICES, Settings(port=9123, registry_path=tmp_path / "services.toml"))


def _controls(tmp_path):
    settings = Settings(port=9123, registry_path=tmp_path / "services.toml", page_forward=True)
    return build_app(
        SERVICES, settings, live=dict, page_forward=(lambda s: None, lambda s: None)
    )


def _add_app(tmp_path, controls):
    f = tmp_path / "services.toml"
    f.write_text(cli.EMPTY_SERVICES)
    extra = {}
    if controls:
        extra = {"live": dict, "page_forward": (lambda s: None, lambda s: None)}
    settings = Settings(
        port=9123, registry_path=f, page_add_service=True, page_forward=controls
    )
    return build_app(SERVICES, settings, services_file=f, **extra)


def _catalog_rows(tree: dict) -> list[dict]:
    catalog = next(
        e for e in _elements(tree)
        if e["tag"] == "section" and e["attrs"].get("id") == "portdeck-catalog"
    )
    tbody = next(e for e in _elements(catalog) if e["tag"] == "tbody")
    return [e for e in tbody["children"] if isinstance(e, dict) and e["tag"] == "tr"]


def test_column_names_are_fixed():
    """Fails if the column names drift or no longer match the table's column count."""
    assert CATALOG_COLUMNS == (
        "namespace", "service", "environment", "forward", "document", "action"
    )
    assert len(set(CATALOG_COLUMNS)) == 6


@pytest.mark.parametrize(
    ("make", "width"), [(_serve, 5), (_controls, 6)], ids=("serve", "controls")
)
def test_every_served_catalog_cell_names_its_column(tmp_path, make, width):
    """Fails if a first-paint catalog cell lacks its data-col or names the wrong column."""
    rows = _catalog_rows(page_tree(served_page(make(tmp_path)).text))
    assert len(rows) == len(SERVICES)
    for row, service in zip(rows, SERVICES, strict=True):
        cells = [c for c in row["children"] if isinstance(c, dict) and c["tag"] == "td"]
        assert [c["attrs"].get("data-col") for c in cells] == list(CATALOG_COLUMNS[:width])
        service_cell = next(c for c in cells if c["attrs"]["data-col"] == "service")
        assert _text(service_cell) == service.name


@pytest.mark.parametrize("controls", [False, True], ids=("serve", "controls"))
def test_a_page_added_row_names_its_columns(tmp_path, controls):
    """Fails if a row the page adds lacks a cell's data-col or names the wrong column."""
    steps = (
        'addRow({name: "invented-new", environment: "dev"});\n'
        'emit($$("#portdeck-catalog tbody tr").map((row) =>'
        ' row.querySelectorAll("td").map((cell) => cell.getAttribute("data-col"))));\n'
    )
    out = run_page(_add_app(tmp_path, controls), {}, steps)
    width = 6 if controls else 5
    rows = out["result"]
    assert len(rows) == len(SERVICES) + 1
    for row in rows:
        assert row == list(CATALOG_COLUMNS[:width])


def test_catalog_cell_finds_a_cell_by_name(tmp_path):
    """Fails if catalogCell does not return the named cell of the given row."""
    steps = (
        'emit(["service", "environment"].map((c) =>'
        ' catalogCell($$("#portdeck-catalog tbody tr")[1], c).textContent));\n'
    )
    out = run_page(_serve(tmp_path), {}, steps)
    assert out["result"] == ["sample-billing", "staging " + READ_ONLY_MARK]


def test_catalog_readers_never_select_by_position(tmp_path):
    """Fails if a catalog reader selects a cell by position or uses a name not in CATALOG_COLUMNS."""
    page = served_page(_serve(tmp_path)).text
    catalog_script = page.split(CATALOG_SCRIPT_OPEN, 1)[1].split("</script>", 1)[0]
    segments = (catalog_script, FILTER_SCRIPT, REFUSED_ROW, ADD_SCRIPT)
    for segment in segments:
        assert ".cells" not in segment
        assert "nth-child" not in segment
    joined = "\n".join(segments)
    names = set(re.findall(r'catalog(?:Cell|Part)\([^,()]+, "([a-z]+)"', joined))
    assert names == {"namespace", "service", "forward", "document"}
    parts = set(re.findall(r'catalogPart\([^,()]+, "[a-z]+", "([a-z]+)"\)', joined))
    assert parts == {"state", "reason", "outcome", "count"}
    assert names <= set(CATALOG_COLUMNS)
    assert "cell.dataset.col = column;" in ADD_SCRIPT
