"""An address row's document load ends after one /spec answer; a Kubernetes row keeps the bounded
502 retry. Pages run through tests/page_harness.py only."""

import json
from pathlib import Path

import pytest
from page_harness import DOC, run_page

from portdeck.forward import REASON_NOT_ANSWERING
from portdeck.proxy import (
    ADDRESS_REFUSED,
    ADDRESS_REFUSED_STATUS,
    CATALOG_LOAD_AGAIN,
    FREE_LABEL,
    HISTORY_LABEL,
    LOAD_ATTEMPTS,
    LOAD_EVERY_MS,
    REASON_NOT_STARTED,
    STATUS_NOT_STARTED,
    _page,
    build_app,
)
from portdeck.registry import Service
from portdeck.settings import Settings

LEDGER = "http://127.0.0.1:18090"
ORDERS = Service(
    name="demo-orders",
    context="demo-cluster",
    namespace="demo",
    target="svc/demo-orders",
    remote_port=8080,
    local_port=18080,
    openapi_path="/openapi.json",
    environment="dev",
    read_only=False,
)
LEDGER_SERVICE = Service(
    name="demo-ledger",
    context=None,
    namespace=None,
    target=None,
    remote_port=None,
    local_port=None,
    openapi_path="/openapi.json",
    environment="dev",
    read_only=False,
    address=LEDGER,
)
KUBE_502 = "spec unavailable for demo-orders: nothing answering on 127.0.0.1:18080"
LEDGER_502 = [ADDRESS_REFUSED_STATUS, ADDRESS_REFUSED.format(name="demo-ledger", address=LEDGER)]
BUTTONS_JS = (
    "Array.from($$('#portdeck-catalog tbody tr')[1]"
    ".querySelector('td[data-col=\"document\"]').querySelectorAll('button'))"
    ".map((b) => b.textContent)"
)
CONFIG_OPEN = '<script id="portdeck-config" type="application/json">'


def _app():
    return build_app(
        (ORDERS, LEDGER_SERVICE),
        Settings(port=9123, registry_path=Path("/nonexistent")),
    )


def _routes(orders_spec, ledger_spec):
    return {
        "GET /status": [
            [
                200,
                [
                    {
                        "name": "demo-orders",
                        "state": STATUS_NOT_STARTED,
                        "reason": REASON_NOT_STARTED,
                    },
                    {
                        "name": "demo-ledger",
                        "state": "not-answering",
                        "reason": REASON_NOT_ANSWERING,
                    },
                ],
            ]
        ],
        "GET /spec/demo-orders": [orders_spec],
        "GET /spec/demo-ledger": [ledger_spec],
    }


def _spec_calls(out, name):
    return sum(
        1 for c in out["calls"] if c["method"] == "GET" and c["path"] == "/spec/" + name
    )


def test_the_page_config_marks_only_address_services():
    """Fails if an address service's config lacks address: true, or a Kubernetes one carries it."""
    text = _page("invented-token", (ORDERS, LEDGER_SERVICE), "127.0.0.1:9123", end_leftovers=False)
    start = text.index(CONFIG_OPEN) + len(CONFIG_OPEN)
    configs = json.loads(text[start : text.index("</script>", start)])
    assert configs[1]["address"] is True
    assert "address" not in configs[0]


def test_a_not_answering_address_row_asks_spec_once(port_check):
    """Fails if a refused address row asks /spec again on a timer or loses load again."""
    steps = (
        "await settle();\n"
        f"await tick({LOAD_ATTEMPTS * LOAD_EVERY_MS});\n"
        f"emit({BUTTONS_JS});\n"
    )
    out = run_page(_app(), _routes([502, KUBE_502], LEDGER_502), steps)
    assert _spec_calls(out, "demo-ledger") == 1
    assert out["result"] == [CATALOG_LOAD_AGAIN, HISTORY_LABEL, FREE_LABEL]


def test_one_load_again_press_asks_spec_once_more(port_check):
    """Fails if one load again press on an address row asks /spec other than exactly once."""
    steps = (
        "await settle();\n"
        f"await tick({LOAD_ATTEMPTS * LOAD_EVERY_MS});\n"
        "await click($$('#portdeck-catalog tbody tr')[1]"
        ".querySelector('td[data-col=\"document\"] button'));\n"
        f"await tick({LOAD_ATTEMPTS * LOAD_EVERY_MS});\n"
        f"emit({BUTTONS_JS});\n"
    )
    out = run_page(_app(), _routes([502, KUBE_502], LEDGER_502), steps)
    assert _spec_calls(out, "demo-ledger") == 2
    assert out["result"] == [CATALOG_LOAD_AGAIN, HISTORY_LABEL, FREE_LABEL]


def test_an_answering_address_row_loads_its_document(port_check):
    """Fails if an answering address row does not reach the viewer after its one /spec answer."""
    steps = (
        "await settle();\n"
        f"await tick({LOAD_ATTEMPTS * LOAD_EVERY_MS});\n"
        "emit(null);\n"
    )
    out = run_page(_app(), _routes([502, KUBE_502], [200, DOC]), steps)
    assert _spec_calls(out, "demo-ledger") == 1
    assert "demo-ledger" in out["scalar"][-1]["slugs"]


@pytest.mark.parametrize(
    ("ticks", "expected"),
    [
        (LOAD_EVERY_MS - 1, 1),
        (LOAD_EVERY_MS, 2),
        (LOAD_ATTEMPTS * LOAD_EVERY_MS, LOAD_ATTEMPTS),
    ],
)
def test_a_kubernetes_row_keeps_the_bounded_502_retry(port_check, ticks, expected):
    """Fails if a Kubernetes row's 502 retry loses its count or spacing, or the address row
    beside it is retried."""
    steps = f"await settle();\nawait tick({ticks});\nemit(null);\n"
    out = run_page(_app(), _routes([502, KUBE_502], LEDGER_502), steps)
    assert _spec_calls(out, "demo-orders") == expected
    assert _spec_calls(out, "demo-ledger") == 1


def test_the_design_states_the_single_answer():
    """Fails if the design of record stops stating an address entry's single /spec answer."""
    design = Path(__file__).resolve().parents[1] / "docs" / "DESIGN.md"
    text = design.read_text(encoding="utf-8")
    assert "An address entry's load asks\n  `/spec` once and is never retried on a timer" in text
