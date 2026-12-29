"""The services table's five columns: forward holds state and reason, the API document cell
holds outcome and operation count, each value in its own named span, rewritten in place.
kubectl is reached only through the one fake in tests/conftest.py."""

import json
from pathlib import Path

import pytest
from page_harness import DOC, SERVICES, page_tree, run_page, served_page

from portdeck import forward
from portdeck.forward import LiveState
from portdeck.proxy import (
    CATALOG_COLUMNS,
    CATALOG_EVERY_MS,
    CATALOG_LOADED,
    CATALOG_VIEW,
    FORWARD_PHRASES,
    FREE_LABEL,
    HISTORY_LABEL,
    READ_ONLY_MARK,
    build_app,
)
from portdeck.settings import Settings

SERVE = Settings(port=9123, registry_path=Path("/nonexistent"))
ON = Settings(port=9123, registry_path=Path("/nonexistent"), page_forward=True)
SNAPSHOT = {"demo-orders": LiveState("running", forward.REASON_FORWARDING)}
RUNNING = {"name": "demo-orders", "state": "running", "reason": forward.REASON_FORWARDING}
LOGIN = {"name": "sample-billing", "state": "needs-login", "reason": forward.REASON_LOGIN_EXPIRED}
STOPPED = {"name": "demo-orders", "state": "stopped", "reason": forward.REASON_EXITED}
ROUTES = {"GET /status": [[200, [RUNNING, LOGIN]]], "GET /spec/demo-orders": [[200, DOC]]}
PARTS = {"forward": ["state", "reason"], "document": ["outcome", "count"]}
TICK = f"await tick({CATALOG_EVERY_MS});\n"


def _controls():
    return build_app(
        SERVICES, ON, live=lambda: SNAPSHOT, page_forward=(lambda s: None, lambda s: None)
    )


def _serve():
    return build_app(SERVICES, SERVE)


def _elements(node: dict):
    for child in node["children"]:
        if isinstance(child, dict):
            yield child
            yield from _elements(child)


def _text(node: dict) -> str:
    return "".join(c if isinstance(c, str) else _text(c) for c in node["children"])


def _catalog(html: str) -> dict:
    return next(
        e for e in _elements(page_tree(html)) if e["attrs"].get("id") == "portdeck-catalog"
    )


def _kids(node: dict, tag: str) -> list[dict]:
    return [c for c in node["children"] if isinstance(c, dict) and c["tag"] == tag]


@pytest.mark.parametrize(("make", "width"), [(_serve, 5), (_controls, 6)], ids=("serve", "up"))
def test_the_header_names_the_five_columns(kubectl, make, width):
    """Fails if the header texts drift from service, environment, forward, API document, action."""
    catalog = _catalog(served_page(make()).text)
    heads = [_text(th) for th in _elements(catalog) if th["tag"] == "th"]
    assert heads == [
        "namespace", "service", "environment", "forward", "API document", "action"
    ][:width]
    assert kubectl.calls == []


@pytest.mark.parametrize(("make", "width"), [(_serve, 5), (_controls, 6)], ids=("serve", "up"))
def test_first_paint_cells_and_their_named_parts(kubectl, make, width):
    """Fails if a first-paint row lacks a column, or a merged cell lacks its two named parts."""
    catalog = _catalog(served_page(make()).text)
    tbody = next(e for e in _elements(catalog) if e["tag"] == "tbody")
    rows = _kids(tbody, "tr")
    assert len(rows) == len(SERVICES)
    for row in rows:
        cells = _kids(row, "td")
        assert [c["attrs"].get("data-col") for c in cells] == list(CATALOG_COLUMNS[:width])
        for cell in cells:
            column = cell["attrs"]["data-col"]
            if column in PARTS:
                spans = [s["attrs"].get("data-part") for s in _kids(cell, "span")]
                assert spans == PARTS[column]
    assert kubectl.calls == []


