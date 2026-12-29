"""The several-address section's list local ports button: one listing request per press, one
unticked text row per port not already listed, and a ticked listed row checked and added exactly
as a typed address. Hermetic: invented names only; the page runs in Node through
page_harness.run_page with mocked routes; kubectl is reached only through the one fake in
tests/conftest.py, and no test runs lsof, resolves a host name or reaches an address."""

import json
from pathlib import Path

import pytest
from page_harness import SERVICES, page_tree, run_page, served_page
from starlette.testclient import TestClient

from portdeck import cli
from portdeck.proxy import (
    ADD_CONFIRM_PATH,
    ADD_DONE_MANY,
    ADD_PREVIEW_PATH,
    ADDRESS_CHECK_PATH,
    ADDRESS_LIST_ADD_LABEL,
    ADDRESS_LIST_ID,
    ADDRESS_LIST_PORTS_LABEL,
    ADDRESS_LIST_PORTS_NONE,
    ADDRESS_LIST_SECTION,
    ADDRESS_LIST_UNCHECKED,
    ADDRESS_RESULT_KEYS,
    LISTENING_PATH,
    LOAD_UNREACHABLE,
    build_app,
)
from portdeck.settings import Settings

ROOT = Path(__file__).resolve().parent.parent
LISTED = "GET " + LISTENING_PATH
CHECK = "POST " + ADDRESS_CHECK_PATH
PREVIEW = "POST " + ADD_PREVIEW_PATH
ADD = "POST " + ADD_CONFIRM_PATH
PROOF = "invented-proof"
LINES = f"#{ADDRESS_LIST_ID}-lines"
ROWS = f"#{ADDRESS_LIST_ID}-rows li"
LOCAL = f"#{ADDRESS_LIST_ID}-local li"
ANSWER = f"#{ADDRESS_LIST_ID}-answer"
BUTTON = f"#{ADDRESS_LIST_ID}-add"
ENV = f"#{ADDRESS_LIST_ID}-environment"
PRESS = f"await click($('#{ADDRESS_LIST_ID}-ports'));\n"
SHOWN = "http://127.0.0.1:7001"


def _result(**values) -> dict:
    base = dict.fromkeys(ADDRESS_RESULT_KEYS)
    base["registered"] = False
    base.update(values)
    assert list(base) == list(ADDRESS_RESULT_KEYS)
    return base


FOUND = _result(address=SHOWN, state="found", path="/openapi.json", name="demo-local")


def _ports(*pairs) -> list:
    return [200, [{"port": p, "process": c} for p, c in pairs]]


def _file(tmp_path: Path) -> Path:
    f = tmp_path / "services.toml"
    f.write_text(cli.EMPTY_SERVICES)
    return f


def _app(tmp_path: Path, on: bool = True):
    f = _file(tmp_path)
    settings = Settings(port=9123, registry_path=f, page_add_service=True)
    if not on:
        return build_app(SERVICES, settings, services_file=f, spec_probe=True)
    return build_app(
        SERVICES, settings, services_file=f, spec_probe=True,
        listening=lambda port, services: ((7001, "node"),),
    )


def _run(app, steps: str, routes: dict) -> dict:
    out = run_page(app, routes, steps)
    assert out["errors"] == []
    return out


def _bodies(out: dict, path: str) -> list[dict]:
    return [
        json.loads(c["body"]) for c in out["calls"] if c["method"] == "POST" and c["path"] == path
    ]


def _elements(node: dict):
    for child in node["children"]:
        if isinstance(child, dict):
            yield child
            yield from _elements(child)


def _text(node: dict) -> str:
    return "".join(c if isinstance(c, str) else _text(c) for c in node["children"])


