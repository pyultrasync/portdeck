"""A row added from the page for an address is checked once by the add itself and joins the page's
live services: it shows its state and loads its document, or shows why not, with no reload. Page
scripts run through tests/page_harness.py with mocked answers; address checks are answered only by
the conftest port stand-in and kubectl only by the conftest fake. Invented names only."""

import json

import pytest
from page_harness import DOC, SERVICES, run_page
from starlette.testclient import TestClient

from portdeck import cli, forward
from portdeck.forward import REASON_ANSWERED, REASON_NOT_ANSWERING
from portdeck.proxy import (
    ADD_CONFIRM_PATH,
    ADD_DONE,
    ADD_DONE_MANY,
    ADD_PREVIEW_PATH,
    ADDRESS_ADD_ID,
    ADDRESS_ANSWERING,
    ADDRESS_CHECK_PATH,
    ADDRESS_LIST_ID,
    ADDRESS_NOT_ANSWERING,
    ADDRESS_RESULT_KEYS,
    CATALOG_BLANK,
    CATALOG_EVERY_MS,
    CATALOG_LOAD_AGAIN,
    CATALOG_LOADED,
    CATALOG_NOT_LOADED,
    FREE_LABEL,
    HISTORY_LABEL,
    JOIN_SKIPPED,
    NO_DOCUMENT_MARK,
    PRESS_ADDED_JOIN,
    PRESS_ADDED_MARK,
    REASON_NOT_STARTED,
    STATUS_NOT_STARTED,
    TOKEN_HEADER,
    build_app,
)
from portdeck.registry import Service
from portdeck.settings import Settings

LEDGER = {
    "name": "demo-ledger",
    "address": "http://127.0.0.1:18090",
    "environment": "dev",
    "openapiPath": "/openapi.json",
}
AUDIT = LEDGER | {"name": "demo-audit", "address": "http://127.0.0.1:18091"}
PLAIN = {"name": "demo-plain", "address": "http://127.0.0.1:18092", "environment": "dev"}
RUNNING = ("running", REASON_ANSWERED)
SILENT = ("not-answering", REASON_NOT_ANSWERING)
SHOWN = {
    RUNNING: f"{ADDRESS_ANSWERING} {REASON_ANSWERED}",
    SILENT: f"{ADDRESS_NOT_ANSWERING} {REASON_NOT_ANSWERING}",
}
NOT_LOADED = f"{CATALOG_NOT_LOADED}{REASON_NOT_ANSWERING} {CATALOG_LOAD_AGAIN}"
TICKS = f"await tick({CATALOG_EVERY_MS});\n" * 2
FORM = (
    "const entry = " + json.dumps(LEDGER) + ";\n"
    f"$$('#{ADDRESS_ADD_ID} input[data-field]').forEach((input) => {{"
    " input.value = entry[input.dataset.field] ?? ''; });\n"
    f"await click($('#{ADDRESS_ADD_ID}-preview'));\n"
    f"await click($('#{ADDRESS_ADD_ID}-confirm'));\n"
)
# The added row is always the table's last; every cell is read by its column name.
READ = (
    'const rows = () => $$("#portdeck-catalog tbody tr");\n'
    "const last = () => rows().length - 1;\n"
)
SHOW = (
    'emit({ forward: cellText(last(), "forward"),\n'
    '  outcome: partText(last(), "document", "outcome"),\n'
    '  count: partText(last(), "document", "count"),\n'
    '  action: catalogCell(rows()[last()], "action").childNodes.length });\n'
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
    "emit({ config: configs[configs.length - 1], kind: rows()[last()].dataset.kind,\n"
    "  cells: Object.fromEntries(" + json.dumps(COLUMNS) + ".map(\n"
    "    (column) => [column, tree(catalogCell(rows()[last()], column))])) });\n"
)


def _service(entry: dict) -> Service:
    return Service(
        name=entry["name"],
        context=None,
        namespace=None,
        target=None,
        remote_port=None,
        local_port=None,
        openapi_path=entry.get("openapiPath"),
        environment=entry["environment"],
        read_only=True,
        address=entry["address"],
    )


def _app(tmp_path, services=(), raises=None):
    registry = tmp_path / "services.toml"
    registry.write_text(cli.EMPTY_SERVICES)
    stop = forward.Stop()

    def address_check(service):
        if service.name == raises:
            raise UnicodeError("invented unreadable host name")
        return forward.check_address(service, stop)

    return build_app(
        tuple(services),
        Settings(port=9123, registry_path=registry, page_add_service=True, page_forward=True),
        live=stop.live,
        page_forward=(lambda s: None, lambda s: None),
        services_file=registry,
        address_check=address_check,
    )


