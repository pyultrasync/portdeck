"""The `up` page drops a document whose forward leaves running and loads it again on return."""

import json
from pathlib import Path

from page_harness import DOC, SERVICES, run_page, served_page

from portdeck import forward
from portdeck.forward import LiveState
from portdeck.proxy import (
    CATALOG_BLANK,
    CATALOG_EVERY_MS,
    CATALOG_LOADED,
    DROP_DOCUMENT,
    DROP_LEFT,
    DROP_LOAD,
    DROP_SHOW,
    FILTER_SCRIPT,
    LOAD_ATTEMPTS,
    LOAD_EVERY_MS,
    REFUSED_ROW_LINE,
    REFUSED_ROW_START,
    build_app,
)
from portdeck.settings import Settings

ON = Settings(port=9123, registry_path=Path("/nonexistent"), page_forward=True)
PLAIN = Settings(port=9123, registry_path=Path("/nonexistent"))
DOC_ONE = {
    "openapi": "3.0.0",
    "info": {"title": "demo-orders", "version": "2"},
    "paths": {"/orders": {"get": {}}},
}
RUNNING = {"name": "demo-orders", "state": "running", "reason": forward.REASON_FORWARDING}
STOPPED = {"name": "demo-orders", "state": "stopped", "reason": forward.REASON_STOPPED}
LOGIN = {"name": "sample-billing", "state": "needs-login", "reason": forward.REASON_LOGIN_EXPIRED}
SPEC = "GET /spec/demo-orders"
TICK = f"await tick({CATALOG_EVERY_MS});\n"
SNAP = (
    '{document: partText(0, "document", "outcome"),'
    ' operations: partText(0, "document", "count"), hidden: $("#app").hidden}'
)


def live():
    return {
        "demo-orders": LiveState("running", forward.REASON_FORWARDING),
        "sample-billing": LiveState("needs-login", forward.REASON_LOGIN_EXPIRED),
    }


def spec_calls(out: dict) -> int:
    return sum(1 for c in out["calls"] if (c["method"], c["path"]) == ("GET", "/spec/demo-orders"))


def _route(key: str, entries: list) -> str:
    return f"route({json.dumps(key)}, {json.dumps(entries)});\n"


def _status(*entries: dict) -> str:
    return _route("GET /status", [[200, list(entries)]])


def _drop_then_running() -> str:
    return (
        "await settle();\n"
        + TICK
        + f"const a = {SNAP};\n"
        + _status(STOPPED, LOGIN)
        + TICK
        + f"const b = {SNAP};\n"
        + _route(SPEC, [[200, DOC_ONE]])
        + _status(RUNNING, LOGIN)
        + TICK
        + TICK
        + f"const c = {SNAP};\n"
    )


def _routes() -> dict:
    return {"GET /status": [[200, [RUNNING, LOGIN]]], SPEC: [[200, DOC]]}


def test_ended_from_outside_drops_then_reloads_with_new_count(kubectl):
    app = build_app(SERVICES, PLAIN, live=live)
    out = run_page(app, _routes(), _drop_then_running() + "emit({a, b, c});\n")
    a, b, c = out["result"]["a"], out["result"]["b"], out["result"]["c"]
    assert [a["document"], a["operations"]] == [CATALOG_LOADED, "3"]
    assert a["hidden"] is False
    assert b["document"] == REFUSED_ROW_LINE + "stopped"
    assert b["document"] != CATALOG_LOADED
    assert b["operations"] == CATALOG_BLANK
    assert b["hidden"] is True
    assert [c["document"], c["operations"]] == [CATALOG_LOADED, "1"]
    assert c["hidden"] is False
    assert spec_calls(out) == 2
    assert [r["call"] for r in out["scalar"]] == ["create", "update"]
    assert json.loads(out["scalar"][-1]["contents"][0]) == DOC_ONE
    assert out["unrouted"] == []
    assert kubectl.calls == []


def test_stopped_from_the_page_drops_then_reloads(kubectl):
    started, stopped = [], []
    app = build_app(SERVICES, ON, live=live, page_forward=(started.append, stopped.append))
    routes = {
        **_routes(),
        "POST /forward/demo-orders/stop": [[200, "forward stopped: demo-orders"]],
        "POST /forward/demo-orders/start": [[202, "forward start requested: demo-orders"]],
    }
    steps = (
        "await settle();\n"
        + TICK
        + "const b = $('button[data-service=\"demo-orders\"]');\n"
        + "const action = b.dataset.action;\n"
        + "await click(b);\n"
        + _status(STOPPED, LOGIN)
        + TICK
        + f"const s = {SNAP};\n"
        + _route(SPEC, [[200, DOC_ONE]])
        + "await click(b);\n"
        + _status(RUNNING, LOGIN)
        + TICK
        + TICK
        + f"const c = {SNAP};\n"
        + "emit({action, s, c});\n"
    )
    out = run_page(app, routes, steps)
    result = out["result"]
    assert result["action"] == "stop"
    assert result["s"]["document"] == REFUSED_ROW_LINE + "stopped" + REFUSED_ROW_START
    assert result["s"]["hidden"] is True
    assert [result["c"]["document"], result["c"]["operations"]] == [CATALOG_LOADED, "1"]
    assert spec_calls(out) == 2
    posts = [c["method"] + " " + c["path"] for c in out["calls"] if c["method"] == "POST"]
    assert posts == ["POST /forward/demo-orders/stop", "POST /forward/demo-orders/start"]
    assert started == stopped == []
    assert kubectl.calls == []


def test_reload_runs_once_per_running_transition(kubectl):
    app = build_app(SERVICES, PLAIN, live=live)
    steps = _drop_then_running() + TICK * 3 + "emit(rowTexts());\n"
    out = run_page(app, _routes(), steps)
    assert spec_calls(out) == 2
    assert kubectl.calls == []


def test_a_late_document_after_the_forward_left_is_discarded(kubectl):
    assert LOAD_ATTEMPTS > 4
    assert CATALOG_EVERY_MS == 2 * LOAD_EVERY_MS
    app = build_app(SERVICES, PLAIN, live=live)
    routes = {
        "GET /status": [[200, [RUNNING, LOGIN]]],
        SPEC: [[502, "spec unavailable for demo-orders: x"]] * 3 + [[200, DOC]],
    }
    prefix = "await settle();\n" + _status(STOPPED, LOGIN) + TICK + TICK
    first = run_page(
        app,
        routes,
        prefix + 'emit([partText(0, "document", "outcome"), partText(0, "document", "count")]);\n',
    )
    rows = first["result"]
    assert rows[0] == REFUSED_ROW_LINE + "stopped"
    assert rows[1] == CATALOG_BLANK
    assert first["scalar"] == []
    assert spec_calls(first) == 4
    steps = (
        prefix
        + _status(RUNNING, LOGIN)
        + TICK
        + TICK
        + 'emit([partText(0, "document", "outcome"), partText(0, "document", "count")]);\n'
    )
    second = run_page(app, routes, steps)
    assert second["result"] == [CATALOG_LOADED, "3"]
    assert kubectl.calls == []


def test_serve_page_carries_no_drop():
    serve = served_page(build_app(SERVICES, PLAIN)).text
    for text in ("dropDocument", "const loads", ".hidden"):
        assert text not in serve.replace(FILTER_SCRIPT, "")
    up = served_page(build_app(SERVICES, PLAIN, live=dict)).text
    for text in (DROP_LOAD, DROP_LEFT, DROP_DOCUMENT, DROP_SHOW):
        assert up.count(text) == 1
