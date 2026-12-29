"""The add-service form's catalog row after an add, run through tests/page_harness.py; kubectl is
reached only through the one fake in tests/conftest.py."""

import json
from pathlib import Path

import pytest
from page_harness import SERVICES, run_page

from portdeck import cli
from portdeck.proxy import (
    ADD_DONE,
    CATALOG_BLANK,
    JOIN_SKIPPED,
    LOAD_UNREACHABLE,
    READ_ONLY_MARK,
    build_app,
)
from portdeck.settings import Settings

ROOT = Path(__file__).resolve().parent.parent
ENTRY = {
    "name": "invented-new",
    "context": "invented-ctx-east",
    "namespace": "demo",
    "target": "svc/invented-new",
    "remotePort": 8080,
    "localPort": 18090,
    "openapiPath": "/openapi.json",
    "environment": "dev",
}
PREVIEW = {
    "POST /services/preview": [
        [200, {"entry": "invented entry text", "proof": "invented-proof"}],
    ],
}
SUCCESS = [[200, ADD_DONE + "invented-new"]]
STEPS = (
    "const before = rowTexts();\n"
    "const entry = " + json.dumps(ENTRY) + ";\n"
    "$$('#portdeck-add input[data-field]').forEach((input) => {"
    " input.value = String(entry[input.dataset.field] ?? ''); });\n"
    "await click($('#portdeck-add-preview'));\n"
    "const enabled = !$('#portdeck-add-confirm').disabled;\n"
    "await click($('#portdeck-add-confirm'));\n"
    "emit({ before, after: rowTexts(), enabled,"
    " answer: $('#portdeck-add-answer').textContent });\n"
)


def _app(services, tmp_path, controls=False):
    f = tmp_path / "services.toml"
    f.write_text(cli.EMPTY_SERVICES)
    extra = {}
    if controls:
        extra = {"live": dict, "page_forward": (lambda s: None, lambda s: None)}
    settings = Settings(
        port=9123, registry_path=f, page_add_service=True, page_forward=controls
    )
    return build_app(services, settings, services_file=f, **extra)


@pytest.mark.parametrize("services", [SERVICES, ()])
def test_a_successful_add_appends_one_row(tmp_path, services):
    """Fails if a successful add does not append exactly one row, or sends any further request."""
    routes = {**PREVIEW, "POST /services/add": SUCCESS}
    out = run_page(_app(services, tmp_path), routes, STEPS)
    result = out["result"]
    assert result["enabled"] is True
    before = result["before"]
    assert result["after"] == before + [["demo", "invented-new", "dev " + READ_ONLY_MARK] + [CATALOG_BLANK] * 2]
    assert len(before) == len(services)
    assert result["answer"] == "service added: invented-new"
    posts = [c["path"] for c in out["calls"] if c["method"] == "POST"]
    assert posts == ["/services/preview", "/services/add"]
    assert out["calls"][-1]["path"] == "/services/add"


@pytest.mark.parametrize(
    "add",
    [
        [[409, "refused: changed: invented reason"]],
        [[422, "refused: invalid: invented reason"]],
        [[200, ADD_DONE + "invented-new; " + JOIN_SKIPPED]],
        None,
    ],
)
def test_a_failed_add_adds_no_row(tmp_path, add):
    """Fails if a refused, joined-later or unanswered add changes the catalog table."""
    routes = dict(PREVIEW)
    if add is not None:
        routes["POST /services/add"] = add
    result = run_page(_app(SERVICES, tmp_path), routes, STEPS)["result"]
    assert result["after"] == result["before"]
    assert result["answer"] == (LOAD_UNREACHABLE if add is None else add[0][1])


def test_the_added_row_fills_every_column_under_controls(tmp_path):
    """Fails if the added row lacks its start control when controls are shown."""
    routes = {**PREVIEW, "POST /services/add": SUCCESS}
    result = run_page(_app(SERVICES, tmp_path, controls=True), routes, STEPS)["result"]
    blank = CATALOG_BLANK + " " + CATALOG_BLANK
    assert result["after"][-1] == [
        "demo", "invented-new", "dev " + READ_ONLY_MARK, blank, blank, "not forwarding start "]
    assert result["after"][:-1] == result["before"]


def test_the_design_describes_the_added_row():
    """Fails if docs/DESIGN.md does not describe the row appended after an add."""
    text = (ROOT / "docs" / "DESIGN.md").read_text()
    flat = " ".join(text.split())
    assert "the form appends one row for that service to the catalog table at once" in flat
    assert "with no reload and no further request" in flat
    assert "adds no row" in flat
