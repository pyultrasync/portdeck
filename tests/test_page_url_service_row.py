"""An address service's catalog row, read as text and attributes through the page harness in
tests/page_harness.py; kubectl is reached only through the one fake in tests/conftest.py. The
address is only parsed: no test resolves its host or connects to it."""

import json
import re
from pathlib import Path

import pytest
from page_harness import DOC, SERVICES, page_tree, run_page, served_page

from portdeck import cli, forward
from portdeck.forward import REASON_ANSWERED, REASON_NOT_ANSWERING, LiveState
from portdeck.proxy import (
    ADDRESS_ANSWERING,
    ADDRESS_NOT_ANSWERING,
    CATALOG_BLANK,
    CATALOG_EVERY_MS,
    FORWARD_PHRASES,
    build_app,
)
from portdeck.registry import Service
from portdeck.settings import Settings

ROOT = Path(__file__).resolve().parent.parent
ORDERS = SERVICES[0]
ADDRESS = "http://ledger.example.test:8081/base"
LEDGER = Service(
    name="demo-ledger",
    context=None,
    namespace=None,
    target=None,
    remote_port=None,
    local_port=None,
    openapi_path="/openapi.json",
    environment="dev",
    read_only=False,
    address=ADDRESS,
)
SERVICES_TOML = (
    "[[services]]\n"
    'name = "demo-orders"\n'
    'context = "invented-ctx-east"\n'
    'namespace = "demo"\n'
    'target = "svc/demo-orders"\n'
    "remotePort = 8080\n"
    "localPort = 18080\n"
    'openapiPath = "/openapi.json"\n'
    'environment = "dev"\n'
    "readOnly = false\n"
    "\n"
    "[[services]]\n"
    'name = "demo-ledger"\n'
    f'address = "{ADDRESS}"\n'
    'environment = "dev"\n'
    "readOnly = false\n"
)


def _ledger(address: str) -> Service:
    return Service(
        name="demo-ledger",
        context=None,
        namespace=None,
        target=None,
        remote_port=None,
        local_port=None,
        openapi_path="/openapi.json",
        environment="dev",
        read_only=False,
        address=address,
    )


def _serve_app(svcs, tmp_path):
    return build_app(tuple(svcs), Settings(port=9123, registry_path=tmp_path / "services.toml"))


def _controls_app(svcs, tmp_path, states=None):
    snapshot = {} if states is None else states
    settings = Settings(port=9123, registry_path=tmp_path / "services.toml", page_forward=True)
    return build_app(
        tuple(svcs),
        settings,
        live=lambda: snapshot,
        page_forward=(lambda s: None, lambda s: None),
    )


def _elements(node):
    for child in node["children"]:
        if isinstance(child, dict):
            yield child
            yield from _elements(child)


def _text(node) -> str:
    return "".join(c if isinstance(c, str) else _text(c) for c in node["children"])


def _row(app, kind_address: bool = True):
    """The catalog row marked data-kind=address, or the demo-orders row."""
    tree = page_tree(served_page(app).text)
    for e in _elements(tree):
        if e["tag"] != "tr":
            continue
        if kind_address and e["attrs"].get("data-kind") == "address":
            return e
        if not kind_address and "data-kind" not in e["attrs"]:
            service = _cell(e, "service")
            if service is not None and _text(service) == ORDERS.name:
                return e
    raise AssertionError("no such catalog row")


def _cell(row, column):
    for e in _elements(row):
        if e["tag"] == "td" and e["attrs"].get("data-col") == column:
            return e
    return None


def _part(row, column, part):
    for e in _elements(_cell(row, column)):
        if e["tag"] == "span" and e["attrs"].get("data-part") == part:
            return e
    raise AssertionError(f"no part {part} of {column}")


def _orders_tr(page: str) -> str:
    rows = re.findall(r"<tr>.*?</tr>", page)
    found = [r for r in rows if f'<td data-col="service" title="{ORDERS.name}">{ORDERS.name}</td>' in r]
    assert len(found) == 1
    return found[0]


def test_the_address_row_shows_host_and_port_with_the_full_address_on_hover(tmp_path):
    """Fails if the address row's namespace cell is not host:port with the address as title."""
    row = _row(_serve_app((ORDERS, LEDGER), tmp_path))
    cell = _cell(row, "namespace")
    assert _text(cell) == "ledger.example.test:8081"
    assert cell["attrs"]["title"] == ADDRESS


@pytest.mark.parametrize(
    ("address", "shown"),
    [
        ("https://ledger.example.test/base/", "ledger.example.test:443"),
        ("http://ledger.example.test", "ledger.example.test:80"),
    ],
)
def test_a_missing_port_shows_the_scheme_default(tmp_path, address, shown):
    """Fails if an address without a port does not show its scheme's default port."""
    cell = _cell(_row(_serve_app((ORDERS, _ledger(address)), tmp_path)), "namespace")
    assert _text(cell) == shown
    assert cell["attrs"]["title"] == address


@pytest.mark.parametrize(
    ("state", "reason", "phrase"),
    [
        ("running", REASON_ANSWERED, ADDRESS_ANSWERING),
        ("not-answering", REASON_NOT_ANSWERING, ADDRESS_NOT_ANSWERING),
    ],
)
def test_a_known_state_shows_its_phrase_on_first_paint(tmp_path, state, reason, phrase):
    """Fails if a read address state does not show its address phrase on first paint, or no
    read state shows other than the blank mark."""
    states = {LEDGER.name: LiveState(state, reason)}
    row = _row(_controls_app((ORDERS, LEDGER), tmp_path, states))
    assert _text(_part(row, "forward", "state")) == phrase
    assert _cell(row, "forward")["attrs"]["title"] == state
    blank = _row(_controls_app((ORDERS, LEDGER), tmp_path, {}))
    assert _text(_part(blank, "forward", "state")) == CATALOG_BLANK
    assert ADDRESS_ANSWERING not in _text(blank)
    assert ADDRESS_NOT_ANSWERING not in _text(blank)


