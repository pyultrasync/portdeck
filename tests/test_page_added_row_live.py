"""A Kubernetes row added from the page joins the page's live services: it reads its forward
state, offers start, and loads its API document only once its forward runs. Run through
tests/page_harness.py with mocked answers; kubectl is reached only through the one fake in
tests/conftest.py. Invented names only."""

import contextlib
import json

import pytest
from page_harness import DOC, SERVICES, run_page, served_page

from portdeck import cli
from portdeck.proxy import (
    ADD_DONE,
    CATALOG_BLANK,
    CATALOG_EVERY_MS,
    CATALOG_LOADED,
    DISCOVERY_PATH,
    FORWARD_HOOK_ON,
    FORWARD_MARK_ON,
    FORWARD_PHRASES,
    FREE_LABEL,
    HISTORY_LABEL,
    NO_DOCUMENT_MARK,
    ONE_PRESS_PATH,
    PRESS_ADDED_JOIN,
    PRESS_ADDED_MARK,
    SERVICES_READ_HEADER,
    SUMMARY_RUNNING,
    SUMMARY_SERVICES,
    build_app,
)
from portdeck.registry import Service
from portdeck.settings import Settings

CONTEXT = "invented-ctx-east"
NAME = "invented-new"
SPEC = "/spec/" + NAME
START = f"/forward/{NAME}/start"
ENTRY = {
    "name": NAME,
    "context": CONTEXT,
    "namespace": "demo",
    "target": "svc/" + NAME,
    "remotePort": 8080,
    "localPort": 18090,
    "openapiPath": "/openapi.json",
    "environment": "dev",
}
ADDED = Service(
    name=NAME,
    context=CONTEXT,
    namespace="demo",
    target="svc/" + NAME,
    remote_port=8080,
    local_port=18090,
    openapi_path="/openapi.json",
    environment="dev",
    read_only=True,
)
ADDRESS_ENTRY = {
    "name": "invented-address",
    "address": "http://invented-host.invalid:8080",
    "environment": "dev",
}
LISTED = [{"name": NAME, "readiness": "ready", "reason": None, "registered": False}]
PRESS = (
    f'$("#portdeck-listing-context").value = "{CONTEXT}";\n'
    '$("#portdeck-listing-namespace").value = "demo";\n'
    'await click($("#portdeck-listing-run"));\n'
    'const box = $("#portdeck-listing-rows input[data-select]");\n'
    "box.checked = true;\n"
    "await click(box);\n"
    '$("#portdeck-batch-environment").value = "dev";\n'
    'await click($("#portdeck-batch-press"));\n'
)
FORM = (
    "const entry = " + json.dumps(ENTRY) + ";\n"
    "$$('#portdeck-add input[data-field]').forEach((input) => {"
    " input.value = String(entry[input.dataset.field] ?? ''); });\n"
    "await click($('#portdeck-add-preview'));\n"
    "await click($('#portdeck-add-confirm'));\n"
)
ADDS = {"press": PRESS, "form": FORM}
TICK = f"await tick({CATALOG_EVERY_MS});\n"
# A finished load shows in the document cell at the next poll, so a test reads it one TICK later.
# The added row is always the table's last; every cell is read by its column name.
READ = (
    'const rows = () => $$("#portdeck-catalog tbody tr");\n'
    "const last = () => rows().length - 1;\n"
    'const control = () => rows()[last()].querySelector("button[data-action]");\n'
    "const read = () => ({\n"
    '  service: cellText(last(), "service"),\n'
    '  state: partText(last(), "forward", "state"),\n'
    '  reason: partText(last(), "forward", "reason"),\n'
    '  outcome: partText(last(), "document", "outcome"),\n'
    '  count: partText(last(), "document", "count"),\n'
    "});\n"
    "const readControl = () => {\n"
    '  const marker = rows()[last()].querySelector("span[data-forward-state]");\n'
    "  return { action: control().dataset.action, text: control().textContent,\n"
    '    label: control().getAttribute("aria-label"), marker: marker.textContent,\n'
    "    hook: marker.dataset.forwardState };\n"
    "};\n"
)
COMPARED = (
    "data-col", "data-label", "data-part", "title", "type", "data-service", "data-action",
    "aria-label", "data-forward-state", "class", "role", "aria-live",
)
COLUMNS = ("namespace", "service", "environment", "forward", "document", "action")
TREES = (
    "const names = " + json.dumps(COMPARED) + ";\n"
    "const tree = (node) => node.tagName === undefined ? node.textContent : {\n"
    "  tag: node.tagName,\n"
    "  attrs: names.map((name) => node.getAttribute(name)),\n"
    "  children: node.childNodes.map(tree),\n"
    "};\n"
    f'emit({{ config: configs.find((c) => c.slug === "{NAME}"),\n'
    "  cells: Object.fromEntries(" + json.dumps(COLUMNS) + ".map(\n"
    "    (column) => [column, tree(catalogCell(rows()[last()], column))])) });\n"
)


