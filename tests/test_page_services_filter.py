"""The services table's name filter, run in Node through tests/page_harness.py."""

from pathlib import Path

from page_harness import run_page, served_page

from portdeck.proxy import (
    CATALOG_HEADING,
    FILTER_ELEMENT,
    FILTER_LABEL,
    FILTER_SCRIPT,
    PORT_TAKEN_ELEMENT,
    SERVICES_HEAD_OPEN,
    TOOLBAR_CLOSE,
    TOOLBAR_OPEN,
    _csp_hash,
    build_app,
)
from portdeck.registry import Service
from portdeck.settings import Settings

SETTINGS = Settings(port=9123, registry_path=Path("/nonexistent"))
NAMES = ("invented-orders-api", "sample-billing", "demo-ORDERS-worker", "invented-catalog")
SERVICES = tuple(
    Service(
        name=name,
        context="invented-ctx-east",
        namespace="demo",
        target=f"svc/{name}",
        remote_port=8080,
        local_port=18200 + i,
        openapi_path="/openapi.json",
        environment="orders" if name == "sample-billing" else "dev",
        read_only=False,
    )
    for i, name in enumerate(NAMES)
)
VISIBLE = '$$("#portdeck-catalog tbody tr").flatMap((r, i) => (r.hidden ? [] : [cellText(i, "service")]))'


def test_the_wording_is_exact():
    assert FILTER_LABEL == "filter by name or namespace"
    assert FILTER_LABEL in FILTER_ELEMENT
    assert 'id="portdeck-filter"' in FILTER_ELEMENT


def test_the_filter_sits_above_the_services_table():
    page = served_page(build_app(SERVICES, SETTINGS)).text
    assert (
        '<section id="portdeck-catalog">\n'
        + SERVICES_HEAD_OPEN
        + CATALOG_HEADING
        + '<span id="portdeck-summary">services: 4</span>\n'
        + "</div>\n"
        + PORT_TAKEN_ELEMENT
        + TOOLBAR_OPEN
        + FILTER_ELEMENT
        + TOOLBAR_CLOSE
        + '<table aria-describedby="portdeck-summary">\n'
    ) in page
    assert page.count('id="portdeck-filter"') == 1


def test_typing_keeps_only_matching_rows():
    steps = (
        'const box = $("#portdeck-filter");\nconst all = ' + VISIBLE + ';\n'
        'await typeInto(box, "  Orders ");\nconst typed = ' + VISIBLE + ';\n'
        'await typeInto(box, "");\nemit({all, typed, cleared: ' + VISIBLE + '});'
    )
    out = run_page(build_app(SERVICES, SETTINGS), {}, steps)
    assert out["errors"] == []
    result = out["result"]
    assert result["all"] == list(NAMES)
    assert result["cleared"] == list(NAMES)
    assert result["typed"] == ["invented-orders-api", "demo-ORDERS-worker"]


def test_no_match_hides_every_row():
    steps = (
        'await typeInto($("#portdeck-filter"), "zzz-none");\n'
        "emit(" + VISIBLE + ");"
    )
    out = run_page(build_app(SERVICES, SETTINGS), {}, steps)
    assert out["errors"] == []
    assert out["result"] == []


def test_filtering_calls_nothing_and_keeps_the_summary():
    app = build_app(SERVICES, SETTINGS)
    read = 'emit({caption: $("#portdeck-summary").textContent, rows: rowTexts()});'
    typed = run_page(app, {}, 'await typeInto($("#portdeck-filter"), "billing");\n' + read)
    plain = run_page(app, {}, read)
    assert typed["errors"] == []
    assert plain["errors"] == []
    assert typed["calls"] == plain["calls"]
    assert typed["result"] == plain["result"]
    assert typed["result"]["caption"] == "services: 4"


def test_the_filter_script_is_served_and_permitted():
    for app in (build_app(SERVICES, SETTINGS), build_app(SERVICES, SETTINGS, live=dict)):
        response = served_page(app)
        assert response.text.count(FILTER_SCRIPT) == 1
        block = FILTER_SCRIPT.split(">", 1)[1].rsplit("</script>", 1)[0]
        assert block.startswith("\n")
        assert _csp_hash(block) in response.headers["content-security-policy"]


def test_the_filter_script_stays_in_the_page():
    for text in ("fetch", "localStorage", "sessionStorage", "location", "history", "innerHTML"):
        assert text not in FILTER_SCRIPT


PAIRS = (
    ("invented-payments", "sample-ledger"),
    ("demo", "invented-payments-gateway"),
    ("invented-payments", "demo-refunds"),
    ("demo", "invented-catalog"),
)
SPREAD = tuple(
    Service(
        name=name,
        context="invented-ctx-east",
        namespace=ns,
        target=f"svc/{name}",
        remote_port=8080,
        local_port=18300 + i,
        openapi_path="/openapi.json",
        environment="dev",
        read_only=False,
    )
    for i, (ns, name) in enumerate(PAIRS)
)


def test_typing_a_namespace_keeps_that_namespaces_rows():
    steps = (
        'await typeInto($("#portdeck-filter"), "  Invented-PAYMENTS ");\n'
        "const first = " + VISIBLE + ";\n"
        'await typeInto($("#portdeck-filter"), "demo");\n'
        "const second = " + VISIBLE + ";\n"
        "emit({first, second});"
    )
    out = run_page(build_app(SPREAD, SETTINGS), {}, steps)
    assert out["errors"] == []
    result = out["result"]
    assert result["first"] == ["sample-ledger", "invented-payments-gateway", "demo-refunds"]
    assert result["second"] == ["invented-payments-gateway", "demo-refunds", "invented-catalog"]


def test_typing_a_name_still_matches_by_name():
    steps = 'await typeInto($("#portdeck-filter"), "ledger");\nemit(' + VISIBLE + ");"
    out = run_page(build_app(SPREAD, SETTINGS), {}, steps)
    assert out["errors"] == []
    assert out["result"] == ["sample-ledger"]


def test_a_row_without_a_namespace_matches_by_name_only():
    steps = (
        'catalogCell($$("#portdeck-catalog tbody tr")[0], "namespace").remove();\n'
        'await typeInto($("#portdeck-filter"), "ledger");\n'
        "const byName = " + VISIBLE + ";\n"
        'await typeInto($("#portdeck-filter"), "invented-payments");\n'
        "const byNamespace = " + VISIBLE + ";\n"
        "emit({byName, byNamespace});"
    )
    out = run_page(build_app(SPREAD, SETTINGS), {}, steps)
    assert out["errors"] == []
    result = out["result"]
    assert result["byName"] == ["sample-ledger"]
    assert result["byNamespace"] == ["invented-payments-gateway", "demo-refunds"]
