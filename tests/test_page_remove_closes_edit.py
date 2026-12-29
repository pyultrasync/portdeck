"""A successful removal of the service the edit form is open on closes the form, run through
tests/page_harness.py; kubectl is reached only through the one fake in tests/conftest.py."""

from pathlib import Path

from page_harness import DOC, SERVICES, run_page

from portdeck import cli
from portdeck.proxy import (
    EDIT_PREVIEW_PATH,
    REMOVE_APPLY_PATH,
    REMOVE_PREVIEW_PATH,
    build_app,
)
from portdeck.settings import Settings

ORDERS = {
    "kind": "kubernetes",
    "remotePort": 8080,
    "localPort": 18080,
    "readOnly": False,
    "openapiPath": "/openapi.json",
    "openapiFile": None,
    "environment": "dev",
}
BILLING = {
    "kind": "kubernetes",
    "remotePort": 8000,
    "localPort": 18081,
    "readOnly": True,
    "openapiPath": "/openapi.json",
    "openapiFile": None,
    "environment": "staging",
}
REMOVE_OK = [[200, {"name": "demo-orders", "saved": "services.toml.1.bak"}]]
REFUSED = [[409, "refused: changed: invented\nsecond"]]

STATE = (
    'const state = () => ({hidden: $("#portdeck-edit").getAttribute("hidden") !== null,\n'
    '  heading: $("#portdeck-edit-heading").textContent,\n'
    '  values: $$("#portdeck-edit-fields input[data-field]")'
    ".map((i) => [i.dataset.field, i.value])});\n"
)
TYPE_QA = 'await typeInto($(\'#portdeck-edit-fields input[data-field="environment"]\'), "qa");\n'
BEFORE = "const before = state();\n"
REMOVE_ORDERS = (
    'await click($(\'button[data-remove="demo-orders"]\'));\n'
    'await click($(\'tr[data-remove-row="demo-orders"] button[data-remove-confirm]\'));\n'
)
EMIT = "emit({before, after: state()});\n"


def _open(name: str) -> str:
    return f"await click($('button[data-edit=\"{name}\"]'));\n"


def _routes(remove: list) -> dict:
    return {
        "GET /status": [[200, []]],
        **{f"GET /spec/{s.name}": [[200, DOC]] for s in SERVICES},
        "GET /services/demo-orders/settings": [[200, ORDERS]],
        "GET /services/sample-billing/settings": [[200, BILLING]],
        "POST " + REMOVE_PREVIEW_PATH: [[200, {"entry": "invented", "proof": "invented-proof"}]],
        "POST " + REMOVE_APPLY_PATH: remove,
    }


def _run(tmp_path, remove: list, steps: str) -> dict:
    f = tmp_path / "services.toml"
    f.write_text(cli.EMPTY_SERVICES)
    settings = Settings(port=9123, registry_path=f, page_add_service=True)
    app = build_app(SERVICES, settings, services_file=f)
    out = run_page(app, _routes(remove), STATE + steps)
    assert out["unrouted"] == []
    return out


def test_removing_the_open_service_closes_the_form(tmp_path, kubectl):
    """Fails if removing the service the form is open on leaves the form open or savable."""
    steps = (
        _open("demo-orders")
        + TYPE_QA
        + BEFORE
        + REMOVE_ORDERS
        + 'await click($("#portdeck-edit-preview"));\n'
        + EMIT
    )
    out = _run(tmp_path, REMOVE_OK, steps)
    result = out["result"]
    assert result["before"]["hidden"] is False
    assert result["after"]["hidden"] is True
    assert result["after"]["values"] == []
    assert [
        c for c in out["calls"] if c["method"] == "POST" and c["path"] == EDIT_PREVIEW_PATH
    ] == []
    assert kubectl.calls == []


def test_removing_another_service_keeps_the_form(tmp_path, kubectl):
    """Fails if removing a service the form is not open on changes the form."""
    steps = _open("sample-billing") + TYPE_QA + BEFORE + REMOVE_ORDERS + EMIT
    result = _run(tmp_path, REMOVE_OK, steps)["result"]
    assert result["after"] == result["before"]
    assert result["after"]["hidden"] is False
    assert result["after"]["heading"].endswith("sample-billing")
    assert ["environment", "qa"] in result["after"]["values"]
    assert kubectl.calls == []


def test_a_refused_removal_keeps_the_form(tmp_path, kubectl):
    """Fails if a refused removal closes or changes the form."""
    steps = _open("demo-orders") + TYPE_QA + BEFORE + REMOVE_ORDERS + EMIT
    result = _run(tmp_path, REFUSED, steps)["result"]
    assert result["after"] == result["before"]
    assert result["after"]["hidden"] is False
    assert kubectl.calls == []


def test_the_design_records_the_form_closing(tmp_path, kubectl):
    """Fails if docs/DESIGN.md stops recording that removing the open service closes the form."""
    design = Path(__file__).resolve().parents[1] / "docs" / "DESIGN.md"
    flat = " ".join(design.read_text().split())
    assert (
        "A successful removal of the service the edit form is open on also closes the form, so "
        "nothing can be saved to a service that is gone; removing another service, or a refused "
        "removal, leaves the form open with its values as they were."
    ) in flat
    assert kubectl.calls == []