STATE = (
    "({\n"
    f"  answer: $('{ANSWER}').textContent,\n"
    f"  rows: $$('{LOCAL}').map((li) => [li.dataset.state,\n"
    "    li.querySelector('span[data-part=\"address\"]').textContent,\n"
    "    li.querySelector('span[data-part=\"process\"]').textContent,\n"
    "    li.querySelector('input[data-pick]').checked === true]),\n"
    f"  bold: $$('#{ADDRESS_LIST_ID} b').length,\n"
    "})"
)
SHOW = f"emit({STATE});\n"
PICK = (
    f"$$('{LOCAL}')[0].querySelector('input[data-pick]').checked = true;\n"
    f"await click($$('{LOCAL}')[0].querySelector('input[data-pick]'));\n"
)
CHECK_PRESS = f"await click($('#{ADDRESS_LIST_ID}-check'));\n"
TICK_AND_ADD = (
    f"$$('{ROWS}')[0].querySelector('input[data-tick]').checked = true;\n"
    f"await click($$('{ROWS}')[0].querySelector('input[data-tick]'));\n"
    f"await typeInto($('{ENV}'), 'dev');\n"
    f"await click($('{BUTTON}'));\n"
    "emit({ rows: rowTexts() });\n"
)
UNPICK = (
    f"$$('{LOCAL}')[0].querySelector('input[data-pick]').checked = false;\n"
    f"await click($$('{LOCAL}')[0].querySelector('input[data-pick]'));\n"
)
ADD_ONLY = (
    f"await typeInto($('{ENV}'), 'dev');\n"
    f"await click($('{BUTTON}'));\n"
    "emit({ rows: rowTexts() });\n"
)


def label(n: int) -> str:
    return ADDRESS_LIST_ADD_LABEL.replace("{n}", str(n))


def test_the_button_is_served_with_the_listing_route(tmp_path, kubectl):
    """Fails if the button or its list is missing from the section while the listing route is
    served, is served while it is not, or the design stops naming the button."""
    tree = page_tree(served_page(_app(tmp_path)).text)
    (section,) = [e for e in _elements(tree) if e["attrs"].get("id") == ADDRESS_LIST_ID]
    by_id = {e["attrs"].get("id"): e for e in _elements(section)}
    button = by_id[f"{ADDRESS_LIST_ID}-ports"]
    assert button["tag"] == "button"
    assert _text(button) == ADDRESS_LIST_PORTS_LABEL
    assert by_id[f"{ADDRESS_LIST_ID}-local"]["tag"] == "ul"
    off = served_page(_app(tmp_path, on=False)).text
    assert ADDRESS_LIST_SECTION in off
    assert f'id="{ADDRESS_LIST_ID}-ports"' not in off
    assert "list local ports" in (ROOT / "docs" / "DESIGN.md").read_text()
    assert kubectl.calls == []


def test_one_press_sends_one_listing_request(tmp_path, kubectl):
    """Fails if one press sends other than exactly one GET of the listing route."""
    routes = {LISTED: [_ports((7001, "node"))]}
    loaded = [(c["method"], c["path"]) for c in _run(_app(tmp_path), "", routes)["calls"]]
    out = _run(_app(tmp_path), PRESS, routes)
    calls = [(c["method"], c["path"]) for c in out["calls"]]
    assert calls[: len(loaded)] == loaded
    assert calls[len(loaded):] == [("GET", LISTENING_PATH)]
    assert [c for c in out["calls"] if c["method"] == "POST"] == []
    assert kubectl.calls == []


def test_n_ports_make_n_unchecked_rows_as_text(tmp_path, kubectl):
    """Fails if a listed port is missing, ticked, not unchecked, or its process name is rendered
    as markup."""
    routes = {LISTED: [_ports((7001, "node"), (7002, "<b>x</b>"), (7003, "python"))]}
    out = _run(_app(tmp_path), PRESS + SHOW, routes)
    assert out["result"]["rows"] == [
        [ADDRESS_LIST_UNCHECKED, "http://127.0.0.1:7001", "node", False],
        [ADDRESS_LIST_UNCHECKED, "http://127.0.0.1:7002", "<b>x</b>", False],
        [ADDRESS_LIST_UNCHECKED, "http://127.0.0.1:7003", "python", False],
    ]
    assert out["result"]["bold"] == 0
    assert out["result"]["answer"] == ""
    assert kubectl.calls == []