def _routes(states: dict) -> dict:
    """The page's requests, with /status giving each named service its (state, reason)."""
    status = [
        {"name": s.name, "state": STATUS_NOT_STARTED, "reason": REASON_NOT_STARTED}
        for s in SERVICES
    ] + [{"name": n, "state": state, "reason": why} for n, (state, why) in states.items()]
    return {
        "GET /status": [[200, status]],
        "POST " + ADD_PREVIEW_PATH: [
            [200, {"entry": "invented entry text", "proof": "invented-proof"}]
        ],
        "POST " + ADD_CONFIRM_PATH: [[200, ADD_DONE + LEDGER["name"]]],
        **{f"GET /spec/{name}": [[200, DOC]] for name in states},
    }


def _sent(out: dict, path: str) -> int:
    return len([c for c in out["calls"] if (c["method"], c["path"]) == ("GET", path)])


class Client:
    """The app's in-process client; its one page load, for the token, is before any add."""

    def __init__(self, app):
        self.client = TestClient(
            app, base_url="http://127.0.0.1:9123", client=("127.0.0.1", 50000)
        )
        page = self.client.get("/").text
        self.headers = {
            TOKEN_HEADER: page.split('name="portdeck-token" content="', 1)[1].split('"', 1)[0],
            "x-portdeck-request": "1",
        }

    def add(self, entries: list[dict], batch: bool) -> list[str]:
        """Previews and adds in one request, or one request per entry; each add's answer."""
        answers = []
        for body in [{"entries": entries}] if batch else [{"entry": e} for e in entries]:
            shown = self.client.post(ADD_PREVIEW_PATH, headers=self.headers, json=body)
            assert shown.status_code == 200, shown.text
            confirmed = body | {"proof": shown.json()["proof"]}
            added = self.client.post(ADD_CONFIRM_PATH, headers=self.headers, json=confirmed)
            assert added.status_code == 200, added.text
            answers.append(added.text)
        return answers

    def states(self) -> dict:
        response = self.client.get("/status", headers=self.headers)
        assert response.status_code == 200
        return {row["name"]: (row["state"], row["reason"]) for row in response.json()}


@pytest.mark.parametrize("services", [SERVICES, ()], ids=["services", "empty"])
def test_an_answering_address_added_by_the_form_loads_at_once(kubectl, tmp_path, services):
    """Fails if an added answering address does not show its state and load its document once,
    without a reload, or gains a control."""
    app = _app(tmp_path, services)
    out = run_page(app, _routes({LEDGER["name"]: RUNNING}), READ + FORM + TICKS + SHOW)
    assert out["result"]["forward"] == SHOWN[RUNNING]
    assert (out["result"]["outcome"], out["result"]["count"]) == (CATALOG_LOADED, "3")
    assert out["result"]["action"] == 0
    assert _sent(out, "/spec/" + LEDGER["name"]) == 1
    assert _sent(out, "/") == 0
    assert out["unrouted"] == []
    assert kubectl.calls == []


def test_a_silent_address_added_by_the_form_shows_its_reason(kubectl, tmp_path):
    """Fails if an added address that does not answer hides its reason or is asked for its
    document."""
    app = _app(tmp_path, SERVICES)
    out = run_page(app, _routes({LEDGER["name"]: SILENT}), READ + FORM + TICKS + SHOW)
    assert out["result"]["forward"] == SHOWN[SILENT]
    assert out["result"]["outcome"] == NOT_LOADED
    assert out["result"]["action"] == 0
    assert _sent(out, "/spec/" + LEDGER["name"]) == 0
    assert _sent(out, "/") == 0
    assert out["unrouted"] == []
    assert kubectl.calls == []


