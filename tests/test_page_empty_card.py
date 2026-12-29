"""The services tab's one empty-state card, run in Node through tests/page_harness.py."""

import json
from pathlib import Path

from page_harness import SERVICES, run_page, served_page

from portdeck import cli
from portdeck.proxy import (
    EMPTY_CARD_BUTTON,
    EMPTY_CARD_ELEMENT,
    EMPTY_CARD_FIND_ELEMENT,
    EMPTY_CARD_LINE,
    EMPTY_CARD_TITLE,
    EMPTY_MESSAGE,
    _page,
    build_app,
)
from portdeck.settings import Settings

OFF = Settings(port=9123, registry_path=Path("/nonexistent"))
STATE = """
const hiddenOf = (el) => el.getAttribute("hidden") !== null;
const state = () => ({
  card: hiddenOf($("#portdeck-empty-card")),
  table: hiddenOf($("#portdeck-catalog table")),
  text: $("#portdeck-empty-card").textContent,
  buttons: $$("#portdeck-empty-card button").map((b) => b.textContent),
  line: $("#portdeck-catalog-empty").textContent,
  app: $("#app").textContent,
  viewer: hiddenOf($("#portdeck-viewer-empty")),
});
"""
TABS = """
const tab = (id) => document.getElementById(id);
const tabs = () => ({
  services: [tab("portdeck-tab-services").getAttribute("aria-selected"),
    tab("portdeck-tab-services").getAttribute("tabindex")],
  discovery: [tab("portdeck-tab-discovery").getAttribute("aria-selected"),
    tab("portdeck-tab-discovery").getAttribute("tabindex")],
  servicesHidden: tab("portdeck-panel-services").getAttribute("hidden"),
  discoveryHidden: tab("portdeck-panel-discovery").getAttribute("hidden"),
});
"""


def _find_app(tmp_path: Path):
    f = tmp_path / "services.toml"
    f.write_text(cli.EMPTY_SERVICES)
    settings = Settings(port=9123, registry_path=f, page_add_service=True)
    return build_app((), settings, services_file=f)


def test_the_wording_is_exact():
    assert EMPTY_CARD_TITLE == "No services yet."
    assert EMPTY_CARD_LINE == "Find services in a cluster, or add one by hand."
    assert EMPTY_CARD_BUTTON == "Find or add services in Discovery"
    assert EMPTY_MESSAGE in EMPTY_CARD_ELEMENT
    for phrase in (EMPTY_CARD_TITLE, EMPTY_CARD_LINE, EMPTY_CARD_BUTTON):
        assert phrase in EMPTY_CARD_FIND_ELEMENT
        assert phrase not in EMPTY_CARD_ELEMENT


def test_the_find_card_shows_in_the_table_place(tmp_path):
    app = _find_app(tmp_path)
    out = run_page(app, {}, STATE + "emit(state());")
    assert out["errors"] == []
    result = out["result"]
    assert result["card"] is False
    assert result["table"] is True
    assert EMPTY_CARD_TITLE in result["text"]
    assert EMPTY_CARD_LINE in result["text"]
    assert result["buttons"] == [EMPTY_CARD_BUTTON]
    assert result["line"] == ""
    assert result["app"] == ""
    assert result["viewer"] is True
    page = served_page(app).text
    assert page.count('id="portdeck-empty-card"') == 1
    assert EMPTY_MESSAGE not in page


def test_the_listing_gives_the_find_card():
    page = _page(
        "invented-token",
        (),
        "127.0.0.1:9123",
        listing=("invented-ctx-east",),
        end_leftovers=False,
    )
    assert page.count(EMPTY_CARD_FIND_ELEMENT) == 1
    assert EMPTY_CARD_ELEMENT not in page


def test_without_discovery_or_the_form_the_card_names_the_file():
    out = run_page(build_app((), OFF), {}, STATE + "emit(state());")
    assert out["errors"] == []
    result = out["result"]
    assert result["card"] is False
    assert result["table"] is True
    assert result["text"].strip() == EMPTY_MESSAGE
    assert result["buttons"] == []
    assert result["line"] == ""
    assert result["app"] == ""
    assert result["viewer"] is True


def test_the_button_selects_discovery_as_a_rail_tab_click_does(tmp_path):
    app = _find_app(tmp_path)
    by_button = run_page(
        app, {}, TABS + 'await click($("#portdeck-empty-card-go"));\nemit(tabs());'
    )
    by_tab = run_page(
        app, {}, TABS + 'await click($("#portdeck-tab-discovery"));\nemit(tabs());'
    )
    assert by_button["errors"] == [] and by_tab["errors"] == []
    assert by_button["result"] == by_tab["result"]
    assert by_button["result"]["discovery"] == ["true", "0"]
    assert by_button["result"]["discoveryHidden"] is None
    assert by_button["replaced"] == ["#tab=discovery"]
    assert by_tab["replaced"] == ["#tab=discovery"]


def test_the_first_added_row_removes_the_card(tmp_path):
    entry = {"namespace": "demo", "name": "invented-new", "environment": "dev"}
    steps = STATE + "addRow(" + json.dumps(entry) + ");\nemit({...state(), rows: rowTexts()});"
    out = run_page(_find_app(tmp_path), {}, steps)
    assert out["errors"] == []
    assert out["result"]["card"] is True
    assert out["result"]["table"] is False
    assert len(out["result"]["rows"]) == 1


def test_no_card_says_below(tmp_path):
    for app in (build_app((), OFF), _find_app(tmp_path)):
        assert "below" not in served_page(app).text


def test_with_services_the_card_stays_hidden():
    out = run_page(build_app(SERVICES, OFF), {}, STATE + "emit(state());")
    assert out["errors"] == []
    assert out["result"]["card"] is True
    assert out["result"]["table"] is False


def test_the_card_has_no_setting(tmp_path):
    f = tmp_path / "services.toml"
    f.write_text(cli.EMPTY_SERVICES)
    defaults = Settings(port=9123, registry_path=f, page_add_service=True)
    page = served_page(build_app((), defaults, services_file=f)).text
    assert EMPTY_CARD_FIND_ELEMENT in page
    assert not [name for name in vars(defaults) if "empty" in name or "card" in name]