def test_a_port_already_listed_is_not_added_again(tmp_path, kubectl):
    """Fails if a second press repeats a listed port, or a press adding nothing answers
    otherwise than the none line."""
    routes = {
        LISTED: [
            _ports((7001, "node"), (7002, "node")),
            _ports((7002, "node"), (7003, "python")),
            _ports((7001, "node")),
        ]
    }
    out = _run(_app(tmp_path), PRESS + PRESS + SHOW, routes)
    assert [r[1] for r in out["result"]["rows"]] == [
        "http://127.0.0.1:7001", "http://127.0.0.1:7002", "http://127.0.0.1:7003"
    ]
    out = _run(_app(tmp_path), PRESS + PRESS + PRESS + SHOW, routes)
    assert len(out["result"]["rows"]) == 3
    assert out["result"]["answer"] == ADDRESS_LIST_PORTS_NONE
    assert kubectl.calls == []


def test_a_refused_or_failed_listing_keeps_the_list(tmp_path, kubectl):
    """Fails if a refused or failed listing changes a row or answers other than its one line."""
    routes = {
        LISTED: [
            _ports((7001, "node")),
            [502, "lsof could not list the listening TCP ports\nmore"],
        ],
        CHECK: [[200, {"results": [FOUND]}]],
    }
    steps = (
        PRESS + PICK + f"const before = {STATE};\n" + PRESS
        + f"emit({{ before, now: {STATE} }});\n"
    )
    out = _run(_app(tmp_path), steps, routes)
    now = out["result"]["now"]
    assert now["answer"] == "lsof could not list the listening TCP ports"
    assert now["rows"] == out["result"]["before"]["rows"]
    assert now["rows"] == [["found", SHOWN, "node", True]]
    out = _run(_app(tmp_path), PRESS + SHOW, {})
    assert out["result"]["answer"] == LOAD_UNREACHABLE
    assert out["result"]["rows"] == []
    assert kubectl.calls == []


def test_a_listed_row_checks_and_adds_as_a_typed_address(tmp_path, kubectl):
    """Fails if a ticked listed row is checked or added otherwise than the same address typed."""
    routes = {
        LISTED: [_ports((7001, "node"))],
        CHECK: [[200, {"results": [FOUND]}]],
        PREVIEW: [[200, {"entries": [], "proof": PROOF}]],
        ADD: [[200, ADD_DONE_MANY + "demo-local"]],
    }
    listed = _run(_app(tmp_path), PRESS + PICK + ADD_ONLY, routes)
    typed = _run(
        _app(tmp_path),
        f"await typeInto($('{LINES}'), {json.dumps(SHOWN)});\n" + CHECK_PRESS + TICK_AND_ADD,
        routes,
    )
    for path in (ADDRESS_CHECK_PATH, ADD_PREVIEW_PATH, ADD_CONFIRM_PATH):
        assert _bodies(listed, path) == _bodies(typed, path)
        assert len(_bodies(listed, path)) == 1
    assert _bodies(listed, ADDRESS_CHECK_PATH) == [{"addresses": [SHOWN]}]
    assert listed["result"]["rows"] == typed["result"]["rows"]
    assert _bodies(listed, ADD_CONFIRM_PATH)[0]["entries"][0]["address"] == SHOWN
    assert kubectl.calls == []