def _app(tmp_path, services=(), page_forward=True):
    registry = tmp_path / "services.toml"
    registry.write_text(cli.EMPTY_SERVICES)
    settings = Settings(
        port=9123,
        registry_path=registry,
        discovery_contexts=(CONTEXT,),
        page_discovery=True,
        page_add_service=True,
        page_forward=page_forward,
    )
    return build_app(
        services,
        settings,
        live=dict,
        page_forward=(lambda s: None, lambda s: None),
        services_file=registry,
        list_services=lambda c, n: (),
        spec_probe=True,
        listed_forward=lambda c, n, s: contextlib.nullcontext(),
    )


def _status(state: str) -> list:
    """GET /status with the added service in `state` and every other service not started."""
    others = [
        {"name": s.name, "state": "not-started", "reason": "invented wait"} for s in SERVICES
    ]
    return [[200, [*others, {"name": NAME, "state": state, "reason": "invented " + state}]]]


def _turn(state: str) -> str:
    return f'route("GET /status", {json.dumps(_status(state))});\n' + TICK


def _routes(state: str = "not-started", outcome: str = "found") -> dict:
    result = {
        "context": CONTEXT, "namespace": "demo", "service": NAME, "state": outcome,
        "outcome": outcome, "name": NAME, "reason": None,
    }
    pressed = {
        "results": [result], "renames": [], "written": True, "needs": None, "next_start": [],
    }
    return {
        "GET /status": _status(state),
        f"GET {DISCOVERY_PATH}?context={CONTEXT}&namespace=demo": [
            [200, LISTED, {SERVICES_READ_HEADER: "invented-digest"}]
        ],
        "POST " + ONE_PRESS_PATH: [[200, pressed]],
        "POST /services/preview": [
            [200, {"entry": "invented entry text", "proof": "invented-proof"}]
        ],
        "POST /services/add": [[200, ADD_DONE + NAME]],
        "POST " + START: [[200, "invented start answer"]],
        "GET " + SPEC: [[200, DOC]],
    }


def _sent(out: dict, method: str, path: str) -> int:
    return len([c for c in out["calls"] if (c["method"], c["path"]) == (method, path)])


@pytest.mark.parametrize("services", [SERVICES, ()], ids=["services", "empty"])
@pytest.mark.parametrize("add", ADDS)
def test_an_added_row_reads_its_state_starts_and_loads_once(kubectl, tmp_path, add, services):
    """Fails if an added row does not show its state, start on one click and load once, without
    a reload."""
    steps = (
        READ + ADDS[add] + TICK
        + "const idle = { ...read(), ...readControl() };\n"
        + "await click(control());\n"
        + _turn("running") + TICK + TICK
        + "emit({ idle, running: { ...read(), ...readControl() },\n"
        '  summary: $("#portdeck-summary").textContent });\n'
    )
    out = run_page(_app(tmp_path, services), _routes(), steps)
    idle, running = out["result"]["idle"], out["result"]["running"]
    assert idle["service"] == NAME
    assert idle["state"] == FORWARD_PHRASES["not-started"]
    assert idle["reason"] == "invented not-started"
    assert (idle["action"], idle["text"], idle["label"]) == ("start", "start", "start " + NAME)
    assert running["state"] == FORWARD_PHRASES["running"]
    assert (running["outcome"], running["count"]) == (CATALOG_LOADED, "3")
    assert (running["action"], running["label"]) == ("stop", "stop " + NAME)
    assert (running["marker"], running["hook"]) == (FORWARD_MARK_ON, FORWARD_HOOK_ON)
    assert out["result"]["summary"] == (
        f"{SUMMARY_SERVICES}{len(services) + 1}{SUMMARY_RUNNING}1"
    )
    assert _sent(out, "POST", START) == 1
    assert _sent(out, "GET", SPEC) == 1
    assert _sent(out, "GET", "/") == 0
    assert out["unrouted"] == []
    assert kubectl.calls == []


