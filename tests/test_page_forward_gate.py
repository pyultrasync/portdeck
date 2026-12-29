"""The page under `up` reads forward state before it requests any service document; under
`serve` it loads every document as before. Read as text; no browser."""

import json
from pathlib import Path

from starlette.testclient import TestClient

from portdeck.forward import LIVE_STATES, LiveState
from portdeck.proxy import (
    CATALOG_RUNNING,
    GATE_LOAD,
    GATE_LOAD_AT,
    GATE_POLL_AT,
    GATE_START,
    GATE_START_AT,
    GATE_UNREAD,
    PAGE,
    STATUS_READ_LIMIT_MS,
    _gate,
    build_app,
)
from portdeck.registry import Service
from portdeck.settings import Settings

FIXED_TOKEN = "invented-page-token-" + "0" * 23
SETTINGS = Settings(port=9123, registry_path=Path("/nonexistent"))
PASS_THROUGH = Settings(port=9123, registry_path=Path("/nonexistent"), refuse_not_forwarded=False)
SERVICES = (
    Service(
        name="demo-orders",
        context="invented-ctx-east",
        namespace="demo",
        target="svc/demo-orders",
        remote_port=8080,
        local_port=18080,
        openapi_path="/openapi.json",
        environment="dev",
        read_only=False,
    ),
    Service(
        name="sample-billing",
        context="invented-ctx-west",
        namespace="demo",
        target="svc/sample-billing",
        remote_port=8000,
        local_port=18081,
        openapi_path="/openapi.json",
        environment="staging",
        read_only=True,
    ),
)
SPEC_CALL = 'customFetch("/spec/"'
ELSE_BRANCH = (
    "    } else {\n"
    "      showReason(c, entry === undefined ? GATE_UNREAD : entry.reason);\n"
    "      outcomes.set(c.slug, null);\n"
    "    }\n"
)


def _client(app) -> TestClient:
    return TestClient(app, base_url="http://127.0.0.1:9123", client=("127.0.0.1", 50000))


def _pages(monkeypatch) -> tuple[str, str]:
    monkeypatch.setattr("portdeck.proxy.secrets.token_urlsafe", lambda _: FIXED_TOKEN)
    serve = _client(build_app(SERVICES, SETTINGS)).get("/").text
    up = _client(build_app(SERVICES, PASS_THROUGH, live=dict)).get("/").text
    return serve, up


def _main_script(page: str) -> str:
    return page.split("<script>\n", 1)[1].split("</script>", 1)[0]


def _catalog(page: str) -> str:
    return page.split('<script id="portdeck-catalog-script">\n', 1)[1].split("</script>", 1)[0]


def _gate_body(page: str) -> str:
    start = page.index("async function gateDocuments(gated = configs) {\n")
    return page[start : page.index("\n}\n", start) + 1]


def test_each_gate_anchor_occurs_once_in_the_page():
    """Fails if a gate anchor is missing from the page or occurs more than once."""
    assert PAGE.count(GATE_LOAD_AT) == PAGE.count(GATE_START_AT) == 1
    assert GATE_LOAD == "}\n"
    assert PAGE.count(GATE_POLL_AT) == 1
    assert GATE_POLL_AT not in GATE_START


def test_serve_page_carries_no_gate(monkeypatch):
    """Fails if the `serve` page carries the gate or loses its at-once document load."""
    serve, _ = _pages(monkeypatch)
    assert GATE_LOAD_AT in serve
    assert GATE_START_AT in serve
    assert "gateDocuments" not in serve
    assert json.dumps(GATE_UNREAD) not in serve
    assert serve.count(SPEC_CALL) == 1


def test_up_page_is_the_serve_page_with_the_gate(monkeypatch):
    """Fails if the `up` page differs from the `serve` page by anything but the gate."""
    serve, up = _pages(monkeypatch)
    assert up == _gate(serve)
    assert up != serve
    assert up.count(GATE_START) == 1
    assert GATE_LOAD_AT not in up


def test_the_state_read_is_issued_before_any_document_request(monkeypatch):
    """Fails if the `up` page can request a document before it has read forward state."""
    _, up = _pages(monkeypatch)
    main = _main_script(up)
    assert "configs.forEach(async (c) => {" not in main
    assert main.count("loadDocument(") == 2
    gate = _gate_body(up)
    read = gate.index('await customFetch("/status", statusLimit())')
    assert read < gate.index("gated.forEach(") < gate.index("retryDocument(c)")
    assert gate.count("customFetch(") == 1
    assert SPEC_CALL not in gate
    assert "if (configs.length > 0) {\n  gateDocuments();\n  refreshCatalog();\n}\n" in up
    assert _catalog(up).count('customFetch("/status"') == 2


def test_a_not_running_forward_gets_no_request_and_shows_its_reason(monkeypatch):
    """Fails if a service whose forward is not running gets a request or no reason."""
    _, up = _pages(monkeypatch)
    assert ELSE_BRANCH in GATE_START
    assert ELSE_BRANCH in up
    for call in ("loadDocument", "retryDocument", "customFetch", "setTimeout"):
        assert call not in ELSE_BRANCH
    assert "showReason" in ELSE_BRANCH
    assert "entry.reason" in ELSE_BRANCH


