"""The row's forward state marker, read as page text and through the served scripts run by
tests/page_harness.py; kubectl is reached only through the one fake in tests/conftest.py."""

import json
from pathlib import Path

import pytest
from page_harness import DOC, SERVICES, run_page, served_page

from portdeck import forward
from portdeck.forward import LIVE_STATES, LiveState
from portdeck.proxy import (
    CATALOG_EVERY_MS,
    CONTROL_RUNNING,
    FORWARD_HOOK_OFF,
    FORWARD_HOOK_ON,
    FORWARD_MARK_OFF,
    FORWARD_MARK_ON,
    PAGE_STYLE,
    build_app,
)
from portdeck.settings import Settings

ON = Settings(port=9123, registry_path=Path("/nonexistent"), page_forward=True)
OFF = Settings(port=9123, registry_path=Path("/nonexistent"), page_forward=False)
STOPPED = [
    {"name": "demo-orders", "state": "stopped", "reason": forward.REASON_STOPPED},
    {"name": "sample-billing", "state": "stopped", "reason": forward.REASON_STOPPED},
]
SNAP = (
    "(() => { const m = $('span[data-forward-state]'); "
    "const b = $('button[data-service=\"demo-orders\"]'); "
    "return {hook: m.dataset.forwardState, text: m.textContent, action: b.dataset.action, "
    "verb: b.textContent}; })()"
)
OFF_SNAP = {"hook": FORWARD_HOOK_OFF, "text": FORWARD_MARK_OFF, "action": "start", "verb": "start"}
ON_SNAP = {"hook": FORWARD_HOOK_ON, "text": FORWARD_MARK_ON, "action": "stop", "verb": "stop"}


def _rows(page: str) -> list[str]:
    return [line for line in page.split("<tbody>", 1)[1].split("</tbody>", 1)[0].split("\n") if line]


def _app(snapshot, started, stopped):
    return build_app(
        SERVICES, ON, live=lambda: snapshot, page_forward=(started.append, stopped.append)
    )


def _marker(hook: str, word: str) -> str:
    return f'<span data-forward-state="{hook}">{word}</span>'


def _routes() -> dict:
    return {"GET /status": [[200, STOPPED]], "GET /spec/demo-orders": [[200, DOC]]}


def _status(demo_state: str, demo_reason: str) -> list[dict]:
    return [
        {"name": "demo-orders", "state": demo_state, "reason": demo_reason},
        {"name": "sample-billing", "state": "stopped", "reason": forward.REASON_STOPPED},
    ]


def test_first_page_marks_running_and_stopped_rows(kubectl):
    started, stopped = [], []
    snapshot = {"demo-orders": LiveState("running", forward.REASON_FORWARDING)}
    demo, billing = _rows(served_page(_app(snapshot, started, stopped)).text)
    for row, hook, word, action in (
        (demo, FORWARD_HOOK_ON, FORWARD_MARK_ON, "stop"),
        (billing, FORWARD_HOOK_OFF, FORWARD_MARK_OFF, "start"),
    ):
        marker = _marker(hook, word)
        assert row.count(marker) == 1
        assert row.index(marker) < row.index("<button")
        assert f'data-action="{action}"' in row
        assert word not in {"start", "stop"}
    assert started == stopped == []
    assert kubectl.calls == []


@pytest.mark.parametrize("state", LIVE_STATES)
def test_marker_matches_button_for_every_state(kubectl, state):
    started, stopped = [], []
    snapshot = {"demo-orders": LiveState(state, "x")}
    demo = _rows(served_page(_app(snapshot, started, stopped)).text)[0]
    if state in CONTROL_RUNNING:
        marker, action = _marker(FORWARD_HOOK_ON, FORWARD_MARK_ON), "stop"
    else:
        marker, action = _marker(FORWARD_HOOK_OFF, FORWARD_MARK_OFF), "start"
    assert marker in demo
    assert f'data-action="{action}"' in demo
    assert kubectl.calls == []


def test_style_colours_both_markers_in_both_schemes(kubectl):
    for opening in (
        "@media (prefers-color-scheme: light) {\n",
        "@media (prefers-color-scheme: dark) {\n",
    ):
        block = PAGE_STYLE.split(opening, 1)[1].split("\n}\n", 1)[0]
        for hook in (FORWARD_HOOK_ON, FORWARD_HOOK_OFF):
            assert f'[data-forward-state="{hook}"] {{ color: #' in block
    assert PAGE_STYLE in served_page(_app({}, [], [])).text
    assert kubectl.calls == []


def test_no_marker_without_the_control(kubectl):
    for app in (
        build_app(SERVICES, OFF),
        build_app(SERVICES, ON),
        build_app(SERVICES, ON, live=dict),
    ):
        assert "<span data-forward-state" not in served_page(app).text
    assert kubectl.calls == []


def test_status_reads_move_marker_with_button(kubectl):
    started, stopped = [], []
    app = _app({}, started, stopped)
    running = _status("running", forward.REASON_FORWARDING)
    ended = _status("stopped", forward.REASON_EXITED)
    steps = (
        "await settle();\n"
        f"await tick({CATALOG_EVERY_MS});\n"
        f"const a = {SNAP};\n"
        f"route('GET /status', [[200, {json.dumps(running)}]]);\n"
        f"await tick({CATALOG_EVERY_MS});\n"
        f"const b2 = {SNAP};\n"
        f"route('GET /status', [[200, {json.dumps(ended)}]]);\n"
        f"await tick({CATALOG_EVERY_MS});\n"
        f"const c = {SNAP};\n"
        "emit({a, b: b2, c});\n"
    )
    out = run_page(app, _routes(), steps)
    result = out["result"]
    assert result["a"] == OFF_SNAP
    assert result["b"] == ON_SNAP
    assert result["c"] == result["a"]
    for snap in (result["a"], result["b"], result["c"]):
        assert snap["text"] != snap["verb"]
        assert (snap["hook"] == FORWARD_HOOK_ON) == (snap["action"] == "stop")
    assert started == stopped == []
    assert kubectl.calls == []
    assert all(c["token"] == out["token"] and c["request"] == "1" for c in out["calls"])


def test_retrying_reads_as_forwarding(kubectl):
    started, stopped = [], []
    app = _app({}, started, stopped)
    retrying = _status("retrying", forward.REASON_EXITED)
    steps = (
        "await settle();\n"
        f"await tick({CATALOG_EVERY_MS});\n"
        f"route('GET /status', [[200, {json.dumps(retrying)}]]);\n"
        f"await tick({CATALOG_EVERY_MS});\n"
        f"emit({SNAP});\n"
    )
    out = run_page(app, _routes(), steps)
    assert out["result"] == ON_SNAP
    assert started == stopped == []
    assert kubectl.calls == []
