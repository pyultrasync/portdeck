"""The listing's count line, `listed: {n}, already added: {m}`, run in Node against the
hand-written stand-in; kubectl is reached only through the one fake in tests/conftest.py.
Invented names only."""

import contextlib
import json
from pathlib import Path

from page_harness import run_page

from portdeck.proxy import (
    DISCOVERY_PATH,
    LISTING_COUNT,
    LISTING_COUNT_ID,
    LISTING_REGISTERED,
    LISTING_SCRIPT,
    ONE_PRESS_PATH,
    SERVICES_READ_HEADER,
    build_app,
)
from portdeck.settings import Settings

ROOT = Path(__file__).resolve().parent.parent
EAST = "invented-ctx-east"
WEST = "invented-ctx-west"
ON = Settings(port=9123, registry_path=Path("/nonexistent"), discovery_contexts=(EAST,))
LISTED = "GET " + DISCOVERY_PATH + f"?context={EAST}&namespace=demo"
PRESS_LISTED = "GET " + DISCOVERY_PATH + f"?context={WEST}&namespace=demo"
SERVICES_TOML = (
    "[[services]]\n"
    'name = "demo-orders"\n'
    f'context = "{WEST}"\n'
    'namespace = "demo"\n'
    'target = "svc/demo-orders"\n'
    "remotePort = 8080\n"
    "localPort = 18080\n"
    'openapiPath = "/openapi.json"\n'
    'environment = "dev"\n'
    "readOnly = true\n"
)
PRESS_ROWS = [
    {"name": "demo-orders", "readiness": "ready", "reason": None, "registered": True},
    {"name": "invented-a", "readiness": "ready", "reason": None, "registered": False},
    {"name": "invented-b", "readiness": "ready", "reason": None, "registered": False},
    {"name": "invented-c", "readiness": "ready", "reason": None, "registered": False},
]
READ = (
    '({count: $("#" + ' + json.dumps(LISTING_COUNT_ID) + ").textContent,\n"
    '  rows: $$("#portdeck-listing-rows tr").length})'
)
ROW_BOX = '$$("#portdeck-listing-rows tr")[{row}].querySelector("input[data-select]")'


def _list(context: str = EAST) -> str:
    return (
        f'$("#portdeck-listing-context").value = "{context}";\n'
        '$("#portdeck-listing-namespace").value = "demo";\n'
        'await click($("#portdeck-listing-run"));\n'
    )


def _entries(**flags: bool) -> list[dict]:
    return [
        {"name": name, "readiness": "ready", "reason": None, "registered": flag}
        for name, flag in flags.items()
    ]


def _mixed() -> list[dict]:
    return _entries(**{"demo-orders": True, "sample-billing": False})


def _plain(routes: dict, steps: str) -> dict:
    app = build_app((), ON, list_services=lambda c, n: ())
    return run_page(app, routes, steps)


