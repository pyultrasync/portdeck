"""Each row's start/stop button is named by its word and its service, served and after a flip;
kubectl is reached only through the one fake in tests/conftest.py."""

import json
from pathlib import Path
from types import SimpleNamespace

from page_harness import SERVICES, page_tree, run_page, served_page

from portdeck import forward
from portdeck.proxy import (
    CATALOG_EVERY_MS,
    START_ALL_HOOK,
    START_ALL_PATH,
    START_ALL_REFUSED,
    START_ALL_STARTED,
    _page,
    build_app,
)
from portdeck.registry import Service
from portdeck.settings import Settings

ON = Settings(port=9123, registry_path=Path("/nonexistent"), page_forward=True)
OWN_HOST = "127.0.0.1:9123"
START = "POST /forward/demo-orders/start"
STOP = "POST /forward/demo-orders/stop"
NAMED = "({service: b.dataset.service, text: b.textContent, label: b.getAttribute('aria-label')})"
PRESS = "const b = $('button[data-service=\"demo-orders\"]');\nawait click(b);\n"
LABELS = '$$("#portdeck-catalog button[data-action]").map((b) => b.getAttribute("aria-label"))'
TICK = f"await tick({CATALOG_EVERY_MS});\n"


def _nodes(node: dict):
    for child in node["children"]:
        if isinstance(child, dict):
            yield child
            yield from _nodes(child)


def _controls(page: str) -> list[tuple[dict, str]]:
    """(attrs, text) for every row control button inside the catalog section."""
    (catalog,) = [
        n for n in _nodes(page_tree(page))
        if n["tag"] == "section" and n["attrs"].get("id") == "portdeck-catalog"
    ]
    return [
        (n["attrs"], "".join(c for c in n["children"] if isinstance(c, str)))
        for n in _nodes(catalog)
        if n["tag"] == "button" and "data-action" in n["attrs"]
    ]


def _app(started: list, stopped: list):
    return build_app(SERVICES, ON, live=dict, page_forward=(started.append, stopped.append))


def _run(kubectl, routes: dict, steps: str) -> dict:
    started, stopped = [], []
    out = run_page(_app(started, stopped), {"GET /status": [[200, []]], **routes}, steps)
    assert started == stopped == []
    assert kubectl.calls == []
    return out


def _status(state: str, reason: str) -> str:
    report = [{"name": "demo-orders", "state": state, "reason": reason}]
    return f"route('GET /status', [[200, {json.dumps(report)}]]);\n"


def test_served_rows_name_each_button_by_word_and_service(kubectl):
    controls = _controls(served_page(_app([], [])).text)
    assert len(controls) == 2
    for attrs, text in controls:
        assert attrs["aria-label"] == text + " " + attrs["data-service"]
        assert attrs["aria-label"].startswith(text)
    assert controls[0][0]["aria-label"] != controls[1][0]["aria-label"]
    assert {attrs["data-service"] for attrs, _ in controls} == {"demo-orders", "sample-billing"}
    assert kubectl.calls == []


def test_served_stop_row_names_stop():
    page = _page(
        "invented-token",
        SERVICES,
        OWN_HOST,
        live={"demo-orders": SimpleNamespace(state="running")},
        end_leftovers=True,
    )
    labels = {attrs["data-service"]: attrs["aria-label"] for attrs, _ in _controls(page)}
    assert labels == {"demo-orders": "stop demo-orders", "sample-billing": "start sample-billing"}


def test_html_special_name_is_escaped_in_the_label():
    name = "demo-<&\"'>"
    odd = Service(**{**vars(SERVICES[0]), "name": name})
    page = _page("invented-token", (odd,), OWN_HOST, live={}, end_leftovers=True)
    assert 'aria-label="start demo-&lt;&amp;&quot;&#x27;&gt;"' in page
    ((attrs, _),) = _controls(page)
    assert attrs["aria-label"] == "start " + name


def test_press_start_then_stop_renames_the_button(kubectl):
    routes = {
        START: [[202, "forward start requested: demo-orders"]],
        STOP: [[200, "forward stopped: demo-orders"]],
    }
    steps = PRESS + f"const a = {NAMED};\nawait click(b);\nemit({{a, b: {NAMED}}});\n"
    result = _run(kubectl, routes, steps)["result"]
    a, b = result["a"], result["b"]
    assert a == {"service": "demo-orders", "text": "stop", "label": "stop demo-orders"}
    assert b == {"service": "demo-orders", "text": "start", "label": "start demo-orders"}
    assert "start" not in a["label"]
    assert "stop" not in b["label"]


def test_refused_press_keeps_the_name(kubectl):
    routes = {START: [[403, "refused: x"]]}
    result = _run(kubectl, routes, PRESS + f"emit({NAMED});\n")["result"]
    assert result["label"] == "start demo-orders"


def test_status_read_renames_the_button(kubectl):
    steps = (
        _status("running", forward.REASON_FORWARDING)
        + TICK
        + f"const a = {LABELS};\n"
        + _status("failed", forward.REASON_NOT_RUNNING)
        + TICK
        + f"emit({{a, b: {LABELS}}});\n"
    )
    result = _run(kubectl, {}, steps)["result"]
    assert result["a"][0] == "stop demo-orders"
    assert result["b"][0] == "start demo-orders"


def test_start_all_renames_started_rows_only(kubectl):
    started_line = "forward start requested: demo-orders"
    entries = [
        {"name": "demo-orders", "outcome": START_ALL_STARTED, "answer": started_line},
        {"name": "sample-billing", "outcome": START_ALL_REFUSED, "answer": "refused: x"},
    ]
    steps = f"await click($('#{START_ALL_HOOK}'));\nemit({LABELS});\n"
    result = _run(kubectl, {"POST " + START_ALL_PATH: [[200, entries]]}, steps)["result"]
    assert result == ["stop demo-orders", "start sample-billing"]
