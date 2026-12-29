"""The recorded tab and source survive a fragment change the page did not make; kubectl is never reached."""

from pathlib import Path

from page_harness import SERVICES, run_page

from portdeck import cli
from portdeck.proxy import SOURCE_CHOICE_ID, build_app
from portdeck.settings import Settings

PICK = (
    "await click($('#portdeck-tab-discovery'));\n"
    f"await choose($('#{SOURCE_CHOICE_ID}'), 'kubernetes');\n"
)
EMIT = (
    "emit({hash: location.hash, "
    "tab: $('#portdeck-tab-discovery').getAttribute('aria-selected'), "
    f"source: $('#{SOURCE_CHOICE_ID}').value}});\n"
)
HELD = "#tab=discovery&source=kubernetes"
HELD_STATE = {"hash": HELD, "tab": "true", "source": "kubernetes"}


def _source_app(tmp_path: Path):
    f = tmp_path / "services.toml"
    f.write_text(cli.EMPTY_SERVICES)
    return build_app(
        (), Settings(port=9123, registry_path=f, page_add_service=True), services_file=f
    )


def _rail_app():
    settings = Settings(
        port=9123,
        registry_path=Path("/nonexistent"),
        discovery_contexts=("invented-ctx-east", "invented-ctx-west"),
    )
    return build_app(SERVICES, settings, list_services=lambda c, n: ())


def test_a_viewer_replace_state_is_put_back(tmp_path):
    steps = PICK + "history.replaceState({}, '', '#tag/orders/GET/orders');\n" + EMIT
    out = run_page(_source_app(tmp_path), {}, steps)
    assert out["errors"] == []
    assert out["result"] == HELD_STATE
    assert out["replaced"] == ["#tab=discovery", HELD, "#tag/orders/GET/orders", HELD]


def test_a_viewer_push_state_is_put_back(tmp_path):
    steps = PICK + "history.pushState({}, '', '#tag/orders');\n" + EMIT
    out = run_page(_source_app(tmp_path), {}, steps)
    assert out["errors"] == []
    assert out["result"]["hash"] == HELD
    assert out["pushed"] == ["#tag/orders"]
    assert out["replaced"][-1] == HELD


def test_an_outside_hashchange_is_put_back(tmp_path):
    steps = PICK + "await outsideHash('#/elsewhere', 'hashchange');\n" + EMIT
    out = run_page(_source_app(tmp_path), {}, steps)
    assert out["errors"] == []
    assert out["result"]["hash"] == HELD
    assert out["replaced"][-1] == HELD


def test_an_outside_popstate_is_put_back(tmp_path):
    steps = PICK + "await outsideHash('', 'popstate');\n" + EMIT
    out = run_page(_source_app(tmp_path), {}, steps)
    assert out["errors"] == []
    assert out["result"]["hash"] == HELD
    assert out["replaced"][-1] == HELD


def test_a_loaded_fragment_is_held_before_any_choice(tmp_path):
    steps = "history.replaceState({}, '', '#tag/orders');\n" + EMIT
    out = run_page(_source_app(tmp_path), {}, steps, HELD)
    assert out["errors"] == []
    assert out["result"] == HELD_STATE
    assert out["replaced"] == ["#tag/orders", HELD]


def test_a_choice_after_an_outside_write_keeps_the_source(tmp_path):
    steps = (
        "history.replaceState({}, '', '#tag/orders');\n"
        "await click($('#portdeck-tab-services'));\n" + EMIT
    )
    out = run_page(_source_app(tmp_path), {}, steps, HELD)
    assert out["errors"] == []
    assert out["replaced"][-1] == "#tab=services&source=kubernetes"
    assert out["result"]["hash"] == "#tab=services&source=kubernetes"


def test_nothing_recorded_leaves_the_viewer_fragment_alone(tmp_path):
    steps = "history.replaceState({}, '', '#tag/orders');\nemit(location.hash);\n"
    out = run_page(_source_app(tmp_path), {}, steps)
    assert out["errors"] == []
    assert out["result"] == "#tag/orders"
    assert out["replaced"] == ["#tag/orders"]


def test_the_rail_only_page_puts_the_tab_back(kubectl):
    steps = (
        "await click($('#portdeck-tab-discovery'));\n"
        "history.replaceState({}, '', '#tag/orders');\n"
        "emit(location.hash);\n"
    )
    out = run_page(_rail_app(), {}, steps)
    assert out["errors"] == []
    assert out["result"] == "#tab=discovery"
    assert kubectl.calls == []