def test_each_address_added_by_the_list_shows_its_own_outcome(kubectl, tmp_path):
    """Fails if a row of a several-address add shows another row's state or document, or loses
    its added mark."""
    entries = [LEDGER, AUDIT, PLAIN]
    names = [e["name"] for e in entries]
    found = [
        dict.fromkeys(ADDRESS_RESULT_KEYS) | {
            "address": e["address"], "name": e["name"], "path": e.get("openapiPath"),
            "state": "found" if "openapiPath" in e else "no-document", "registered": False,
        }
        for e in entries
    ]
    routes = _routes(dict(zip(names, (RUNNING, SILENT, RUNNING)))) | {
        "POST " + ADDRESS_CHECK_PATH: [[200, {"results": found}]],
        "POST " + ADD_PREVIEW_PATH: [[200, {"entries": [], "proof": "invented-proof"}]],
        "POST " + ADD_CONFIRM_PATH: [[200, ADD_DONE_MANY + ", ".join(names)]],
    }
    typed = "\n".join(e["address"] for e in entries)
    steps = (
        f"await typeInto($('#{ADDRESS_LIST_ID}-lines'), {json.dumps(typed)});\n"
        f"await click($('#{ADDRESS_LIST_ID}-check'));\n"
        f"for (const box of $$('#{ADDRESS_LIST_ID}-rows input[data-tick]')) {{\n"
        "  box.checked = true;\n"
        "  await click(box);\n"
        "}\n"
        f"await typeInto($('#{ADDRESS_LIST_ID}-environment'), 'dev');\n"
        f"await click($('#{ADDRESS_LIST_ID}-add'));\n"
        + TICKS
        + "const at = [2, 3, 4];\n"
        "emit({ services: at.map((i) => cellText(i, 'service')),\n"
        "  forwards: at.map((i) => cellText(i, 'forward')),\n"
        "  loaded: [partText(2, 'document', 'outcome'), partText(2, 'document', 'count')],\n"
        "  silent: partText(3, 'document', 'outcome'), plain: cellText(4, 'document') });\n"
    )
    out = run_page(_app(tmp_path, SERVICES), routes, steps)
    mark = PRESS_ADDED_MARK + PRESS_ADDED_JOIN
    assert out["result"] == {
        "services": names,
        "forwards": [mark + SHOWN[state] for state in (RUNNING, SILENT, RUNNING)],
        "loaded": [CATALOG_LOADED, "3"],
        "silent": NOT_LOADED,
        "plain": f"{NO_DOCUMENT_MARK} {CATALOG_BLANK} {HISTORY_LABEL} {FREE_LABEL}",
    }
    assert [_sent(out, "/spec/" + name) for name in names] == [1, 0, 0]
    assert out["unrouted"] == []
    assert kubectl.calls == []


@pytest.mark.parametrize("state", [RUNNING, SILENT], ids=["answering", "silent"])
@pytest.mark.parametrize("document", [True, False], ids=["document", "no-document"])
def test_an_added_address_row_matches_the_row_at_load(
    kubectl, port_check, tmp_path, state, document
):
    """Fails if an added address row's config, kind or cells differ from those of the same
    service at load."""
    entry = {k: v for k, v in LEDGER.items() if document or k != "openapiPath"}
    if state == RUNNING:
        port_check.answering.add(entry["address"])
    form = FORM.replace(json.dumps(LEDGER), json.dumps(entry))
    routes = _routes({entry["name"]: state})
    added = run_page(_app(tmp_path, SERVICES), routes, READ + form + TICKS + TREES)
    held = _app(tmp_path, (*SERVICES, _service(entry)))
    loaded = run_page(held, routes, READ + TICKS + TREES)
    environment = loaded["result"]["cells"]["environment"]
    text, *buttons = environment["children"]
    assert [b if isinstance(b, str) else b["children"] for b in buttons] == [
        " ", ["edit"], " ", ["remove"],
    ]
    environment["children"] = [text]
    assert added["result"] == loaded["result"]
    assert added["result"]["config"]["slug"] == entry["name"]
    assert added["result"]["kind"] == "address"
    assert added["unrouted"] == loaded["unrouted"] == []
    assert kubectl.calls == []


@pytest.mark.parametrize("batch", [False, True], ids=["entry", "entries"])
def test_an_add_checks_each_new_address_once(kubectl, port_check, tmp_path, batch):
    """Fails if an add leaves a new address unchecked until a page load, checks one twice, or
    gives one the other's state."""
    port_check.answering.add(LEDGER["address"])
    client = Client(_app(tmp_path))
    client.add([LEDGER, AUDIT], batch)
    assert client.states() == {LEDGER["name"]: RUNNING, AUDIT["name"]: SILENT}
    assert sorted(port_check.reached) == [LEDGER["address"], AUDIT["address"]]
    assert kubectl.calls == []


@pytest.mark.parametrize("batch", [False, True], ids=["entry", "entries"])
def test_an_entry_whose_name_is_held_is_not_checked(kubectl, port_check, tmp_path, batch):
    """Fails if an entry served only from the next start is checked, or changes the state of the
    held service of that name."""
    port_check.answering.add(LEDGER["address"])
    client = Client(_app(tmp_path, [_service(LEDGER)]))
    (answer,) = client.add([LEDGER | {"address": AUDIT["address"]}], batch)
    assert JOIN_SKIPPED in answer
    assert port_check.reached == [LEDGER["address"]]
    assert client.states() == {LEDGER["name"]: RUNNING}
    assert kubectl.calls == []


@pytest.mark.parametrize("batch", [False, True], ids=["entry", "entries"])
def test_a_check_that_raises_leaves_the_other_rows_alone(kubectl, port_check, tmp_path, batch):
    """Fails if one address check that raises fails the add or the other address's check."""
    port_check.answering.add(LEDGER["address"])
    client = Client(_app(tmp_path, raises=AUDIT["name"]))
    client.add([AUDIT, LEDGER], batch)
    assert client.states() == {
        AUDIT["name"]: (STATUS_NOT_STARTED, REASON_NOT_STARTED),
        LEDGER["name"]: RUNNING,
    }
    assert port_check.reached == [LEDGER["address"]]
    assert kubectl.calls == []