def test_a_running_forward_loads_its_document_as_before():
    """Fails if a service whose forward is running does not load its document as before."""
    assert (
        "    if (entry !== undefined && entry.state === CATALOG_RUNNING) {\n"
        "      retryDocument(c);\n"
        "    } else {\n"
    ) in GATE_START
    assert CATALOG_RUNNING == "running"
    assert CATALOG_RUNNING in LIVE_STATES
    assert GATE_START.count("retryDocument(") == 1


def test_a_failed_state_read_shows_the_failure_and_requests_no_document(monkeypatch):
    """Fails if a failed state read falls back to requesting documents or hides the failure."""
    _, up = _pages(monkeypatch)
    assert "const GATE_UNREAD = " + json.dumps(GATE_UNREAD) + ";\n" in up
    assert "  let report = null;\n" in up
    assert (
        "    if (response.ok) {\n"
        "      report = new Map((await response.json()).map((entry) => [entry.name, entry]));\n"
    ) in up
    assert "  } catch (error) {}\n" in up
    assert "entry === undefined ? GATE_UNREAD" in ELSE_BRANCH


def test_one_named_time_limit_bounds_both_status_reads(monkeypatch):
    """Fails if either `/status` read under `up` runs without the one named time limit."""
    _, up = _pages(monkeypatch)
    assert STATUS_READ_LIMIT_MS == 2000
    assert "const STATUS_READ_LIMIT_MS = " + str(STATUS_READ_LIMIT_MS) + ";\n" in up
    assert up.count("AbortSignal.timeout(STATUS_READ_LIMIT_MS)") == 1
    assert up.count('customFetch("/status", statusLimit())') == 2
    assert 'customFetch("/status")' not in up
    poll = up.split("async function refreshCatalog() {", 1)[1].split("setTimeout(refreshCatalog", 1)[0]
    assert 'customFetch("/status", statusLimit())' in poll
    assert "setTimeout(refreshCatalog, CATALOG_EVERY_MS)" in up


def test_a_timed_out_first_read_takes_the_unread_fallback(monkeypatch):
    """Fails if a first read that runs past its limit does not fall back to the unread reason."""
    _, up = _pages(monkeypatch)
    gate = _gate_body(up)
    read = gate.index('customFetch("/status", statusLimit())')
    assert read < gate.index("  } catch (error) {}\n") < gate.index(ELSE_BRANCH)
    assert "entry === undefined ? GATE_UNREAD" in ELSE_BRANCH


def test_the_first_read_stores_each_state_it_reads(monkeypatch):
    """Fails if the first read does not store each state it reads where the poll looks."""
    _, up = _pages(monkeypatch)
    gate = _gate_body(up)
    assert "      forwardStates.set(c.slug, entry.state);\n" in gate
    assert "      forwardStates.delete(c.slug);\n" in gate
    assert up.count("const forwardStates = new Map();") == 1
    each = gate[gate.index("gated.forEach(") :]
    load = each.index("retryDocument(c)")
    assert each.index("forwardStates.delete(c.slug);") < load
    assert each.index("forwardStates.set(c.slug, entry.state);") < load


def test_a_fallback_service_gets_its_one_load_when_a_later_read_shows_running(monkeypatch):
    """Fails if a service on the unread fallback cannot load once a later read shows running."""
    _, up = _pages(monkeypatch)
    gate = _gate_body(up)
    assert "outcomes.set(c.slug, null);" in ELSE_BRANCH
    assert "    if (entry === undefined) {\n      forwardStates.delete(c.slug);\n" in gate
    assert "const turned = entry.state === CATALOG_RUNNING" in up
    assert "&& forwardStates.get(c.slug) !== CATALOG_RUNNING;" in up
    assert "if (turned && outcomes.get(c.slug) === null) {" in up
    assert "retryDocument(c);" in up
    assert SPEC_CALL not in gate


def test_serve_page_is_unchanged_by_the_time_limit(monkeypatch):
    """Fails if the `serve` page carries the time limit or changes from one load to the next."""
    serve, _ = _pages(monkeypatch)
    assert serve.count('customFetch("/status")') == 1
    assert "statusLimit" not in serve
    assert "STATUS_READ_LIMIT_MS" not in serve
    assert "AbortSignal" not in serve
    assert serve == _client(build_app(SERVICES, SETTINGS)).get("/").text


def test_the_poll_starts_independently_of_the_first_read(monkeypatch):
    """Fails if the catalog poll waits on the first read instead of starting right after it."""
    _, up = _pages(monkeypatch)
    assert "refreshCatalog" not in _gate_body(up)
    assert "if (configs.length > 0) {\n  gateDocuments();\n  refreshCatalog();\n}\n" in up
    assert up.count("  refreshCatalog();\n") == 1
    assert "if (turned && outcomes.get(c.slug) === null) {" in up


def test_the_status_route_carries_the_reason_the_gate_shows(monkeypatch):
    """Fails if /status does not carry the state and reason the gate shows."""
    monkeypatch.setattr("portdeck.proxy.secrets.token_urlsafe", lambda _: FIXED_TOKEN)
    live = {"demo-orders": LiveState("needs-login", "invented login expired")}
    client = _client(build_app(SERVICES, SETTINGS, live=lambda: live))
    page = client.get("/").text
    token = page.split('name="portdeck-token" content="', 1)[1].split('"', 1)[0]
    report = client.get("/status", headers={"x-portdeck-token": token}).json()
    assert report[0] == {
        "name": "demo-orders",
        "state": "needs-login",
        "reason": "invented login expired",
    }
    assert report[1]["state"] != CATALOG_RUNNING
