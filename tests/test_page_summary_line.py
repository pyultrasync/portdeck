"""The services table's summary line: a served count, then a running count after each status read."""

import json
from pathlib import Path

import pytest
from page_harness import DOC, SERVICES, run_page
from starlette.testclient import TestClient

from portdeck import forward
from portdeck.forward import LiveState
from portdeck.proxy import (
    CATALOG_EVERY_MS,
    CATALOG_HEADING,
    CATALOG_RUNNING,
    NARROW_OPEN,
    PAGE_STYLE,
    REASON_NOT_STARTED,
    SERVICES_HEAD_ID,
    SERVICES_HEAD_OPEN,
    SERVICES_HEAD_STYLE,
    STATUS_NOT_STARTED,
    SUMMARY_RUNNING,
    SUMMARY_SERVICES,
    TOOLBAR_OPEN,
    TOOLBAR_STYLE,
    build_app,
)
from portdeck.registry import Service
from portdeck.settings import Settings

SETTINGS = Settings(port=9123, registry_path=Path("/nonexistent"))
OPEN = '<span id="portdeck-summary">'
READ = "document.getElementById('portdeck-summary').textContent"


def _invented(n):
    return tuple(
        Service(
            name=f"invented-svc-{i}",
            context="invented-ctx-east",
            namespace="demo",
            target=f"svc/invented-svc-{i}",
            remote_port=8080,
            local_port=18100 + i,
            openapi_path="/openapi.json",
            environment="dev",
            read_only=False,
        )
        for i in range(n)
    )


def _get(app):
    client = TestClient(app, base_url="http://127.0.0.1:9123", client=("127.0.0.1", 50000))
    return client.get("/").text


def _caption(page):
    return page.split(OPEN, 1)[1].split("</span>", 1)[0]


def _status(states):
    return [
        {
            "name": service.name,
            "state": state,
            "reason": (
                REASON_NOT_STARTED if state == STATUS_NOT_STARTED else forward.REASON_FORWARDING
            ),
        }
        for service, state in zip(SERVICES, states, strict=True)
    ]


def test_the_wording_is_exact():
    """Breaks if either fixed piece of the summary wording changes."""
    assert SUMMARY_SERVICES == "services: "
    assert SUMMARY_RUNNING == ", running: "


def test_the_summary_follows_the_services_heading():
    """Breaks if the summary moves from beside the heading or appears twice."""
    page = _get(build_app(SERVICES, SETTINGS))
    assert (
        '<section id="portdeck-catalog">\n'
        + SERVICES_HEAD_OPEN
        + CATALOG_HEADING
        + OPEN
        + "services: 2</span>\n</div>\n"
    ) in page
    assert page.count(OPEN) == 1
    assert TOOLBAR_OPEN + OPEN not in page


def test_the_summary_is_muted_and_inline_beside_the_heading():
    """Breaks if the heading row loses its inline layout or the summary its muted colour."""
    assert SERVICES_HEAD_ID == "portdeck-services-head"
    assert PAGE_STYLE.count(SERVICES_HEAD_STYLE) == 1
    assert (
        "#portdeck-catalog #portdeck-summary { color: var(--portdeck-muted); }"
        in SERVICES_HEAD_STYLE
    )
    assert "#portdeck-catalog #portdeck-services-head { display: flex;" in SERVICES_HEAD_STYLE
    assert "align-items: baseline;" in SERVICES_HEAD_STYLE
    assert (
        PAGE_STYLE.index(TOOLBAR_STYLE)
        < PAGE_STYLE.index(SERVICES_HEAD_STYLE)
        < PAGE_STYLE.index(NARROW_OPEN)
    )


@pytest.mark.parametrize("n", (1, 2, 3))
def test_the_summary_shows_n_registered(n):
    """Breaks if the served count is not the number of registered services."""
    assert _caption(_get(build_app(_invented(n), SETTINGS))) == f"services: {n}"


def test_zero_services_still_render_a_count_of_0():
    """Breaks if an empty registry drops the count instead of showing 0."""
    assert _caption(_get(build_app((), SETTINGS))) == "services: 0"


@pytest.mark.parametrize(
    ("settings", "extra"),
    (
        (SETTINGS, {}),
        (SETTINGS, {"live": dict}),
        (
            Settings(port=9123, registry_path=Path("/nonexistent"), page_forward=True),
            {
                "live": lambda: {
                    "demo-orders": LiveState("running", forward.REASON_FORWARDING)
                },
                "page_forward": ([].append, [].append),
            },
        ),
    ),
    ids=("serve", "up", "controls"),
)
def test_no_served_page_claims_a_running_count(settings, extra):
    """Breaks if any serve path renders a running count on the server."""
    caption = _caption(_get(build_app(SERVICES, settings, **extra)))
    assert caption == "services: 2"
    assert SUMMARY_RUNNING not in caption


SEQUENCE = (
    (STATUS_NOT_STARTED, STATUS_NOT_STARTED),
    (CATALOG_RUNNING, STATUS_NOT_STARTED),
    (CATALOG_RUNNING, CATALOG_RUNNING),
    ("stopped", CATALOG_RUNNING),
    ("stopped", "stopped"),
)


@pytest.mark.parametrize("live", (None, dict))
def test_the_running_count_follows_each_status_read(live):
    """Breaks if the client line does not recount exactly-running services on each read."""
    app = build_app(SERVICES, SETTINGS, live=live)
    routes = {
        "GET /status": [[200, _status(SEQUENCE[0])]],
        "GET /spec/demo-orders": [[200, DOC]],
        "GET /spec/sample-billing": [[200, DOC]],
    }
    steps = "await settle();\n" f"const seen = [{READ}];\n"
    for states in SEQUENCE[1:]:
        steps += (
            f"route('GET /status', [[200, {json.dumps(_status(states))}]]);\n"
            f"await tick({CATALOG_EVERY_MS});\n"
            f"seen.push({READ});\n"
        )
    steps += "emit(seen);\n"
    assert run_page(app, routes, steps)["result"] == [
        "services: 2, running: " + str(m) for m in (0, 1, 2, 1, 0)
    ]


def test_no_running_count_before_any_state_is_known():
    """Breaks if a failed status read changes the served line."""
    app = build_app(SERVICES, SETTINGS)
    routes = {
        "GET /status": [[503, "invented unavailable"]],
        "GET /spec/demo-orders": [[200, DOC]],
        "GET /spec/sample-billing": [[200, DOC]],
    }
    steps = (
        "await settle();\n"
        f"const seen = [{READ}];\n"
        f"await tick({CATALOG_EVERY_MS});\n"
        f"seen.push({READ});\n"
        "emit(seen);\n"
    )
    assert run_page(app, routes, steps)["result"] == ["services: 2", "services: 2"]


def test_zero_services_page_keeps_the_count_and_reads_no_status():
    """Breaks if an empty page loses its count or starts reading /status."""
    out = run_page(build_app((), SETTINGS), {}, f"emit({READ});")
    assert out["result"] == "services: 0"
    assert all(call.get("path") != "/status" for call in out["calls"])
