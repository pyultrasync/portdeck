"""The chosen rail tab, recorded in the page's URL fragment beside the recorded listing."""

from pathlib import Path

import pytest
from page_harness import SERVICES, page_tree, run_page, served_page

from portdeck.proxy import DISCOVERY_PATH, build_app
from portdeck.settings import Settings

ROOT = Path(__file__).resolve().parent.parent
CONTEXTS = ("invented-ctx-east", "invented-ctx-west")
ON = Settings(port=9123, registry_path=Path("/nonexistent"), discovery_contexts=CONTEXTS)
LISTED = DISCOVERY_PATH + "?context=invented-ctx-west&namespace=demo"
ROUTES = {"GET " + LISTED: [[200, ["demo-orders"]]]}
RECORDED = "#context=invented-ctx-west&namespace=demo"
SERVICES_TAB = "portdeck-tab-services"
DISCOVERY_TAB = "portdeck-tab-discovery"
SERVICES_PANEL = "portdeck-panel-services"
DISCOVERY_PANEL = "portdeck-panel-discovery"
STATE = """
const tab = (id) => document.getElementById(id);
const state = () => ({
  services: [tab("portdeck-tab-services").getAttribute("aria-selected"),
    tab("portdeck-tab-services").getAttribute("tabindex")],
  discovery: [tab("portdeck-tab-discovery").getAttribute("aria-selected"),
    tab("portdeck-tab-discovery").getAttribute("tabindex")],
  servicesHidden: tab("portdeck-panel-services").getAttribute("hidden"),
  discoveryHidden: tab("portdeck-panel-discovery").getAttribute("hidden"),
});
"""
ON_SERVICES = {
    "services": ["true", "0"],
    "discovery": ["false", "-1"],
    "servicesHidden": None,
    "discoveryHidden": "",
}
ON_DISCOVERY = {
    "services": ["false", "-1"],
    "discovery": ["true", "0"],
    "servicesHidden": "",
    "discoveryHidden": None,
}
LIST = (
    '$("#portdeck-listing-context").value = "invented-ctx-west";\n'
    '$("#portdeck-listing-namespace").value = "demo";\n'
    'await click($("#portdeck-listing-run"));\n'
)
EMIT_STATE = STATE + "await settle();\nemit(state());\n"


def _app():
    return build_app(SERVICES, ON, list_services=lambda c, n: ())


def _elements(node: dict):
    for child in node["children"]:
        if isinstance(child, dict):
            yield child
            yield from _elements(child)


def _attrs(tree: dict, id_: str) -> dict:
    found = [e for e in _elements(tree) if e["attrs"].get("id") == id_]
    assert len(found) == 1, id_
    return found[0]["attrs"]


def test_a_named_discovery_tab_opens_discovery_and_records_nothing(kubectl):
    """Fails if '#tab=discovery' does not open Discovery, or if the load writes the address."""
    out = run_page(_app(), ROUTES, EMIT_STATE, url_hash="#tab=discovery")
    assert out["result"] == ON_DISCOVERY
    assert out["replaced"] == []
    assert kubectl.calls == []


def test_a_named_tab_wins_over_a_recorded_listing(kubectl):
    """Fails if a recorded listing overrides the tab the fragment names."""
    out = run_page(_app(), ROUTES, EMIT_STATE, url_hash=RECORDED + "&tab=services")
    assert out["result"] == ON_SERVICES
    assert kubectl.calls == []


def test_tab_choices_keep_the_recorded_listing(kubectl):
    """Fails if choosing a tab erases the recorded listing."""
    steps = (
        LIST
        + 'await click(document.getElementById("portdeck-tab-discovery"));\n'
        + 'await click(document.getElementById("portdeck-tab-services"));\n'
        + "emit(null);\n"
    )
    out = run_page(_app(), ROUTES, steps)
    assert out["replaced"] == [
        RECORDED,
        RECORDED + "&tab=discovery",
        RECORDED + "&tab=services",
    ]
    assert kubectl.calls == []


def test_a_listing_keeps_the_recorded_tab(kubectl):
    """Fails if recording a listing erases the recorded tab."""
    steps = 'await click(document.getElementById("portdeck-tab-discovery"));\n' + LIST
    out = run_page(_app(), ROUTES, steps + "emit(null);\n")
    assert out["replaced"] == ["#tab=discovery", RECORDED + "&tab=discovery"]
    assert kubectl.calls == []


def test_a_recorded_listing_with_no_tab_opens_discovery(kubectl):
    """Fails if a recorded listing with no tab named does not open Discovery, or invents a tab."""
    out = run_page(_app(), ROUTES, EMIT_STATE, url_hash=RECORDED)
    assert out["result"] == ON_DISCOVERY
    assert out["result"]["servicesHidden"] == ""
    assert out["replaced"] == [RECORDED]
    assert kubectl.calls == []


def test_no_fragment_opens_services_as_served(kubectl):
    """Fails if a load with no fragment leaves the served services tab, lists or writes anything."""
    app = _app()
    tree = page_tree(served_page(app).text)
    assert _attrs(tree, SERVICES_TAB)["aria-selected"] == "true"
    assert _attrs(tree, DISCOVERY_TAB)["aria-selected"] == "false"
    assert "hidden" in _attrs(tree, DISCOVERY_PANEL)
    assert "hidden" not in _attrs(tree, SERVICES_PANEL)
    out = run_page(app, ROUTES, EMIT_STATE)
    assert out["result"] == ON_SERVICES
    assert out["replaced"] == []
    assert [c for c in out["calls"] if c["path"].startswith(DISCOVERY_PATH)] == []
    assert kubectl.calls == []


@pytest.mark.parametrize(
    ("url_hash", "expected"),
    [
        ("#tab=nonsense", ON_SERVICES),
        ("#tab=nonsense&context=invented-ctx-west&namespace=demo", ON_DISCOVERY),
        ("#tab=", ON_SERVICES),
    ],
)
def test_a_garbled_tab_falls_back(kubectl, url_hash, expected):
    """Fails if an unknown tab name is not treated as no tab named."""
    out = run_page(_app(), ROUTES, EMIT_STATE, url_hash=url_hash)
    assert out["result"] == expected
    assert out["errors"] == []
    assert kubectl.calls == []


def test_a_key_move_records_the_tab(kubectl):
    """Fails if moving to a tab by key does not record it."""
    steps = 'await press(document.getElementById("portdeck-tab-services"), "ArrowDown");\n'
    out = run_page(_app(), ROUTES, steps + "emit(null);\n")
    assert out["replaced"] == ["#tab=discovery"]
    assert kubectl.calls == []


def test_the_page_has_no_jump_link_to_record(kubectl):
    """Fails if the page carries an in-page jump link, or loading it writes the address."""
    tree = page_tree(served_page(_app()).text)
    assert not [
        e
        for e in _elements(tree)
        if e["tag"] == "a" and e["attrs"].get("href", "").startswith("#")
    ]
    out = run_page(_app(), ROUTES, "emit(null);\n")
    assert out["replaced"] == []
    assert kubectl.calls == []


def test_the_design_describes_the_recorded_tab(kubectl):
    """Fails if docs/DESIGN.md does not describe the recorded tab."""
    flat = " ".join((ROOT / "docs" / "DESIGN.md").read_text().split())
    for phrase in (
        "records it in the fragment beside the recorded listing",
        "with no tab named",
    ):
        assert phrase in flat
    assert kubectl.calls == []
