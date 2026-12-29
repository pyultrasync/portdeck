"""The page's add form names every empty field at once, run in Node; kubectl is reached only
through the one fake in tests/conftest.py."""

import json

from page_harness import run_page

from portdeck import cli
from portdeck.proxy import (
    ADD_MISSING_MANY,
    ADD_MISSING_ONE,
    ADD_PREVIEW_PATH,
    FIELD_LABELS,
    build_app,
)
from portdeck.registry import FIELDS
from portdeck.settings import Settings

FORM = [k for k, _, _ in FIELDS if k != "readOnly"]
ENTRY = {
    "name": "invented-new",
    "context": "invented-ctx-east",
    "namespace": "demo",
    "target": "svc/invented-new",
    "remotePort": "8080",
    "localPort": "18090",
    "openapiPath": "/openapi.json",
    "environment": "dev",
}
SEVERAL = {k: v for k, v in ENTRY.items() if k not in ("context", "localPort", "environment")}
ONE = {k: v for k, v in ENTRY.items() if k != "namespace"}


def _app(tmp_path):
    f = tmp_path / "services.toml"
    f.write_text(cli.EMPTY_SERVICES)
    return build_app(
        (), Settings(port=9123, registry_path=f, page_add_service=True), services_file=f
    )


def _preview(tmp_path, values, routes):
    steps = (
        f"const values = {json.dumps(values)};\n"
        '$$("#portdeck-add input[data-field]").forEach((input) => {\n'
        '  input.value = values[input.dataset.field] ?? "";\n'
        "});\n"
        'await click($("#portdeck-add-preview"));\n'
        'emit({answer: $("#portdeck-add-answer").textContent, '
        'entry: $("#portdeck-add-entry").textContent, '
        'disabled: $("#portdeck-add-confirm").disabled});\n'
    )
    return run_page(_app(tmp_path), routes, steps)


def test_several_empty_fields_are_named_in_one_message(tmp_path):
    """Catches a preview that names only the first empty field or sends a request anyway."""
    out = _preview(tmp_path, SEVERAL, {})
    assert out["result"]["answer"] == ADD_MISSING_MANY + "Kubernetes context, local port, environment label"
    assert [c for c in out["calls"] if c["path"] == ADD_PREVIEW_PATH] == []
    assert out["unrouted"] == []
    assert out["result"]["disabled"] is True


def test_every_field_empty_names_all_in_form_order(tmp_path):
    """Catches empty fields named out of form order or a POST sent with an empty form."""
    out = _preview(tmp_path, {}, {})
    assert out["result"]["answer"] == ADD_MISSING_MANY + ", ".join(FIELD_LABELS[k] for k in FORM)
    assert [c for c in out["calls"] if c["method"] == "POST"] == []


def test_one_empty_field_names_that_field(tmp_path):
    """Catches the plural prefix used for a single empty field or a POST sent anyway."""
    out = _preview(tmp_path, ONE, {})
    assert out["result"]["answer"] == ADD_MISSING_ONE + "Kubernetes namespace"
    assert [c for c in out["calls"] if c["method"] == "POST"] == []


def test_no_empty_field_previews_as_before(tmp_path):
    """Catches the missing-field check blocking or changing a preview with every field filled."""
    routes = {
        "POST " + ADD_PREVIEW_PATH: [[200, {"entry": "invented-entry-text", "proof": "invented-proof"}]]
    }
    out = _preview(tmp_path, ENTRY, routes)
    assert out["result"]["answer"] == ""
    assert out["result"]["entry"] == "invented-entry-text"
    assert out["result"]["disabled"] is False
    posts = [c for c in out["calls"] if c["method"] == "POST" and c["path"] == ADD_PREVIEW_PATH]
    assert len(posts) == 1


def test_the_message_is_one_line(tmp_path):
    """Catches a missing-field message that spans more than one line."""
    for values in (SEVERAL, ONE):
        assert "\n" not in _preview(tmp_path, values, {})["result"]["answer"]