def test_one_read_fills_each_part_and_the_merged_text(kubectl):
    """Fails if a /status read or a document load misses its part or joins them other than by
    one space."""
    steps = (
        "await settle();\n"
        + TICK
        + "emit({environment: cellText(1, 'environment'),"
        " state: partText(0, 'forward', 'state'), reason: partText(0, 'forward', 'reason'),"
        " forward: cellText(0, 'forward'), outcome: partText(0, 'document', 'outcome'),"
        " count: partText(0, 'document', 'count'), document: cellText(0, 'document')});\n"
    )
    out = run_page(_controls(), ROUTES, steps)
    assert out["errors"] == []
    result = out["result"]
    phrase = FORWARD_PHRASES["running"]
    assert result["environment"] == "staging " + READ_ONLY_MARK
    assert result["state"] == phrase
    assert result["reason"] == forward.REASON_FORWARDING
    assert result["forward"] == phrase + " " + forward.REASON_FORWARDING
    assert result["outcome"] == CATALOG_LOADED
    assert result["count"] == "3"
    assert result["document"] == f"{CATALOG_LOADED} 3 {HISTORY_LABEL} {FREE_LABEL} {CATALOG_VIEW}"
    assert kubectl.calls == []


def test_reads_rewrite_only_the_parts_in_place(kubectl):
    """Fails if a /status read or document load replaces a row, cell or part instead of its
    text, or changes the service or environment cell."""
    steps = (
        "const rows = $$('#portdeck-catalog tbody tr');\n"
        "const cells = rows[0].querySelectorAll('td');\n"
        "const spans = rows[0].querySelectorAll('span[data-part]');\n"
        "const fixed = () => [cellText(0, 'service'), cellText(0, 'environment')];\n"
        "const parts = () => spans.map((s) => s.textContent);\n"
        "await settle();\n"
        + TICK
        + "const before = {fixed: fixed(), parts: parts()};\n"
        f"route('GET /status', [[200, {json.dumps([STOPPED, LOGIN])}]]);\n"
        + TICK
        + TICK
        + "const now = $$('#portdeck-catalog tbody tr');\n"
        "const nowCells = now[0].querySelectorAll('td');\n"
        "const nowSpans = now[0].querySelectorAll('span[data-part]');\n"
        "emit({before, after: {fixed: fixed(), parts: parts()},"
        " count: [rows.length, now.length],"
        " rows: rows.every((r, i) => r === now[i]),"
        " cells: cells.length === nowCells.length && cells.every((c, i) => c === nowCells[i]),"
        " spans: spans.length === nowSpans.length && spans.every((s, i) => s === nowSpans[i]),"
        " names: spans.map((s) => s.getAttribute('data-part'))});\n"
    )
    out = run_page(_controls(), ROUTES, steps)
    assert out["errors"] == []
    result = out["result"]
    assert result["count"] == [len(SERVICES), len(SERVICES)]
    assert result["rows"] is True
    assert result["cells"] is True
    assert result["spans"] is True
    assert result["names"] == ["state", "reason", "outcome", "count", "history", "free"]
    before, after = result["before"], result["after"]
    assert after["fixed"] == before["fixed"] == ["demo-orders", "dev"]
    assert before["parts"][:2] == [FORWARD_PHRASES["running"], forward.REASON_FORWARDING]
    assert after["parts"][:2] == [FORWARD_PHRASES["stopped"], forward.REASON_EXITED]
    assert before["parts"][2:] == [CATALOG_LOADED, "3", " " + HISTORY_LABEL, " " + FREE_LABEL]
    assert after["parts"][2:] != before["parts"][2:]
    assert kubectl.calls == []


def test_the_filter_still_reads_the_service_cell(kubectl):
    """Fails if the name filter stops matching on the service cell after the merge."""
    visible = (
        '$$("#portdeck-catalog tbody tr")'
        '.flatMap((r, i) => (r.hidden ? [] : [cellText(i, "service")]))'
    )
    steps = (
        "await settle();\n"
        + TICK
        + 'await typeInto($("#portdeck-filter"), "billing");\n'
        "emit(" + visible + ");\n"
    )
    out = run_page(_controls(), ROUTES, steps)
    assert out["errors"] == []
    assert out["result"] == ["sample-billing"]
    assert kubectl.calls == []
