"""The Discovery listing table's header row, run in Node. kubectl is reached only through the one
fake in tests/conftest.py. Invented names only."""

import contextlib
from pathlib import Path

from page_harness import run_page

from portdeck.proxy import (
    BATCH_HEAD_LABELS,
    BATCH_SELECT_ALL_ID,
    DISCOVERY_PATH,
    SERVICES_READ_HEADER,
    build_app,
)
from portdeck.settings import Settings

ROOT = Path(__file__).resolve().parent.parent
CONTEXTS = ("invented-ctx-east", "invented-ctx-west")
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
LISTING_ROUTE = {"GET " + LISTED: [[200, ROWS, {SERVICES_READ_HEADER: "invented-digest"}]]}
LIST = (
    f'$("#portdeck-listing-context").value = "{CONTEXT}";\n'
    '$("#portdeck-listing-namespace").value = "demo";\n'
    'await click($("#portdeck-listing-run"));\n'
)
SELECT_ALL = f'$("#{BATCH_SELECT_ALL_ID}")'
CHECKED = (
    '$$("#portdeck-listing-rows input[data-select]").filter((b) => b.checked === true).length'
)


def _app(tmp_path):
    services = tmp_path / "services.toml"
    services.write_text(SERVICES_TOML)
    settings = Settings(
        port=9123,
        registry_path=services,
        discovery_contexts=CONTEXTS,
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


def _clean(out: dict, kubectl) -> None:
    assert out["unrouted"] == []
    assert kubectl.calls == []


def test_the_header_row_is_select_all_then_service_pods_result(kubectl, tmp_path):
    """Fails if the listing's header is not one row of select-all and the three labels."""
    steps = LIST + (
        'emit({rows: $$("#portdeck-listing thead tr").length,\n'
        '  cells: $$("#portdeck-listing thead th").map((th) => {\n'
        '    const input = th.querySelector("input");\n'
        '    return [th.getAttribute("scope"), th.textContent,\n'
        '      input === null ? null : input.getAttribute("id")];\n'
        "  })});\n"
    )
    out = run_page(_app(tmp_path), LISTING_ROUTE, steps)
    assert BATCH_HEAD_LABELS == ("service", "pods", "result")
    assert out["result"]["rows"] == 1
    assert out["result"]["cells"] == [["col", "", BATCH_SELECT_ALL_ID]] + [
        ["col", label, None] for label in BATCH_HEAD_LABELS
    ]
    _clean(out, kubectl)


def test_each_listed_row_has_one_cell_per_header_cell(kubectl, tmp_path):
    """Fails if a listed row's cells do not line up with the header cells."""
    steps = LIST + (
        'emit({head: $$("#portdeck-listing thead th").length,\n'
        '  rows: $$("#portdeck-listing-rows tr").map((r) => r.querySelectorAll("td").length)});\n'
    )
    out = run_page(_app(tmp_path), LISTING_ROUTE, steps)
    assert out["result"] == {"head": 4, "rows": [4, 4, 4, 4]}
    _clean(out, kubectl)


def test_select_all_ticks_and_clears_every_listed_row(kubectl, tmp_path):
    """Fails if select-all no longer ticks and clears every unregistered listed row."""
    steps = LIST + (
        f"{SELECT_ALL}.checked = true;\n"
        f"await click({SELECT_ALL});\n"
        f"const ticked = {CHECKED};\n"
        f"{SELECT_ALL}.checked = false;\n"
        f"await click({SELECT_ALL});\n"
        f"emit([ticked, {CHECKED}]);\n"
    )
    out = run_page(_app(tmp_path), LISTING_ROUTE, steps)
    assert out["result"] == [3, 0]
    _clean(out, kubectl)


def test_the_design_names_the_header_cells():
    """Fails if docs/DESIGN.md does not name the header cells."""
    flat = " ".join((ROOT / "docs" / "DESIGN.md").read_text().split())
    assert "three header cells after it, `service`, `pods` and `result`" in flat
