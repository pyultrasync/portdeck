"""A service with no API document: its row shows NO_DOCUMENT_MARK from first paint, the page never
requests its document under `serve` or `up`, and its forward controls work as on any other row.
The page's requests go to the route table, never to the app; kubectl is reached only through the
one fake in tests/conftest.py."""

import dataclasses
import json
from pathlib import Path

import pytest
from page_harness import DOC, SERVICES, run_page, served_page

from portdeck.proxy import (
    CATALOG_BLANK,
    CATALOG_EVERY_MS,
    CATALOG_LOADED,
    FREE_LABEL,
    HISTORY_LABEL,
    NO_DOCUMENT_MARK,
    START_ALL_HOOK,
    build_app,
)
from portdeck.registry import Service
from portdeck.settings import Settings

ROOT = Path(__file__).resolve().parents[1]
BARE: Service = dataclasses.replace(
    SERVICES[1],
    name="invented-bare",
    target="svc/invented-bare",
    local_port=18082,
    openapi_path=None,
    read_only=False,
)
MIXED = (SERVICES[0], BARE)
RUNNING = [
    {"name": "demo-orders", "state": "running", "reason": ""},
    {"name": "invented-bare", "state": "running", "reason": ""},
]
STOPPED_BARE = [
    {"name": "demo-orders", "state": "running", "reason": ""},
    {"name": "invented-bare", "state": "stopped", "reason": ""},
]
DOC_TEXT = json.dumps(DOC)
BARE_SPEC = "/spec/invented-bare"
START = "POST /forward/invented-bare/start"
STOP = "POST /forward/invented-bare/stop"
START_LINE = "forward start requested: invented-bare"
STOP_LINE = "forward stopped: invented-bare"
CONFIG_OPEN = '<script id="portdeck-config" type="application/json">'


def _app(mode: str, started: list, stopped: list):
    if mode == "serve":
        return build_app(MIXED, Settings(port=9123, registry_path=Path("/nonexistent")))
    return build_app(
        MIXED,
        Settings(port=9123, registry_path=Path("/nonexistent"), page_forward=True),
        live=dict,
        page_forward=(started.append, stopped.append),
    )


def _run(app, routes: dict, steps: str) -> dict:
    out = run_page(app, routes, steps)
    assert all(c["token"] == out["token"] and c["request"] == "1" for c in out["calls"])
    return out


def _row(page: str, name: str) -> str:
    rows = page.split("<tbody>", 1)[1].split("</tbody>", 1)[0].split("<tr>")
    matching = [r for r in rows if f'<td data-col="service" title="{name}">{name}</td>' in r]
    assert len(matching) == 1
    return matching[0]


def test_mark_text_is_exact(kubectl):
    assert NO_DOCUMENT_MARK == "no API document"
    assert kubectl.calls == []


@pytest.mark.parametrize("mode", ["serve", "up"])
def test_no_document_row_is_marked_and_never_requested(kubectl, mode):
    started, stopped = [], []
    routes = {"GET /status": [[200, RUNNING]], "GET /spec/demo-orders": [[200, DOC_TEXT]]}
    steps = (
        "await settle();\n"
        f"await tick({CATALOG_EVERY_MS});\n"
        'emit({rows: [[partText(0, "document", "outcome"), partText(0, "document", "count")],'
        ' [partText(1, "document", "outcome"), partText(1, "document", "count")]],'
        " buttons: $$('#portdeck-catalog tbody tr')[1]"
        ".querySelectorAll('td[data-col=\"document\"] button').map((b) => b.textContent)});\n"
    )
    out = _run(_app(mode, started, stopped), routes, steps)
    assert out["result"]["rows"][1] == [NO_DOCUMENT_MARK, CATALOG_BLANK]
    assert out["result"]["rows"][0] == [CATALOG_LOADED, "3"]
    assert out["result"]["buttons"] == [HISTORY_LABEL, FREE_LABEL]
    assert not any(c["path"] == BARE_SPEC for c in out["calls"])
    assert "GET " + BARE_SPEC not in out["unrouted"]
    assert len([c for c in out["calls"] if c["path"] == "/spec/demo-orders"]) == 1
    for entry in out["scalar"]:
        assert entry["slugs"] == ["demo-orders"]
    assert out["unrouted"] == []
    assert started == stopped == []
    assert kubectl.calls == []