def _one_press_app(tmp_path):
    services = tmp_path / "services.toml"
    services.write_text(SERVICES_TOML)
    settings = Settings(
        port=9123,
        registry_path=services,
        discovery_contexts=(EAST, WEST),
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


def _written(name: str) -> dict:
    result = {
        "context": WEST, "namespace": "demo", "service": name, "state": "found",
        "outcome": "found", "name": name, "reason": None,
    }
    return {
        "results": [result], "renames": [], "written": True, "needs": None, "next_start": [],
    }


def test_mixed_listing_counts_added_rows(kubectl):
    """Fails if a registered row drops out of n or is not counted in m."""
    out = _plain({LISTED: [[200, _mixed()]]}, _list() + "emit(" + READ + ");\n")
    assert out["result"]["count"] == LISTING_COUNT.format(n=2, m=1)
    assert out["result"]["count"] == "listed: 2, already added: 1"
    assert out["result"]["rows"] == 2
    assert out["unrouted"] == []
    assert kubectl.calls == []


def test_no_added_rows(kubectl):
    """Fails if m is not zero when no listed row is registered."""
    entries = _entries(**{"demo-orders": False, "sample-billing": False})
    out = _plain({LISTED: [[200, entries]]}, _list() + "emit(" + READ + ");\n")
    assert out["result"]["count"] == "listed: 2, already added: 0"
    assert out["result"]["rows"] == 2
    assert out["unrouted"] == []
    assert kubectl.calls == []


def test_names_only_answer_counts_rows(kubectl):
    """Fails if a names-only answer is not counted or counts a row as added."""
    names = ["demo-orders", "sample-billing"]
    out = _plain({LISTED: [[200, names]]}, _list() + "emit(" + READ + ");\n")
    assert out["result"]["count"] == "listed: 2, already added: 0"
    assert out["result"]["rows"] == 2
    assert out["unrouted"] == []
    assert kubectl.calls == []


def test_refusal_leaves_count_empty(kubectl):
    """Fails if a refused listing writes a count line."""
    out = _plain({LISTED: [[403, "refused: invented\n"]]}, _list() + "emit(" + READ + ");\n")
    assert out["result"]["count"] == ""
    assert out["result"]["rows"] == 0
    assert out["unrouted"] == []
    assert kubectl.calls == []


def test_relisting_replaces_count(kubectl):
    """Fails if a second listing keeps the first listing's count."""
    steps = (
        _list() + "const first = " + READ + ";\n"
        + _list() + "const second = " + READ + ";\n"
        + "emit({first, second});\n"
    )
    out = _plain({LISTED: [[200, _mixed()], [200, []]]}, steps)
    assert out["result"]["first"]["count"] == "listed: 2, already added: 1"
    assert out["result"]["second"]["count"] == "listed: 0, already added: 0"
    assert out["result"]["second"]["rows"] == 0
    assert out["unrouted"] == []
    assert kubectl.calls == []


def test_one_press_page_counts_registered_row(kubectl, tmp_path):
    """Fails if the registered row is left out of n, or a press changes the count."""
    app = _one_press_app(tmp_path)
    box = ROW_BOX.format(row=1)
    steps = (
        _list(WEST)
        + "const before = " + READ + ";\n"
        + 'const boxes = $$("#portdeck-listing-rows tr")[0]'
        + '.querySelectorAll("input[data-select]").length;\n'
        + f"{box}.checked = true;\nawait click({box});\n"
        + '$("#portdeck-batch-environment").value = "dev";\n'
        + 'await click($("#portdeck-batch-press"));\n'
        + "emit({before, boxes, after: " + READ + "});\n"
    )
    routes = {
        PRESS_LISTED: [[200, PRESS_ROWS, {SERVICES_READ_HEADER: "invented-digest"}]],
        "POST " + ONE_PRESS_PATH: [[200, _written("invented-a")]],
    }
    out = run_page(app, routes, steps)
    result = out["result"]
    assert result["before"] == {"count": "listed: 4, already added: 1", "rows": 4}
    assert result["boxes"] == 0
    assert result["after"] == {"count": "listed: 4, already added: 1", "rows": 4}
    assert out["unrouted"] == []
    assert kubectl.calls == []


def test_count_written_as_text(kubectl):
    """Fails if the script loses the count text, its id or the mark, or writes markup."""
    assert json.dumps(LISTING_COUNT) in LISTING_SCRIPT
    assert json.dumps(LISTING_COUNT_ID) in LISTING_SCRIPT
    assert json.dumps(LISTING_REGISTERED) in LISTING_SCRIPT
    assert "innerHTML" not in LISTING_SCRIPT
    assert kubectl.calls == []


def test_design_describes_listing_count(kubectl):
    """Fails if docs/DESIGN.md does not describe the listing's count line."""
    flat = " ".join((ROOT / "docs" / "DESIGN.md").read_text().split())
    assert "`listed: {n}, already added: {m}`" in flat
    assert "never left out of n" in flat
    assert kubectl.calls == []