@pytest.mark.parametrize("add", ADDS)
def test_an_added_row_loads_no_document_before_its_forward_runs(kubectl, tmp_path, add):
    """Fails if an added row's document is requested or shown before its forward is running."""
    states = ("not-started", "starting", "failed")
    steps = READ + ADDS[add] + "const seen = [];\n"
    steps += "".join(_turn(state) + "seen.push(read().state);\n" for state in states)
    out = run_page(_app(tmp_path, SERVICES), _routes(), steps + "emit(seen);\n")
    assert out["result"] == [FORWARD_PHRASES[state] for state in states]
    assert [c for c in out["calls"] if c["path"].startswith("/spec/")] == []
    assert out["scalar"] == []
    assert out["unrouted"] == []
    assert kubectl.calls == []


@pytest.mark.parametrize("state", ["not-started", "running"])
def test_an_added_row_matches_the_row_the_server_gives_it_at_load(kubectl, tmp_path, state):
    """Fails if an added row's config or cells differ from those of the same service at load."""
    polls = TICK + TICK + TREES
    added = run_page(_app(tmp_path, SERVICES), _routes(state), READ + FORM + polls)
    loaded = run_page(_app(tmp_path, (*SERVICES, ADDED)), _routes(state), READ + polls)
    environment = loaded["result"]["cells"]["environment"]
    text, *buttons = environment["children"]
    assert [b if isinstance(b, str) else b["children"] for b in buttons] == [
        " ", ["edit"], " ", ["remove"],
    ]
    environment["children"] = [text]
    assert added["result"]["config"] == loaded["result"]["config"]
    assert added["result"]["config"]["slug"] == NAME
    assert added["result"]["cells"] == loaded["result"]["cells"]
    assert added["unrouted"] == loaded["unrouted"] == []
    assert kubectl.calls == []


def test_a_row_added_with_no_document_never_asks_for_one(kubectl, tmp_path):
    """Fails if a service added with no API document is asked for one once it runs."""
    steps = READ + PRESS + TICK + TICK + "emit(read());\n"
    out = run_page(_app(tmp_path), _routes("running", "no-document"), steps)
    assert out["result"]["state"] == FORWARD_PHRASES["running"]
    assert out["result"]["outcome"] == NO_DOCUMENT_MARK
    assert _sent(out, "GET", SPEC) == 0
    assert out["unrouted"] == []
    assert kubectl.calls == []


def test_the_added_mark_stays_beside_the_live_state(kubectl, tmp_path):
    """Fails if a poll removes the added mark, or the mark hides the live state."""
    app = _app(tmp_path)
    out = run_page(app, _routes(), READ + PRESS + TICK + 'emit(cellText(last(), "forward"));\n')
    assert out["result"] == (
        PRESS_ADDED_MARK + PRESS_ADDED_JOIN
        + FORWARD_PHRASES["not-started"] + " invented not-started"
    )
    assert "reload to start" not in served_page(app).text
    assert out["unrouted"] == []
    assert kubectl.calls == []


def test_an_address_row_added_first_is_left_as_it_is(kubectl, tmp_path):
    """Fails if a Kubernetes row added after an address row writes into the address row."""
    steps = (
        READ
        + "addressListMark(addressRow(" + json.dumps(ADDRESS_ENTRY) + "));\n"
        + "const at = last();\n"
        + FORM + TICK + TICK
        + 'emit({ added: read(), address: ["service", "forward", "document", "action"]\n'
        "  .map((column) => cellText(at, column)) });\n"
    )
    out = run_page(_app(tmp_path, SERVICES), _routes("running"), steps)
    added = out["result"]["added"]
    assert (added["service"], added["state"]) == (NAME, FORWARD_PHRASES["running"])
    assert (added["outcome"], added["count"]) == (CATALOG_LOADED, "3")
    assert out["result"]["address"] == [
        ADDRESS_ENTRY["name"],
        f"{PRESS_ADDED_MARK}{PRESS_ADDED_JOIN}{CATALOG_BLANK} {CATALOG_BLANK}",
        f"{NO_DOCUMENT_MARK} {CATALOG_BLANK} {HISTORY_LABEL} {FREE_LABEL}",
        "",
    ]
    assert out["unrouted"] == []
    assert kubectl.calls == []


def test_an_added_row_offers_no_control_where_the_page_has_none(kubectl, tmp_path):
    """Fails if an added row offers start on a page without controls, or lacks its state there."""
    steps = READ + FORM + TICK + "emit({ ...read(), control: control() !== null });\n"
    out = run_page(_app(tmp_path, SERVICES, page_forward=False), _routes(), steps)
    assert out["result"]["service"] == NAME
    assert out["result"]["state"] == FORWARD_PHRASES["not-started"]
    assert out["result"]["control"] is False
    assert out["unrouted"] == []
    assert kubectl.calls == []
