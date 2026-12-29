"""The `view` control on a loaded services row: when it shows, what a press does, what is kept."""

import dataclasses
import json
from pathlib import Path

import pytest
from page_harness import DOC, SERVICES, run_page

from portdeck import forward
from portdeck.forward import LiveState
from portdeck.proxy import (
    CATALOG_EVERY_MS,
    CATALOG_VIEW,
    SPEC_FINAL_STATUS,
    VIEWER_HEADING_ID,
    build_app,
)
from portdeck.settings import Settings

ROOT = Path(__file__).resolve().parents[1]
FIRST, SECOND = "demo-orders", "sample-billing"
ODD_NAME = "a&tab=b #c/d"
REFUSED = [[SPEC_FINAL_STATUS, "refused"]]
TICK = f"await tick({CATALOG_EVERY_MS});\n"
CONTROL = (
    "const control = (i) => $$('#portdeck-catalog tbody tr')[i]"
    ".querySelector('span[data-part=\"view\"] button');\n"
)
SHOWN = "emit({shown: viewerShown(), hash: location.hash, control: control(0) !== null});\n"


def _run(steps, services=SERVICES, routes=None, url_hash="", live=None):
    app = build_app(
        services, Settings(port=9123, registry_path=Path("/nonexistent")), live=live
    )
    table = {
        "GET /status": [[200, []]],
        "GET /spec/demo-orders": [[200, DOC]],
        "GET /spec/sample-billing": [[200, DOC]],
        **(routes or {}),
    }
    out = run_page(app, table, CONTROL + "await settle();\n" + TICK + steps, url_hash)
    assert out["unrouted"] == []
    return out


def _slugs(out):
    return [entry["slugs"] for entry in out["scalar"]]


def test_only_a_loaded_row_has_the_control(kubectl):
    steps = (
        "emit({text: control(0).textContent, label: control(0).getAttribute('aria-label'),"
        " refused: control(1)});\n"
    )
    out = _run(steps, routes={"GET /spec/sample-billing": REFUSED})
    assert out["result"] == {"text": CATALOG_VIEW, "label": "view demo-orders", "refused": None}
    assert kubectl.calls == []


def test_a_redraw_keeps_the_same_control():
    steps = (
        "const before = [control(0), control(1)];\n"
        + TICK
        + TICK
        + "emit({same: before.map((b, i) => b !== null && b === control(i)),"
        " parts: $$('#portdeck-catalog tbody tr')"
        ".map((row) => row.querySelectorAll('span[data-part=\"view\"]').length)});\n"
    )
    out = _run(steps)
    assert out["result"] == {"same": [True, True], "parts": [1, 1]}


def test_the_control_goes_when_the_forward_stops(kubectl):
    running = {"name": FIRST, "state": "running", "reason": forward.REASON_FORWARDING}
    stopped = {"name": FIRST, "state": "stopped", "reason": forward.REASON_STOPPED}
    steps = (
        "const before = control(0) !== null;\n"
        f"route('GET /status', [[200, {json.dumps([stopped])}]]);\n"
        + TICK
        + "emit({before, after: control(0) !== null});\n"
    )
    out = _run(
        steps,
        services=SERVICES[:1],
        routes={"GET /status": [[200, [running]]]},
        live=lambda: {FIRST: LiveState("running", forward.REASON_FORWARDING)},
    )
    assert out["result"] == {"before": True, "after": False}
    assert kubectl.calls == []


def test_a_press_shows_that_service_and_scrolls_to_the_viewer():
    steps = (
        "const before = viewerShown();\n"
        "await click(control(1));\n"
        "emit([before, viewerShown()]);\n"
    )
    out = _run(steps)
    assert out["result"] == [FIRST, SECOND]
    assert _slugs(out)[-2:] == [[SECOND], [SECOND, FIRST]]
    assert out["scalar"][-1]["call"] == "update"
    assert out["scrolled"] == [VIEWER_HEADING_ID]


def test_a_press_wins_over_a_pick_in_the_viewer_every_time():
    again = (
        f"viewerPick({json.dumps(SECOND)});\n"
        "await click(control(0));\n"
        "shown.push(viewerShown());\n"
    )
    out = _run("const shown = [];\n" + again + again + "emit(shown);\n")
    assert out["result"] == [FIRST, FIRST]


def test_the_choice_is_recorded_and_survives_a_reload():
    pressed = _run("await click(control(1));\n", url_hash="#tab=services")
    recorded = "#view=sample-billing&tab=services"
    assert pressed["replaced"][-1] == recorded

    out = _run(SHOWN, url_hash=recorded)
    assert out["result"] == {"shown": SECOND, "hash": recorded, "control": True}
    assert _slugs(out)[-1] == [SECOND, FIRST]
    assert out["replaced"] == []
    assert out["scrolled"] == []


def test_a_name_with_address_characters_survives_a_reload():
    services = (SERVICES[0], dataclasses.replace(SERVICES[1], name=ODD_NAME))
    routes = {"GET /spec/a%26tab%3Db%20%23c%2Fd": [[200, DOC]]}
    recorded = "#view=a%26tab%3Db+%23c%2Fd"
    pressed = _run("await click(control(1));\n", services=services, routes=routes)
    assert pressed["replaced"][-1] == recorded

    out = _run(SHOWN, services=services, routes=routes, url_hash=recorded)
    assert out["result"]["shown"] == ODD_NAME


@pytest.mark.parametrize(
    ("url_hash", "routes", "slugs"),
    [
        ("#view=no-such", {}, [FIRST, SECOND]),
        ("#view=sample-billing", {"GET /spec/sample-billing": REFUSED}, [FIRST]),
    ],
    ids=("unknown", "refused"),
)
def test_a_name_with_no_loaded_document_changes_nothing(url_hash, routes, slugs):
    out = _run(SHOWN, routes=routes, url_hash=url_hash)
    assert out["errors"] == []
    assert out["result"]["shown"] == FIRST
    assert out["result"]["control"] is True
    assert _slugs(out)[-1] == slugs
    assert all(entry == slugs[: len(entry)] for entry in _slugs(out))


def test_the_design_names_the_control_and_its_address_key():
    text = " ".join((ROOT / "docs" / "DESIGN.md").read_text(encoding="utf-8").split())
    assert "shows a `view` button" in text
    assert "`view=<service name>`" in text