def test_a_typed_twin_is_sent_once(tmp_path, kubectl):
    """Fails if the tick does not check the listed address at once, or the press then sends a
    ticked listed address equal to a typed line twice."""
    steps = PRESS + PICK + f"await typeInto($('{LINES}'), {json.dumps(SHOWN)});\n" + CHECK_PRESS
    routes = {LISTED: [_ports((7001, "node"))], CHECK: [[200, {"results": [FOUND]}]]}
    out = _run(_app(tmp_path), steps, routes)
    assert [b["addresses"] for b in _bodies(out, ADDRESS_CHECK_PATH)] == [[SHOWN], [SHOWN]]
    assert kubectl.calls == []


TICKS = (
    "emit({\n"
    f"  answer: $('{ANSWER}').textContent,\n"
    f"  button: $('{BUTTON}').textContent,\n"
    f"  checked: $$('{ROWS}').map((li) => [li.dataset.state,\n"
    "    li.querySelector('input[data-tick]').checked === true,\n"
    "    li.querySelector('input[data-tick]').disabled === true]),\n"
    f"  local: $$('{LOCAL}').map((li) => [li.dataset.state,\n"
    "    li.querySelector('input[data-pick]').checked === true]),\n"
    "});\n"
)
BOX = f"$$('{LOCAL}')[0].querySelector('input[data-pick]')"


def _checks(out: dict) -> list:
    return [b["addresses"] for b in _bodies(out, ADDRESS_CHECK_PATH)]


def test_ticking_a_listed_port_checks_it_at_once(tmp_path, kubectl):
    """Fails if a tick sends other than one check naming only its address, or the found answer
    is not shown as a ticked, counted row."""
    routes = {LISTED: [_ports((7001, "node"))], CHECK: [[200, {"results": [FOUND]}]]}
    out = _run(_app(tmp_path), PRESS + PICK + TICKS, routes)
    assert _bodies(out, ADDRESS_CHECK_PATH) == [{"addresses": [SHOWN]}]
    assert out["result"]["checked"] == [["found", True, False]]
    assert out["result"]["local"] == [["found", True]]
    assert out["result"]["button"] == label(1)
    assert kubectl.calls == []


@pytest.mark.parametrize(
    "answer",
    [_result(address=SHOWN, state="refused"), {**FOUND, "registered": True}],
)
def test_a_listed_port_not_addable_is_checked_not_ticked(tmp_path, kubectl, answer):
    """Fails if a listed port whose answer cannot be added stays ticked or is counted."""
    routes = {LISTED: [_ports((7001, "node"))], CHECK: [[200, {"results": [answer]}]]}
    out = _run(_app(tmp_path), PRESS + PICK + TICKS, routes)
    assert len(_bodies(out, ADDRESS_CHECK_PATH)) == 1
    assert out["result"]["checked"] == [[answer["state"], False, True]]
    assert out["result"]["local"] == [[answer["state"], False]]
    assert out["result"]["button"] == label(0)
    assert kubectl.calls == []


def test_a_failed_tick_check_unticks_the_port(tmp_path, kubectl):
    """Fails if a failed tick check leaves the port ticked, makes a row, or answers other than
    its one line."""
    routes = {LISTED: [_ports((7001, "node"))], CHECK: [[502, "check failed\nmore"]]}
    out = _run(_app(tmp_path), PRESS + PICK + TICKS, routes)
    assert out["result"]["answer"] == "check failed"
    assert out["result"]["local"] == [[ADDRESS_LIST_UNCHECKED, False]]
    assert out["result"]["checked"] == []
    assert out["result"]["button"] == label(0)
    out = _run(_app(tmp_path), PRESS + PICK + TICKS, {LISTED: [_ports((7001, "node"))]})
    assert out["result"]["answer"] == LOAD_UNREACHABLE
    assert out["result"]["local"] == [[ADDRESS_LIST_UNCHECKED, False]]
    assert kubectl.calls == []


