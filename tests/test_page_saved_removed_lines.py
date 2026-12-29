"""The edit form's saved line and the remove notice clear each other on success, run through
tests/page_harness.py; kubectl is reached only through the one fake in tests/conftest.py."""

from pathlib import Path

from page_harness import DOC, SERVICES, run_page

from portdeck import cli
from portdeck.proxy import (
    EDIT_APPLY_PATH,
    EDIT_DONE,
    EDIT_PREVIEW_PATH,
    EDIT_SAVED_AS,
    REMOVE_APPLY_PATH,
    REMOVE_DONE,
    REMOVE_PREVIEW_PATH,
    REMOVE_SAVED_AS,
    build_app,
)
from portdeck.settings import Settings

COPY = "services.toml.1.bak"
BILLING = {
    "kind": "kubernetes",
    "remotePort": 8000,
    "localPort": 18081,
    "readOnly": True,
    "openapiPath": "/openapi.json",
    "openapiFile": None,
    "environment": "staging",
}
REFUSED = [[409, "refused: changed: invented\nsecond"]]
EDIT_OK = [[200, {"name": "sample-billing", "saved": COPY}]]
REMOVE_OK = [[200, {"name": "demo-orders", "saved": COPY}]]
SAVED = EDIT_DONE + "sample-billing" + EDIT_SAVED_AS + COPY
REMOVED = REMOVE_DONE + "demo-orders" + REMOVE_SAVED_AS + COPY

SAVE = (
    'await click($(\'button[data-edit="sample-billing"]\'));\n'
    'await typeInto($(\'#portdeck-edit-fields input[data-field="environment"]\'), "qa");\n'
    'await click($("#portdeck-edit-preview"));\n'
    'await click($("#portdeck-edit-save"));\n'
)
REMOVE = (
    'await click($(\'button[data-remove="demo-orders"]\'));\n'
    'await click($(\'tr[data-remove-row="demo-orders"] button[data-remove-confirm]\'));\n'
)
LINES = (
    'emit({saved: $("#portdeck-edit-answer").textContent,\n'
    '  notice: $("#portdeck-remove-answer").textContent,\n'
    "  rowAnswer: ((el) => el === null ? null : el.textContent)(\n"
    '    $(\'span[data-remove-answer="demo-orders"]\'))});\n'
)


def _routes(edit: list, remove: list) -> dict:
    return {
        "GET /status": [[200, []]],
        **{f"GET /spec/{s.name}": [[200, DOC]] for s in SERVICES},
        "GET /services/sample-billing/settings": [[200, BILLING]],
        "POST " + EDIT_PREVIEW_PATH: [[200, {"entry": "invented", "proof": "invented-proof"}]],
        "POST " + EDIT_APPLY_PATH: edit,
        "POST " + REMOVE_PREVIEW_PATH: [[200, {"entry": "invented", "proof": "invented-proof"}]],
        "POST " + REMOVE_APPLY_PATH: remove,
    }


def _run(tmp_path, edit: list, remove: list, steps: str) -> dict:
    f = tmp_path / "services.toml"
    f.write_text(cli.EMPTY_SERVICES)
    settings = Settings(port=9123, registry_path=f, page_add_service=True)
    app = build_app(SERVICES, settings, services_file=f)
    out = run_page(app, _routes(edit, remove), steps + LINES)
    assert out["unrouted"] == []
    return out["result"]


def test_a_removal_after_a_save_clears_the_saved_line(tmp_path, kubectl):
    """Fails if a successful removal leaves the edit form's saved line showing."""
    result = _run(tmp_path, EDIT_OK, REMOVE_OK, SAVE + REMOVE)
    assert result["saved"] == ""
    assert result["notice"] == REMOVED
    assert kubectl.calls == []


def test_a_save_after_a_removal_clears_the_notice(tmp_path, kubectl):
    """Fails if a successful save leaves the remove notice showing."""
    result = _run(tmp_path, EDIT_OK, REMOVE_OK, REMOVE + SAVE)
    assert result["notice"] == ""
    assert result["saved"] == SAVED
    assert kubectl.calls == []


def test_a_refused_removal_after_a_save_keeps_the_saved_line(tmp_path, kubectl):
    """Fails if a refused removal clears the saved line or writes a notice."""
    result = _run(tmp_path, EDIT_OK, REFUSED, SAVE + REMOVE)
    assert result["saved"] == SAVED
    assert result["notice"] == ""
    assert result["rowAnswer"] == "refused: changed: invented"
    assert kubectl.calls == []


def test_a_refused_save_after_a_removal_keeps_the_notice(tmp_path, kubectl):
    """Fails if a refused save clears the remove notice."""
    result = _run(tmp_path, REFUSED, REMOVE_OK, REMOVE + SAVE)
    assert result["notice"] == REMOVED
    assert result["saved"] == "refused: changed: invented"
    assert kubectl.calls == []


def test_the_design_records_the_lines_clearing_each_other(tmp_path, kubectl):
    """Fails if docs/DESIGN.md stops recording that the two lines clear each other."""
    design = Path(__file__).resolve().parents[1] / "docs" / "DESIGN.md"
    flat = " ".join(design.read_text().split())
    assert (
        "A successful save empties the remove notice line and a successful removal empties the "
        "edit form's saved line, so only the latest result shows; a refused save or removal "
        "leaves the other line as it was."
    ) in flat
    assert kubectl.calls == []
