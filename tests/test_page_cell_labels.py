"""Services-table cells carry their column's label, run through tests/page_harness.py; kubectl
is reached only through the one fake in tests/conftest.py."""

import pytest
from page_harness import SERVICES, page_tree, run_page, served_page

from portdeck import cli
from portdeck.proxy import (
    CATALOG_COLUMNS,
    CATALOG_LABELS,
    NARROW_OPEN,
    PAGE_STYLE,
    build_app,
)
from portdeck.settings import Settings

EMIT_LABELS = (
    'emit($$("#portdeck-catalog tbody tr").map((row) =>'
    ' row.querySelectorAll("td").map((cell) =>'
    ' [cell.getAttribute("data-col"), cell.getAttribute("data-label")])));\n'
)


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


def _heads(html: str) -> list[str]:
    catalog = next(
        e for e in _elements(page_tree(html))
        if e["tag"] == "section" and e["attrs"].get("id") == "portdeck-catalog"
    )
    return [_text(e) for e in _elements(catalog) if e["tag"] == "th"]


def _expected(width: int) -> list[list[str]]:
    return [[c, CATALOG_LABELS[c]] for c in CATALOG_COLUMNS[:width]]


def test_labels_follow_the_columns():
    """Fails if CATALOG_LABELS names other columns or a different order than CATALOG_COLUMNS."""
    assert tuple(CATALOG_LABELS) == CATALOG_COLUMNS


@pytest.mark.parametrize(
    ("make", "width"), [(_serve, 5), (_controls, 6)], ids=("serve", "controls")
)
def test_header_text_comes_from_the_labels(kubectl, tmp_path, make, width):
    """Fails if the services-table header text differs from CATALOG_LABELS."""
    heads = _heads(served_page(make(tmp_path)).text)
    assert heads == [CATALOG_LABELS[c] for c in CATALOG_COLUMNS[:width]]
    assert kubectl.calls == []


@pytest.mark.parametrize(
    ("make", "width"), [(_serve, 5), (_controls, 6)], ids=("serve", "controls")
)
def test_first_paint_cells_carry_their_column_label(kubectl, tmp_path, make, width):
    """Fails if a first-paint cell lacks its data-label or its label differs from the header."""
    app = make(tmp_path)
    out = run_page(app, {}, EMIT_LABELS)
    assert out["errors"] == []
    rows = out["result"]
    assert len(rows) == len(SERVICES)
    heads = _heads(served_page(app).text)
    for row in rows:
        assert row == _expected(width)
        assert [label for _, label in row] == heads
    assert kubectl.calls == []


@pytest.mark.parametrize("controls", [False, True], ids=("serve", "controls"))
def test_a_page_added_row_carries_its_labels(tmp_path, controls):
    """Fails if a row the page adds lacks a cell's data-label or carries the wrong one."""
    steps = 'addRow({name: "invented-new", environment: "dev"});\n' + EMIT_LABELS
    out = run_page(_add_app(tmp_path, controls), {}, steps)
    width = 6 if controls else 5
    rows = out["result"]
    assert len(rows) == len(SERVICES) + 1
    assert rows[-1] == _expected(width)


def test_narrow_rule_shows_each_label():
    """Fails if the phone-width block stops showing labels or hides the header from readers."""
    block = PAGE_STYLE.split(NARROW_OPEN, 1)[1].split("\n}\n", 1)[0]
    before = [line for line in block.splitlines() if "::before" in line]
    assert len(before) == 1
    selector, declarations = before[0].split("{", 1)
    assert selector.strip() == "#portdeck-catalog td[data-label]::before"
    assert "content: attr(data-label)" in declarations
    assert any(
        line.strip().startswith("#portdeck-catalog thead") and "clip-path" in line
        for line in block.splitlines()
    )
    assert "display: none" not in block