def test_untick_then_retick_counts_once(tmp_path, kubectl):
    """Fails if an untick keeps the checked row or count, or a re-tick counts twice."""
    routes = {LISTED: [_ports((7001, "node"))], CHECK: [[200, {"results": [FOUND]}]]}
    out = _run(_app(tmp_path), PRESS + PICK + UNPICK + TICKS, routes)
    assert out["result"]["checked"] == []
    assert out["result"]["button"] == label(0)
    assert out["result"]["local"] == [[ADDRESS_LIST_UNCHECKED, False]]
    out = _run(_app(tmp_path), PRESS + PICK + UNPICK + PICK + TICKS, routes)
    assert _checks(out) == [[SHOWN], [SHOWN]]
    assert out["result"]["checked"] == [["found", True, False]]
    assert out["result"]["button"] == label(1)
    assert kubectl.calls == []


def test_an_answer_after_untick_is_dropped(tmp_path, kubectl):
    """Fails if an answer landing after its port was unticked makes a row or counts."""
    routes = {LISTED: [_ports((7001, "node"))], CHECK: [[200, {"results": [FOUND]}]]}
    steps = (
        PRESS + f"{BOX}.checked = true;\n" + f"click({BOX});\n"
        + f"{BOX}.checked = false;\n" + f"await click({BOX});\n" + TICKS
    )
    out = _run(_app(tmp_path), steps, routes)
    assert _checks(out) == [[SHOWN]]
    assert out["result"]["checked"] == []
    assert out["result"]["button"] == label(0)
    assert kubectl.calls == []


def test_a_press_overtaking_a_tick_counts_once(tmp_path, kubectl):
    """Fails if a check press made before a tick's answer lands leaves two rows or counts the
    address twice."""
    routes = {LISTED: [_ports((7001, "node"))], CHECK: [[200, {"results": [FOUND]}]]}
    steps = PRESS + f"{BOX}.checked = true;\n" + f"click({BOX});\n" + CHECK_PRESS + TICKS
    out = _run(_app(tmp_path), steps, routes)
    assert _checks(out) == [[SHOWN], [SHOWN]]
    assert out["result"]["checked"] == [["found", True, False]]
    assert out["result"]["button"] == label(1)
    assert kubectl.calls == []


def test_a_check_press_after_a_tick_counts_once(tmp_path, kubectl):
    """Fails if a check press after a settled tick leaves two rows or counts the address twice."""
    routes = {LISTED: [_ports((7001, "node"))], CHECK: [[200, {"results": [FOUND]}]]}
    out = _run(_app(tmp_path), PRESS + PICK + CHECK_PRESS + TICKS, routes)
    assert out["result"]["checked"] == [["found", True, False]]
    assert out["result"]["button"] == label(1)
    assert kubectl.calls == []


def test_the_docs_state_the_at_once_rule(kubectl):
    """Fails if a doc still states the next-check rule, or the design stops stating the at-once
    rule."""
    for name in ("README.md", "docs/SETUP.md", "docs/DESIGN.md"):
        assert "by the next check" not in (ROOT / name).read_text()
    design = " ".join((ROOT / "docs" / "DESIGN.md").read_text().split())
    assert "Ticking a listed row checks that one address at once" in design
    assert kubectl.calls == []


def test_the_page_reads_the_real_listing_shape(tmp_path, kubectl):
    """Fails if the page cannot read the listing route's own answer into a row."""
    app = _app(tmp_path)
    client = TestClient(app, base_url="http://127.0.0.1:9123", client=("127.0.0.1", 50000))
    page = client.get("/").text
    token = page.split('name="portdeck-token" content="', 1)[1].split('"', 1)[0]
    headers = {"x-portdeck-token": token, "x-portdeck-request": "1"}
    answer = client.get(LISTENING_PATH, headers=headers)
    assert answer.status_code == 200, answer.text
    out = _run(_app(tmp_path), PRESS + SHOW, {LISTED: [[200, answer.json()]]})
    assert [r[1:3] for r in out["result"]["rows"]] == [[SHOWN, "node"]]
    assert kubectl.calls == []
