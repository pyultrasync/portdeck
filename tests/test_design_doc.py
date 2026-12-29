"""docs/DESIGN.md is the design of record; its section on page-triggered actions is held here."""

from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
DESIGN = (ROOT / "docs" / "DESIGN.md").read_text()
HEADING = "## Actions the page may trigger"

MARKERS = {
    "actions": ["**start forward**", "**stop forward**", "**discovery**", "**add service**"],
    "checks": [
        "passes the same six checks as a proxied call",
        "looked up in the registry on the server",
        "the deny-list (`PORTDECK_CONTEXT_DENY`)",
    ],
    "settings": [
        "`PORTDECK_PAGE_FORWARD`",
        "`PORTDECK_PAGE_DISCOVERY`",
        "`PORTDECK_PAGE_ADD_SERVICE`",
        "on when absent or blank",
    ],
    "status": ["The status report never carries"],
    "preview": [
        "shown first as a preview",
        "appends that text unchanged to the end of the file",
        "an existing entry is rewritten only through the edit preview and apply below",
    ],
    "never": ["Never possible from the page:"],
}


def _section() -> str:
    body = DESIGN.split("\n" + HEADING + "\n", 1)[1].split("\n## ", 1)[0]
    return " ".join(body.split())


def test_the_design_has_one_page_triggered_actions_section():
    """Fails if docs/DESIGN.md loses, renames or repeats the page-triggered actions heading."""
    assert DESIGN.count("\n" + HEADING + "\n") == 1


@pytest.mark.parametrize("part", sorted(MARKERS))
def test_the_section_states_each_part(part):
    """Fails if the page-triggered actions section drops any of its six parts."""
    section = _section()
    for marker in MARKERS[part]:
        assert marker in section


def test_up_serves_until_interrupted():
    """Fails if the design says `up` stops the dashboard once every forward has ended."""
    assert "When every forward has ended on its own, it stops the server" not in DESIGN
    assert "The dashboard serves until `up` is" in DESIGN
    assert "`portdeck up` prints the dashboard address" in DESIGN


def test_the_spec_route_records_the_local_document():
    """Fails if the design stops recording the local OpenAPI document file."""
    flat = " ".join(DESIGN.split())
    assert "`openapiFile` in place of `openapiPath`, never both" in flat
    assert "through the same validation as a fetched document" in flat
    assert "nothing is fetched over the network" in flat


def test_page_added_services_are_read_only_unless_confirmed():
    """Fails if the design stops stating page-added services are read-only unless write is confirmed."""
    flat = " ".join(DESIGN.split())
    assert "An entry added from the page is read-only by default" in flat
    assert "is rendered `readOnly = true`" in flat
    assert "only when the same request also carries `confirmWrite` true" in flat
    assert "One `confirmWrite` true covers every entry in the list" in flat
    assert "`PORTDECK_PAGE_ADD_SERVICE` on, `portdeck up` serves" in flat


OVERVIEW = "## What it is for"


def _overview() -> str:
    body = DESIGN.split("\n" + OVERVIEW + "\n", 1)[1].split("\n## ", 1)[0]
    return " ".join(body.split())


def test_the_overview_names_both_service_kinds_and_the_deny_list_limit():
    """Fails if the overview loses either service kind, the data line or the deny list limit."""
    overview = _overview()
    assert (
        "A service is one of two kinds: a Kubernetes service portdeck port-forwards,"
        " or a URL service at a local or remote address" in overview
    )
    assert "Data does not go only to a forwarded service." in overview
    assert "The deny list guards what portdeck starts and not what the user starts" in overview
    assert (
        "a URL service, which the user starts and portdeck never does,"
        " is never checked against it" in overview
    )
    assert "they work on in Kubernetes" not in overview
    assert "sent anywhere except to the forwarded service" not in overview


def test_page_edits_are_guarded_and_name_the_deny_exception():
    """Fails if the design stops recording the page's guarded edit routes and their deny-list
    exception, or goes back to saying existing entries are never rewritten."""
    flat = " ".join(DESIGN.split())
    assert "`POST /services/edit/preview`" in flat
    assert "a service whose context matches the deny-list stays changeable" in flat
    assert "except by the edit preview and apply below" in flat
    assert "Existing entries are never rewritten" not in flat


def test_the_command_line_and_the_edit_routes_rename_a_service():
    """Fails if the design loses either way of renaming a service."""
    flat = " ".join(DESIGN.split())
    assert "`name=NEW` renames the service by replacing only the name's value" in flat
    assert "A `name` key in `values` renames the service, and apply then answers the new name" in flat
    assert "A rename, a key the entry does not set" not in flat


def test_the_design_does_not_send_readers_to_other_tools_first():
    """Fails if the section advising a trial of other tools returns, heading or body."""
    flat = " ".join(DESIGN.split())
    assert "Try first" not in flat
    assert "before relying on portdeck" not in flat
    assert "covers needs 2 to 5 today with no code" not in flat
    assert "short trial to learn which pains are real" not in flat
