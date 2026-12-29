"""The services count and the summary line after a Discovery add, run in Node through
tests/page_harness.py. kubectl is reached only through the one fake in tests/conftest.py.
Invented names only."""

import contextlib
import json
from pathlib import Path

from page_harness import DOC, SERVICES, run_page

from portdeck import cli
from portdeck.proxy import (
    ADD_DONE,
    DISCOVERY_PATH,
    ONE_PRESS_PATH,
    REMOVE_APPLY_PATH,
    REMOVE_PREVIEW_PATH,
    SERVICES_READ_HEADER,
    SUMMARY_RUNNING,
    SUMMARY_SERVICES,
    TAB_COUNT_CLASS,
    build_app,
)
from portdeck.settings import Settings

ROOT = Path(__file__).resolve().parent.parent
READ = (
    "emit({badge: $(" + json.dumps(f'span[class="{TAB_COUNT_CLASS}"]') + ").textContent,\n"
    '  summary: $("#portdeck-summary").textContent});\n'
)

# The one-press add, as tests/test_page_one_press_add.py builds it.
CONTEXT = "invented-ctx-west"
LISTED = DISCOVERY_PATH + "?" + f"context={CONTEXT}&namespace=demo"
SERVICES_TOML = (
    "[[services]]\n"
    'name = "demo-orders"\n'
    f'context = "{CONTEXT}"\n'
    'namespace = "demo"\n'
    'target = "svc/demo-orders"\n'
    "remotePort = 8080\n"
    "localPort = 18080\n"
    'openapiPath = "/openapi.json"\n'
    'environment = "dev"\n'
    "readOnly = true\n"
)
ROWS = [
    {"name": "demo-orders", "readiness": "ready", "reason": None, "registered": True},
    {"name": "invented-a", "readiness": "ready", "reason": None, "registered": False},
    {"name": "invented-b", "readiness": "ready", "reason": None, "registered": False},
    {"name": "invented-c", "readiness": "ready", "reason": None, "registered": False},
]
LIST = (
    f'$("#portdeck-listing-context").value = "{CONTEXT}";\n'
    '$("#portdeck-listing-namespace").value = "demo";\n'
    'await click($("#portdeck-listing-run"));\n'
)
ENV = '$("#portdeck-batch-environment").value = "dev";\n'
PRESS = 'await click($("#portdeck-batch-press"));\n'

# The add-service form, as tests/test_page_add_refresh.py drives it.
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
FORM_ADD = (
    "await settle();\n"
    "const entry = " + json.dumps(ENTRY) + ";\n"
    "$$('#portdeck-add input[data-field]').forEach((input) => {"
    " input.value = String(entry[input.dataset.field] ?? ''); });\n"
    "await click($('#portdeck-add-preview'));\n"
    "await click($('#portdeck-add-confirm'));\n"
)
RUNNING_ONE = [
    {"name": "demo-orders", "state": "running", "reason": "invented"},
    {"name": "sample-billing", "state": "stopped", "reason": "invented"},
]
ROW0 = 'const row0 = () => $$("#portdeck-catalog tbody tr")[0];\n'


def _tick(row: int) -> str:
    box = f'$$("#portdeck-listing-rows tr")[{row}].querySelector("input[data-select]")'
    return f"{box}.checked = true;\nawait click({box});\n"


def _result(name: str, outcome: str) -> dict:
    state = {"found": "found", "no-document": "no-document"}[outcome]
    return {
        "context": CONTEXT, "namespace": "demo", "service": name, "state": state,
        "outcome": outcome, "name": name, "reason": None,
    }


def _press_app(tmp_path):
    services = tmp_path / "services.toml"
    services.write_text(SERVICES_TOML)
    settings = Settings(
        port=9123,
        registry_path=services,
        discovery_contexts=("invented-ctx-east", "invented-ctx-west"),
        page_discovery=True,
        page_add_service=True,
    )
    return build_app(
        (),
        settings,
        services_file=services,
        list_services=lambda c, n: (),
        spec_probe=True,
        listed_forward=lambda c, n, s: contextlib.nullcontext(),
    )


