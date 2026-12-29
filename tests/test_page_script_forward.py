"""The served page's own forward control script, run in Node: pressing start and stop sends the
POST and flips the control; a refusal or no answer keeps it. The page's requests go to the route
table, never to the app, so no forward starts. kubectl is reached only through the one fake in
tests/conftest.py."""

import json
from pathlib import Path

from page_harness import SERVICES, run_page

from portdeck import forward
from portdeck.proxy import (
    CATALOG_EVERY_MS,
    CONTROL_ENDED,
    CONTROL_SETTLED,
    FORWARD_PHRASES,
    LOAD_UNREACHABLE,
    START_ALL_HOOK,
    START_ALL_PATH,
    START_ALL_REFUSED,
    START_ALL_SKIPPED,
    START_ALL_STARTED,
    build_app,
)
from portdeck.settings import Settings

ON = Settings(port=9123, registry_path=Path("/nonexistent"), page_forward=True)
STATUS = {"GET /status": [[200, []]]}
START = "POST /forward/demo-orders/start"
STOP = "POST /forward/demo-orders/stop"
DENIED = (
    "refused: context invented-ctx-west of sample-billing matches deny pattern 'invented-ctx-w*'"
)
SNAPSHOT = (
    "({action: b.dataset.action, text: b.textContent, answer: b.nextElementSibling.textContent,"
    " started: b.nextElementSibling.dataset.started ?? null, disabled: b.disabled})"
)


def _press(service: str) -> str:
    return f"const b = $('button[data-service=\"{service}\"]');\nawait click(b);\n"


def _run(kubectl, routes: dict, steps: str) -> dict:
    started, stopped = [], []
    app = build_app(SERVICES, ON, live=dict, page_forward=(started.append, stopped.append))
    out = run_page(app, {**STATUS, **routes}, steps)
    assert all(c["token"] == out["token"] and c["request"] == "1" for c in out["calls"])
    assert started == stopped == []
    assert kubectl.calls == []
    return out


def _posts(out: dict) -> list[str]:
    return [c["method"] + " " + c["path"] for c in out["calls"] if c["method"] == "POST"]


def test_start_then_stop_issues_requests_and_flips_control(kubectl):
    routes = {
        START: [[202, "forward start requested: demo-orders"]],
        STOP: [[200, "forward stopped: demo-orders"]],
    }
    steps = (
        _press("demo-orders")
        + f"const a = {SNAPSHOT};\nawait click(b);\nemit({{a, b: {SNAPSHOT}}});\n"
    )
    out = _run(kubectl, routes, steps)
    assert out["result"]["a"] == {
        "action": "stop",
        "text": "stop",
        "answer": "forward start requested: demo-orders",
        "started": "1",
        "disabled": False,
    }
    assert out["result"]["b"] == {
        "action": "start",
        "text": "start",
        "answer": "forward stopped: demo-orders",
        "started": None,
        "disabled": False,
    }
    assert _posts(out) == [START, STOP]
    assert out["unrouted"] == []


def test_refused_start_keeps_control(kubectl):
    routes = {"POST /forward/sample-billing/start": [[403, DENIED + "\nx"]]}
    out = _run(kubectl, routes, _press("sample-billing") + f"emit({SNAPSHOT});\n")
    result = out["result"]
    assert (result["action"], result["text"]) == ("start", "start")
    assert result["answer"] == DENIED
    assert result["started"] is None
    assert _posts(out) == ["POST /forward/sample-billing/start"]


def test_unreachable_start_shows_load_unreachable(kubectl):
    out = _run(kubectl, {}, _press("demo-orders") + f"emit({SNAPSHOT});\n")
    assert out["result"]["answer"] == LOAD_UNREACHABLE
    assert out["result"]["action"] == "start"
    assert out["unrouted"] == [START]


def test_started_forward_that_ends_reports_reason(kubectl):
    report = [
        {"name": "demo-orders", "state": "failed", "reason": forward.REASON_NOT_RUNNING},
        {"name": "sample-billing", "state": "stopped", "reason": forward.REASON_STOPPED},
    ]
    steps = (
        _press("demo-orders")
        + f"route('GET /status', [[200, {json.dumps(report)}]]);\n"
        + f"await tick({CATALOG_EVERY_MS});\n"
        + f"emit({{control: {SNAPSHOT}, forward: partText(0, 'forward', 'state')}});\n"
    )
    out = _run(kubectl, {START: [[202, "forward start requested: demo-orders"]]}, steps)
    control = out["result"]["control"]
    assert control["action"] == "start"
    assert control["answer"] == CONTROL_ENDED + forward.REASON_NOT_RUNNING
    assert control["started"] is None
    assert out["result"]["forward"] == FORWARD_PHRASES["failed"]
    assert _posts(out) == [START]


TICK = f"await tick({CATALOG_EVERY_MS});\n"
START_LINE = "forward start requested: demo-orders"
STOP_LINE = "forward stopped: demo-orders"
ANSWERED = {START: [[202, START_LINE]], STOP: [[200, STOP_LINE]]}


def _status(state: str, reason: str) -> str:
    report = [{"name": "demo-orders", "state": state, "reason": reason}]
    return f"route('GET /status', [[200, {json.dumps(report)}]]);\n"


