"""An in-place address change naming a tab selects it; kubectl is never reached."""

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
    "services: $('#portdeck-tab-services').getAttribute('aria-selected'), "
    "discovery: $('#portdeck-tab-discovery').getAttribute('aria-selected')});\n"
)
HELD = "#tab=discovery&source=kubernetes"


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


def test_a_hashchange_naming_services_switches_the_tab(tmp_path):
    steps = PICK + "await outsideHash('#tab=services', 'hashchange');\n" + EMIT
    out = run_page(_source_app(tmp_path), {}, steps)
    assert out["errors"] == []
    assert out["result"] == {
        "hash": "#tab=services&source=kubernetes",
        "services": "true",
        "discovery": "false",
    }
    assert out["replaced"] == ["#tab=discovery", HELD, "#tab=services&source=kubernetes"]


def test_a_popstate_naming_discovery_switches_the_tab(kubectl):
    steps = (
        "await click($('#portdeck-tab-services'));\n"
        "await outsideHash('#tab=discovery', 'popstate');\n" + EMIT
    )
    out = run_page(_rail_app(), {}, steps)
    assert out["errors"] == []
    assert out["result"] == {"hash": "#tab=discovery", "services": "false", "discovery": "true"}
    assert kubectl.calls == []


def test_a_push_state_naming_a_tab_switches_it(tmp_path):
    steps = PICK + "history.pushState({}, '', '#tab=services');\n" + EMIT
    out = run_page(_source_app(tmp_path), {}, steps)
    assert out["errors"] == []
    assert out["result"]["services"] == "true"
    assert out["result"]["discovery"] == "false"
    assert out["result"]["hash"] == "#tab=services&source=kubernetes"
    assert out["pushed"] == ["#tab=services"]


def test_an_unknown_tab_keeps_the_shown_tab(tmp_path):
    steps = PICK + "await outsideHash('#tab=elsewhere', 'hashchange');\n" + EMIT
    out = run_page(_source_app(tmp_path), {}, steps)
    assert out["errors"] == []
    assert out["result"] == {"hash": HELD, "services": "false", "discovery": "true"}
    assert out["replaced"][-1] == HELD


def test_a_missing_tab_with_nothing_recorded_keeps_the_load_tab(kubectl):
    steps = "await outsideHash('#/elsewhere', 'hashchange');\n" + EMIT
    out = run_page(_rail_app(), {}, steps)
    assert out["errors"] == []
    assert out["result"] == {"hash": "#/elsewhere", "services": "true", "discovery": "false"}
    assert out["replaced"] == []
    assert kubectl.calls == []


def test_other_keys_of_the_changed_fragment_are_not_taken(tmp_path):
    steps = (
        PICK
        + "await outsideHash('#tab=services&source=address', 'hashchange');\n"
        + EMIT.replace("});", f", source: $('#{SOURCE_CHOICE_ID}').value}});")
    )
    out = run_page(_source_app(tmp_path), {}, steps)
    assert out["errors"] == []
    assert out["result"]["hash"] == "#tab=services&source=kubernetes"
    assert out["result"]["source"] == "kubernetes"
