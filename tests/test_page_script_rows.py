"""The served page's own catalog script, run in Node: row states follow /status. kubectl is
reached only through the one fake in tests/conftest.py."""

import json
from pathlib import Path

import page_harness
import pytest
from page_harness import DOC, SERVICES, run_page, served_page

from portdeck import forward, proxy
from portdeck.forward import LiveState
from portdeck.proxy import (
    CATALOG_BLANK,
    CATALOG_EVERY_MS,
    CATALOG_LOADED,
    REFUSED_ROW_LINE,
    REFUSED_ROW_START,
    build_app,
)
from portdeck.settings import Settings

ON = Settings(port=9123, registry_path=Path("/nonexistent"), page_forward=True)
SNAPSHOT = {
    "demo-orders": LiveState("running", forward.REASON_FORWARDING),
    "sample-billing": LiveState("needs-login", forward.REASON_LOGIN_EXPIRED),
}


def _app(started, stopped):
    return build_app(
        SERVICES, ON, live=lambda: SNAPSHOT, page_forward=(started.append, stopped.append)
    )


def test_node_absent_fails_with_one_line(monkeypatch, tmp_path):
    ran = []
    monkeypatch.setenv("PATH", str(tmp_path))
    monkeypatch.setattr(page_harness.subprocess, "run", lambda *a, **k: ran.append(a))
    with pytest.raises(pytest.fail.Exception) as caught:
        run_page(_app([], []), {}, "")
    assert caught.type is pytest.fail.Exception
    assert caught.type is not pytest.skip.Exception
    message = str(caught.value)
    assert message == page_harness.NODE_MISSING
    assert "\n" not in message
    assert "Node.js" in message
    assert ran == []


def test_executed_scripts_are_the_served_inline_scripts():
    response = served_page(_app([], []))
    scripts = page_harness.page_scripts(page_harness.page_tree(response.text))
    policy = response.headers["content-security-policy"]
    for script in scripts:
        assert proxy._csp_hash(script["code"]) in policy
    body = response.text
    src = body.count("<script src=")
    config = body.count('<script id="portdeck-config" type="application/json">')
    assert src == 1 and config == 1
    assert len(scripts) == body.count("<script") - src - config


def test_row_states_follow_status(kubectl):
    started, stopped = [], []
    app = _app(started, stopped)
    running = {"name": "demo-orders", "state": "running", "reason": forward.REASON_FORWARDING}
    login = {"name": "sample-billing", "state": "needs-login", "reason": forward.REASON_LOGIN_EXPIRED}
    ended = {"name": "demo-orders", "state": "stopped", "reason": forward.REASON_EXITED}
    routes = {
        "GET /status": [[200, [running, login]]],
        "GET /spec/demo-orders": [[200, DOC]],
    }
    steps = (
        "await settle();\n"
        f"await tick({CATALOG_EVERY_MS});\n"
        'const first = [0, 1].map((i) => [["forward", "state"], ["forward", "reason"],'
        ' ["document", "outcome"], ["document", "count"]].map(([c, p]) => partText(i, c, p)));\n'
        f"route('GET /status', [[200, {json.dumps([ended, login])}]]);\n"
        f"await tick({CATALOG_EVERY_MS});\n"
        'emit({first, second: [partText(0, "forward", "state"), partText(0, "forward", "reason")],'
        " action: $('button[data-service=\"demo-orders\"]').dataset.action});\n"
    )
    out = run_page(app, routes, steps)
    first, second = out["result"]["first"], out["result"]["second"]
    assert first[0] == [
        proxy.FORWARD_PHRASES["running"],
        forward.REASON_FORWARDING,
        CATALOG_LOADED,
        "3",
    ]
    assert first[1] == [
        proxy.FORWARD_PHRASES["needs-login"],
        forward.REASON_LOGIN_EXPIRED,
        REFUSED_ROW_LINE + "needs-login" + REFUSED_ROW_START,
        CATALOG_BLANK,
    ]
    assert second[0] == proxy.FORWARD_PHRASES["stopped"]
    assert second[1] == forward.REASON_EXITED
    assert out["result"]["action"] == "start"
    calls = out["calls"]
    assert (calls[0]["method"], calls[0]["path"]) == ("GET", "/status")
    paths = [(c["method"], c["path"]) for c in calls]
    assert ("GET", "/spec/demo-orders") in paths
    assert ("GET", "/spec/sample-billing") not in paths
    assert all(c["token"] == out["token"] and c["request"] == "1" for c in calls)
    assert out["unrouted"] == []
    assert started == stopped == []
    assert kubectl.calls == []