def test_start_answer_clears_on_first_running_read(kubectl):
    steps = (
        _press("demo-orders")
        + f"const a = {SNAPSHOT};\n"
        + _status("running", forward.REASON_FORWARDING)
        + TICK
        + f"emit({{a, after: {SNAPSHOT}}});\n"
    )
    out = _run(kubectl, ANSWERED, steps)
    a, after = out["result"]["a"], out["result"]["after"]
    assert a["answer"] == START_LINE
    assert (after["answer"], after["action"], after["started"]) == ("", "stop", "1")
    assert _posts(out) == [START]


def test_stop_answer_clears_on_first_stopped_read(kubectl):
    steps = (
        _press("demo-orders")
        + "await click(b);\n"
        + f"const a = {SNAPSHOT};\n"
        + _status("stopped", forward.REASON_STOPPED)
        + TICK
        + f"emit({{a, after: {SNAPSHOT}}});\n"
    )
    out = _run(kubectl, ANSWERED, steps)
    a, after = out["result"]["a"], out["result"]["after"]
    assert a["answer"] == STOP_LINE
    assert (after["answer"], after["action"], after["started"]) == ("", "start", None)
    assert _posts(out) == [START, STOP]


def test_start_answer_stays_on_a_starting_read(kubectl):
    steps = (
        _press("demo-orders")
        + _status("starting", forward.REASON_LAUNCHING)
        + TICK
        + f"emit({SNAPSHOT});\n"
    )
    out = _run(kubectl, ANSWERED, steps)
    assert (out["result"]["answer"], out["result"]["action"]) == (START_LINE, "stop")
    assert _posts(out) == [START]


def test_stop_answer_stays_on_a_running_read(kubectl):
    steps = (
        _press("demo-orders")
        + "await click(b);\n"
        + _status("running", forward.REASON_FORWARDING)
        + TICK
        + f"emit({SNAPSHOT});\n"
    )
    out = _run(kubectl, ANSWERED, steps)
    assert out["result"]["answer"] == STOP_LINE
    assert _posts(out) == [START, STOP]


def test_ended_line_stays_after_a_start_that_ran(kubectl):
    steps = (
        _press("demo-orders")
        + _status("running", forward.REASON_FORWARDING)
        + TICK
        + f"const ran = {SNAPSHOT};\n"
        + _status("failed", forward.REASON_EXITED)
        + TICK
        + f"const ended = {SNAPSHOT};\n"
        + _status("running", forward.REASON_FORWARDING)
        + TICK
        + f"emit({{ran, ended, again: {SNAPSHOT}}});\n"
    )
    result = _run(kubectl, ANSWERED, steps)["result"]
    assert result["ran"]["answer"] == ""
    assert result["ended"]["answer"] == CONTROL_ENDED + forward.REASON_EXITED
    assert result["ended"]["started"] is None
    assert result["again"]["answer"] == CONTROL_ENDED + forward.REASON_EXITED


def test_settled_states_are_the_exact_status_words():
    assert CONTROL_SETTLED == {"start": "running", "stop": "stopped"}
    assert set(CONTROL_SETTLED.values()) <= set(forward.LIVE_STATES)


START_ALL = "POST " + START_ALL_PATH
PRESS_ALL = f"await click($('#{START_ALL_HOOK}'));\n"
ROWS = (
    '$$("#portdeck-catalog button[data-action]").map((b) => '
    "({service: b.dataset.service, action: b.dataset.action,"
    " answer: b.nextElementSibling.textContent,"
    " started: b.nextElementSibling.dataset.started ?? null}))"
)


def test_start_all_idle_gives_every_row_an_answer(kubectl):
    entries = [
        {"name": "demo-orders", "outcome": START_ALL_STARTED, "answer": START_LINE},
        {"name": "sample-billing", "outcome": START_ALL_REFUSED, "answer": DENIED},
    ]
    out = _run(kubectl, {START_ALL: [[200, entries]]}, PRESS_ALL + f"emit({ROWS});\n")
    rows = {row["service"]: row for row in out["result"]}
    assert len(out["result"]) == 2
    assert all(row["answer"] for row in out["result"])
    demo, billing = rows["demo-orders"], rows["sample-billing"]
    assert (demo["action"], demo["answer"], demo["started"]) == ("stop", START_LINE, "1")
    assert (billing["action"], billing["answer"], billing["started"]) == ("start", DENIED, None)
    assert _posts(out) == [START_ALL]
    assert out["unrouted"] == []


def test_start_all_skipped_row_shows_noop_answer(kubectl):
    noop = "forward for demo-orders is already running; nothing to start"
    entries = [
        {"name": "demo-orders", "outcome": START_ALL_SKIPPED, "answer": noop},
        {"name": "sample-billing", "outcome": START_ALL_REFUSED, "answer": DENIED},
    ]
    out = _run(kubectl, {START_ALL: [[200, entries]]}, PRESS_ALL + f"emit({ROWS});\n")
    rows = {row["service"]: row for row in out["result"]}
    assert len(out["result"]) == 2
    assert (rows["demo-orders"]["action"], rows["demo-orders"]["answer"]) == ("stop", noop)
    assert rows["sample-billing"]["answer"] == DENIED
    assert _posts(out) == [START_ALL]
    assert out["unrouted"] == []


def test_start_all_unreachable_answers_every_row(kubectl):
    out = _run(kubectl, {}, PRESS_ALL + f"emit({ROWS});\n")
    assert len(out["result"]) == 2
    for row in out["result"]:
        assert (row["answer"], row["action"]) == (LOAD_UNREACHABLE, "start")
    assert out["unrouted"] == [START_ALL]