def _form_app(tmp_path):
    f = tmp_path / "services.toml"
    f.write_text(cli.EMPTY_SERVICES)
    settings = Settings(port=9123, registry_path=f, page_add_service=True)
    return build_app(SERVICES, settings, services_file=f)


def _form_routes(status, add) -> dict:
    return {
        "GET /status": [[200, status]],
        **{f"GET /spec/{s.name}": [[200, DOC]] for s in SERVICES},
        "POST /services/preview": [
            [200, {"entry": "invented entry text", "proof": "invented-proof"}],
        ],
        "POST /services/add": add,
    }


def test_a_one_press_add_updates_badge_and_summary(tmp_path, kubectl):
    """Fails if the rows a one-press add appends do not raise the services count and the
    summary line at once, or count as running."""
    answer = {
        "results": [_result("invented-a", "found"), _result("invented-c", "no-document")],
        "renames": [], "written": True, "needs": None, "next_start": [],
    }
    routes = {
        "GET " + LISTED: [[200, ROWS, {SERVICES_READ_HEADER: "invented-digest"}]],
        "POST " + ONE_PRESS_PATH: [[200, answer]],
    }
    out = run_page(_press_app(tmp_path), routes, LIST + _tick(1) + _tick(3) + ENV + PRESS + READ)
    assert out["result"]["badge"] == "2"
    assert out["result"]["summary"] == SUMMARY_SERVICES + "2" + SUMMARY_RUNNING + "0"
    assert out["unrouted"] == []
    assert kubectl.calls == []


def test_a_form_add_updates_badge_and_summary_and_keeps_running(tmp_path, kubectl):
    """Fails if a form add does not raise the services count and the summary line at once, or
    changes the running count."""
    routes = _form_routes(RUNNING_ONE, [[200, ADD_DONE + "invented-new"]])
    out = run_page(_form_app(tmp_path), routes, FORM_ADD + READ)
    assert out["result"]["badge"] == "3"
    assert out["result"]["summary"] == SUMMARY_SERVICES + "3" + SUMMARY_RUNNING + "1"
    assert out["unrouted"] == []
    assert kubectl.calls == []


def test_a_refused_form_add_leaves_the_counts(tmp_path, kubectl):
    """Fails if a refused add changes the services count or the summary line."""
    routes = _form_routes(RUNNING_ONE, [[409, "refused: changed: invented reason"]])
    out = run_page(_form_app(tmp_path), routes, FORM_ADD + READ)
    assert out["result"]["badge"] == "2"
    assert out["result"]["summary"] == SUMMARY_SERVICES + "2" + SUMMARY_RUNNING + "1"
    assert out["unrouted"] == []
    assert kubectl.calls == []


def test_a_removal_after_an_add_counts_every_row(tmp_path, kubectl):
    """Fails if a removal after an add counts the served services instead of every row."""
    routes = _form_routes([], [[200, ADD_DONE + "invented-new"]]) | {
        "POST " + REMOVE_PREVIEW_PATH: [[200, {"entry": "invented", "proof": "invented-proof"}]],
        "POST " + REMOVE_APPLY_PATH: [[200, {"name": "demo-orders", "saved": "services.toml.1.bak"}]],
    }
    steps = (
        ROW0
        + FORM_ADD
        + 'await click(row0().querySelector("button[data-remove]"));\n'
        + 'await click($(\'tr[data-remove-row="demo-orders"] button[data-remove-confirm]\'));\n'
        + READ
    )
    out = run_page(_form_app(tmp_path), routes, steps)
    assert out["result"]["badge"] == "2"
    assert out["result"]["summary"] == SUMMARY_SERVICES + "2" + SUMMARY_RUNNING + "0"
    assert out["unrouted"] == []
    assert kubectl.calls == []


def test_the_design_records_the_add_count_refresh(kubectl):
    """Fails if docs/DESIGN.md does not record that an add refreshes the counts."""
    text = (ROOT / "docs" / "DESIGN.md").read_text()
    flat = " ".join(text.split())
    assert "also updates the services count and the summary line at once" in flat
    assert "so the running count stays as it was" in flat
    assert kubectl.calls == []
