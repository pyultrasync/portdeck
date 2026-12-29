"""The listing view's recorded namespace, run in Node: it is listed again on a fresh load."""

from pathlib import Path

from page_harness import run_page

from portdeck.proxy import CATALOG_BLANK, DISCOVERY_PATH, build_app
from portdeck.settings import Settings

ROOT = Path(__file__).resolve().parent.parent
CONTEXTS = ("invented-ctx-east", "invented-ctx-west")
ON = Settings(port=9123, registry_path=Path("/nonexistent"), discovery_contexts=CONTEXTS)
LISTED = DISCOVERY_PATH + "?context=invented-ctx-west&namespace=demo"
ROUTES = {"GET " + LISTED: [[200, ["demo-orders", "sample-billing"]]]}
ROWS = '$$("#portdeck-listing-rows tr").map((r) => r.cells.map((c) => c.textContent))'
PRESS_LIST = (
    '$("#portdeck-listing-context").value = "invented-ctx-west";\n'
    '$("#portdeck-listing-namespace").value = "demo";\n'
    'await click($("#portdeck-listing-run"));\n'
    "emit(null);\n"
)


def _app():
    return build_app((), ON, list_services=lambda c, n: ())


def test_a_list_then_a_fresh_load_lists_the_same_namespace(kubectl):
    """Fails if a fresh load does not list the recorded context and namespace again."""
    first = run_page(_app(), ROUTES, PRESS_LIST)
    assert first["replaced"] == ["#context=invented-ctx-west&namespace=demo"]
    steps = (
        "await settle();\n"
        "emit({rows: " + ROWS + ","
        ' ns: $("#portdeck-listing-namespace").value,'
        ' ctx: $("#portdeck-listing-context").value});\n'
    )
    out = run_page(_app(), ROUTES, steps, url_hash=first["replaced"][-1])
    calls = out["calls"]
    assert [(c["method"], c["path"]) for c in calls] == [("GET", LISTED)]
    assert out["result"]["rows"] == [
        ["demo-orders", CATALOG_BLANK],
        ["sample-billing", CATALOG_BLANK],
    ]
    assert out["result"]["ns"] == "demo"
    assert out["result"]["ctx"] == "invented-ctx-west"
    assert all(c["token"] == out["token"] and c["request"] == "1" for c in calls)
    assert out["unrouted"] == []
    assert kubectl.calls == []


def test_a_load_with_nothing_recorded_makes_no_listing_request(kubectl):
    """Fails if a load with an empty fragment requests, lists or records anything."""
    out = run_page(_app(), {}, "await settle();\nemit(" + ROWS + ");\n")
    assert out["calls"] == []
    assert out["result"] == []
    assert out["replaced"] == []
    assert kubectl.calls == []


def test_a_recorded_unknown_context_makes_no_listing_request(kubectl):
    """Fails if a recorded context that is not a served choice is listed."""
    out = run_page(
        _app(), {}, "await settle();\n", url_hash="#context=invented-ctx-north&namespace=demo"
    )
    assert out["calls"] == []
    assert kubectl.calls == []


def test_a_refused_listing_is_not_recorded(kubectl):
    """Fails if a listing the route refuses is recorded in the fragment."""
    routes = {"GET " + LISTED: [[403, "refused: invented"]]}
    out = run_page(_app(), routes, PRESS_LIST)
    assert [c["path"] for c in out["calls"]] == [LISTED]
    assert out["replaced"] == []
    assert kubectl.calls == []


def test_the_design_describes_the_recorded_listing(kubectl):
    """Fails if docs/DESIGN.md does not describe the recorded listing and the unrecorded load."""
    flat = " ".join((ROOT / "docs" / "DESIGN.md").read_text().split())
    for phrase in (
        "recorded in the page's own URL fragment",
        "with none recorded the page makes no listing request",
    ):
        assert phrase in flat
    assert kubectl.calls == []