@pytest.mark.parametrize("mode", ["serve", "up"])
def test_turning_running_requests_no_document(kubectl, mode):
    started, stopped = [], []
    routes = {
        "GET /status": [[200, STOPPED_BARE], [200, RUNNING]],
        "GET /spec/demo-orders": [[200, DOC_TEXT]],
    }
    steps = (
        "await settle();\n"
        f"await tick({3 * CATALOG_EVERY_MS});\n"
        'emit({outcome: partText(1, "document", "outcome")});\n'
    )
    out = _run(_app(mode, started, stopped), routes, steps)
    assert not any(c["path"] == BARE_SPEC for c in out["calls"])
    assert "GET " + BARE_SPEC not in out["unrouted"]
    assert out["result"]["outcome"] == NO_DOCUMENT_MARK
    assert started == stopped == []
    assert kubectl.calls == []


@pytest.mark.parametrize("mode", ["serve", "up"])
def test_first_paint_marks_row_and_config(kubectl, mode):
    page = served_page(_app(mode, [], [])).text
    assert '<span data-part="outcome">no API document</span>' in _row(page, "invented-bare")
    assert '<span data-part="outcome">-</span>' in _row(page, "demo-orders")
    configs = json.loads(page.split(CONFIG_OPEN, 1)[1].split("</script>", 1)[0])
    assert configs[1]["noDocument"] is True
    assert "noDocument" not in configs[0]
    assert kubectl.calls == []


def test_controls_on_no_document_row_work(kubectl):
    started, stopped = [], []
    routes = {
        "GET /status": [[200, []]],
        "GET /spec/demo-orders": [[200, DOC_TEXT]],
        START: [[202, START_LINE]],
        STOP: [[200, STOP_LINE]],
    }
    snapshot = (
        "({action: b.dataset.action, disabled: b.disabled,"
        " answer: b.nextElementSibling.textContent})"
    )
    steps = (
        "await settle();\n"
        "const row = $$('#portdeck-catalog tbody tr')[1];\n"
        "const b = row.querySelector('button[data-service=\"invented-bare\"]');\n"
        f"const before = b === null ? null : {snapshot};\n"
        "await click(b);\n"
        f"const after = {snapshot};\n"
        "await click(b);\n"
        f"const again = {snapshot};\n"
        "emit({before, after, again,"
        " state: row.querySelector('td[data-col=\"forward\"] span[data-part=\"state\"]') !== null,"
        f" startAll: $('#{START_ALL_HOOK}') !== null}});\n"
    )
    out = _run(_app("up", started, stopped), routes, steps)
    result = out["result"]
    assert result["before"] is not None
    assert (result["before"]["action"], result["before"]["disabled"]) == ("start", False)
    assert result["after"] == {"action": "stop", "disabled": False, "answer": START_LINE}
    assert result["again"]["action"] == "start"
    posts = [c["method"] + " " + c["path"] for c in out["calls"] if c["method"] == "POST"]
    assert posts == [START, STOP]
    assert result["state"] is True
    assert result["startAll"] is True
    assert not any(c["path"] == BARE_SPEC for c in out["calls"])
    assert started == stopped == []
    assert kubectl.calls == []


def test_design_records_no_document_row(kubectl):
    flat = " ".join((ROOT / "docs" / "DESIGN.md").read_text().split())
    assert "its row's document cell shows `no API document` from first paint" in flat
    assert kubectl.calls == []