def test_the_script_writes_the_address_phrase_from_status(tmp_path, kubectl):
    """Fails if a /status read does not write the address phrase and reason into the address
    row, or changes how the Kubernetes row shows its state."""
    app = _serve_app((ORDERS, LEDGER), tmp_path)
    reads = [
        ("running", REASON_ANSWERED, "running", forward.REASON_FORWARDING),
        ("not-answering", REASON_NOT_ANSWERING, "stopped", forward.REASON_EXITED),
        ("not-started", "not started", "running", forward.REASON_FORWARDING),
    ]

    def status(ledger_state, ledger_reason, orders_state, orders_reason):
        return [
            {"name": ORDERS.name, "state": orders_state, "reason": orders_reason},
            {"name": LEDGER.name, "state": ledger_state, "reason": ledger_reason},
        ]

    routes = {
        "GET /status": [[200, status(*reads[0])]],
        "GET /spec/demo-orders": [[200, DOC]],
        "GET /spec/demo-ledger": [[200, DOC]],
    }
    read = (
        "seen.push([partText(1, 'forward', 'state'), partText(1, 'forward', 'reason'),"
        " partText(0, 'forward', 'state')]);\n"
    )
    steps = "const seen = [];\nawait settle();\n" f"await tick({CATALOG_EVERY_MS});\n" + read
    for entry in reads[1:]:
        steps += (
            f"route('GET /status', [[200, {json.dumps(status(*entry))}]]);\n"
            f"await tick({CATALOG_EVERY_MS});\n" + read
        )
    steps += "emit(seen);\n"
    out = run_page(app, routes, steps)
    assert out["result"] == [
        [ADDRESS_ANSWERING, REASON_ANSWERED, FORWARD_PHRASES["running"]],
        [ADDRESS_NOT_ANSWERING, REASON_NOT_ANSWERING, FORWARD_PHRASES["stopped"]],
        [CATALOG_BLANK, CATALOG_BLANK, FORWARD_PHRASES["running"]],
    ]
    assert kubectl.calls == []


def test_the_address_row_has_no_start_or_stop_control(tmp_path):
    """Fails if the address row offers a forward control, or the Kubernetes row loses its own."""
    app = _controls_app((ORDERS, LEDGER), tmp_path)
    address = _row(app)
    assert [e for e in _elements(address) if e["tag"] == "button"] == []
    assert _text(_cell(address, "action")) == ""
    orders = _row(app, kind_address=False)
    buttons = [e for e in _elements(orders) if e["tag"] == "button"]
    assert len(buttons) == 1
    assert buttons[0]["attrs"]["data-action"] == "start"
    assert buttons[0]["attrs"]["aria-label"] == "start demo-orders"


@pytest.mark.parametrize("make", [_serve_app, _controls_app], ids=["serve", "controls"])
def test_a_kubernetes_row_is_unchanged_beside_an_address_row(tmp_path, make):
    """Fails if an address row beside it changes the Kubernetes row by one byte."""
    alone = _orders_tr(served_page(make((ORDERS,), tmp_path)).text)
    beside = _orders_tr(served_page(make((ORDERS, LEDGER), tmp_path)).text)
    assert beside == alone


def test_serve_accepts_an_address_entry_and_lists_its_row(tmp_path, monkeypatch, kubectl):
    """Fails if serve refuses a file holding an address entry, or its page does not list it."""
    path = tmp_path / "services.toml"
    path.write_text(SERVICES_TOML)
    monkeypatch.setenv("PORTDECK_REGISTRY", str(path))
    monkeypatch.setenv("PORTDECK_PORT", "9123")
    monkeypatch.delenv("PORTDECK_CONTEXT_DENY", raising=False)
    recorded = []
    monkeypatch.setattr(cli, "_run_server", lambda app, host, port: recorded.append(app))
    with pytest.raises(SystemExit) as caught:
        cli.main(["serve"])
    assert caught.value.code == 0
    assert len(recorded) == 1
    address = _row(recorded[0])
    assert _text(_cell(address, "namespace")) == "ledger.example.test:8081"
    assert _text(_cell(address, "service")) == LEDGER.name
    orders = _row(recorded[0], kind_address=False)
    assert _text(_cell(orders, "namespace")) == "demo"
    assert kubectl.calls == []


def _collapse(text: str) -> str:
    return " ".join(text.split())


def test_the_design_names_the_address_row_exception():
    """Fails if docs/DESIGN.md does not name serve's address row, or still says serve refuses."""
    design = _collapse((ROOT / "docs" / "DESIGN.md").read_text(encoding="utf-8"))
    intro = (
        "`portdeck services` lists it, `portdeck forward` and `portdeck up` check it once (see "
        "the supervisor below), `portdeck serve` shows it as a catalog row, and the page's add "
        "routes add one, which the running app serves at once."
    )
    row = (
        "column comes first and shows each service's registered namespace, read-only; an address "
        "entry's row shows there its address's `host:port` (the scheme's default port when none "
        "is given) with the full address as the cell's hover title, shows in its forward cell "
        "only `Address is answering` for a read `running` state or `Address is not answering` "
        "for a read `not-answering` state and `-` otherwise, and has no start or stop control."
    )
    assert intro in design
    assert row in design
    assert "until it learns it, `up` refuses" not in design
    assert "shows no context or target, and no port except an address entry's." in design
    assert "until they learn it, `serve` and `up` refuse" not in design
