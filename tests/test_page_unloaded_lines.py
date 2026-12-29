"""The page prints no per-service unloaded-document line under serve or up, and the table cells
are unchanged. kubectl is reached only through the one fake in tests/conftest.py."""

import json
from pathlib import Path

import pytest
from page_harness import DOC, SERVICES, run_page, served_page

from portdeck import forward
from portdeck.proxy import (
    CATALOG_BLANK,
    CATALOG_EVERY_MS,
    CATALOG_LOAD_AGAIN,
    CATALOG_LOADED,
    CATALOG_NOT_LOADED,
    READ_ONLY_MARK,
    REASON_NOT_STARTED,
    REFUSED_ROW_LINE,
    SPEC_FINAL_STATUS,
    STATUS_NOT_STARTED,
    build_app,
)
from portdeck.settings import Settings

PLAIN = Settings(port=9123, registry_path=Path("/nonexistent"))
PASS = Settings(port=9123, registry_path=Path("/nonexistent"), refuse_not_forwarded=False)
ON = Settings(port=9123, registry_path=Path("/nonexistent"), page_forward=True)
LINES = (
    '$$("p").filter((p) => p.parentElement.id !== "portdeck-empty-card")'
    '.map((p) => p.textContent).filter((t) => t !== "")'
)
NAMED = ("environment", "forward", "reason", "document", "operations")
STEPS = (
    "await settle();\n"
    f"await tick({CATALOG_EVERY_MS});\n"
    'const PARTS = {"forward": ["forward", "state"], "reason": ["forward", "reason"],'
    ' "document": ["document", "outcome"], "operations": ["document", "count"]};\n'
    "emit({rows: [0, 1].map((i) => Object.fromEntries("
    + json.dumps(list(NAMED))
    + ".map((c) => [c, c in PARTS ? partText(i, ...PARTS[c]) : cellText(i, c)]))), lines: "
    + LINES
    + ', load: $("#portdeck-load") === null});\n'
)
REFUSAL = "refused: sample-billing document has no openapi key"
UP_STATUS = {
    "GET /status": [[200, [
        {"name": "demo-orders", "state": "running", "reason": forward.REASON_FORWARDING},
        {"name": "sample-billing", "state": STATUS_NOT_STARTED, "reason": REASON_NOT_STARTED},
    ]]],
    "GET /spec/demo-orders": [[200, json.dumps(DOC)]],
}


def test_serve_prints_no_unloaded_line_and_keeps_the_cells(kubectl):
    """Fails if serve prints a line for an unloaded document or changes a table cell."""
    routes = {
        "GET /status": [[200, []]],
        "GET /spec/demo-orders": [[200, json.dumps(DOC)]],
        "GET /spec/sample-billing": [[SPEC_FINAL_STATUS, REFUSAL]],
    }
    out = run_page(build_app(SERVICES, PLAIN), routes, STEPS)
    assert out["errors"] == []
    result = out["result"]
    assert result["lines"] == []
    assert result["load"] is True
    assert [result["rows"][0]["document"], result["rows"][0]["operations"]] == [CATALOG_LOADED, "3"]
    assert [result["rows"][1][c] for c in NAMED] == [
        "staging " + READ_ONLY_MARK,
        CATALOG_BLANK,
        CATALOG_BLANK,
        CATALOG_NOT_LOADED + REFUSAL + " " + CATALOG_LOAD_AGAIN,
        CATALOG_BLANK,
    ]
    assert kubectl.calls == []


def test_up_prints_no_unloaded_line_for_a_forward_not_started(kubectl):
    """Fails if up prints a line for a forward not started or changes its row's cells."""
    out = run_page(build_app(SERVICES, PLAIN, live=dict), UP_STATUS, STEPS)
    assert out["errors"] == []
    result = out["result"]
    assert result["lines"] == []
    assert result["load"] is True
    row = result["rows"][1]
    assert row["environment"] == "staging " + READ_ONLY_MARK
    assert row["reason"] == REASON_NOT_STARTED
    assert row["document"] == REFUSED_ROW_LINE + STATUS_NOT_STARTED
    assert row["operations"] == CATALOG_BLANK
    assert kubectl.calls == []


def test_up_without_refusal_keeps_the_reason_in_the_document_cell(kubectl):
    """Fails if up with refusal off loses the document cell's reason or prints a line."""
    out = run_page(build_app(SERVICES, PASS, live=dict), UP_STATUS, STEPS)
    result = out["result"]
    assert result["lines"] == []
    row = result["rows"][1]
    assert row["reason"] == REASON_NOT_STARTED
    assert row["document"] == CATALOG_NOT_LOADED + REASON_NOT_STARTED + " " + CATALOG_LOAD_AGAIN
    assert kubectl.calls == []


@pytest.mark.parametrize(
    ("settings", "live"), [(PLAIN, None), (PLAIN, dict), (PASS, dict), (ON, dict)]
)
def test_no_page_carries_the_line_machinery(settings, live):
    """Fails if any served page still holds the line container or the code that filled it."""
    page_forward = (lambda s: None, lambda s: None) if settings is ON else None
    app = build_app(SERVICES, settings, live=live, page_forward=page_forward)
    page = served_page(app).text
    for gone in ("portdeck-load", 'c.title + ": "', "clearReason", "const lines"):
        assert gone not in page


def test_the_design_names_no_unloaded_line():
    """Fails if the design no longer says the page prints no per-service line."""
    text = (Path(__file__).resolve().parents[1] / "docs" / "DESIGN.md").read_text()
    assert "prints no per-service line of its own" in " ".join(text.split())
