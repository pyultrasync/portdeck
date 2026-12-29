"""Each services row shows its cells in header order, a phrase per forward state and one shared
placeholder for an absent value."""

import pytest
from page_harness import SERVICES, page_tree, served_page

from portdeck.forward import LIVE_STATES, LiveState
from portdeck.proxy import (
    CATALOG_BLANK,
    CATALOG_COLUMNS,
    CATALOG_LABELS,
    FORWARD_PHRASES,
    LOOPBACK_HOST,
    NO_DOCUMENT_MARK,
    build_app,
)
from portdeck.registry import Service
from portdeck.settings import Settings

SPARSE = Service(
    name="sample-sparse",
    context="invented-ctx-east",
    namespace="demo",
    target="svc/sample-sparse",
    remote_port=8080,
    local_port=18082,
    openapi_path=None,
    environment="dev",
    read_only=False,
)
RUNNING = {"demo-orders": LiveState("running", "kubectl reported forwarding")}


def _app(tmp_path, snapshot):
    return build_app(
        (SERVICES[0], SPARSE),
        Settings(port=9123, registry_path=tmp_path / "services.toml"),
        live=lambda: snapshot,
        page_forward=(lambda s: None, lambda s: None),
    )


def _elements(node: dict):
    for child in node["children"]:
        if isinstance(child, dict):
            yield child
            yield from _elements(child)


def _text(node: dict) -> str:
    return "".join(c if isinstance(c, str) else _text(c) for c in node["children"])


def _catalog(app) -> dict:
    tree = page_tree(served_page(app).text)
    return next(e for e in _elements(tree) if e["attrs"].get("id") == "portdeck-catalog")


def _rows(app) -> list[dict]:
    tbody = next(e for e in _elements(_catalog(app)) if e["tag"] == "tbody")
    return [e for e in _elements(tbody) if e["tag"] == "tr"]


def _cell(row: dict, col: str) -> dict:
    return next(
        e for e in _elements(row) if e["tag"] == "td" and e["attrs"].get("data-col") == col
    )


def _part(cell: dict, name: str) -> str:
    return _text(
        next(
            c
            for c in cell["children"]
            if isinstance(c, dict) and c["attrs"].get("data-part") == name
        )
    )


def test_one_row_per_service_cells_in_header_order(tmp_path):
    """Fails when a service lacks a row, or cells or headers leave the column order."""
    app = _app(tmp_path, {})
    rows = _rows(app)
    assert len(rows) == 2
    for row in rows:
        cols = tuple(e["attrs"].get("data-col") for e in _elements(row) if e["tag"] == "td")
        assert cols == CATALOG_COLUMNS
    thead = next(e for e in _elements(_catalog(app)) if e["tag"] == "thead")
    heads = [_text(e) for e in _elements(thead) if e["tag"] == "th"]
    assert heads == [CATALOG_LABELS[c] for c in CATALOG_COLUMNS]


def test_populated_row_shows_each_value(tmp_path):
    """Fails when a populated row drops or changes a value, or blanks the wrong part."""
    row = _rows(_app(tmp_path, RUNNING))[0]
    assert _text(_cell(row, "namespace")) == "demo"
    assert _text(_cell(row, "service")) == "demo-orders"
    assert _text(_cell(row, "environment")) == "dev"
    forward, document = _cell(row, "forward"), _cell(row, "document")
    assert _part(forward, "state") == FORWARD_PHRASES["running"]
    assert forward["attrs"]["title"] == "running"
    assert _part(forward, "reason") == CATALOG_BLANK
    assert _part(document, "outcome") == CATALOG_BLANK
    assert _part(document, "count") == CATALOG_BLANK


def test_missing_values_show_the_shared_placeholder(tmp_path):
    """Fails when an absent value shows as empty, a null word or a different placeholder."""
    rows = _rows(_app(tmp_path, {}))
    forward, document = _cell(rows[1], "forward"), _cell(rows[1], "document")
    assert _part(forward, "state") == CATALOG_BLANK
    assert _part(forward, "reason") == CATALOG_BLANK
    assert "title" not in forward["attrs"]
    assert _part(document, "outcome") == NO_DOCUMENT_MARK
    assert _part(document, "count") == CATALOG_BLANK
    for row in rows:
        for element in _elements(row):
            attrs = element["attrs"]
            value_cell = element["tag"] == "td" and attrs.get("data-col") != "action"
            if "data-part" in attrs or value_cell:
                assert _text(element).strip() not in {"", "None", "null", "undefined"}


@pytest.mark.parametrize("state", LIVE_STATES)
def test_every_modelled_state_reads_as_its_phrase(tmp_path, state):
    """Fails when a forward state shows its raw word instead of its phrase, or loses the title."""
    row = _rows(_app(tmp_path, {"demo-orders": LiveState(state, "invented reason")}))[0]
    forward = _cell(row, "forward")
    assert _part(forward, "state") == FORWARD_PHRASES[state]
    assert _part(forward, "state") != state
    assert forward["attrs"]["title"] == state


def test_row_shows_no_local_address_target_or_context(tmp_path):
    """Fails when a row's text reveals its local address or port, target or context."""
    rows = _rows(_app(tmp_path, RUNNING))
    for row, service in zip(rows, (SERVICES[0], SPARSE), strict=True):
        shown = _text(row)
        for hidden in (
            f"{LOOPBACK_HOST}:{service.local_port}",
            str(service.local_port),
            service.target,
            service.context,
        ):
            assert hidden not in shown
